//! Zero-AI runtime helpers: preview tour (hot-reload aware) and renderer bench.

use crate::explore::{Action, ActionStep};
use crate::session::Session;
use hrc_core::util::write_atomic;
use hrc_core::io::encode_png;
use hrc_core::{AssetStore, OverlayRuntime, RefreshKind};
use hrc_protocol::{FrameView, HeadlessContainer, InputEvent};
use hrc_reference::DemoGame;
use anyhow::{Context, Result};
use serde::Serialize;
use std::path::Path;
use std::time::Instant;

#[derive(Debug, Serialize)]
pub struct TourReport {
    pub frames_rendered: u64,
    pub sprites_in_table: usize,
    pub tiles_total: u64,
    pub tile_hits: u64,
    pub tile_misses: u64,
    pub tile_hit_rate: f64,
    pub render_ms_mean: f64,
    pub render_ms_p95: f64,
    pub render_ms_max: f64,
    pub render_ms_last: f64,
    pub refresh_events: Vec<String>,
    pub asset_total: usize,
    pub asset_with_hd: usize,
    pub asset_manual_verified: usize,
    pub raw_frame: String,
    pub hd_frame: String,
    pub nearest_frame: String,
    pub tile_size: u32,
    pub scale: u32,
}

fn describe_event(hash: &str, kind: &RefreshKind) -> String {
    match kind {
        RefreshKind::Reloaded { auto_locked: true } => {
            format!("AUTO-LOCKED {} — hd PNG changed on disk, now manual_verified + reloaded", &hash[..hash.len().min(12)])
        }
        RefreshKind::Reloaded { auto_locked: false } => {
            format!("reloaded {} (HD draft updated)", &hash[..hash.len().min(12)])
        }
        RefreshKind::Removed => format!("removed {} from table (hd file gone)", &hash[..hash.len().min(12)]),
        RefreshKind::Error(msg) => format!("error reloading {}: {msg}", &hash[..hash.len().min(12)]),
    }
}

fn percentile(sorted: &[f64], p: f64) -> f64 {
    if sorted.is_empty() {
        return 0.0;
    }
    let idx = ((sorted.len() - 1) as f64 * p).round() as usize;
    sorted[idx.min(sorted.len() - 1)]
}

#[derive(Default)]
struct TourAcc {
    frames_rendered: u64,
    tiles_total: u64,
    tile_hits: u64,
    tile_misses: u64,
    times_ms: Vec<f64>,
    last_ms: f64,
    events: Vec<String>,
    last_raw: Option<hrc_core::Frame>,
    last_hd: Option<hrc_core::Frame>,
}

/// Step the container one frame, hot-refresh the table, time the composite.
fn render_and_accumulate(
    acc: &mut TourAcc,
    session: &mut Session,
    runtime: &mut OverlayRuntime,
) -> Result<()> {
    session.step(1)?;
    let raw = session.read_raw()?;
    for ev in runtime.refresh()? {
        let msg = describe_event(&ev.hash, &ev.kind);
        if !acc.events.contains(&msg) {
            acc.events.push(msg);
        }
    }
    let t0 = Instant::now();
    let (hd, stats) = runtime.render(&raw)?;
    let ms = t0.elapsed().as_secs_f64() * 1000.0;
    acc.times_ms.push(ms);
    acc.last_ms = ms;
    acc.frames_rendered += 1;
    acc.tiles_total += stats.tiles_total;
    acc.tile_hits += stats.hits;
    acc.tile_misses += stats.misses;
    acc.last_raw = Some(raw);
    acc.last_hd = Some(hd);
    Ok(())
}

/// Apply actions frame by frame, refreshing the overlay table before each render.
/// Returns aggregate render statistics and writes raw/nearest/HD PNG previews + a
/// JSON report when `out` is given.
pub fn run_tour(
    session: &mut Session,
    runtime: &mut OverlayRuntime,
    actions: &[Action],
    out: Option<&Path>,
) -> Result<TourReport> {
    let scale = runtime.store.meta.scale;
    let tile = runtime.store.meta.tile_size;
    let mut acc = TourAcc::default();

    // Refresh the table once up front so the initial state is included.
    for ev in runtime.refresh()? {
        let msg = describe_event(&ev.hash, &ev.kind);
        if !acc.events.contains(&msg) {
            acc.events.push(msg);
        }
    }

    for act in actions {
        for step in &act.steps {
            match step {
                ActionStep::Tap(k) => session.send(InputEvent::tap(k))?,
                ActionStep::Down(k) => session.send(InputEvent::key_down(k))?,
                ActionStep::Up(k) => session.send(InputEvent::key_up(k))?,
                ActionStep::Wait(n) => {
                    for _ in 0..*n {
                        render_and_accumulate(&mut acc, session, runtime)?;
                    }
                }
            }
        }
        // Always render the frame produced by the action itself (e.g. a tap).
        render_and_accumulate(&mut acc, session, runtime)?;
    }
    if actions.is_empty() {
        render_and_accumulate(&mut acc, session, runtime)?;
    }

    let raw = acc.last_raw.take().ok_or_else(|| anyhow::anyhow!("no frame rendered"))?;
    let hd = acc.last_hd.take().ok_or_else(|| anyhow::anyhow!("no frame rendered"))?;
    let nearest = raw.scale_nearest(scale);

    let (raw_name, hd_name, nearest_name) = if let Some(dir) = out {
        std::fs::create_dir_all(dir).with_context(|| format!("creating {}", dir.display()))?;
        let p_raw = dir.join("raw.png");
        let p_near = dir.join("nearest.png");
        let p_hd = dir.join("hd.png");
        write_atomic(&p_raw, &encode_png(&raw)?)?;
        write_atomic(&p_near, &encode_png(&nearest)?)?;
        write_atomic(&p_hd, &encode_png(&hd)?)?;
        (
            p_raw.to_string_lossy().to_string(),
            p_hd.to_string_lossy().to_string(),
            p_near.to_string_lossy().to_string(),
        )
    } else {
        (String::new(), String::new(), String::new())
    };

    let stats = runtime.store.stats();
    let mut sorted = acc.times_ms.clone();
    sorted.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
    let report = TourReport {
        frames_rendered: acc.frames_rendered,
        sprites_in_table: runtime.table.len(),
        tiles_total: acc.tiles_total,
        tile_hits: acc.tile_hits,
        tile_misses: acc.tile_misses,
        tile_hit_rate: if acc.tiles_total == 0 {
            0.0
        } else {
            acc.tile_hits as f64 / acc.tiles_total as f64
        },
        render_ms_mean: if acc.times_ms.is_empty() {
            0.0
        } else {
            acc.times_ms.iter().sum::<f64>() / acc.times_ms.len() as f64
        },
        render_ms_p95: percentile(&sorted, 0.95),
        render_ms_max: sorted.last().copied().unwrap_or(0.0),
        render_ms_last: acc.last_ms,
        refresh_events: acc.events,
        asset_total: stats.total,
        asset_with_hd: stats.with_hd,
        asset_manual_verified: stats.manual_verified,
        raw_frame: raw_name,
        hd_frame: hd_name,
        nearest_frame: nearest_name,
        tile_size: tile,
        scale,
    };
    if let Some(dir) = out {
        write_atomic(
            &dir.join("report.json"),
            serde_json::to_string_pretty(&report)?.as_bytes(),
        )?;
    }
    Ok(report)
}

