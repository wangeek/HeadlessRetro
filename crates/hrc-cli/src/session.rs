//! Connection helper: one `Session` wraps any HeadlessContainer (built-in demo
//! or a remote TCP bridge) and tracks the current container frame index.

use anyhow::{bail, Context, Result};
use hrc_core::Frame;
use hrc_protocol::{
    FrameView, HeadlessContainer, InputEvent, RemoteContainer, StateInfo, StepInfo,
    PROTOCOL_VERSION,
};
use hrc_reference::DemoGame;

/// Resolve a `--container` spec: `builtin` (the Moss Knight reference game) or a
/// TCP address such as `tcp://127.0.0.1:7801` / `127.0.0.1:7801`.
pub fn open_container(spec: &str) -> Result<Box<dyn HeadlessContainer>> {
    let s = spec.trim();
    if s.eq_ignore_ascii_case("builtin")
        || s.eq_ignore_ascii_case("demo")
        || s.eq_ignore_ascii_case("builtin-demo")
    {
        return Ok(Box::new(DemoGame::new()));
    }
    let addr = s.strip_prefix("tcp://").unwrap_or(s);
    if addr.contains(':') && !addr.contains('\\') && !addr.contains('/') {
        let conn = RemoteContainer::connect(addr).with_context(|| {
            format!("connecting to headless container at {addr} (is `hrc serve` running?)")
        })?;
        return Ok(Box::new(conn));
    }
    bail!("unknown container spec {spec:?}: use `builtin` or `tcp://HOST:PORT`")
}

pub struct Session {
    pub container: Box<dyn HeadlessContainer>,
    pub info: hrc_protocol::ContainerInfo,
    /// Last known container frame index (restored by load_state).
    pub frame_index: u64,
}

impl Session {
    pub fn start(spec: &str) -> Result<Self> {
        let mut container = open_container(spec)?;
        let info = container.hello().context("container hello handshake failed")?;
        if info.protocol != PROTOCOL_VERSION {
            bail!(
                "container speaks protocol {:?}, this CLI speaks {PROTOCOL_VERSION:?}",
                info.protocol
            );
        }
        if info.width == 0 || info.height == 0 {
            bail!("container reported invalid frame geometry {}x{}", info.width, info.height);
        }
        let frame_index = info.frame_index;
        Ok(Self {
            container,
            info,
            frame_index,
        })
    }

    pub fn read_raw(&mut self) -> Result<Frame> {
        let payload = self.container.read_frame(FrameView::Raw)?;
        payload.to_frame().context("decoding container frame")
    }

    pub fn read_present(&mut self) -> Result<Frame> {
        let payload = self.container.read_frame(FrameView::Present)?;
        payload.to_frame().context("decoding presented frame")
    }

    pub fn step(&mut self, n: u32) -> Result<StepInfo> {
        let info = self.container.step_frame(n)?;
        self.frame_index = info.frame_index;
        Ok(info)
    }

    pub fn send(&mut self, event: InputEvent) -> Result<()> {
        self.container.send_input(event)
    }

    pub fn save_state(&mut self, id: &str) -> Result<StateInfo> {
        self.container.save_state(id)
    }

    pub fn load_state(&mut self, id: &str) -> Result<StateInfo> {
        let info = self.container.load_state(id)?;
        self.frame_index = info.frame_index;
        Ok(info)
    }
}
