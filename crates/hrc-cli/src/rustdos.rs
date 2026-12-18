//! rust-dos container adapter.
//!
//! `rust-dos` (https://github.com/dividebysandwich/rust-dos, GPL-2.0-or-later) ships a
//! debug HTTP server with just about everything hrc/1 needs: screenshots, key/mouse
//! input, whole-machine save states and a deterministic (emulated-time) mode.
//! This module launches it headless, talks to that HTTP API and exposes the resulting
//! session as an ordinary [`HeadlessContainer`] (so `hrc serve` / `hrc compile` /
//! `hrc overlay` work against `tcp://...` without knowing anything about rust-dos).
//!
//! Mapping notes
//! -------------
//! * `read_frame(raw)` = `GET /api/screenshot?format=raw` (RGB24). For modes that the
//!   emulator draws doubled (e.g. `Graphics320x200` is a 640x400 picture), we sample
//!   every 2nd pixel and return the native 320x200 frame, i.e. `video.width/height`.
//! * `step_frame(n)` advances deterministic emulated time by `n * frame_ms`
//!   (default 10 ms — rust-dos' own input tick). The protocol's `frame_index` is
//!   `emulated_ms / frame_ms`, restored by `load_state`. It is NOT a VBlank-exact
//!   count: DOS has no single frame clock, and the debug API only offers emulated ms.
//! * `save_state/load_state` map ids to files under a per-process temp folder and use
//!   `POST /api/state/save|load`. The whole machine is in the state; host files are not.
//! * `inject_overlay` installs the hash table in the bridge and `view=present` is
//!   composited with `hrc_core::composite_frame` (same algorithm as the runtime).
//! * The emulator is started with `SDL_VIDEO_DRIVER=dummy`, `--no-config`,
//!   `--deterministic --cycles N --start-time ...`, `--audio-output null`.

use anyhow::{anyhow, bail, Context, Result};
use hrc_core::io::decode_png;
use hrc_core::{composite_frame, Frame, OverlayTable};
use hrc_protocol::{
    decode_overlay_entries, ButtonAction, Capabilities, ContainerInfo, FramePayload, FrameView,
    HeadlessContainer, InputEvent, MouseButton, StateInfo, StepInfo, WireOverlay,
    PROTOCOL_VERSION,
};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::fs;
use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream, ToSocketAddrs};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

#[derive(Debug, Clone)]
pub struct RustDosConfig {
    /// Path to rust-dos.exe (or a bare name resolved via PATH).
    pub exe: PathBuf,
    /// Folder mounted as C:. It must already contain the game and its AUTOEXEC.BAT.
    pub game_dir: PathBuf,
    pub game_id: String,
    pub cycles: u32,
    pub start_time: String,
    /// Emulated milliseconds per `step_frame(1)`. Keep 10 = rust-dos input tick.
    pub frame_ms: u64,
    /// Optional: after startup, advance emulated time to this many ms before serving.
    pub boot_ms: Option<u64>,
    pub log: Option<PathBuf>,
}

struct HttpResponse {
    status: u16,
    headers: HashMap<String, String>,
    body: Vec<u8>,
}

fn decode_chunked(body: &[u8]) -> Result<Vec<u8>> {
    let mut out = Vec::new();
    let mut i = 0usize;
    loop {
        let Some(pos) = body[i..].windows(2).position(|w| w == b"\r\n") else {
            bail!("rust-dos sent a truncated chunked body");
        };
        let line = std::str::from_utf8(&body[i..i + pos]).unwrap_or("");
        let size = usize::from_str_radix(line.split(';').next().unwrap_or("").trim(), 16)
            .with_context(|| format!("bad chunk size line {line:?}"))?;
        i += pos + 2;
        if size == 0 {
            break;
        }
        if i + size > body.len() {
            bail!("rust-dos chunk exceeds the response body");
        }
        out.extend_from_slice(&body[i..i + size]);
        i += size + 2;
    }
    Ok(out)
}

