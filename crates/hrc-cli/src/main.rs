//! hrc — HeadlessRetro command line.
//!
//! Compile-time (offline, AI allowed): probe / capture / crawl / compile.
//! Runtime (zero AI): overlay / bench / assets.

mod conformance;
mod explore;
mod rustdos;
mod runtime;
mod session;
mod worker;

use anyhow::{bail, Context, Result};
use base64::Engine as _;
use clap::{Args, Parser, Subcommand};
use explore::{default_actions, parse_action_list, CrawlConfig};
use hrc_core::assets::{AssetChange, AssetStatus, AssetStore};
use hrc_core::util::write_atomic;
use hrc_core::io::encode_png;
use hrc_core::io::decode_png;
use hrc_core::OverlayRuntime;
use session::Session;
use std::collections::HashSet;
use std::fs;
use std::net::TcpListener;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::Instant;

#[derive(Parser, Debug)]
#[command(
    name = "hrc",
    version,
    about = "HeadlessRetro — headless retro-game HD asset compiler + zero-AI overlay runtime"
)]
struct Cli {
    #[command(subcommand)]
    command: Command,
}

#[derive(Args, Clone, Debug)]
struct ConnArg {
    /// `builtin` (Moss Knight reference game) or `tcp://HOST:PORT` of a running container bridge
    #[arg(long, default_value = "builtin")]
    container: String,
}

#[derive(Subcommand, Debug)]
enum Command {
    /// Handshake with a container and print its capabilities
    Probe(ProbeArgs),
    /// Serve the built-in reference container over the hrc/1 TCP protocol
    Serve(ServeArgs),
    /// Launch a real game in rust-dos (headless, deterministic) and expose it as an hrc/1 TCP container
    Rustdos(RustdosArgs),
    /// Black-box conformance checks for any container
    Conformance(ConformanceArgs),
    /// Capture raw low-resolution frames as PNGs (Step 1 smoke test)
    Capture(CaptureArgs),
    /// Explore states with save_state/load_state and harvest raw blocks only
    Crawl(CrawlArgs),
    /// Full compile: crawl + block dedupe + worker HD drafts
    Compile(CompileArgs),
    /// Ingest captured PNG frames (e.g. from `hrc capture`) into an asset library; dedupe by block hash
    Ingest(IngestArgs),
    /// Frame-level SAM3-LiteText matte (GPU worker /sam3/matte) -> per-tile precut HD via /compile
    SamIngest(SamIngestArgs),
    /// Runtime overlay preview: hash lookup, HD composite and stats
    Overlay(OverlayArgs),
    /// Inspect / verify / lock an asset library
    Assets(AssetsArgs),
    /// Benchmark the zero-AI overlay renderer
    Bench(BenchArgs),
}

#[derive(Args, Debug)]
struct ProbeArgs {
    #[command(flatten)]
    conn: ConnArg,
    #[arg(long)]
    json: bool,
}

#[derive(Args, Debug)]
struct ServeArgs {
    #[arg(long, default_value = "builtin")]
    container: String,
    #[arg(long, default_value = "127.0.0.1:7801")]
    bind: String,
}

#[derive(Args, Debug)]
struct RustdosArgs {
    /// Path to rust-dos.exe (or a name resolvable through PATH)
    #[arg(long, default_value = "rust-dos")]
    rustdos: String,
    /// Folder mounted as C: — a copy of the game that contains AUTOEXEC.BAT
    #[arg(long)]
    game_dir: PathBuf,
    /// hrc/1 TCP listen address
    #[arg(long, default_value = "127.0.0.1:7802")]
    bind: String,
    /// Game id reported by hello and used for default asset directories
    #[arg(long)]
    game_id: Option<String>,
    /// Fixed instruction budget per emulated millisecond (rust-dos --cycles)
    #[arg(long, default_value_t = 30000)]
    cycles: u32,
    /// Deterministic clock start (rust-dos --start-time)
    #[arg(long, default_value = "1995-04-11 12:34:56")]
    start_time: String,
    /// Emulated milliseconds per step_frame(1); 10 matches rust-dos' input tick
    #[arg(long, default_value_t = 10)]
    frame_ms: u64,
    /// After startup, advance emulated time to this many ms before serving hello
    #[arg(long)]
    boot_ms: Option<u64>,
    /// Optional rust-dos log file path
    #[arg(long)]
    log: Option<PathBuf>,
}

#[derive(Args, Debug)]
struct IngestArgs {
    /// Game id recorded in meta.json
    #[arg(long)]
    game_id: String,
    /// Asset library directory (default: assets/<game_id>)
    #[arg(long)]
    assets: Option<PathBuf>,
    /// Directory of raw low-resolution PNG frames (sorted by file name)
    #[arg(long)]
    dir: PathBuf,
    #[arg(long)]
    tile: Option<u32>,
    #[arg(long)]
    scale: Option<u32>,
    /// Optional worker URL: immediately compile all pending blocks after ingesting
    #[arg(long)]
    worker: Option<String>,
    #[arg(long)]
    backend: Option<String>,
    #[arg(long)]
    style: Option<String>,
    #[arg(long)]
    prompt: Option<String>,
    /// Frame number assigned to the first file (default 0)
    #[arg(long, default_value_t = 0)]
    frame_base: u64,
    /// Only ingest the first N PNG files
    #[arg(long)]
    limit: Option<usize>,
}