#[derive(Debug, Serialize)]
pub struct BenchReport {
    pub frames: u32,
    pub scale: u32,
    pub tile_size: u32,
    pub sprites_in_table: usize,
    pub memory_table_mb: f64,
    pub overlay_ms_mean: f64,
    pub overlay_ms_p50: f64,
    pub overlay_ms_p95: f64,
    pub overlay_ms_p99: f64,
    pub overlay_ms_max: f64,
    pub baseline_nearest_ms_mean: f64,
    pub implied_fps: f64,
    pub tiles_per_frame: u64,
    pub tile_hits_per_frame: f64,
    pub tile_hit_rate: f64,
    pub output_width: u32,
    pub output_height: u32,
}

/// Measure the in-memory compositor on the built-in game's opening play frame.
pub fn run_bench(assets_dir: &Path, frames: u32) -> Result<BenchReport> {
    let store = AssetStore::open(assets_dir)
        .with_context(|| format!("opening asset library {}", assets_dir.display()))?;
    let scale = store.meta.scale;
    let tile = store.meta.tile_size;
    let runtime = OverlayRuntime::new(store)?;
    if runtime.table.is_empty() {
        anyhow::bail!("the HD table is empty; run `hrc compile` first");
    }
    // Produce a real gameplay frame using the built-in reference container.
    let mut game = DemoGame::new();
    let _ = game.hello()?;
    game.send_input(InputEvent::tap("Enter"))?;
    game.step_frame(8)?;
    let raw = game.current_frame();
    let (_, stats0) = runtime.render(&raw)?;
    let expected_w = raw.width * scale;
    let expected_h = raw.height * scale;

    // warm-up
    for _ in 0..3 {
        let _ = runtime.render(&raw)?;
    }
    let mut times_ms: Vec<f64> = Vec::with_capacity(frames as usize);
    for _ in 0..frames {
        let t0 = Instant::now();
        let (hd, _) = runtime.render(&raw)?;
        let ms = t0.elapsed().as_secs_f64() * 1000.0;
        debug_assert_eq!((hd.width, hd.height), (expected_w, expected_h));
        times_ms.push(ms);
    }
    let mut base_times: Vec<f64> = Vec::with_capacity(frames as usize);
    for _ in 0..frames {
        let t0 = Instant::now();
        let base = raw.scale_nearest(scale);
        let ms = t0.elapsed().as_secs_f64() * 1000.0;
        debug_assert_eq!(base.width, expected_w);
        base_times.push(ms);
    }
    let mut sorted = times_ms.clone();
    sorted.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
    let mean = times_ms.iter().sum::<f64>() / times_ms.len().max(1) as f64;
    let base_mean = base_times.iter().sum::<f64>() / base_times.len().max(1) as f64;
    let memory_table_mb = runtime
        .table
        .entries
        .values()
        .map(|f| f.rgba.len() as f64)
        .sum::<f64>()
        / (1024.0 * 1024.0);
    Ok(BenchReport {
        frames,
        scale,
        tile_size: tile,
        sprites_in_table: runtime.table.len(),
        memory_table_mb,
        overlay_ms_mean: mean,
        overlay_ms_p50: percentile(&sorted, 0.5),
        overlay_ms_p95: percentile(&sorted, 0.95),
        overlay_ms_p99: percentile(&sorted, 0.99),
        overlay_ms_max: sorted.last().copied().unwrap_or(0.0),
        baseline_nearest_ms_mean: base_mean,
        implied_fps: if mean > 0.0 { 1000.0 / mean } else { 0.0 },
        tiles_per_frame: stats0.tiles_total,
        tile_hits_per_frame: stats0.hits as f64,
        tile_hit_rate: stats0.hit_rate() as f64,
        output_width: expected_w,
        output_height: expected_h,
    })
}

/// Convenience: get a preview from a raw frame & HD output for README tooling.
#[allow(dead_code)]
pub fn read_raw_fixture(path: &Path) -> Result<hrc_core::Frame> {
    let bytes = std::fs::read(path)?;
    let _ = FrameView::Raw;
    hrc_core::io::decode_png(&bytes)
}
