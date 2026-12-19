//! HRC read-only instrumentation: count VGA dirty-mark operations per log interval.
//! Enabled only when main's `HRC_IMAGE_LOG` env var is set; atomics have negligible cost otherwise.
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Mutex, OnceLock};

static DIRTY_ROWS_CALLS: AtomicU64 = AtomicU64::new(0);
static DIRTY_FULL_CALLS: AtomicU64 = AtomicU64::new(0);
static DIRTY_ROW_SPAN_TOTAL: AtomicU64 = AtomicU64::new(0);
static VIDEO_WRITE_CALLS: AtomicU64 = AtomicU64::new(0);
static VIDEO_WRITE_BYTES: AtomicU64 = AtomicU64::new(0);
static PALETTE_WRITES: AtomicU64 = AtomicU64::new(0);
static MODE13_WRITES: AtomicU64 = AtomicU64::new(0);
static VIDEO_COPY_CALLS: AtomicU64 = AtomicU64::new(0);
static VIDEO_COPY_BYTES: AtomicU64 = AtomicU64::new(0);

fn video_copies() -> &'static Mutex<Vec<[u64; 4]>> {
    static COPIES: OnceLock<Mutex<Vec<[u64; 4]>>> = OnceLock::new();
    COPIES.get_or_init(|| Mutex::new(Vec::new()))
}

/// One operation in the ordered stream of writes that reach the linear
/// 320x200 mode-13h framebuffer. The ordering is the order of the calls that
/// perform the writes; the stream is cleared once per HRC_IMAGE_LOG interval.
#[derive(Clone, Copy, Debug)]
pub enum VramOp {
    /// A single byte CPU store: the raw (offset, value) pair.
    Store8 { offset: u32, value: u8 },
    /// A `rep movs` / string copy from RAM, including content identity.
    Copy { src: u64, dst: u32, len: u32, hash: u64 },
    /// A repeated element fill (also used for 16/32-bit plain VGA stores).
    Fill { offset: u32, len: u32, unit: u8, value: u32 },
}

fn vram_ops() -> &'static Mutex<Vec<VramOp>> {
    static OPS: OnceLock<Mutex<Vec<VramOp>>> = OnceLock::new();
    OPS.get_or_init(|| Mutex::new(Vec::new()))
}

pub fn take_vram_ops() -> Vec<VramOp> {
    vram_ops()
        .lock()
        .ok()
        .map(|mut g| std::mem::take(&mut *g))
        .unwrap_or_default()
}

fn push_vram_op(op: VramOp) {
    if let Ok(mut g) = vram_ops().lock() {
        g.push(op);
    }
}

fn mode13_bbox() -> &'static Mutex<Option<[u32; 4]>> {
    static BBOX: OnceLock<Mutex<Option<[u32; 4]>>> = OnceLock::new();
    BBOX.get_or_init(|| Mutex::new(None))
}

#[derive(Default, Debug, Clone)]
pub struct ImageProbeCounts {
    pub dirty_rows_calls: u64,
    pub dirty_full_calls: u64,
    pub dirty_row_span_total: u64,
    pub video_write_calls: u64,
    pub video_write_bytes: u64,
    pub palette_writes: u64,
    pub mode13_write_calls: u64,
    pub mode13_bbox: Option<[u32; 4]>,
    pub video_copy_calls: u64,
    pub video_copy_bytes: u64,
    pub video_copies: Vec<[u64; 4]>,
}

#[inline]
pub fn record_dirty_rows(y_start: u32, y_end: u32) {
    DIRTY_ROWS_CALLS.fetch_add(1, Ordering::Relaxed);
    DIRTY_ROW_SPAN_TOTAL.fetch_add((y_end.saturating_sub(y_start)) as u64, Ordering::Relaxed);
}

#[inline]
pub fn record_dirty_full() {
    DIRTY_FULL_CALLS.fetch_add(1, Ordering::Relaxed);
}

#[inline]
pub fn record_video_write(bytes: u64) {
    VIDEO_WRITE_CALLS.fetch_add(1, Ordering::Relaxed);
    VIDEO_WRITE_BYTES.fetch_add(bytes, Ordering::Relaxed);
}

#[inline]
pub fn record_palette_write() {
    PALETTE_WRITES.fetch_add(1, Ordering::Relaxed);
}