fn http_request(
    addr: &str,
    method: &str,
    path: &str,
    body: Option<&[u8]>,
    timeout: Duration,
) -> Result<HttpResponse> {
    let sock = addr
        .to_socket_addrs()
        .with_context(|| format!("resolving rust-dos debug address {addr}"))?
        .next()
        .ok_or_else(|| anyhow!("rust-dos debug address {addr} did not resolve"))?;
    let mut stream = TcpStream::connect_timeout(&sock, Duration::from_secs(3))
        .with_context(|| format!("connecting to rust-dos debug server at {addr}"))?;
    stream.set_nodelay(true).ok();
    stream.set_read_timeout(Some(timeout)).ok();
    stream.set_write_timeout(Some(Duration::from_secs(10))).ok();
    let mut req = format!(
        "{method} {path} HTTP/1.1\r\nHost: {addr}\r\nAccept: */*\r\nConnection: close\r\n"
    );
    if let Some(b) = body {
        req.push_str("Content-Type: application/json\r\n");
        req.push_str(&format!("Content-Length: {}\r\n", b.len()));
    }
    req.push_str("\r\n");
    stream.write_all(req.as_bytes())?;
    if let Some(b) = body {
        stream.write_all(b)?;
    }
    stream.flush()?;
    let mut buf = Vec::new();
    stream
        .read_to_end(&mut buf)
        .with_context(|| format!("reading rust-dos debug response for {method} {path}"))?;
    let split = buf
        .windows(4)
        .position(|w| w == b"\r\n\r\n")
        .ok_or_else(|| anyhow!("rust-dos debug server sent a malformed HTTP response"))?;
    let head = String::from_utf8_lossy(&buf[..split]);
    let mut lines = head.lines();
    let status_line = lines.next().unwrap_or("");
    let status: u16 = status_line
        .split_whitespace()
        .nth(1)
        .and_then(|s| s.parse().ok())
        .ok_or_else(|| anyhow!("rust-dos debug server sent a bad status line: {status_line:?}"))?;
    let mut headers = HashMap::new();
    for line in lines {
        if let Some((k, v)) = line.split_once(':') {
            headers.insert(k.trim().to_ascii_lowercase(), v.trim().to_string());
        }
    }
    let raw_body = &buf[split + 4..];
    let body = if headers
        .get("transfer-encoding")
        .map(|v| v.to_ascii_lowercase().contains("chunked"))
        .unwrap_or(false)
    {
        decode_chunked(raw_body)?
    } else {
        raw_body.to_vec()
    };
    Ok(HttpResponse {
        status,
        headers,
        body,
    })
}

fn error_text(v: &Value) -> String {
    if let Some(e) = v.get("error") {
        if let Some(s) = e.as_str() {
            return s.to_string();
        }
    }
    v.to_string()
}

/// Check an HTTP status and parse a JSON body. Rust-dos returns 4xx/409 with
/// `{"error": "...", ...}` for every refusal, which we surface verbatim.
fn parse_ok(resp: &HttpResponse, what: &str) -> Result<Value> {
    let value: Value = serde_json::from_slice(&resp.body)
        .with_context(|| format!("rust-dos {what}: response is not JSON (HTTP {})", resp.status))?;
    if !(200..300).contains(&resp.status) {
        bail!("rust-dos {what} failed (HTTP {}): {}", resp.status, error_text(&value));
    }
    Ok(value)
}

fn debug_get(addr: &str, path: &str, timeout: Duration) -> Result<Value> {
    let resp = http_request(addr, "GET", path, None, timeout)?;
    parse_ok(&resp, path)
}

fn debug_post(addr: &str, path: &str, body: &Value, timeout: Duration) -> Result<Value> {
    let bytes = serde_json::to_vec(body)?;
    let resp = http_request(addr, "POST", path, Some(&bytes), timeout)?;
    parse_ok(&resp, path)
}

