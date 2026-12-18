//! Runtime overlay compositor: low-resolution frame -> nearest-neighbour base,
//! then every block hash that has an HD sprite is alpha-composited on top.
//!
//! No AI, no resampling of the base art, no randomness: the output only depends
//! on the current frame and the current contents of the HD table.

use crate::assets::{AssetChange, AssetStore};
use crate::frame::Frame;
use crate::hash::tile_grid;
use anyhow::Result;
use std::collections::HashMap;

/// hash hex -> decoded HD RGBA frame. Kept in memory by the runtime.
#[derive(Clone, Debug, Default)]
pub struct OverlayTable {
    pub entries: HashMap<String, Frame>,
}

impl OverlayTable {
    pub fn insert(&mut self, hash: impl Into<String>, frame: Frame) {
        self.entries.insert(hash.into(), frame);
    }
    pub fn remove(&mut self, hash: &str) -> Option<Frame> {
        self.entries.remove(hash)
    }
    pub fn len(&self) -> usize {
        self.entries.len()
    }
    pub fn is_empty(&self) -> bool {
        self.entries.is_empty()
    }
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct RenderStats {
    pub tiles_total: u64,
    pub hits: u64,
    pub misses: u64,
    pub pixels_blended: u64,
}

impl RenderStats {
    pub fn hit_rate(&self) -> f32 {
        if self.tiles_total == 0 {
            0.0
        } else {
            self.hits as f32 / self.tiles_total as f32
        }
    }
}

/// Scale `base` by `scale` (nearest neighbour) and composite every HD tile whose
/// block hash is present in `table` at its scaled grid position.
pub fn composite_frame(
    base: &Frame,
    table: &OverlayTable,
    tile: u32,
    scale: u32,
) -> Result<(Frame, RenderStats)> {
    let grid = tile_grid(base, tile)?;
    let mut out = base.scale_nearest(scale);
    let mut stats = RenderStats {
        tiles_total: grid.len() as u64,
        ..Default::default()
    };
    let mut resampled: HashMap<String, Frame> = HashMap::new();
    for t in &grid {
        let key = t.hash.to_hex();
        let Some(hd) = table.entries.get(&key) else {
            stats.misses += 1;
            continue;
        };
        stats.hits += 1;
        let target_w = t.width * scale;
        let target_h = t.height * scale;
        let sprite: &Frame = if hd.width == target_w && hd.height == target_h {
            hd
        } else {
            // Defensive: a worker returned the wrong scale. Fit it to the cell so the
            // runtime can never panic or paint across tile boundaries.
            resampled
                .entry(key.clone())
                .or_insert_with(|| hd.resize_nearest(target_w, target_h))
        };
        let dx = (t.x * scale) as i32;
        let dy = (t.y * scale) as i32;
        for sy in 0..target_h {
            for sx in 0..target_w {
                let px = sprite.pixel(sx, sy);
                if px[3] == 0 {
                    continue;
                }
                out.blend(dx + sx as i32, dy + sy as i32, px);
                stats.pixels_blended += 1;
            }
        }
    }
    Ok((out, stats))
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum RefreshKind {
    Reloaded { auto_locked: bool },
    Removed,
    Error(String),
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct RefreshEvent {
    pub hash: String,
    pub kind: RefreshKind,
}

/// A hot-reloading runtime overlay: owns an [`AssetStore`] plus the decoded HD
/// frames. Call [`OverlayRuntime::refresh`] periodically (or before every frame);
/// it stats files cheaply and only decodes what changed.
pub struct OverlayRuntime {
    pub store: AssetStore,
    pub table: OverlayTable,
    pub refresh_count: u64,
}

impl OverlayRuntime {
    /// Open the library and load every available HD sprite. Also reconciles
    /// edits made while nobody was watching (auto-locking them).
    pub fn new(store: AssetStore) -> Result<Self> {
        let mut rt = Self {
            store,
            table: OverlayTable::default(),
            refresh_count: 0,
        };
        let evs = rt.refresh()?;
        for e in evs {
            if let RefreshKind::Error(msg) = e.kind {
                anyhow::bail!("loading hd/{} failed: {msg}", e.hash);
            }
        }
        Ok(rt)
    }

    /// Detect external edits / worker updates and reload affected sprites.
    pub fn refresh(&mut self) -> Result<Vec<RefreshEvent>> {
        self.refresh_count += 1;
        let changes = self.store.scan_external_changes()?;
        let mut events = Vec::new();
        for c in changes {
            match c {
                AssetChange::Reloaded { hash, auto_locked } => match self.store.load_hd(&hash) {
                    Ok(frame) => {
                        self.table.insert(hash.clone(), frame);
                        events.push(RefreshEvent {
                            hash,
                            kind: RefreshKind::Reloaded { auto_locked },
                        });
                    }
                    Err(e) => events.push(RefreshEvent {
                        hash,
                        kind: RefreshKind::Error(format!("{e:#}")),
                    }),
                },
                AssetChange::Removed { hash } => {
                    self.table.remove(&hash);
                    events.push(RefreshEvent {
                        hash,
                        kind: RefreshKind::Removed,
                    });
                }
                AssetChange::ReloadError { hash, message } => events.push(RefreshEvent {
                    hash,
                    kind: RefreshKind::Error(message),
                }),
            }
        }
        Ok(events)
    }

    pub fn render(&self, base: &Frame) -> Result<(Frame, RenderStats)> {
        composite_frame(base, &self.table, self.store.meta.tile_size, self.store.meta.scale)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::assets::WorkerInfo;
    use crate::hash::block_hash;
    use crate::io::encode_png;

    #[test]
    fn overlay_blends_transparent_hd_over_base() {
        let base = Frame::filled(8, 8, [10, 10, 10, 255]);
        let tile = block_hash(&base.rgba, 8, 8).to_hex();
        let mut hd = Frame::filled(16, 16, [0, 0, 0, 0]);
        hd.put(4, 4, [250, 0, 0, 255]);
        hd.put(5, 4, [250, 0, 0, 255]);
        hd.put(6, 4, [250, 0, 0, 255]);
        let mut table = OverlayTable::default();
        table.insert(tile, hd);
        let (out, stats) = composite_frame(&base, &table, 8, 2).unwrap();
        assert_eq!((out.width, out.height), (16, 16));
        assert_eq!(stats.hits, 1);
        assert_eq!(stats.tiles_total, 1);
        assert_eq!(out.pixel(4, 4), [250, 0, 0, 255]);
        assert_eq!(out.pixel(8, 8), [10, 10, 10, 255]);
        assert_eq!(out.pixel(0, 0), [10, 10, 10, 255]); // transparent area shows base
        assert_eq!(out.pixel(15, 15), [10, 10, 10, 255]);
    }

    #[test]
    fn overlay_runtime_hot_reloads_and_autolocks() {
        let root = std::env::temp_dir().join(format!("hrc-overlay-test-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&root);
        let mut store = AssetStore::create(&root, "demo", 8, 2).unwrap();
        let raw = Frame::filled(8, 8, [10, 20, 30, 255]);
        let h = block_hash(&raw.rgba, 8, 8);
        let key = h.to_hex();
        let raw_png = encode_png(&raw).unwrap();
        store.insert_raw(&h, &raw_png, 8, 8, 0, 0, 0).unwrap();
        store.flush().unwrap();

        let mut rt = OverlayRuntime::new(AssetStore::open(&root).unwrap()).unwrap();
        assert!(rt.table.is_empty());
        let mut hd1 = Frame::filled(16, 16, [0, 0, 0, 0]);
        hd1.put(1, 1, [255, 0, 0, 255]);
        let png1 = encode_png(&hd1).unwrap();
        assert_eq!(
            store
                .set_hd(&key, &png1, WorkerInfo { backend: "test".into(), version: None, elapsed_ms: None, alpha_coverage: None, notes: vec![] })
                .unwrap(),
            crate::assets::HdOutcome::Written
        );
        store.flush().unwrap();

        // Runtime sees the new HD file (meta.json changed + hd changed).
        let evs = rt.refresh().unwrap();
        assert!(evs.iter().any(|e| e.hash == key && matches!(e.kind, RefreshKind::Reloaded { auto_locked: false })));
        let (out, _) = rt.render(&raw).unwrap();
        assert_eq!(out.pixel(1, 1), [255, 0, 0, 255]);
        assert_eq!(out.pixel(2, 2), [10, 20, 30, 255]);

        // Human edit: different colour, written straight to hd/.
        let mut hd2 = Frame::filled(16, 16, [0, 0, 0, 0]);
        hd2.put(2, 2, [0, 255, 0, 255]);
        std::fs::write(rt.store.hd_path(&key), encode_png(&hd2).unwrap()).unwrap();
        let evs = rt.refresh().unwrap();
        assert!(evs.iter().any(|e| e.kind == RefreshKind::Reloaded { auto_locked: true }));
        let (out, _) = rt.render(&raw).unwrap();
        assert_eq!(out.pixel(2, 2), [0, 255, 0, 255]);
        assert_eq!(out.pixel(4, 4), [10, 20, 30, 255]);
        assert_eq!(rt.store.get(&key).unwrap().status, crate::assets::AssetStatus::ManualVerified);

        std::fs::remove_dir_all(&root).ok();
    }
}