/// One CPU byte store into the standard linear mode-13h 320x200 framebuffer.
/// `offset` is the byte offset in the VGA window; one byte is one pixel.
/// The raw (offset, value) pair is kept in the ordered VRAM stream.
#[inline]
pub fn record_mode13_write(offset: usize, value: u8) {
    record_mode13_span(offset, 1);
    push_vram_op(VramOp::Store8 {
        offset: offset as u32,
        value,
    });
}

/// A repeated fill into the linear mode-13h window. `unit` is the element
/// size (1, 2 or 4) and `value` its little-endian bit pattern.
#[inline]
pub fn record_mode13_fill(offset: usize, len: usize, unit: usize, value: u32) {
    if len == 0 {
        return;
    }
    push_vram_op(VramOp::Fill {
        offset: offset as u32,
        len: len as u32,
        unit: unit as u8,
        value,
    });
}

/// A contiguous CPU write into the linear mode-13h 320x200 window.
#[inline]
pub fn record_mode13_span(offset: usize, len: usize) {
    if len == 0 {
        return;
    }
    MODE13_WRITES.fetch_add(len as u64, Ordering::Relaxed);
    let x0 = (offset % 320) as u32;
    let y0 = (offset / 320) as u32;
    let end = offset + len - 1;
    let x1 = (end % 320) as u32;
    let y1 = (end / 320) as u32;
    if let Ok(mut guard) = mode13_bbox().lock() {
        match *guard {
            None => *guard = Some([x0, y0, x1, y1]),
            Some([a, b, c, d]) => *guard = Some([a.min(x0), b.min(y0), c.max(x1), d.max(y1)]),
        }
    }
}

/// A CPU `rep movs` / string-copy into the VGA window: source RAM, destination
/// window offset, length. Captured to expose the game's own source buffers.
#[inline]
pub fn record_video_copy(src: usize, dst_window_offset: usize, len: usize, data: &[u8]) {
    VIDEO_COPY_CALLS.fetch_add(1, Ordering::Relaxed);
    VIDEO_COPY_BYTES.fetch_add(len as u64, Ordering::Relaxed);
    // FNV-1a 64 over the source bytes: cheap content hash for "is this really
    // the same source image?" checks across frames.
    let mut hash = 0xcbf29ce484222325u64;
    for &b in data.iter().take(len) {
        hash ^= b as u64;
        hash = hash.wrapping_mul(0x100000001b3);
    }
    // Optional raw dump of each distinct source content (hash + len in the name).
    if let Some(dir) = std::env::var_os("HRC_CONTENT_DUMP") {
        let p = std::path::PathBuf::from(dir).join(format!("{hash:016x}_{len}.bin"));
        if !p.exists() {
            let _ = std::fs::write(p, &data[..len.min(data.len())]);
        }
    }
    if let Ok(mut g) = video_copies().lock() {
        // No per-interval cap: earlier versions kept only the first 256 copies
        // and silently dropped the rest of large redraws.
        g.push([src as u64, dst_window_offset as u64, len as u64, hash]);
    }
    push_vram_op(VramOp::Copy {
        src: src as u64,
        dst: dst_window_offset as u32,
        len: len as u32,
        hash,
    });
}

pub fn take_counts() -> ImageProbeCounts {
    ImageProbeCounts {
        dirty_rows_calls: DIRTY_ROWS_CALLS.swap(0, Ordering::Relaxed),
        dirty_full_calls: DIRTY_FULL_CALLS.swap(0, Ordering::Relaxed),
        dirty_row_span_total: DIRTY_ROW_SPAN_TOTAL.swap(0, Ordering::Relaxed),
        video_write_calls: VIDEO_WRITE_CALLS.swap(0, Ordering::Relaxed),
        video_write_bytes: VIDEO_WRITE_BYTES.swap(0, Ordering::Relaxed),
        palette_writes: PALETTE_WRITES.swap(0, Ordering::Relaxed),
        mode13_write_calls: MODE13_WRITES.swap(0, Ordering::Relaxed),
        mode13_bbox: mode13_bbox().lock().ok().and_then(|mut g| g.take()),
        video_copy_calls: VIDEO_COPY_CALLS.swap(0, Ordering::Relaxed),
        video_copy_bytes: VIDEO_COPY_BYTES.swap(0, Ordering::Relaxed),
        video_copies: video_copies().lock().ok().map(|mut g| std::mem::take(&mut *g)).unwrap_or_default(),
    }
}