pub struct RustDosBridge {
    addr: String,
    child: Child,
    frame_ms: u64,
    game_id: String,
    emu_ms: u64,
    states_dir: PathBuf,
    state_paths: HashMap<String, PathBuf>,
    overlay: Option<(OverlayTable, u32, u32)>,
}

impl RustDosBridge {
    pub fn start(cfg: &RustDosConfig) -> Result<Self> {
        if cfg.frame_ms == 0 {
            bail!("frame_ms must be > 0");
        }
        if !cfg.game_dir.is_dir() {
            bail!("rust-dos drive C directory does not exist: {}", cfg.game_dir.display());
        }
        // Reserve a port by binding :0, then let rust-dos take it. A tiny race is
        // acceptable for a local dev bridge.
        let probe = TcpListener::bind("127.0.0.1:0").context("picking a free debug port")?;
        let addr = probe.local_addr()?.to_string();
        drop(probe);

        let states_dir = std::env::temp_dir().join(format!(
            "hrc-rustdos-{}-{}",
            std::process::id(),
            Instant::now().elapsed().as_nanos()
        ));
        fs::create_dir_all(&states_dir)?;
        let log_path = cfg.log.clone().unwrap_or_else(|| states_dir.join("rust-dos.log"));

        let exe_parent = cfg
            .exe
            .parent()
            .filter(|p| !p.as_os_str().is_empty())
            .map(|p| p.to_path_buf())
            .unwrap_or_else(|| std::env::current_dir().unwrap_or_else(|_| PathBuf::from(".")));

        let mut command = Command::new(&cfg.exe);
        command
            .arg("--no-config")
            .arg("-d")
            .arg(&cfg.game_dir)
            .arg("--debug-server")
            .arg(&addr)
            .arg("--deterministic")
            .arg("--cycles")
            .arg(cfg.cycles.to_string())
            .arg("--start-time")
            .arg(&cfg.start_time)
            .arg("--audio-output")
            .arg("null")
            .arg("--no-run-lock")
            .arg("--log")
            .arg(&log_path)
            .arg("--exit-with-parent")
            .env("SDL_VIDEO_DRIVER", "dummy")
            .current_dir(&exe_parent)
            .stdout(Stdio::null())
            .stderr(Stdio::inherit());
        let mut child = command
            .spawn()
            .with_context(|| format!("starting rust-dos ({})", cfg.exe.display()))?;

        // Wait for the debug server to come up (or the child to die with an error).
        let t0 = Instant::now();
        loop {
            if let Ok(Some(status)) = child.try_wait() {
                let _ = fs::remove_dir_all(&states_dir);
                bail!(
                    "rust-dos exited before its debug server came up ({status}); log: {}",
                    log_path.display()
                );
            }
            if let Ok(resp) = http_request(&addr, "GET", "/api/status", None, Duration::from_secs(2)) {
                if resp.status == 200 {
                    break;
                }
            }
            if t0.elapsed() > Duration::from_secs(30) {
                let _ = child.kill();
                let _ = fs::remove_dir_all(&states_dir);
                bail!(
                    "rust-dos debug server at {addr} did not answer /api/status within 30s (log: {})",
                    log_path.display()
                );
            }
            std::thread::sleep(Duration::from_millis(100));
        }

        let mut bridge = Self {
            addr,
            child,
            frame_ms: cfg.frame_ms,
            game_id: cfg.game_id.clone(),
            emu_ms: 0,
            states_dir,
            state_paths: HashMap::new(),
            overlay: None,
        };
        let st = bridge.status()?;
        bridge.update_clock(&st);
        if let Some(boot_ms) = cfg.boot_ms {
            if boot_ms > bridge.emu_ms {
                bridge.run_until(boot_ms)?;
            }
        }
        Ok(bridge)
    }

