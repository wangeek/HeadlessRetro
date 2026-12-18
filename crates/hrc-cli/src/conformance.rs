//! `hrc conformance`: black-box protocol checks against any container.
//!
//! Every check only uses the five protocol primitives. A new adapter (DOSBox
//! hook, 86Box/QEMU bridge, built-in reference) is considered protocol-compliant
//! when this run is green. `--json` emits the same results machine-readably.

use crate::session::Session;
use anyhow::Result;
use base64::Engine as _;
use hrc_core::hash::block_hash;
use hrc_core::io::encode_png;
use hrc_protocol::{InputEvent, OverlayEntry, WireOverlay, PROTOCOL_VERSION};
use serde::Serialize;
use serde_json::json;

#[derive(Debug, Clone, Serialize)]
pub struct Check {
    pub name: String,
    pub ok: bool,
    pub detail: String,
}

fn push(checks: &mut Vec<Check>, name: &str, ok: bool, detail: impl Into<String>) {
    checks.push(Check {
        name: name.to_string(),
        ok,
        detail: detail.into(),
    });
}

/// Run the full conformance suite. Returns the checks; the caller decides the
/// exit code from `all ok`.
pub fn run(session: &mut Session) -> Result<Vec<Check>> {
    let mut checks: Vec<Check> = Vec::new();
    let info = session.info.clone();

    // 1. hello / capabilities ------------------------------------------------
    let caps = &info.capabilities;
    let missing: Vec<&str> = [
        ("read_frame", caps.read_frame),
        ("send_input", caps.send_input),
        ("step_frame", caps.step_frame),
        ("save_state", caps.save_state),
        ("load_state", caps.load_state),
        ("inject_overlay", caps.inject_overlay),
    ]
    .iter()
    .filter(|(_, ok)| !*ok)
    .map(|(name, _)| *name)
    .collect();
    push(
        &mut checks,
        "hello: hrc/1 handshake + all five primitives",
        info.protocol == PROTOCOL_VERSION && info.width > 0 && info.height > 0 && missing.is_empty(),
        format!(
            "protocol={} container={} game={} {}x{} frame={} missing_caps={:?}",
            info.protocol, info.container, info.game_id, info.width, info.height, info.frame_index, missing
        ),
    );

    // 2. read_frame: raw framebuffer at advertised size ------------------------
    let raw0 = match session.read_raw() {
        Ok(f) => {
            let ok = f.width == info.width && f.height == info.height;
            push(
                &mut checks,
                "read_frame: raw RGBA matches advertised size",
                ok,
                format!("{}x{} RGBA ({} bytes)", f.width, f.height, f.rgba.len()),
            );
            Some(f)
        }
        Err(e) => {
            push(&mut checks, "read_frame: raw RGBA matches advertised size", false, format!("{e:#}"));
            None
        }
    };
    let Some(raw0) = raw0 else {
        return Ok(checks);
    };

    // 3. step_frame advances the frame index and n=0 is a no-op ----------------
    let before_index = session.frame_index;
    match session.step(1) {
        Ok(info1) => {
            let advanced = info1.frame_index == before_index + 1 && session.frame_index == info1.frame_index;
            let zero = session.step(0).map(|z| (z.frame_index, z.stepped)).ok();
            let frame_after = session.read_raw().ok();
            let ok = advanced && zero == Some((info1.frame_index, 0));
            push(
                &mut checks,
                "step_frame: +1 advances frame_index, step(0) is stable",
                ok,
                format!(
                    "frame={} -> {} ; step(0) -> {:?} ; frame changed by step(1)? {:?}",
                    before_index,
                    info1.frame_index,
                    zero,
                    frame_after.map(|f| f != raw0)
                ),
            );
        }
        Err(e) => {
            push(&mut checks, "step_frame: +1 advances frame_index, step(0) is stable", false, format!("{e:#}"));
        }
    }

    // 4. send_input changes the screen (the reference game reacts to Enter) ----
    let before_input = session.read_raw().ok();
    let input_result = session
        .send(InputEvent::tap("Enter"))
        .and_then(|_| session.step(4))
        .and_then(|_| session.read_raw());
    match (input_result, before_input) {
        (Ok(after), Some(before)) => push(
            &mut checks,
            "send_input: injected Enter is processed after stepping",
            after != before,
            "screen changed after tap Enter + 4 frames",
        ),
        (Err(e), _) => push(&mut checks, "send_input: injected Enter is processed after stepping", false, format!("{e:#}")),
        _ => push(&mut checks, "send_input: injected Enter is processed after stepping", false, "could not read frames"),
    }

    // 5. save_state / load_state roundtrip ------------------------------------
    let snapshot_ok = (|| -> Result<(bool, String, Option<hrc_core::Frame>)> {
        let frame_a = session.read_raw()?;
        let saved = session.save_state("hrc-conformance-0")?;
        session.step(2)?;
        let frame_b = session.read_raw()?;
        let loaded = session.load_state("hrc-conformance-0")?;
        let frame_a2 = session.read_raw()?;
        let ok = frame_a == frame_a2
            && loaded.frame_index == saved.frame_index
            && loaded.id == "hrc-conformance-0"
            && frame_a != frame_b // stepped frames are not accidentally identical
            && saved.frame_index == session.frame_index;
        let detail = format!(
            "saved frame={} loaded frame={} ; restored pixels identical: {} ; frame advanced between: {}",
            saved.frame_index, loaded.frame_index, frame_a == frame_a2, frame_a != frame_b
        );
        Ok((ok, detail, Some(frame_a)))
    })();
    let frame_a_for_overlay = match snapshot_ok {
        Ok((ok, detail, frame)) => {
            push(&mut checks, "save_state / load_state: snapshot restores identical pixels + frame index", ok, detail);
            frame
        }
        Err(e) => {
            push(&mut checks, "save_state / load_state: snapshot restores identical pixels + frame index", false, format!("{e:#}"));
            None
        }
    };

    // 6. replay determinism: loading again and stepping 2 yields the same frame --
    let replay_ok = (|| -> Result<bool> {
        let b1 = {
            session.load_state("hrc-conformance-0")?;
            session.step(2)?;
            session.read_raw()?
        };
        session.load_state("hrc-conformance-0")?;
        session.step(2)?;
        let b2 = session.read_raw()?;
        Ok(b1 == b2)
    })();
    match replay_ok {
        Ok(ok) => push(
            &mut checks,
            "determinism: replaying the same 2 frames from a snapshot is bit-identical",
            ok,
            "loaded snapshot twice, stepped twice, compared pixels",
        ),
        Err(e) => push(
            &mut checks,
            "determinism: replaying the same 2 frames from a snapshot is bit-identical",
            false,
            format!("{e:#}"),
        ),
    }

    // 7. inject_overlay: an opaque HD tile equals the nearest-scaled base -------
    let overlay = (|| -> Result<(bool, String)> {
        session.load_state("hrc-conformance-0")?;
        let raw = session.read_raw()?;
        let tile = 16u32;
        let scale = 2u32;
        let grid = hrc_core::tile_grid(&raw, tile)?;
        let first = grid
            .first()
            .ok_or_else(|| anyhow::anyhow!("frame has no blocks"))?;
        let block = raw
            .crop(first.x, first.y, first.width, first.height)
            .ok_or_else(|| anyhow::anyhow!("cannot crop first block"))?;
        // Recompute the hash independently: guards against adapter-side hash mismatch.
        let computed = block_hash(&block.rgba, block.width, block.height);
        let hd = block.scale_nearest(scale);
        let png = encode_png(&hd)?;
        let overlay = WireOverlay {
            tile_size: tile,
            scale,
            entries: vec![OverlayEntry {
                hash: computed.to_hex(),
                png: base64::engine::general_purpose::STANDARD.encode(&png),
            }],
        };
        let accepted = session.container.inject_overlay(overlay)?;
        let present = session.read_present()?;
        let expected = raw.scale_nearest(scale);
        let dims_ok = present.width == raw.width * scale && present.height == raw.height * scale;
        let pixels_ok = present == expected;
        // Clean up: install an empty table.
        let _ = session.container.inject_overlay(WireOverlay {
            tile_size: tile,
            scale,
            entries: vec![],
        });
        Ok((
            accepted == 1 && dims_ok && pixels_ok,
            format!(
                "accepted={accepted} ; present {}x{} ; expected {}x{} ; aligned_with_nearest_base={pixels_ok}",
                present.width, present.height, expected.width, expected.height
            ),
        ))
    })();
    match overlay {
        Ok((ok, detail)) => push(&mut checks, "inject_overlay: one HD tile aligns with its scaled grid cell", ok, detail),
        Err(e) => push(&mut checks, "inject_overlay: one HD tile aligns with its scaled grid cell", false, format!("{e:#}")),
    }

    // 8. absent state must produce an error, not a silent success -------------
    match session.container.load_state("hrc-conformance-state-that-does-not-exist") {
        Ok(_) => push(&mut checks, "load_state: unknown snapshot id is rejected", false, "load_state succeeded for a missing id"),
        Err(_) => push(&mut checks, "load_state: unknown snapshot id is rejected", true, "error returned as expected"),
    }

    let _ = frame_a_for_overlay;
    Ok(checks)
}

/// `hrc conformance` output helpers.
pub fn print_checks(checks: &[Check], as_json: bool) -> bool {
    let all_ok = checks.iter().all(|c| c.ok);
    if as_json {
        println!(
            "{}",
            serde_json::to_string_pretty(&json!({
                "ok": all_ok,
                "passed": checks.iter().filter(|c| c.ok).count(),
                "failed": checks.iter().filter(|c| !c.ok).count(),
                "checks": checks,
            }))
            .unwrap_or_default()
        );
    } else {
        for c in checks {
            let tag = if c.ok { "PASS" } else { "FAIL" };
            println!("[{tag}] {}\n       {}", c.name, c.detail);
        }
        println!(
            "\n{} passed, {} failed",
            checks.iter().filter(|c| c.ok).count(),
            checks.iter().filter(|c| !c.ok).count()
        );
    }
    all_ok
}