#[derive(Args, Debug)]
struct SamIngestArgs {
    #[arg(long)]
    game_id: String,
    #[arg(long)]
    assets: Option<PathBuf>,
    /// Directory of raw frames (same PNGs used for `hrc ingest`)
    #[arg(long)]
    dir: PathBuf,
    /// GPU worker base URL with /sam3/matte (e.g. http://172.17.10.17:8787)
    #[arg(long)]
    worker: String,
    /// Text concept for SAM3-LiteText (e.g. "character")
    #[arg(long)]
    prompt: String,
    #[arg(long, default_value_t = 0.5)]
    threshold: f64,
    #[arg(long, default_value_t = 0.5)]
    mask_threshold: f64,
    #[arg(long, default_value_t = 4)]
    max_masks: usize,
    /// Upscaler backend used by /compile after the SAM alpha cutout: native | xbrz | scalefx | vtracer
    #[arg(long, default_value = "native")]
    upscaler: String,
    #[arg(long)]
    limit: Option<usize>,
}

#[derive(Args, Debug)]
struct ConformanceArgs {
    #[command(flatten)]
    conn: ConnArg,
    #[arg(long)]
    json: bool,
}

#[derive(Args, Debug)]
struct CaptureArgs {
    #[command(flatten)]
    conn: ConnArg,
    /// Output directory for raw frame_0000.png ... files
    #[arg(long)]
    out: PathBuf,
    #[arg(long, default_value_t = 8)]
    frames: u32,
    /// Tap this key before capturing (repeatable; 2 frames settle each)
    #[arg(long = "tap")]
    tap: Vec<String>,
    /// Hold this key while capturing
    #[arg(long)]
    hold: Option<String>,
}

#[derive(Args, Debug)]
struct CrawlArgs {
    #[command(flatten)]
    conn: ConnArg,
    /// Asset library directory (default: assets/<game_id>)
    #[arg(long)]
    assets: Option<PathBuf>,
    #[arg(long)]
    tile: Option<u32>,
    #[arg(long)]
    scale: Option<u32>,
    #[arg(long, default_value_t = 36)]
    max_states: usize,
    #[arg(long, default_value_t = 12)]
    settle: u32,
    #[arg(long, default_value_t = 48)]
    canonical_phase: u64,
    /// Comma-separated actions: tap:Enter, hold:ArrowRight:8, wait:4 ...
    #[arg(long)]
    actions: Option<String>,
}

#[derive(Args, Debug)]
struct CompileArgs {
    #[command(flatten)]
    conn: ConnArg,
    /// Asset library directory (default: assets/<game_id>)
    #[arg(long)]
    assets: Option<PathBuf>,
    #[arg(long)]
    tile: Option<u32>,
    #[arg(long)]
    scale: Option<u32>,
    #[arg(long, default_value_t = 36)]
    max_states: usize,
    #[arg(long, default_value_t = 12)]
    settle: u32,
    #[arg(long, default_value_t = 48)]
    canonical_phase: u64,
    #[arg(long)]
    actions: Option<String>,
    #[arg(long, default_value = "http://127.0.0.1:8787")]
    worker: String,
    /// Worker backend: native | vtracer | sam
    #[arg(long)]
    backend: Option<String>,
    #[arg(long)]
    style: Option<String>,
    /// Text prompt for the optional SAM 3.1 matte backend
    #[arg(long)]
    prompt: Option<String>,
    /// Do not call the worker; only explore and store raw blocks
    #[arg(long)]
    raw_only: bool,
    /// Skip exploration; only compile assets still pending in the library
    #[arg(long)]
    no_crawl: bool,
    /// Recompile every auto_draft asset (even if HD exists); manual_verified is never touched
    #[arg(long)]
    refresh_drafts: bool,
}

#[derive(Args, Debug)]
struct OverlayArgs {
    #[command(flatten)]
    conn: ConnArg,
    #[arg(long)]
    assets: Option<PathBuf>,
    /// Comma-separated tour: tap:Enter, wait:8, hold:ArrowRight:20 ...
    #[arg(long, default_value = "tap:Enter,wait:8")]
    actions: String,
    /// Save raw.png, nearest.png, hd.png and report.json here
    #[arg(long)]
    out: Option<PathBuf>,
    #[arg(long)]
    json: bool,
}

#[derive(Args, Debug)]
struct BenchArgs {
    #[arg(long, default_value = "assets/moss_knight")]
    assets: PathBuf,
    #[arg(long, default_value_t = 300)]
    frames: u32,
    #[arg(long)]
    json: bool,
}

#[derive(Args, Debug)]
struct AssetsArgs {
    #[command(subcommand)]
    cmd: AssetsCmd,
}

