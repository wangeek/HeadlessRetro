//! # hrc-protocol
//!
//! The one contract that keeps the Rust compiler, the Python worker side and
//! every emulator adapter decoupled: **five atomic primitives** (plus capability
//! discovery and ping) carried as newline-delimited JSON.
//!
//! * [`messages`] — wire structs and the [`HeadlessContainer`] trait
//! * [`client`] — [`RemoteContainer`], the trait implemented over TCP
//! * [`server`] — `serve_tcp` / `serve_io` for any `HeadlessContainer`
//!
//! See `docs/PROTOCOL.md` for the human-readable specification and examples.

pub mod client;
pub mod messages;
pub mod server;

pub use client::RemoteContainer;
pub use messages::*;
pub use server::{dispatch, serve_io, serve_stream, serve_tcp};
