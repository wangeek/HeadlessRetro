//! Minimal HTTP/1.1 JSON client for the local Python worker (std only).
//!
//! The worker listens on 127.0.0.1 only; one request = one asset compile.
//! No TLS, no connection pooling, no external crate: the JSON protocol is tiny.

use anyhow::{bail, Context, Result};
use base64::Engine as _;
use serde::Deserialize;
use serde_json::json;
use std::io::{Read, Write};
use std::net::{TcpStream, ToSocketAddrs};
use std::time::Duration;

pub const WORKER_PROTOCOL: u32 = 1;

#[derive(Debug, Clone, Deserialize, Default)]
pub struct WorkerHealth {
    #[serde(default)]
    pub status: String,
    #[serde(default)]
    pub service: Option<String>,
    #[serde(default)]
    pub version: Option<String>,
    #[serde(default)]
    pub protocol: Option<u32>,
    #[serde(default)]
    pub default_backend: Option<String>,
    #[serde(default)]
    pub backends: serde_json::Value,
}

#[derive(Debug, Clone)]
pub struct WorkerCompileSuccess {
    pub hd_png: Vec<u8>,
    pub width: u32,
    pub height: u32,
    pub backend: String,
    pub matte: String,
    pub alpha_coverage: Option<f32>,
    pub elapsed_ms: Option<u64>,
    pub version: Option<String>,
    pub notes: Vec<String>,
}

fn decode_chunked(body: &[u8]) -> Result<Vec<u8>> {
    let mut out = Vec::new();
    let mut i = 0usize;
    loop {
        let Some(pos) = body[i..].windows(2).position(|w| w == b"\r\n") else {
            bail!("truncated chunked body");
        };
        let size_line = std::str::from_utf8(&body[i..i + pos]).unwrap_or("");
        let size = usize::from_str_radix(size_line.split(';').next().unwrap_or("").trim(), 16)
            .with_context(|| format!("bad chunk size line {size_line:?}"))?;
        i += pos + 2;
        if size == 0 {
            break;
        }
        if i + size > body.len() {
            bail!("chunk larger than body");
        }
        out.extend_from_slice(&body[i..i + size]);
        i += size + 2;
    }
    Ok(out)
}

fn http_json(method: &str, url: &str, body: Option<&[u8]>, timeout: Duration) -> Result<(u16, Vec<u8>)> {
    let rest = url
        .strip_prefix("http://")
        .with_context(|| format!("only http:// worker URLs are supported, got {url:?}"))?;
    let (authority, path) = match rest.find('/') {
        Some(i) => (&rest[..i], &rest[i..]),
        None => (rest, "/"),
    };
    let (host, port) = match authority.rsplit_once(':') {
        Some((h, p)) => (h, p.parse::<u16>().context("invalid port in worker URL")?),
        None => (authority, 80),
    };
    let addr = (host, port)
        .to_socket_addrs()?
        .next()
        .with_context(|| format!("cannot resolve worker host {host:?}"))?;
    let mut stream = TcpStream::connect_timeout(&addr, timeout).with_context(|| {
        format!(
            "cannot connect to worker at {authority}: start it with `python -m hrc_worker serve --port {port}` (or pass --no-compile / --raw-only)"
        )
    })?;
    stream.set_read_timeout(Some(timeout)).ok();
    stream.set_write_timeout(Some(timeout)).ok();
    let mut req = format!(
        "{method} {path} HTTP/1.1\r\nHost: {authority}\r\nUser-Agent: hrc-cli/0.1\r\nAccept: application/json\r\nConnection: close\r\n"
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
    stream.read_to_end(&mut buf).context("reading worker response")?;
    let Some(split) = buf.windows(4).position(|w| w == b"\r\n\r\n") else {
        bail!("malformed HTTP response from worker (no header terminator)");
    };
    let head = String::from_utf8_lossy(&buf[..split]);
    let mut lines = head.lines();
    let status_line = lines.next().unwrap_or("");
    let status: u16 = status_line
        .split_whitespace()
        .nth(1)
        .and_then(|s| s.parse().ok())
        .with_context(|| format!("bad HTTP status line from worker: {status_line:?}"))?;
    let mut chunked = false;
    for line in lines {
        if let Some((k, v)) = line.split_once(':') {
            if k.eq_ignore_ascii_case("transfer-encoding") && v.to_ascii_lowercase().contains("chunked") {
                chunked = true;
            }
        }
    }
    let raw_body = &buf[split + 4..];
    let body = if chunked { decode_chunked(raw_body)? } else { raw_body.to_vec() };
    Ok((status, body))
}

pub fn health(base: &str) -> Result<WorkerHealth> {
    let url = format!("{}/health", base.trim_end_matches('/'));
    let (status, body) = http_json("GET", &url, None, Duration::from_secs(10))?;
    if status != 200 {
        bail!("worker /health answered HTTP {status}: {}", String::from_utf8_lossy(&body[..body.len().min(300)]));
    }
    let parsed: WorkerHealth = serde_json::from_slice(&body).context("worker /health returned unexpected JSON")?;
    if parsed.status != "ok" {
        bail!("worker /health status is {:?}", parsed.status);
    }
    if let Some(p) = parsed.protocol {
        if p != WORKER_PROTOCOL {
            bail!("worker speaks protocol {p}, CLI speaks {WORKER_PROTOCOL}");
        }
    }
    Ok(parsed)
}

/// Request body for `POST /compile` (worker protocol 1).
pub struct CompileRequest<'a> {
    pub asset_id: &'a str,
    pub game_id: &'a str,
    pub tile_size: u32,
    pub scale: u32,
    pub raw_png: &'a [u8],
    pub backend: Option<&'a str>,
    pub style: Option<&'a str>,
    pub prompt: Option<&'a str>,
}

