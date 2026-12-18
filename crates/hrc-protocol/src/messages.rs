//! Wire types and the transport-neutral [`HeadlessContainer`] trait.
//!
//! Every transport (in-process `DemoGame`, TCP bridge, future DOSBox hook)
//! exposes exactly the same five primitives:
//!
//! 1. [`HeadlessContainer::read_frame`]   — current raw framebuffer (optional palette)
//! 2. [`HeadlessContainer::send_input`]   — inject keyboard / mouse events
//! 3. [`HeadlessContainer::step_frame`]   — advance the emulated clock by exactly n frames
//! 4. [`HeadlessContainer::save_state`] / [`HeadlessContainer::load_state`]
//! 5. [`HeadlessContainer::inject_overlay`] — install the hash -> HD PNG overlay table
//!
//! plus `hello` (capability discovery) and `ping` (liveness). No other op exists:
//! if a container speaks this protocol, the compiler can drive it unmodified.

use anyhow::{bail, Result};
use base64::engine::general_purpose::STANDARD;
use base64::Engine as _;
use hrc_core::Frame;
use serde::{Deserialize, Serialize};
use serde_json::Value;

pub const PROTOCOL_VERSION: &str = "hrc/1";

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "op", rename_all = "snake_case")]
pub enum Request {
    /// Capability discovery. Must be the first request on a new connection.
    Hello,
    ReadFrame {
        /// `raw` (default): original low-resolution framebuffer.
        /// `present`: post-`inject_overlay` frame, usually at HD resolution.
        #[serde(default)]
        view: FrameView,
    },
    SendInput {
        event: InputEvent,
    },
    /// Advance emulated time by exactly `n` video frames (n >= 0).
    StepFrame {
        n: u32,
    },
    SaveState {
        id: String,
    },
    LoadState {
        id: String,
    },
    InjectOverlay {
        overlay: WireOverlay,
    },
    Ping,
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum FrameView {
    #[default]
    Raw,
    Present,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum InputEvent {
    Key {
        /// Logical key name, e.g. `Enter`, `Escape`, `ArrowLeft`, `KeyZ`, `Space`.
        key: String,
        action: ButtonAction,
    },
    /// Relative mouse motion in native low-resolution pixels.
    MouseMove { dx: i32, dy: i32 },
    MouseButton { button: MouseButton, action: ButtonAction },
}

impl InputEvent {
    pub fn key(key: &str, action: ButtonAction) -> Self {
        InputEvent::Key {
            key: key.to_string(),
            action,
        }
    }
    pub fn key_down(key: &str) -> Self {
        Self::key(key, ButtonAction::Down)
    }
    pub fn key_up(key: &str) -> Self {
        Self::key(key, ButtonAction::Up)
    }
    pub fn tap(key: &str) -> Self {
        Self::key(key, ButtonAction::Tap)
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ButtonAction {
    Down,
    Up,
    /// Down immediately followed by Up (does not stay held across steps).
    Tap,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum MouseButton {
    Left,
    Right,
    Middle,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct FramePayload {
    pub width: u32,
    pub height: u32,
    /// RGBA8, straight alpha, row-major, base64.
    pub rgba: String,
    /// Optional 256-entry RGB palette, 768 bytes base64. Informational.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub palette: Option<String>,
}

impl FramePayload {
    pub fn from_frame(frame: &Frame) -> Self {
        Self {
            width: frame.width,
            height: frame.height,
            rgba: STANDARD.encode(&frame.rgba),
            palette: None,
        }
    }

    pub fn to_frame(&self) -> Result<Frame> {
        let bytes = STANDARD
            .decode(self.rgba.as_bytes())
            .map_err(|e| anyhow::anyhow!("invalid base64 frame: {e}"))?;
        Frame::new(self.width, self.height, bytes)
    }

    pub fn palette_bytes(&self) -> Result<Option<Vec<u8>>> {
        match &self.palette {
            None => Ok(None),
            Some(p) => Ok(Some(
                STANDARD
                    .decode(p.as_bytes())
                    .map_err(|e| anyhow::anyhow!("invalid base64 palette: {e}"))?,
            )),
        }
    }
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(default)]
pub struct Capabilities {
    pub read_frame: bool,
    pub send_input: bool,
    pub step_frame: bool,
    pub save_state: bool,
    pub load_state: bool,
    pub inject_overlay: bool,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ContainerInfo {
    pub protocol: String,
    /// Adapter name, e.g. `builtin-demo`, `dosbox-staging`.
    pub container: String,
    pub game_id: String,
    pub width: u32,
    pub height: u32,
    /// Number of video frames stepped since the container started.
    pub frame_index: u64,
    pub capabilities: Capabilities,
    #[serde(default)]
    pub notes: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct StepInfo {
    pub frame_index: u64,
    pub stepped: u32,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct StateInfo {
    pub id: String,
    pub frame_index: u64,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct OverlayEntry {
    /// 32 lowercase hex characters (BlockHash).
    pub hash: String,
    /// Base64-encoded RGBA PNG.
    pub png: String,
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct WireOverlay {
    pub tile_size: u32,
    pub scale: u32,
    pub entries: Vec<OverlayEntry>,
}

#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct Response {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub result: Option<Value>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub error: Option<RpcError>,
}

impl Response {
    pub fn ok(result: Value) -> Self {
        Self {
            result: Some(result),
            error: None,
        }
    }
    pub fn err(code: &str, message: impl Into<String>) -> Self {
        Self {
            result: None,
            error: Some(RpcError {
                code: code.to_string(),
                message: message.into(),
            }),
        }
    }
    pub fn is_ok(&self) -> bool {
        self.error.is_none()
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RpcError {
    pub code: String,
    pub message: String,
}

/// The five atomic primitives every headless container adapter implements.
///
/// The trait is intentionally payload-oriented (the same JSON structs travel on
/// the wire), so a single implementation can be used in-process or via the TCP
/// bridge with no adapter code differences.
pub trait HeadlessContainer: Send {
    fn hello(&mut self) -> Result<ContainerInfo>;
    fn read_frame(&mut self, view: FrameView) -> Result<FramePayload>;
    fn send_input(&mut self, event: InputEvent) -> Result<()>;
    fn step_frame(&mut self, n: u32) -> Result<StepInfo>;
    fn save_state(&mut self, id: &str) -> Result<StateInfo>;
    fn load_state(&mut self, id: &str) -> Result<StateInfo>;
    fn inject_overlay(&mut self, overlay: WireOverlay) -> Result<usize>;
}

/// Decode a wire overlay entry list into `(hash, PNG bytes)` pairs.
pub fn decode_overlay_entries(overlay: &WireOverlay) -> Result<Vec<(String, Vec<u8>)>> {
    let mut out = Vec::with_capacity(overlay.entries.len());
    for e in &overlay.entries {
        if e.hash.len() != 32 || !e.hash.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase()) {
            bail!("overlay entry hash {:?} is not a lowercase 32-hex block hash", e.hash);
        }
        let bytes = STANDARD
            .decode(e.png.as_bytes())
            .map_err(|err| anyhow::anyhow!("overlay entry {} has invalid base64 png: {err}", e.hash))?;
        out.push((e.hash.clone(), bytes));
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn request_json_shapes() {
        let j = serde_json::to_string(&Request::StepFrame { n: 3 }).unwrap();
        assert_eq!(j, r#"{"op":"step_frame","n":3}"#);
        let r: Request = serde_json::from_str(r#"{"op":"read_frame"}"#).unwrap();
        assert_eq!(r, Request::ReadFrame { view: FrameView::Raw });
        let r: Request = serde_json::from_str(r#"{"op":"send_input","event":{"type":"key","key":"Enter","action":"tap"}}"#).unwrap();
        assert_eq!(r, Request::SendInput { event: InputEvent::tap("Enter") });
        let r: Request = serde_json::from_str(r#"{"op":"load_state","id":"s-1"}"#).unwrap();
        assert_eq!(r, Request::LoadState { id: "s-1".into() });
    }

    #[test]
    fn frame_payload_roundtrip() {
        let f = Frame::filled(2, 2, [1, 2, 3, 255]);
        let p = FramePayload::from_frame(&f);
        assert_eq!(p.to_frame().unwrap(), f);
        let j = serde_json::to_string(&p).unwrap();
        let back: FramePayload = serde_json::from_str(&j).unwrap();
        assert_eq!(back, p);
    }

    #[test]
    fn bad_overlay_hash_rejected() {
        let overlay = WireOverlay {
            tile_size: 16,
            scale: 4,
            entries: vec![OverlayEntry { hash: "nope".into(), png: STANDARD.encode(b"x") }],
        };
        assert!(decode_overlay_entries(&overlay).is_err());
    }
}
