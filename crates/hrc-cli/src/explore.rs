//! State-tree crawling + asset compilation.
//!
//! `compile` = explore the game with save_state/load_state breadth-first search,
//! harvest every block hash it sees into raw/, then send each new hash to the
//! Python worker once and store the returned HD draft.

use crate::session::Session;
use crate::worker::{self, CompileRequest};
use anyhow::{bail, Context, Result};
use hrc_core::assets::{AssetStatus, AssetStore, HdOutcome, WorkerInfo};
use hrc_core::hash::{frame_digest, tile_grid};
use hrc_core::io::encode_png;
use hrc_core::Frame;
use hrc_protocol::InputEvent;
use std::collections::{BTreeMap, HashSet, VecDeque};
use std::fs;
use std::time::Instant;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ActionStep {
    Tap(String),
    Down(String),
    Up(String),
    Wait(u32),
}

#[derive(Debug, Clone)]
pub struct Action {
    pub name: String,
    pub steps: Vec<ActionStep>,
}

/// Parse one action spec: `tap:Key`, `hold:Key:N`, or `wait:N`.
pub fn parse_action(spec: &str) -> Result<Action> {
    let spec = spec.trim();
    let parts: Vec<&str> = spec.split(':').collect();
    match parts.as_slice() {
        ["tap", key] if !key.is_empty() => Ok(Action {
            name: format!("tap:{key}"),
            steps: vec![ActionStep::Tap(key.to_string())],
        }),
        ["hold", key, n] if !key.is_empty() => {
            let n: u32 = n.parse().with_context(|| format!("bad hold length in action {spec:?}"))?;
            if n == 0 {
                bail!("hold length must be > 0 in action {spec:?}");
            }
            Ok(Action {
                name: format!("hold:{key}:{n}"),
                steps: vec![
                    ActionStep::Down(key.to_string()),
                    ActionStep::Wait(n),
                    ActionStep::Up(key.to_string()),
                ],
            })
        }
        ["wait", n] => {
            let n: u32 = n.parse().with_context(|| format!("bad wait length in action {spec:?}"))?;
            Ok(Action {
                name: format!("wait:{n}"),
                steps: vec![ActionStep::Wait(n)],
            })
        }
        _ => bail!("invalid action spec {spec:?}: expected tap:Key, hold:Key:N or wait:N"),
    }
}

pub fn parse_action_list(list: &str) -> Result<Vec<Action>> {
    let mut out = Vec::new();
    for part in list.split([',', ';']).map(str::trim).filter(|s| !s.is_empty()) {
        out.push(parse_action(part)?);
    }
    if out.is_empty() {
        bail!("no actions given");
    }
    Ok(out)
}

/// The default auto-play repertoire for the built-in Moss Knight reference game.
pub fn default_actions() -> Vec<Action> {
    // Rightward walking suffices to visit every interactive spot of Moss Knight
    // (sign x=32/48, slime x=64/80, coin-jump at 64, chest x=96/112, door
    // x=128/142). Up/Down/Escape are no-ops in the field but drive the shop
    // menu, and Space jumps/advances dialogs. Deliberately no Left: mirroring
    // the walk produced visually distinct but position-duplicate states.
    [
        "tap:Enter",
        "hold:ArrowRight:8",
        "tap:Space",
        "tap:ArrowUp",
        "tap:ArrowDown",
        "tap:Escape",
    ]
    .iter()
    .map(|s| parse_action(s).expect("built-in action spec"))
    .collect()
}

pub struct Harvester<'a> {
    pub store: &'a mut AssetStore,
    pub tile: u32,
    pub frames: u64,
    pub blocks: u64,
    pub new_blocks: u64,
}

impl<'a> Harvester<'a> {
    pub fn new(store: &'a mut AssetStore) -> Self {
        let tile = store.meta.tile_size;
        Self {
            store,
            tile,
            frames: 0,
            blocks: 0,
            new_blocks: 0,
        }
    }