#[derive(Subcommand, Debug)]
enum AssetsCmd {
    /// List assets of a library
    List {
        #[arg(long)]
        assets: PathBuf,
        #[arg(long)]
        json: bool,
        /// Filter: auto_draft | manual_verified | pending
        #[arg(long)]
        status: Option<String>,
    },
    /// Detect external edits (auto-lock them) and report missing HD files
    Verify {
        #[arg(long)]
        assets: PathBuf,
        #[arg(long)]
        json: bool,
    },
    /// Lock an asset as manual_verified (accepts a unique hash prefix)
    Lock {
        #[arg(long)]
        assets: PathBuf,
        #[arg(long)]
        hash: String,
        #[arg(long)]
        note: Option<String>,
    },
    /// Return an asset to auto_draft so the worker may overwrite it again
    Unlock {
        #[arg(long)]
        assets: PathBuf,
        #[arg(long)]
        hash: String,
    },
    /// Library totals
    Stats {
        #[arg(long)]
        assets: PathBuf,
        #[arg(long)]
        json: bool,
    },
}

fn main() {
    let cli = Cli::parse();
    match run(cli) {
        Ok(code) => {
            if code != 0 {
                std::process::exit(code);
            }
        }
        Err(e) => {
            eprintln!("hrc: error: {e:#}");
            std::process::exit(1);
        }
    }
}

fn run(cli: Cli) -> Result<i32> {
    match cli.command {
        Command::Probe(a) => cmd_probe(a),
        Command::Serve(a) => cmd_serve(a),
        Command::Rustdos(a) => cmd_rustdos(a),
        Command::Ingest(a) => cmd_ingest(a),
        Command::SamIngest(a) => cmd_sam_ingest(a),
        Command::Conformance(a) => cmd_conformance(a),
        Command::Capture(a) => cmd_capture(a),
        Command::Crawl(a) => cmd_crawl(a),
        Command::Compile(a) => cmd_compile(a),
        Command::Overlay(a) => cmd_overlay(a),
        Command::Assets(a) => cmd_assets(a),
        Command::Bench(a) => cmd_bench(a),
    }
}

fn default_assets_dir(game_id: &str) -> PathBuf {
    PathBuf::from("assets").join(game_id)
}

fn open_library(dir: &Path, game_id: &str, tile: Option<u32>, scale: Option<u32>) -> Result<AssetStore> {
    if AssetStore::exists(dir) {
        let store = AssetStore::open(dir)?;
        if store.meta.game_id != game_id {
            bail!(
                "library {} belongs to game {:?}, but the container reports game {:?}",
                dir.display(),
                store.meta.game_id,
                game_id
            );
        }
        if let Some(t) = tile {
            if t != store.meta.tile_size {
                bail!(
                    "library {} was built with tile size {} (you asked for {}); use the stored value or a fresh --assets directory",
                    dir.display(),
                    store.meta.tile_size,
                    t
                );
            }
        }
        if let Some(sc) = scale {
            if sc != store.meta.scale {
                bail!(
                    "library {} was built with scale {} (you asked for {}); use the stored value or a fresh --assets directory",
                    dir.display(),
                    store.meta.scale,
                    sc
                );
            }
        }
        println!(
            "library  : {} (existing: tile={} scale={} assets={})",
            dir.display(),
            store.meta.tile_size,
            store.meta.scale,
            store.meta.assets.len()
        );
        Ok(store)
    } else {
        let t = tile.unwrap_or(16);
        let sc = scale.unwrap_or(4);
        let store = AssetStore::create(dir, game_id, t, sc)?;
        println!("library  : {} (new: tile={} scale={})", dir.display(), t, sc);
        Ok(store)
    }
}

fn cmd_probe(a: ProbeArgs) -> Result<i32> {
    let s = Session::start(&a.conn.container)?;
    if a.json {
        println!("{}", serde_json::to_string_pretty(&s.info)?);
    } else {
        println!("container : {}  ({})", s.info.container, s.info.protocol);
        println!(
            "game      : {}  {}x{}  frame_index={}",
            s.info.game_id, s.info.width, s.info.height, s.info.frame_index
        );
        let c = &s.info.capabilities;
        println!(
            "primitives: read_frame={} send_input={} step_frame={} save_state={} load_state={} inject_overlay={}",
            c.read_frame, c.send_input, c.step_frame, c.save_state, c.load_state, c.inject_overlay
        );
        for n in &s.info.notes {
            println!("note      : {n}");
        }
    }
    Ok(0)
}

fn cmd_serve(a: ServeArgs) -> Result<i32> {
    let container = session::open_container(&a.container)?;
    let listener = TcpListener::bind(&a.bind).with_context(|| format!("binding {}", a.bind))?;
    let local = listener.local_addr()?;
    println!(
        "hrc bridge: serving {:?} on tcp://{} (hrc/1, newline-delimited JSON)",
        a.container, local
    );
    let shared = Arc::new(Mutex::new(container));
    hrc_protocol::serve_tcp(listener, shared)?;
    Ok(0)
}

