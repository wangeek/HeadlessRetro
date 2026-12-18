//! # hrc-core
//!
//! Shared foundations of HeadlessRetro's compile-time / runtime split:
//!
//! * [`frame`] — canonical straight-alpha RGBA8 [`Frame`];
//! * [`hash`] — exact per-block fingerprints ([`BlockHash`]) and frame digests;
//! * [`io`] — PNG encode/decode;
//! * [`palette`] — optional indexed -> RGBA helpers for DOS adapters;
//! * [`assets`] — the on-disk asset library (`raw/`, `hd/`, `meta.json`) with
//!   `auto_draft` / `manual_verified` lock semantics and external-edit detection;
//! * [`overlay`] — the zero-AI runtime compositor and its hot-reloading runtime.

pub mod assets;
pub mod frame;
pub mod hash;
pub mod io;
pub mod overlay;
pub mod palette;
pub mod util;

pub use assets::{
    AssetChange, AssetMeta, AssetStatus, AssetStore, HdOutcome, LibraryMeta, LibraryStats,
    Verification, WorkerInfo,
};
pub use frame::Frame;
pub use hash::{block_hash, frame_digest, tile_grid, BlockHash, BlockTile, HASH_SCHEME};
pub use overlay::{
    composite_frame, OverlayRuntime, OverlayTable, RefreshEvent, RefreshKind, RenderStats,
};
