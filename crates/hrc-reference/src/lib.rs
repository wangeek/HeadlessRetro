//! # hrc-reference
//!
//! A deterministic, self-contained "reference container" (the 160x120 pixel-art
//! test game **Moss Knight**) that implements all five protocol primitives.
//! It exists so the whole pipeline — crawl, block hashing, worker compile,
//! overlay lookup, hot reload, conformance — can be exercised without any ROM or
//! emulator binary, and so new adapters have a known-good exemplar to match.

pub mod art;
pub mod demo;
pub mod font;

pub use demo::DemoGame;