fn cmd_rustdos(a: RustdosArgs) -> Result<i32> {
    let game_dir = std::fs::canonicalize(&a.game_dir)
        .with_context(|| format!("resolving game directory {}", a.game_dir.display()))?;
    let exe = if a.rustdos.contains('\\') || a.rustdos.contains('/') {
        std::fs::canonicalize(&a.rustdos)
            .with_context(|| format!("resolving rust-dos executable {}", a.rustdos))?
    } else {
        PathBuf::from(&a.rustdos)
    };
    let game_id = a.game_id.unwrap_or_else(|| {
        game_dir
            .file_name()
            .map(|s| s.to_string_lossy().to_string())
            .unwrap_or_else(|| "game".to_string())
    });
    let cfg = rustdos::RustDosConfig {
        exe,
        game_dir: game_dir.clone(),
        game_id,
        cycles: a.cycles,
        start_time: a.start_time,
        frame_ms: a.frame_ms,
        boot_ms: a.boot_ms,
        log: a.log,
    };
    println!(
        "rust-dos : starting headless deterministic session (cycles={}, frame_ms={}ms, dir={})",
        cfg.cycles,
        cfg.frame_ms,
        game_dir.display()
    );
    let bridge = rustdos::RustDosBridge::start(&cfg)?;
    let listener = TcpListener::bind(&a.bind).with_context(|| format!("binding {}", a.bind))?;
    let local = listener.local_addr()?;
    println!("rust-dos : bridge ready at tcp://{local}");
    println!("           e.g. hrc probe --container tcp://{local}");
    println!("           keep this process running; Ctrl+C stops both the bridge and rust-dos");
    let shared = Arc::new(Mutex::new(
        Box::new(bridge) as Box<dyn hrc_protocol::HeadlessContainer>
    ));
    hrc_protocol::serve_tcp(listener, shared)?;
    Ok(0)
}

fn cmd_ingest(a: IngestArgs) -> Result<i32> {
    let dir = a.assets.clone().unwrap_or_else(|| default_assets_dir(&a.game_id));
    let mut store = open_library(&dir, &a.game_id, a.tile, a.scale)?;
    let mut files: Vec<PathBuf> = fs::read_dir(&a.dir)
        .with_context(|| format!("reading frame directory {}", a.dir.display()))?
        .filter_map(|e| e.ok().map(|e| e.path()))
        .filter(|p| {
            p.is_file()
                && p.extension()
                    .map(|e| e.eq_ignore_ascii_case("png"))
                    .unwrap_or(false)
        })
        .collect();
    files.sort();
    if let Some(limit) = a.limit {
        files.truncate(limit);
    }
    if files.is_empty() {
        bail!("no PNG frames found in {}", a.dir.display());
    }
    let (mut frames, mut new_blocks) = (0u64, 0u64);
    {
        let mut harvester = explore::Harvester::new(&mut store);
        for (i, path) in files.iter().enumerate() {
            let bytes = fs::read(path).with_context(|| format!("reading frame {}", path.display()))?;
            let frame = decode_png(&bytes).with_context(|| format!("decoding frame {}", path.display()))?;
            if i == 0 {
                println!("first frame: {}x{} RGBA", frame.width, frame.height);
            }
            new_blocks += harvester.harvest(&frame, a.frame_base + i as u64)? as u64;
            frames += 1;
        }
    }
    store.flush()?;
    let st = store.stats();
    println!(
        "ingest   : {} frames from {} -> {} new blocks | library {} assets | {} with hd | {} pending",
        frames,
        a.dir.display(),
        new_blocks,
        st.total,
        st.with_hd,
        st.pending
    );
    if let Some(worker) = &a.worker {
        let health = worker::health(worker)
            .with_context(|| format!("checking worker at {worker}: start it or omit --worker"))?;
        println!(
            "worker   : {} v{} at {}",
            health.service.unwrap_or_else(|| "hrc-worker".into()),
            health.version.unwrap_or_else(|| "?".into()),
            worker
        );
        let stats = explore::compile_pending(
            &mut store,
            worker,
            a.backend.as_deref(),
            a.style.as_deref(),
            a.prompt.as_deref(),
            false,
            |i, total, _| {
                if i == 1 || i % 100 == 0 || i == total {
                    println!("worker   : compiled {i}/{total} pending assets");
                }
            },
        )?;
        println!(
            "compile  : tried {} pending | written {} | unchanged {} | locked-skipped {} | failed {}",
            stats.attempted, stats.written, stats.unchanged, stats.locked, stats.failed
        );
        for e in stats.errors.iter().take(10) {
            eprintln!("worker error: {e}");
        }
        if stats.failed > 0 {
            return Ok(1);
        }
    }
    let st = store.stats();
    println!(
        "done     : {} assets | {} with hd | {} pending | {} auto_draft | {} manual_verified",
        st.total, st.with_hd, st.pending, st.auto_draft, st.manual_verified
    );
    Ok(0)
}