    /// Split one raw frame into blocks; new hashes become `raw/<hash>.png` records.
    pub fn harvest(&mut self, frame: &Frame, frame_number: u64) -> Result<usize> {
        let tiles = tile_grid(frame, self.tile)?;
        let mut new_here = 0usize;
        for t in tiles {
            self.blocks += 1;
            let key = t.hash.to_hex();
            if self.store.get(&key).is_some() {
                self.store.touch(&key, frame_number);
                continue;
            }
            let block = frame
                .crop(t.x, t.y, t.width, t.height)
                .ok_or_else(|| anyhow::anyhow!("tile outside frame"))?;
            let png = encode_png(&block)?;
            self.store
                .insert_raw(&t.hash, &png, t.width, t.height, frame_number, t.x, t.y)?;
            new_here += 1;
        }
        self.frames += 1;
        self.new_blocks += new_here as u64;
        Ok(new_here)
    }
}

#[derive(Debug, Clone)]
pub struct CrawlConfig {
    pub max_states: usize,
    pub settle: u32,
    /// If > 0, after each action step (no input) until frame_index % phase == 0
    /// before taking the state fingerprint. The reference game's animation loops
    /// every 48 frames so equal semantic states fingerprint identically.
    pub canonical_phase: u64,
    pub actions: Vec<Action>,
}

#[derive(Debug, Clone)]
pub struct StateNode {
    pub state_id: String,
    pub depth: u32,
    pub frame_index: u64,
    pub digest: String,
    pub parent: Option<usize>,
    pub action: Option<String>,
}

#[derive(Debug, Clone)]
pub struct CrawlOutcome {
    pub nodes: Vec<StateNode>,
    pub actions_tried: usize,
    pub frames_harvested: u64,
    pub blocks_seen: u64,
    pub new_blocks: u64,
    pub elapsed_ms: u128,
}

fn step_and_harvest(session: &mut Session, harvester: &mut Harvester, n: u32) -> Result<()> {
    for _ in 0..n {
        let info = session.step(1)?;
        let frame = session.read_raw()?;
        harvester.harvest(&frame, info.frame_index)?;
    }
    Ok(())
}

fn canonicalize(session: &mut Session, harvester: &mut Harvester, phase: u64) -> Result<()> {
    if phase == 0 {
        return Ok(());
    }
    let rem = session.frame_index % phase;
    if rem != 0 {
        step_and_harvest(session, harvester, (phase - rem) as u32)?;
    }
    Ok(())
}

fn apply_action(
    session: &mut Session,
    harvester: &mut Harvester,
    action: &Action,
    cfg: &CrawlConfig,
) -> Result<()> {
    for step in &action.steps {
        match step {
            ActionStep::Tap(k) => session.send(InputEvent::tap(k))?,
            ActionStep::Down(k) => session.send(InputEvent::key_down(k))?,
            ActionStep::Up(k) => session.send(InputEvent::key_up(k))?,
            ActionStep::Wait(n) => step_and_harvest(session, harvester, *n)?,
        }
    }
    step_and_harvest(session, harvester, cfg.settle)?;
    canonicalize(session, harvester, cfg.canonical_phase)?;
    Ok(())
}