    fn status(&self) -> Result<Value> {
        debug_get(&self.addr, "/api/status", Duration::from_secs(15))
    }

    fn update_clock(&mut self, status: &Value) {
        if let Some(ms) = status
            .pointer("/deterministic/emulated_ms")
            .and_then(|v| v.as_u64())
        {
            self.emu_ms = ms;
        }
    }

    fn frame_index(&self) -> u64 {
        self.emu_ms / self.frame_ms
    }

    fn run_until(&mut self, target_ms: u64) -> Result<()> {
        if target_ms <= self.emu_ms {
            return Ok(());
        }
        let body = json!({ "until_ms": target_ms });
        let started = debug_post(&self.addr, "/api/control/resume", &body, Duration::from_secs(15))?;
        let op = started
            .get("op")
            .and_then(|v| v.as_i64())
            .or_else(|| started.get("req").and_then(|v| v.as_i64()))
            .ok_or_else(|| anyhow!("rust-dos resume response had no op: {started}"))?;
        // The wait request blocks until the deterministic run stops (paused) or the
        // harness times out. In our measurements a 10-emulated-second run took ~11s
        // real on this host but the call can be long for big crawls, so be generous.
        let wait_path = format!("/api/control/wait?op={op}&timeout_ms=1800000");
        let stopped = debug_get(&self.addr, &wait_path, Duration::from_secs(1800))
            .with_context(|| format!("waiting for rust-dos operation {op} (until_ms={target_ms})"))?;
        let _ = stopped;
        let st = self.status()?;
        self.update_clock(&st);
        if st.get("paused").and_then(|v| v.as_bool()) != Some(true) {
            bail!("rust-dos did not pause after we ran to until_ms={target_ms}: paused={:?}", st.get("paused"));
        }
        Ok(())
    }

    fn native_dims(status: &Value) -> (u32, u32) {
        let v = &status["video"];
        let w = v.get("width").and_then(|x| x.as_u64()).unwrap_or(0) as u32;
        let h = v.get("height").and_then(|x| x.as_u64()).unwrap_or(0) as u32;
        (w, h)
    }

    fn fetch_frame(&mut self) -> Result<Frame> {
        let status = self.status()?;
        let (nw, nh) = Self::native_dims(&status);
        if nw == 0 || nh == 0 {
            bail!("rust-dos status has no video dimensions yet");
        }
        // /api/screenshot?format=raw = RGB24 with x-width / x-height / x-pixel-format headers
        let resp = http_request(
            &self.addr,
            "GET",
            "/api/screenshot?format=raw",
            None,
            Duration::from_secs(60),
        )?;
        if resp.status != 200 {
            bail!(
                "rust-dos screenshot failed (HTTP {}): {}",
                resp.status,
                String::from_utf8_lossy(&resp.body[..resp.body.len().min(300)])
            );
        }
        let rw: u32 = resp.headers.get("x-width").and_then(|s| s.parse().ok()).unwrap_or(0);
        let rh: u32 = resp.headers.get("x-height").and_then(|s| s.parse().ok()).unwrap_or(0);
        let fmt = resp.headers.get("x-pixel-format").map(|s| s.as_str()).unwrap_or("");
        if rw == 0 || rh == 0 || !fmt.eq_ignore_ascii_case("RGB24") {
            bail!("rust-dos raw screenshot headers unexpected: width={rw} height={rh} format={fmt:?}");
        }
        let expect = rw as usize * rh as usize * 3;
        if resp.body.len() != expect {
            bail!("rust-dos raw screenshot has {} bytes, expected {expect}", resp.body.len());
        }
        // Small VGA modes are doubled by rust-dos (320x200 -> 640x400 picture).
        // Sample the top-left pixel of each 2x2 block to get the native frame back.
        let factor = if nw * 2 == rw && nh * 2 == rh { 2u32 } else if nw == rw && nh == rh { 1 } else {
            bail!("rust-dos video size {nw}x{nh} and screenshot {rw}x{rh} disagree");
        };
        let mut rgba = vec![0u8; nw as usize * nh as usize * 4];
        for y in 0..nh {
            for x in 0..nw {
                let si = ((y * factor) as usize * rw as usize + (x * factor) as usize) * 3;
                let di = (y as usize * nw as usize + x as usize) * 4;
                rgba[di] = resp.body[si];
                rgba[di + 1] = resp.body[si + 1];
                rgba[di + 2] = resp.body[si + 2];
                rgba[di + 3] = 255;
            }
        }
        Frame::new(nw, nh, rgba)
    }