fn cmd_sam_ingest(a: SamIngestArgs) -> Result<i32> {
    use hrc_core::assets::{HdOutcome, WorkerInfo};
    let dir = a.assets.clone().unwrap_or_else(|| default_assets_dir(&a.game_id));
    if !AssetStore::exists(&dir) {
        bail!(
            "asset library {} does not exist; run `hrc ingest --game-id {} --assets {} --dir {}` first",
            dir.display(),
            a.game_id,
            dir.display(),
            a.dir.display()
        );
    }
    let mut store = AssetStore::open(&dir)?;
    if store.meta.game_id != a.game_id {
        bail!("library {} belongs to game {:?}, not {:?}", dir.display(), store.meta.game_id, a.game_id);
    }
    let tile = store.meta.tile_size;
    let scale = store.meta.scale;
    let mut files: Vec<PathBuf> = fs::read_dir(&a.dir)
        .with_context(|| format!("reading frame directory {}", a.dir.display()))?
        .filter_map(|e| e.ok().map(|e| e.path()))
        .filter(|p| p.is_file() && p.extension().map(|e| e.eq_ignore_ascii_case("png")).unwrap_or(false))
        .collect();
    files.sort();
    if let Some(limit) = a.limit {
        files.truncate(limit);
    }
    if files.is_empty() {
        bail!("no PNG frames found in {}", a.dir.display());
    }
    let (mut masks_total, mut tiles_considered, mut written, mut unchanged, mut locked, mut failed) =
        (0usize, 0usize, 0usize, 0usize, 0usize, 0usize);

    for (i, path) in files.iter().enumerate() {
        let png = fs::read(path).with_context(|| format!("reading frame {}", path.display()))?;
        let frame = decode_png(&png).with_context(|| format!("decoding frame {}", path.display()))?;
        let reply = match worker::sam3_matte(&a.worker, &png, &a.prompt, a.threshold, a.mask_threshold, a.max_masks) {
            Ok(r) => r,
            Err(e) => {
                eprintln!("[sam-ingest] {}: {e:#}", path.display());
                failed += 1;
                continue;
            }
        };
        masks_total += reply.masks.len();
        let scores: Vec<f64> = reply.masks.iter().map(|m| (m.score * 1000.0).round() / 1000.0).collect();
        println!(
            "frame {:>3}: {:<24} {} masks scores={:?}",
            i,
            path.file_name().map(|s| s.to_string_lossy().to_string()).unwrap_or_default(),
            reply.masks.len(),
            scores
        );
        let grid = hrc_core::tile_grid(&frame, tile)?;
        let mut claimed = vec![false; grid.len()];
        for (mi, m) in reply.masks.iter().enumerate() {
            let mask_bytes = base64::engine::general_purpose::STANDARD
                .decode(m.mask_png.as_bytes())
                .with_context(|| format!("mask #{mi} mask_png is not base64"))?;
            let mf = decode_png(&mask_bytes).with_context(|| format!("decoding mask #{mi} PNG"))?;
            if mf.width != frame.width || mf.height != frame.height {
                eprintln!("[sam-ingest] mask #{mi} size {}x{} != frame {}x{}", mf.width, mf.height, frame.width, frame.height);
                failed += 1;
                continue;
            }
            let mut tiles_this = 0usize;
            for (ti, t) in grid.iter().enumerate() {
                if claimed[ti] {
                    continue;
                }
                // Any pixel with mask alpha >= 16 claims the tile for this (highest-score) mask.
                let mut any = false;
                'scan: for yy in t.y..t.y + t.height {
                    for xx in t.x..t.x + t.width {
                        if mf.rgba[(((yy * mf.width + xx) as usize) * 4)] >= 16 {
                            any = true;
                            break 'scan;
                        }
                    }
                }
                if !any {
                    continue;
                }
                claimed[ti] = true;
                tiles_this += 1;
                tiles_considered += 1;
                let Some(block) = frame.crop(t.x, t.y, t.width, t.height) else { continue };
                let mut rgba = block.rgba;
                for yy in 0..t.height {
                    for xx in 0..t.width {
                        let a = mf.rgba[(((t.y + yy) * mf.width + (t.x + xx)) as usize) * 4];
                        let o = ((yy * t.width + xx) as usize) * 4 + 3;
                        rgba[o] = a;
                    }
                }
                let precut = hrc_core::Frame::from_raw(t.width, t.height, rgba);
                let precut_png = hrc_core::io::encode_png(&precut)?;
                let key = t.hash.to_hex();
                let req = worker::CompileRequest {
                    asset_id: &key,
                    game_id: &a.game_id,
                    tile_size: tile,
                    scale,
                    raw_png: &precut_png,
                    backend: Some(a.upscaler.as_str()),
                    style: None,
                    prompt: None,
                };
                match worker::compile_asset(&a.worker, &req) {
                    Ok(ok) => {
                        let mut notes = vec![format!(
                            "SAM3-LiteText prompt={:?} score={:.4} area={} bbox={:?}",
                            a.prompt, m.score, m.area, m.bbox
                        )];
                        notes.extend(ok.notes);
                        let info = WorkerInfo {
                            backend: format!("sam3_litetext+{}", ok.backend),
                            version: ok.version,
                            elapsed_ms: ok.elapsed_ms,
                            alpha_coverage: ok.alpha_coverage,
                            notes,
                        };
                        match store.set_hd(&key, &ok.hd_png, info)? {
                            HdOutcome::Written => written += 1,
                            HdOutcome::Unchanged => unchanged += 1,
                            HdOutcome::Locked => locked += 1,
                        }
                    }
                    Err(e) => {
                        failed += 1;
                        eprintln!("[sam-ingest] compile {key} failed: {e:#}");
                    }
                }
            }
            if tiles_this > 0 {
                println!(
                    "        mask #{mi} score {:.3} area {} bbox {:?}: {} tiles claimed",
                    m.score, m.area, m.bbox, tiles_this
                );
            }
        }
        store.flush()?;
    }
    let st = store.stats();
    println!(
        "sam-ingest: {} frames | {} masks | {} tiles with SAM alpha | written {} unchanged {} locked {} failed {}",
        files.len(), masks_total, tiles_considered, written, unchanged, locked, failed
    );
    println!(
        "library  : {} assets | {} with hd | {} pending | {} auto_draft | {} manual_verified",
        st.total, st.with_hd, st.pending, st.auto_draft, st.manual_verified
    );
    Ok(if failed > 0 { 1 } else { 0 })
}

