//! Server side of the newline-delimited JSON protocol.
//!
//! Wire format: one JSON object per line, UTF-8, `\n` terminated.
//! Request:  `{"op":"read_frame","view":"raw"}`
//! Response: `{"result":{...}}` or `{"error":{"code":"...","message":"..."}}`

use crate::messages::*;
use anyhow::{Context, Result};
use serde::Serialize;
use serde_json::{json, Value};
use std::io::{BufRead, BufReader, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::{Arc, Mutex};
use std::thread;

fn ok<T: Serialize>(value: Result<T>) -> Response {
    match value {
        Ok(v) => match serde_json::to_value(v) {
            Ok(v) => Response::ok(v),
            Err(e) => Response::err("encode_error", format!("encoding response: {e}")),
        },
        Err(e) => Response::err("container_error", format!("{e:#}")),
    }
}

/// Execute one request against a container and wrap the result in a [`Response`].
pub fn dispatch(container: &mut dyn HeadlessContainer, request: Request) -> Response {
    match request {
        Request::Hello => ok(container.hello()),
        Request::ReadFrame { view } => ok(container.read_frame(view)),
        Request::SendInput { event } => match container.send_input(event) {
            Ok(()) => Response::ok(Value::Null),
            Err(e) => Response::err("container_error", format!("{e:#}")),
        },
        Request::StepFrame { n } => ok(container.step_frame(n)),
        Request::SaveState { id } => ok(container.save_state(&id)),
        Request::LoadState { id } => ok(container.load_state(&id)),
        Request::InjectOverlay { overlay } => match container.inject_overlay(overlay) {
            Ok(n) => Response::ok(json!({ "accepted": n })),
            Err(e) => Response::err("container_error", format!("{e:#}")),
        },
        Request::Ping => Response::ok(json!({ "pong": true })),
    }
}

/// Serve a single bidirectional JSON-lines connection until the peer disconnects.
pub fn serve_io<R: BufRead, W: Write>(
    mut reader: R,
    mut writer: W,
    container: &mut dyn HeadlessContainer,
) -> Result<()> {
    loop {
        let mut line = String::new();
        let n = reader.read_line(&mut line).context("reading request line")?;
        if n == 0 {
            break;
        }
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }
        let response = match serde_json::from_str::<Request>(trimmed) {
            Ok(request) => dispatch(container, request),
            Err(e) => Response::err("bad_request", format!("invalid request: {e}")),
        };
        let text = serde_json::to_string(&response)?;
        writer.write_all(text.as_bytes())?;
        writer.write_all(b"\n")?;
        writer.flush()?;
    }
    Ok(())
}

/// Serve requests from one connected TCP client.
pub fn serve_stream(stream: TcpStream, container: &mut dyn HeadlessContainer) -> Result<()> {
    stream.set_nodelay(true).ok();
    let read_half = stream.try_clone().context("cloning client stream")?;
    let reader = BufReader::new(read_half);
    serve_io(reader, stream, container)
}

/// Accept clients forever; each connection gets its own thread sharing the one
/// container behind a mutex (the headless emulator has exactly one machine).
pub fn serve_tcp(
    listener: TcpListener,
    container: Arc<Mutex<Box<dyn HeadlessContainer>>>,
) -> Result<()> {
    for incoming in listener.incoming() {
        let stream = match incoming {
            Ok(s) => s,
            Err(e) => {
                eprintln!("[hrc serve] accept error: {e}");
                continue;
            }
        };
        let container = Arc::clone(&container);
        thread::spawn(move || {
            let mut guard = container.lock().unwrap_or_else(|p| p.into_inner());
            if let Err(e) = serve_stream(stream, guard.as_mut()) {
                eprintln!("[hrc serve] client error: {e:#}");
            }
        });
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    struct Echo;
    impl HeadlessContainer for Echo {
        fn hello(&mut self) -> Result<ContainerInfo> {
            Ok(ContainerInfo {
                protocol: PROTOCOL_VERSION.into(),
                container: "echo".into(),
                game_id: "echo".into(),
                width: 2,
                height: 2,
                frame_index: 5,
                capabilities: Capabilities {
                    read_frame: true,
                    send_input: true,
                    step_frame: true,
                    save_state: true,
                    load_state: true,
                    inject_overlay: false,
                },
                notes: vec![],
            })
        }
        fn read_frame(&mut self, _view: FrameView) -> Result<FramePayload> {
            Ok(FramePayload::from_frame(&hrc_core::Frame::filled(2, 2, [1, 2, 3, 255])))
        }
        fn send_input(&mut self, _event: InputEvent) -> Result<()> {
            Ok(())
        }
        fn step_frame(&mut self, n: u32) -> Result<StepInfo> {
            Ok(StepInfo { frame_index: 5 + n as u64, stepped: n })
        }
        fn save_state(&mut self, id: &str) -> Result<StateInfo> {
            Ok(StateInfo { id: id.into(), frame_index: 5 })
        }
        fn load_state(&mut self, id: &str) -> Result<StateInfo> {
            Ok(StateInfo { id: id.into(), frame_index: 5 })
        }
        fn inject_overlay(&mut self, _overlay: WireOverlay) -> Result<usize> {
            anyhow::bail!("inject_overlay not supported by echo")
        }
    }

    #[test]
    fn dispatch_and_error_envelope() {
        let raw = r#"{"op":"step_frame","n":4}"#;
        let req: Request = serde_json::from_str(raw).unwrap();
        let mut echo = Echo;
        let resp = dispatch(&mut echo, req);
        assert!(resp.is_ok());
        assert_eq!(resp.result.unwrap()["frame_index"], 9);

        let bad: Request = serde_json::from_str(r#"{"op":"send_input","event":{"type":"key","key":"A","action":"down"}}"#).unwrap();
        assert!(dispatch(&mut echo, bad).is_ok());
        let resp = dispatch(&mut echo, Request::InjectOverlay { overlay: WireOverlay::default() });
        assert!(!resp.is_ok());
        assert_eq!(resp.error.unwrap().code, "container_error");
    }

    #[test]
    fn serve_io_roundtrip_over_a_mock_stream() {
        use std::io::Cursor;
        let input = concat!(
            "{\"op\":\"hello\"}\n",
            "{\"op\":\"step_frame\",\"n\":2}\n",
            "not json\n",
            "{\"op\":\"ping\"}\n"
        );
        let mut out = Vec::new();
        let mut echo = Echo;
        serve_io(Cursor::new(input.as_bytes()), &mut out, &mut echo).unwrap();
        let text = String::from_utf8(out).unwrap();
        let lines: Vec<&str> = text.lines().collect();
        assert_eq!(lines.len(), 4);
        let v: Value = serde_json::from_str(lines[0]).unwrap();
        assert_eq!(v["result"]["protocol"], PROTOCOL_VERSION);
        let v: Value = serde_json::from_str(lines[1]).unwrap();
        assert_eq!(v["result"]["frame_index"], 7);
        let v: Value = serde_json::from_str(lines[2]).unwrap();
        assert_eq!(v["error"]["code"], "bad_request");
        let v: Value = serde_json::from_str(lines[3]).unwrap();
        assert_eq!(v["result"]["pong"], true);
    }
}