    fn normalize_key(key: &str) -> String {
        match key {
            "Enter" | "NumpadEnter" => "enter".into(),
            "Escape" => "esc".into(),
            "ArrowLeft" => "left".into(),
            "ArrowRight" => "right".into(),
            "ArrowUp" => "up".into(),
            "ArrowDown" => "down".into(),
            "Space" => "space".into(),
            "Backspace" => "backspace".into(),
            "Tab" => "tab".into(),
            "Delete" => "delete".into(),
            "Insert" => "insert".into(),
            "Home" => "home".into(),
            "End" => "end".into(),
            "PageUp" => "pageup".into(),
            "PageDown" => "pagedown".into(),
            _ => {
                if let Some(rest) = key.strip_prefix("Key") {
                    if rest.len() == 1 && rest.chars().next().unwrap().is_ascii_alphabetic() {
                        return rest.to_ascii_lowercase();
                    }
                }
                if let Some(rest) = key.strip_prefix("Digit") {
                    if rest.len() == 1 && rest.chars().next().unwrap().is_ascii_digit() {
                        return rest.to_string();
                    }
                }
                let low = key.to_ascii_lowercase();
                if low.starts_with('f') && low[1..].parse::<u8>().is_ok() {
                    return low;
                }
                low
            }
        }
    }
}

impl HeadlessContainer for RustDosBridge {
    fn hello(&mut self) -> Result<ContainerInfo> {
        let st = self.status()?;
        let (w, h) = Self::native_dims(&st);
        if w == 0 || h == 0 {
            bail!("rust-dos reports no video mode");
        }
        Ok(ContainerInfo {
            protocol: PROTOCOL_VERSION.to_string(),
            container: "rust-dos-1.x".to_string(),
            game_id: self.game_id.clone(),
            width: w,
            height: h,
            frame_index: self.frame_index(),
            capabilities: Capabilities {
                read_frame: true,
                send_input: true,
                step_frame: true,
                save_state: true,
                load_state: true,
                inject_overlay: true,
            },
            notes: vec![
                format!(
                    "rust-dos debug-server bridge; deterministic emulated clock; frame_index = emulated_ms / {}ms",
                    self.frame_ms
                ),
                "read_frame returns native video.width x video.height (doubled small modes are downsampled 2x)".into(),
                "step_frame(n) = advance emulated time by n*frame_ms; not a VBlank-exact frame count".into(),
                "save states live in a temp directory and last for this process".into(),
            ],
        })
    }

    fn read_frame(&mut self, view: FrameView) -> Result<FramePayload> {
        let raw = self.fetch_frame()?;
        match view {
            FrameView::Raw => Ok(FramePayload::from_frame(&raw)),
            FrameView::Present => {
                let Some((table, tile_size, scale)) = self.overlay.as_ref() else {
                    bail!("present view requested before inject_overlay installed a table");
                };
                let (out, _) = composite_frame(&raw, table, *tile_size, *scale)?;
                Ok(FramePayload::from_frame(&out))
            }
        }
    }