fn cmd_conformance(a: ConformanceArgs) -> Result<i32> {
    let mut s = Session::start(&a.conn.container)?;
    let checks = conformance::run(&mut s)?;
    let ok = conformance::print_checks(&checks, a.json);
    Ok(if ok { 0 } else { 1 })
}

fn cmd_capture(a: CaptureArgs) -> Result<i32> {
    let mut s = Session::start(&a.conn.container)?;
    fs::create_dir_all(&a.out).with_context(|| format!("creating {}", a.out.display()))?;
    for key in &a.tap {
        s.send(hrc_protocol::InputEvent::tap(key))?;
        s.step(2)?;
    }
    if let Some(key) = &a.hold {
        s.send(hrc_protocol::InputEvent::key_down(key))?;
    }
    let t0 = Instant::now();
    let mut digests: HashSet<String> = HashSet::new();
    let mut last_frame = None;
    for i in 0..a.frames {
        let frame = s.read_raw()?;
        let path = a.out.join(format!("frame_{i:04}.png"));
        write_atomic(&path, &encode_png(&frame)?)?;
        digests.insert(hrc_core::hash::frame_digest(&frame));
        last_frame = Some(frame);
        s.step(1)?;
    }
    if let Some(key) = &a.hold {
        s.send(hrc_protocol::InputEvent::key_up(key))?;
    }
    let (w, h) = last_frame
        .map(|f| (f.width, f.height))
        .unwrap_or((s.info.width, s.info.height));
    println!(
        "captured {} raw frames ({} distinct images) at {}x{} in {:.1} ms -> {}",
        a.frames,
        digests.len(),
        w,
        h,
        t0.elapsed().as_secs_f64() * 1000.0,
        a.out.display()
    );
    println!("frame_index now {}", s.frame_index);
    Ok(0)
}

fn resolve_hash(store: &AssetStore, prefix: &str) -> Result<String> {
    let matches: Vec<&String> = store.meta.assets.keys().filter(|k| k.starts_with(prefix)).collect();
    match matches.len() {
        0 => bail!("no asset hash starts with {prefix:?}"),
        1 => Ok(matches[0].clone()),
        n => bail!("ambiguous hash prefix {prefix:?}: {n} assets match"),
    }
}

fn print_crawl_summary(outcome: &explore::CrawlOutcome, store: &AssetStore) {
    let st = store.stats();
    println!(
        "crawl    : {} states discovered, {} actions tried, {} frames harvested, {} frame blocks seen, {} new in {:.2}s",
        outcome.nodes.len(),
        outcome.actions_tried,
        outcome.frames_harvested,
        outcome.blocks_seen,
        outcome.new_blocks,
        outcome.elapsed_ms as f64 / 1000.0
    );
    println!(
        "library  : {} assets total | {} with hd | {} pending | {} auto_draft | {} manual_verified",
        st.total, st.with_hd, st.pending, st.auto_draft, st.manual_verified
    );
}

fn cmd_crawl(a: CrawlArgs) -> Result<i32> {
    let mut s = Session::start(&a.conn.container)?;
    let game_id = s.info.game_id.clone();
    let dir = a.assets.clone().unwrap_or_else(|| default_assets_dir(&game_id));
    let mut store = open_library(&dir, &game_id, a.tile, a.scale)?;
    let actions = match &a.actions {
        Some(spec) => parse_action_list(spec)?,
        None => default_actions(),
    };
    let cfg = CrawlConfig {
        max_states: a.max_states,
        settle: a.settle,
        canonical_phase: a.canonical_phase,
        actions,
    };
    println!(
        "crawl    : max_states={} settle={} canonical_phase={} actions={}",
        cfg.max_states,
        cfg.settle,
        cfg.canonical_phase,
        cfg.actions.iter().map(|x| x.name.clone()).collect::<Vec<_>>().join(" ")
    );
    let outcome = explore::explore(&mut s, &mut store, &cfg, |msg| println!("  {msg}"))?;
    print_crawl_summary(&outcome, &store);
    Ok(0)
}