#[derive(Deserialize)]
struct CompileReply {
    #[serde(default)]
    ok: bool,
    #[serde(default)]
    hd_png: Option<String>,
    #[serde(default)]
    error: Option<String>,
    #[serde(default)]
    width: Option<u32>,
    #[serde(default)]
    height: Option<u32>,
    #[serde(default)]
    backend: Option<String>,
    #[serde(default)]
    matte: Option<String>,
    #[serde(default)]
    alpha_coverage: Option<f32>,
    #[serde(default)]
    version: Option<String>,
    #[serde(default)]
    timings_ms: Option<serde_json::Value>,
    #[serde(default)]
    notes: Vec<String>,
}

pub fn compile_asset(base: &str, req: &CompileRequest<'_>) -> Result<WorkerCompileSuccess> {
    let url = format!("{}/compile", base.trim_end_matches('/'));
    let mut body = json!({
        "protocol": WORKER_PROTOCOL,
        "asset_id": req.asset_id,
        "game_id": req.game_id,
        "tile_size": req.tile_size,
        "scale": req.scale,
        "raw_png": base64::engine::general_purpose::STANDARD.encode(req.raw_png),
    });
    let obj = body.as_object_mut().unwrap();
    if let Some(b) = req.backend {
        obj.insert("backend".into(), json!(b));
    }
    if let Some(s) = req.style {
        obj.insert("style".into(), json!(s));
    }
    if let Some(p) = req.prompt {
        obj.insert("prompt".into(), json!(p));
    }
    let bytes = serde_json::to_vec(&body)?;
    let timeout = Duration::from_secs(300);
    let (status, reply_body) = http_json("POST", &url, Some(&bytes), timeout)?;
    let preview = String::from_utf8_lossy(&reply_body[..reply_body.len().min(300)]).to_string();
    let reply: CompileReply = serde_json::from_slice(&reply_body)
        .with_context(|| format!("worker returned non-JSON (HTTP {status}): {preview}"))?;
    if status != 200 || !reply.ok {
        bail!(
            "worker rejected asset {} (HTTP {status}): {}",
            req.asset_id,
            reply.error.unwrap_or_else(|| "unknown worker error".into())
        );
    }
    let hd_b64 = reply.hd_png.ok_or_else(|| anyhow::anyhow!("worker reply has no hd_png"))?;
    let hd_png = base64::engine::general_purpose::STANDARD
        .decode(hd_b64.as_bytes())
        .context("worker returned invalid base64 for hd_png")?;
    let elapsed_ms = reply
        .timings_ms
        .as_ref()
        .and_then(|t| t.get("total").and_then(|v| v.as_u64()));
    Ok(WorkerCompileSuccess {
        hd_png,
        width: reply.width.unwrap_or(0),
        height: reply.height.unwrap_or(0),
        backend: reply.backend.unwrap_or_else(|| "unknown".into()),
        matte: reply.matte.unwrap_or_else(|| "unknown".into()),
        alpha_coverage: reply.alpha_coverage,
        elapsed_ms,
        version: reply.version,
        notes: reply.notes,
    })
}

// ---------------------------------------------------------------------------
// Frame-level SAM3-LiteText matte endpoint (GPU worker, optional)
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Deserialize)]
pub struct SamMask {
    pub score: f64,
    #[serde(default)]
    pub bbox: Vec<i64>,
    #[serde(default)]
    pub area: u64,
    #[serde(default)]
    pub mask_png: String,
}

#[derive(Debug, Clone, Deserialize, Default)]
pub struct SamMatteResult {
    #[serde(default)]
    pub ok: bool,
    #[serde(default)]
    pub error: Option<String>,
    #[serde(default)]
    pub masks: Vec<SamMask>,
    #[serde(default)]
    pub timings_ms: Option<serde_json::Value>,
    #[serde(default)]
    pub vram_peak_gb: Option<f64>,
}

/// POST /sam3/matte: a full screenshot + text prompt -> binary masks (png).
pub fn sam3_matte(
    base: &str,
    image_png: &[u8],
    prompt: &str,
    threshold: f64,
    mask_threshold: f64,
    max_masks: usize,
) -> Result<SamMatteResult> {
    let url = format!("{}/sam3/matte", base.trim_end_matches('/'));
    let body = json!({
        "protocol": 1,
        "image_png": base64::engine::general_purpose::STANDARD.encode(image_png),
        "prompt": prompt,
        "threshold": threshold,
        "mask_threshold": mask_threshold,
        "max_masks": max_masks,
    });
    let bytes = serde_json::to_vec(&body)?;
    let (status, reply_body) = http_json("POST", &url, Some(&bytes), Duration::from_secs(600))?;
    let preview = String::from_utf8_lossy(&reply_body[..reply_body.len().min(300)]).to_string();
    let reply: SamMatteResult = serde_json::from_slice(&reply_body)
        .with_context(|| format!("SAM worker answered non-JSON (HTTP {status}): {preview}"))?;
    if status != 200 || !reply.ok {
        bail!(
            "SAM3-LiteText worker rejected the request (HTTP {status}): {}",
            reply.error.unwrap_or_else(|| "unknown error".into())
        );
    }
    Ok(reply)
}