    fn send_input(&mut self, event: InputEvent) -> Result<()> {
        match event {
            InputEvent::Key { key, action } => {
                let name = Self::normalize_key(&key);
                let mut body = json!({ "key": name });
                match action {
                    ButtonAction::Down => body["action"] = json!("down"),
                    ButtonAction::Up => body["action"] = json!("up"),
                    ButtonAction::Tap => {
                        // rust-dos' default key action is a press (tap).
                    }
                }
                debug_post(&self.addr, "/api/input/key?wait=false", &body, Duration::from_secs(15))?;
            }
            InputEvent::MouseMove { dx, dy } => {
                let body = json!({ "action": "move", "dx": dx, "dy": dy });
                debug_post(&self.addr, "/api/input/mouse?wait=false", &body, Duration::from_secs(15))?;
            }
            InputEvent::MouseButton { button, action } => {
                let b = match button {
                    MouseButton::Left => "left",
                    MouseButton::Right => "right",
                    MouseButton::Middle => "middle",
                };
                let act = match action {
                    ButtonAction::Down => "down",
                    ButtonAction::Up => "up",
                    ButtonAction::Tap => "click",
                };
                let body = json!({ "action": act, "button": b });
                debug_post(&self.addr, "/api/input/mouse?wait=false", &body, Duration::from_secs(15))?;
            }
        }
        Ok(())
    }

    fn step_frame(&mut self, n: u32) -> Result<StepInfo> {
        if n == 0 {
            return Ok(StepInfo { frame_index: self.frame_index(), stepped: 0 });
        }
        let target = self.emu_ms + n as u64 * self.frame_ms;
        self.run_until(target)?;
        Ok(StepInfo { frame_index: self.frame_index(), stepped: n })
    }

    fn save_state(&mut self, id: &str) -> Result<StateInfo> {
        let fname = format!("{}.state", &hrc_core::util::digest_hex(id.as_bytes())[..32]);
        let path = self.states_dir.join(fname);
        let path_str = path.to_string_lossy().to_string();
        let body = json!({ "path": path_str });
        debug_post(&self.addr, "/api/state/save", &body, Duration::from_secs(300))
            .with_context(|| format!("saving rust-dos state {id:?}"))?;
        self.state_paths.insert(id.to_string(), path);
        Ok(StateInfo { id: id.to_string(), frame_index: self.frame_index() })
    }

    fn load_state(&mut self, id: &str) -> Result<StateInfo> {
        let Some(path) = self.state_paths.get(id).cloned() else {
            bail!("no saved state named {id:?}");
        };
        let body = json!({ "path": path.to_string_lossy().to_string() });
        debug_post(&self.addr, "/api/state/load", &body, Duration::from_secs(300))
            .with_context(|| format!("loading rust-dos state {id:?}"))?;
        let st = self.status()?;
        self.update_clock(&st);
        Ok(StateInfo { id: id.to_string(), frame_index: self.frame_index() })
    }

    fn inject_overlay(&mut self, overlay: WireOverlay) -> Result<usize> {
        if overlay.tile_size == 0 || overlay.scale == 0 || overlay.scale > 32 {
            bail!("invalid overlay geometry: tile_size={} scale={}", overlay.tile_size, overlay.scale);
        }
        let mut table = OverlayTable::default();
        for (hash, bytes) in decode_overlay_entries(&overlay)? {
            let frame = decode_png(&bytes)?;
            table.insert(hash, frame);
        }
        let accepted = table.len();
        self.overlay = Some((table, overlay.tile_size, overlay.scale));
        Ok(accepted)
    }
}

impl Drop for RustDosBridge {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
        let _ = fs::remove_dir_all(&self.states_dir);
    }
}

/// Quick helper for `hrc rustdos --print-info`: not used by the main path.
#[allow(dead_code)]
pub fn check_game_dir(dir: &Path) -> Result<()> {
    if !dir.is_dir() {
        bail!("{} is not a directory", dir.display());
    }
    if !dir.join("AUTOEXEC.BAT").is_file() {
        bail!("{} has no AUTOEXEC.BAT (copy the game there and add the startup line)", dir.display());
    }
    Ok(())
}