/// Breadth-first explore states with save_state/load_state tree search.
/// Every frame visited is harvested into the asset store's `raw/` area.
pub fn explore(
    session: &mut Session,
    store: &mut AssetStore,
    cfg: &CrawlConfig,
    mut on_event: impl FnMut(&str),
) -> Result<CrawlOutcome> {
    if cfg.max_states == 0 {
        bail!("max_states must be > 0");
    }
    let t0 = Instant::now();
    let mut harvester = Harvester::new(store);

    canonicalize(session, &mut harvester, cfg.canonical_phase)?;
    let first = session.read_raw()?;
    let first_digest = frame_digest(&first);
    harvester.harvest(&first, session.frame_index)?;
    session.save_state("hrc-s0")?;
    let mut nodes = vec![StateNode {
        state_id: "hrc-s0".to_string(),
        depth: 0,
        frame_index: session.frame_index,
        digest: first_digest.clone(),
        parent: None,
        action: None,
    }];
    let mut seen: HashSet<String> = HashSet::new();
    seen.insert(first_digest);
    let mut queue: VecDeque<usize> = VecDeque::new();
    queue.push_back(0);
    let mut actions_tried = 0usize;

    'explore: while let Some(idx) = queue.pop_front() {
        if nodes.len() >= cfg.max_states {
            break;
        }
        for act in &cfg.actions {
            if nodes.len() >= cfg.max_states {
                break 'explore;
            }
            let parent_state = nodes[idx].state_id.clone();
            session.load_state(&parent_state)?;
            apply_action(session, &mut harvester, act, cfg)?;
            actions_tried += 1;
            let frame = session.read_raw()?;
            let digest = frame_digest(&frame);
            if seen.contains(&digest) {
                continue;
            }
            let nid = nodes.len();
            let state_id = format!("hrc-s{nid}");
            session.save_state(&state_id)?;
            let depth = nodes[idx].depth + 1;
            nodes.push(StateNode {
                state_id: state_id.clone(),
                depth,
                frame_index: session.frame_index,
                digest: digest.clone(),
                parent: Some(idx),
                action: Some(act.name.clone()),
            });
            seen.insert(digest);
            on_event(&format!(
                "state #{nid}  depth {depth}  frame {}  via {:<18} from #{idx}  ({} new blocks)",
                session.frame_index, act.name, harvester.new_blocks
            ));
            queue.push_back(nid);
        }
    }

    harvester.store.flush()?;
    let outcome = CrawlOutcome {
        nodes,
        actions_tried,
        frames_harvested: harvester.frames,
        blocks_seen: harvester.blocks,
        new_blocks: harvester.new_blocks,
        elapsed_ms: t0.elapsed().as_millis(),
    };
    Ok(outcome)
}

/// What one worker compile pass did.
#[derive(Debug, Default)]
pub struct CompileStats {
    pub attempted: usize,
    pub written: usize,
    pub unchanged: usize,
    pub locked: usize,
    pub failed: usize,
    pub backend_counts: BTreeMap<String, usize>,
    pub errors: Vec<String>,
}

/// Send every pending (no HD yet) asset to the worker once. Never overwrites a
/// `manual_verified` asset: `AssetStore::set_hd` refuses those.
pub fn compile_pending(
    store: &mut AssetStore,
    worker_base: &str,
    backend: Option<&str>,
    style: Option<&str>,
    prompt: Option<&str>,
    include_drafts: bool,
    mut on_progress: impl FnMut(usize, usize, &str),
) -> Result<CompileStats> {
    let pending: Vec<String> = store
        .meta
        .assets
        .iter()
        .filter(|(_, a)| {
            if include_drafts {
                // "model upgrade" pass: every auto_draft is recompiled; a
                // manual_verified asset is never even sent to the worker.
                a.status == AssetStatus::AutoDraft
            } else {
                a.hd_digest.is_none()
            }
        })
        .map(|(k, _)| k.clone())
        .collect();
    let total = pending.len();
    let mut stats = CompileStats::default();
    for (i, hash) in pending.iter().enumerate() {
        stats.attempted += 1;
        let raw = match fs::read(store.raw_path(hash)) {
            Ok(b) => b,
            Err(e) => {
                stats.failed += 1;
                stats.errors.push(format!("{hash}: reading raw PNG: {e}"));
                continue;
            }
        };
        let request = CompileRequest {
            asset_id: hash,
            game_id: &store.meta.game_id,
            tile_size: store.meta.tile_size,
            scale: store.meta.scale,
            raw_png: &raw,
            backend,
            style,
            prompt,
        };
        match worker::compile_asset(worker_base, &request) {
            Ok(ok) => {
                let info = WorkerInfo {
                    backend: ok.backend.clone(),
                    version: ok.version.clone(),
                    elapsed_ms: ok.elapsed_ms,
                    alpha_coverage: ok.alpha_coverage,
                    notes: ok.notes.clone(),
                };
                match store.set_hd(hash, &ok.hd_png, info)? {
                    HdOutcome::Written => {
                        stats.written += 1;
                        *stats.backend_counts.entry(ok.backend.clone()).or_insert(0) += 1;
                    }
                    HdOutcome::Unchanged => stats.unchanged += 1,
                    HdOutcome::Locked => stats.locked += 1,
                }
                // Persist progress: a later run resumes from here.
                store.flush()?;
            }
            Err(e) => {
                stats.failed += 1;
                stats.errors.push(format!("{hash}: {e:#}"));
            }
        }
        on_progress(i + 1, total, hash);
    }
    store.flush()?;
    Ok(stats)
}