fn cmd_compile(a: CompileArgs) -> Result<i32> {
    let mut s = Session::start(&a.conn.container)?;
    let game_id = s.info.game_id.clone();
    let dir = a.assets.clone().unwrap_or_else(|| default_assets_dir(&game_id));
    let mut store = open_library(&dir, &game_id, a.tile, a.scale)?;

    let mut crawl_report: Option<explore::CrawlOutcome> = None;
    if !a.no_crawl {
        let actions = match &a.actions {
            Some(spec) => parse_action_list(spec)?,
            None => default_actions(),
        };
        let cfg = CrawlConfig {
            max_states: a.max_states,
            settle: a.settle,
            canonical_phase: a.canonical_phase,
            actions,
        };
        println!(
            "crawl    : max_states={} settle={} canonical_phase={} actions={}",
            cfg.max_states,
            cfg.settle,
            cfg.canonical_phase,
            cfg.actions.iter().map(|x| x.name.clone()).collect::<Vec<_>>().join(" ")
        );
        let outcome = explore::explore(&mut s, &mut store, &cfg, |msg| println!("  {msg}"))?;
        print_crawl_summary(&outcome, &store);
        crawl_report = Some(outcome);
    } else {
        println!("crawl    : skipped (--no-crawl): compiling pending assets in {}", dir.display());
    }

    let mut exit = 0;
    if !a.raw_only {
        let health = worker::health(&a.worker).with_context(|| {
            format!(
                "checking the worker at {}: start it with `python -m hrc_worker serve --port 8787` or pass --raw-only",
                a.worker
            )
        })?;
        println!(
            "worker   : {} v{} (protocol {:?}, default backend {:?}) at {}",
            health.service.unwrap_or_else(|| "hrc-worker".into()),
            health.version.unwrap_or_else(|| "?".into()),
            health.protocol,
            health.default_backend,
            a.worker
        );
        let stats = explore::compile_pending(
            &mut store,
            &a.worker,
            a.backend.as_deref(),
            a.style.as_deref(),
            a.prompt.as_deref(),
            a.refresh_drafts,
            |i, total, _hash| {
                if i == 1 || i % 25 == 0 || i == total {
                    println!("worker   : compiled {i}/{total} pending assets");
                }
            },
        )?;
        println!(
            "compile  : tried {} pending | written {} | unchanged {} | locked-skipped {} | failed {}",
            stats.attempted, stats.written, stats.unchanged, stats.locked, stats.failed
        );
        if !stats.backend_counts.is_empty() {
            println!(
                "backend  : {}",
                stats
                    .backend_counts
                    .iter()
                    .map(|(k, v)| format!("{k}={v}"))
                    .collect::<Vec<_>>()
                    .join(" ")
            );
        }
        println!(
            "protected: {} manual_verified assets were never sent to the worker",
            store.stats().manual_verified
        );
        for e in stats.errors.iter().take(10) {
            eprintln!("worker error: {e}");
        }
        if stats.failed > 0 {
            exit = 1;
        }
    } else {
        println!("compile  : skipped worker (--raw-only): raw blocks stay pending");
    }

    let st = store.stats();
    println!(
        "done     : {} assets | {} with hd | {} pending | {} auto_draft | {} manual_verified",
        st.total, st.with_hd, st.pending, st.auto_draft, st.manual_verified
    );
    if let Some(cr) = &crawl_report {
        println!("crawl ms : {}", cr.elapsed_ms);
    }
    Ok(exit)
}

fn cmd_overlay(a: OverlayArgs) -> Result<i32> {
    let mut s = Session::start(&a.conn.container)?;
    let dir = a.assets.clone().unwrap_or_else(|| default_assets_dir(&s.info.game_id));
    if !AssetStore::exists(&dir) {
        bail!(
            "no asset library at {} — run `hrc compile` first (or pass --assets)",
            dir.display()
        );
    }
    let store = AssetStore::open(&dir)?;
    let mut rt = OverlayRuntime::new(store)?;
    if rt.table.is_empty() {
        eprintln!("warning: HD table is empty — the output will equal the nearest-neighbour baseline");
    }
    let actions = parse_action_list(&a.actions)?;
    let report = runtime::run_tour(&mut s, &mut rt, &actions, a.out.as_deref())?;
    if a.json {
        println!("{}", serde_json::to_string_pretty(&report)?);
    } else {
        println!(
            "overlay  : rendered {} frames | {} HD sprites in table | tile hits {}/{} ({:.1}%)",
            report.frames_rendered,
            report.sprites_in_table,
            report.tile_hits,
            report.tiles_total,
            report.tile_hit_rate * 100.0
        );
        println!(
            "timing   : composite mean {:.3} ms | p95 {:.3} ms | max {:.3} ms | last {:.3} ms",
            report.render_ms_mean, report.render_ms_p95, report.render_ms_max, report.render_ms_last
        );
        println!(
            "library  : {} assets | {} with hd | {} manual_verified",
            report.asset_total, report.asset_with_hd, report.asset_manual_verified
        );
        for e in &report.refresh_events {
            println!("reload   : {e}");
        }
        if !report.hd_frame.is_empty() {
            println!("saved    : {} (HD)  {} (raw)  {} (nearest)", report.hd_frame, report.raw_frame, report.nearest_frame);
        }
    }
    Ok(0)
}

fn cmd_bench(a: BenchArgs) -> Result<i32> {
    let report = runtime::run_bench(&a.assets, a.frames)?;
    if a.json {
        println!("{}", serde_json::to_string_pretty(&report)?);
    } else {
        println!(
            "bench    : {} frames over a {}x{} output (scale {}, tile {})",
            report.frames, report.output_width, report.output_height, report.scale, report.tile_size
        );
        println!(
            "table    : {} HD sprites, {:.2} MiB decoded | per-frame tiles {} hits {:.1} ({:.1}%)",
            report.sprites_in_table,
            report.memory_table_mb,
            report.tiles_per_frame,
            report.tile_hits_per_frame,
            report.tile_hit_rate * 100.0
        );
        println!(
            "overlay  : mean {:.3} ms | p50 {:.3} | p95 {:.3} | p99 {:.3} | max {:.3}",
            report.overlay_ms_mean, report.overlay_ms_p50, report.overlay_ms_p95, report.overlay_ms_p99, report.overlay_ms_max
        );
        println!(
            "baseline : nearest-only upscale mean {:.3} ms | implied throughput {:.0} FPS (CPU compositor, no AI)",
            report.baseline_nearest_ms_mean, report.implied_fps
        );
    }
    Ok(0)
}

