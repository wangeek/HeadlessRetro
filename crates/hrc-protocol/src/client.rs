//! Client side of the protocol: [`RemoteContainer`] implements the same
//! [`HeadlessContainer`] trait as an in-process adapter.

use crate::messages::*;
use anyhow::{bail, Context, Result};
use serde::de::DeserializeOwned;
use serde_json::Value;
use std::io::{BufRead, BufReader, Write};
use std::net::TcpStream;

pub struct RemoteContainer {
    reader: BufReader<TcpStream>,
    writer: TcpStream,
    /// Number of request/response round-trips performed (for diagnostics).
    pub calls: u64,
}

impl RemoteContainer {
    /// Connect to a container bridge listening on `host:port`.
    pub fn connect(addr: &str) -> Result<Self> {
        let stream = TcpStream::connect(addr).with_context(|| format!("connecting to container at {addr}"))?;
        Self::from_stream(stream)
    }

    pub fn from_stream(stream: TcpStream) -> Result<Self> {
        stream.set_nodelay(true).ok();
        let read_half = stream.try_clone().context("cloning container stream")?;
        Ok(Self {
            reader: BufReader::new(read_half),
            writer: stream,
            calls: 0,
        })
    }

    /// Send one request line and return the decoded `result` value.
    pub fn call_value(&mut self, request: &Request) -> Result<Value> {
        let line = serde_json::to_string(request)?;
        self.writer.write_all(line.as_bytes())?;
        self.writer.write_all(b"\n")?;
        self.writer.flush()?;
        let mut reply = String::new();
        let n = self.reader.read_line(&mut reply).context("reading container reply")?;
        if n == 0 {
            bail!("container closed the connection");
        }
        self.calls += 1;
        let response: Response = serde_json::from_str(reply.trim())
            .with_context(|| format!("container sent a malformed reply: {}", reply.trim()))?;
        if let Some(err) = response.error {
            bail!("container error [{}]: {}", err.code, err.message);
        }
        // A successful reply may legitimately carry `null` (send_input returns
        // {"result": null}). serde turns that JSON null into None inside
        // Option<Value>, so a missing payload on an error-free reply means null.
        Ok(response.result.unwrap_or(serde_json::Value::Null))
    }

    fn call<T: DeserializeOwned>(&mut self, request: &Request) -> Result<T> {
        let value = self.call_value(request)?;
        serde_json::from_value(value).context("container result has an unexpected shape")
    }
}

impl HeadlessContainer for RemoteContainer {
    fn hello(&mut self) -> Result<ContainerInfo> {
        self.call(&Request::Hello)
    }
    fn read_frame(&mut self, view: FrameView) -> Result<FramePayload> {
        self.call(&Request::ReadFrame { view })
    }
    fn send_input(&mut self, event: InputEvent) -> Result<()> {
        let _ = self.call_value(&Request::SendInput { event })?;
        Ok(())
    }
    fn step_frame(&mut self, n: u32) -> Result<StepInfo> {
        self.call(&Request::StepFrame { n })
    }
    fn save_state(&mut self, id: &str) -> Result<StateInfo> {
        self.call(&Request::SaveState { id: id.to_string() })
    }
    fn load_state(&mut self, id: &str) -> Result<StateInfo> {
        self.call(&Request::LoadState { id: id.to_string() })
    }
    fn inject_overlay(&mut self, overlay: WireOverlay) -> Result<usize> {
        let v = self.call_value(&Request::InjectOverlay { overlay })?;
        Ok(v.get("accepted").and_then(|x| x.as_u64()).unwrap_or(0) as usize)
    }
}