fn cmd_assets(a: AssetsArgs) -> Result<i32> {
    match a.cmd {
        AssetsCmd::List { assets, json, status } => {
            let store = AssetStore::open(&assets)?;
            let mut list: Vec<_> = store.meta.assets.values().collect();
            if let Some(filter) = &status {
                match filter.as_str() {
                    "pending" => list.retain(|x| x.hd_digest.is_none()),
                    "auto_draft" => list.retain(|x| x.status == AssetStatus::AutoDraft),
                    "manual_verified" => list.retain(|x| x.status == AssetStatus::ManualVerified),
                    other => bail!("unknown --status {other:?} (auto_draft | manual_verified | pending)"),
                }
            }
            if json {
                let stats = store.stats();
                let payload = serde_json::json!({
                    "game_id": store.meta.game_id,
                    "tile_size": store.meta.tile_size,
                    "scale": store.meta.scale,
                    "stats": stats,
                    "assets": list,
                });
                println!("{}", serde_json::to_string_pretty(&payload)?);
            } else {
                println!(
                    "{:<10} {:<15} {:<9} {:<9} {:<6} {:<14} source",
                    "hash", "status", "raw", "hd", "seen", "backend"
                );
                for x in &list {
                    let raw = format!("{}x{}", x.width, x.height);
                    let hd = match (x.hd_width, x.hd_height) {
                        (Some(w), Some(h)) => format!("{w}x{h}"),
                        _ => "-".into(),
                    };
                    let backend = x.worker.as_ref().map(|w| w.backend.clone()).unwrap_or_else(|| "-".into());
                    println!(
                        "{:<10} {:<15} {:<9} {:<9} {:<6} {:<14} frame {} @ ({},{})",
                        &x.hash[..x.hash.len().min(8)],
                        x.status.as_str(),
                        raw,
                        hd,
                        x.seen_count,
                        backend,
                        x.source.frame,
                        x.source.x,
                        x.source.y
                    );
                }
                println!("{} assets listed", list.len());
            }
            Ok(0)
        }
        AssetsCmd::Verify { assets, json } => {
            let mut store = AssetStore::open(&assets)?;
            let changes = store.scan_external_changes()?;
            let mut auto_locked = Vec::new();
            let mut consistent = 0usize;
            let mut removed = Vec::new();
            let mut reload_errors: Vec<(String, String)> = Vec::new();
            for c in &changes {
                match c {
                    AssetChange::Reloaded { hash, auto_locked: true } => auto_locked.push(hash.clone()),
                    AssetChange::Reloaded { auto_locked: false, .. } => consistent += 1,
                    AssetChange::Removed { hash } => removed.push(hash.clone()),
                    AssetChange::ReloadError { hash, message } => reload_errors.push((hash.clone(), message.clone())),
                }
            }
            if json {
                println!(
                    "{}",
                    serde_json::to_string_pretty(&serde_json::json!({
                        "auto_locked": auto_locked,
                        "consistent": consistent,
                        "missing_hd": removed,
                        "reload_errors": reload_errors,
                        "stats": store.stats(),
                    }))?
                );
            } else {
                for h in &auto_locked {
                    println!("AUTO-LOCKED {h} — hd PNG differs from meta.json; status is now manual_verified");
                }
                for h in &removed {
                    println!("MISSING HD  {h} — hd file disappeared; asset is pending again");
                }
                for (h, message) in &reload_errors {
                    println!("RETRY       {h} — {message}");
                }
                println!(
                    "verify   : {} HD files consistent, {} auto-locked from external edits, {} missing HD, {} undecodable (will retry)",
                    consistent,
                    auto_locked.len(),
                    removed.len(),
                    reload_errors.len()
                );
                let st = store.stats();
                println!(
                    "library  : {} assets | {} with hd | {} pending | {} auto_draft | {} manual_verified",
                    st.total, st.with_hd, st.pending, st.auto_draft, st.manual_verified
                );
            }
            Ok(0)
        }
        AssetsCmd::Lock { assets, hash, note } => {
            let mut store = AssetStore::open(&assets)?;
            let full = resolve_hash(&store, &hash)?;
            store.set_status(&full, AssetStatus::ManualVerified, "command", note)?;
            println!("locked   : {full} → manual_verified (the worker will never overwrite it)");
            Ok(0)
        }
        AssetsCmd::Unlock { assets, hash } => {
            let mut store = AssetStore::open(&assets)?;
            let full = resolve_hash(&store, &hash)?;
            store.set_status(&full, AssetStatus::AutoDraft, "command", None)?;
            println!("unlocked : {full} → auto_draft (the worker may overwrite it again)");
            Ok(0)
        }
        AssetsCmd::Stats { assets, json } => {
            let store = AssetStore::open(&assets)?;
            if json {
                println!("{}", serde_json::to_string_pretty(&store.stats())?);
            } else {
                let st = store.stats();
                println!(
                    "{}: {} assets | {} with hd | {} pending | {} auto_draft | {} manual_verified",
                    assets.display(),
                    st.total,
                    st.with_hd,
                    st.pending,
                    st.auto_draft,
                    st.manual_verified
                );
            }
            Ok(0)
        }
    }
}
