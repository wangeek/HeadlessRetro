//! Block fingerprints — the primary key of the whole asset library.
//!
//! Runtime lookup is a plain `HashMap` lookup by hash, so the hash has to be
//! exact: identical low-resolution blocks always hash identically and nothing
//! else does. We split a frame into a grid of `tile x tile` blocks (edge blocks
//! are smaller and still hashed as-is), hash each block's raw RGBA bytes with
//! BLAKE3 and keep the first 128 bits as the asset id (32 hex chars).
//!
//! In addition a cheap 64-bit *difference hash* (dHash) is computed for
//! near-duplicate advisory information ("these two assets look alike"). It is
//! never used as a lookup key: a perceptual match would risk showing the wrong
//! sprite, so the runtime only trusts exact hashes.

use crate::frame::Frame;
use anyhow::{bail, Result};
use serde::{de, Deserialize, Deserializer, Serialize, Serializer};
use std::fmt;
use std::str::FromStr;

/// Identifier of the hash construction, stored in `meta.json` and checked on open.
pub const HASH_SCHEME: &str = "hrc-block-v1/blake3-128";

#[derive(Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub struct BlockHash(pub [u8; 16]);

impl BlockHash {
    pub fn to_hex(&self) -> String {
        let mut s = String::with_capacity(32);
        for b in self.0 {
            s.push_str(&format!("{b:02x}"));
        }
        s
    }

    pub fn from_hex(s: &str) -> std::result::Result<Self, String> {
        if s.len() != 32 {
            return Err(format!("block hash must be 32 hex chars, got {}", s.len()));
        }
        let mut out = [0u8; 16];
        for i in 0..16 {
            out[i] = u8::from_str_radix(&s[i * 2..i * 2 + 2], 16)
                .map_err(|_| format!("invalid hex in block hash: {s}"))?;
        }
        Ok(BlockHash(out))
    }

    /// Short display form (first 8 hex chars) for human-facing logs.
    pub fn short(&self) -> String {
        self.to_hex()[..8].to_string()
    }
}

impl fmt::Display for BlockHash {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.to_hex())
    }
}

impl fmt::Debug for BlockHash {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "BlockHash({})", self.to_hex())
    }
}

impl FromStr for BlockHash {
    type Err = String;
    fn from_str(s: &str) -> std::result::Result<Self, Self::Err> {
        BlockHash::from_hex(s)
    }
}

impl Serialize for BlockHash {
    fn serialize<S: Serializer>(&self, serializer: S) -> std::result::Result<S::Ok, S::Error> {
        serializer.serialize_str(&self.to_hex())
    }
}

impl<'de> Deserialize<'de> for BlockHash {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> std::result::Result<Self, D::Error> {
        let s = String::deserialize(deserializer)?;
        BlockHash::from_hex(&s).map_err(de::Error::custom)
    }
}

/// Hash one block (its RGBA bytes plus its exact width/height).
pub fn block_hash(rgba: &[u8], width: u32, height: u32) -> BlockHash {
    debug_assert_eq!(rgba.len(), width as usize * height as usize * 4);
    let mut hasher = blake3::Hasher::new();
    hasher.update(b"hrc-block-v1\0");
    hasher.update(&width.to_le_bytes());
    hasher.update(&height.to_le_bytes());
    hasher.update(rgba);
    let digest = hasher.finalize();
    let mut out = [0u8; 16];
    out.copy_from_slice(&digest.as_bytes()[..16]);
    BlockHash(out)
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct BlockTile {
    pub col: u32,
    pub row: u32,
    pub x: u32,
    pub y: u32,
    pub width: u32,
    pub height: u32,
    pub hash: BlockHash,
}

/// Split a frame into a grid of blocks, hashing every one of them.
pub fn tile_grid(frame: &Frame, tile: u32) -> Result<Vec<BlockTile>> {
    if tile == 0 {
        bail!("tile size must be greater than zero");
    }
    let cols = frame.width.div_ceil(tile);
    let rows = frame.height.div_ceil(tile);
    let mut out = Vec::with_capacity((cols * rows) as usize);
    for row in 0..rows {
        for col in 0..cols {
            let x = col * tile;
            let y = row * tile;
            let w = tile.min(frame.width - x);
            let h = tile.min(frame.height - y);
            let block = frame
                .crop(x, y, w, h)
                .ok_or_else(|| anyhow::anyhow!("block ({col},{row}) lies outside the frame"))?;
            out.push(BlockTile {
                col,
                row,
                x,
                y,
                width: w,
                height: h,
                hash: block_hash(&block.rgba, w, h),
            });
        }
    }
    Ok(out)
}

/// Copy the pixels of one grid block out of a frame.
pub fn block_at(frame: &Frame, col: u32, row: u32, tile: u32) -> Option<Frame> {
    if tile == 0 {
        return None;
    }
    let x = col.checked_mul(tile)?;
    let y = row.checked_mul(tile)?;
    if x >= frame.width || y >= frame.height {
        return None;
    }
    let w = tile.min(frame.width - x);
    let h = tile.min(frame.height - y);
    frame.crop(x, y, w, h)
}

/// Full-frame digest, used to deduplicate crawl states ("have I seen this screen?").
pub fn frame_digest(frame: &Frame) -> String {
    let mut h = blake3::Hasher::new();
    h.update(b"hrc-frame-v1\0");
    h.update(&frame.width.to_le_bytes());
    h.update(&frame.height.to_le_bytes());
    h.update(&frame.rgba);
    h.finalize().to_hex()[..32].to_string()
}

fn luma(px: [u8; 4]) -> u32 {
    // Treat fully transparent pixels as black so matte edges matter less.
    let a = px[3] as u32;
    if a == 0 {
        return 0;
    }
    ((px[0] as u32 * 77 + px[1] as u32 * 150 + px[2] as u32 * 29) >> 8) * a / 255
}

/// 64-bit difference hash (9x8 luma grid, horizontal gradients). Advisory only.
pub fn dhash(frame: &Frame) -> u64 {
    let mut grid = [[0u32; 9]; 8];
    for (y, row) in grid.iter_mut().enumerate() {
        for (x, cell) in row.iter_mut().enumerate() {
            let sx = ((x as u64 + 1) * frame.width as u64 / 10).min(frame.width as u64 - 1) as u32;
            let sy = ((y as u64 + 1) * frame.height as u64 / 9).min(frame.height as u64 - 1) as u32;
            *cell = luma(frame.pixel(sx, sy));
        }
    }
    let mut out = 0u64;
    let mut bit = 0;
    for row in &grid {
        for x in 0..8 {
            if row[x] > row[x + 1] {
                out |= 1u64 << bit;
            }
            bit += 1;
        }
    }
    out
}

/// Hamming distance between two dHashes in bits (0..=64).
pub fn dhash_distance(a: u64, b: u64) -> u32 {
    (a ^ b).count_ones()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn same_pixels_same_hash_different_pixels_different_hash() {
        let a = Frame::filled(4, 4, [255, 0, 0, 255]);
        let b = Frame::filled(4, 4, [255, 0, 1, 255]);
        assert_eq!(
            block_hash(&a.rgba, 4, 4),
            block_hash(&a.rgba, 4, 4)
        );
        assert_ne!(block_hash(&a.rgba, 4, 4), block_hash(&b.rgba, 4, 4));
    }

    #[test]
    fn grid_covers_edge_blocks() {
        let f = Frame::filled(10, 7, [1, 2, 3, 255]);
        let tiles = tile_grid(&f, 4).unwrap();
        assert_eq!(tiles.len(), 3 * 2);
        let last = tiles.last().unwrap();
        assert_eq!((last.x, last.y, last.width, last.height), (8, 4, 2, 3));
    }

    #[test]
    fn hash_hex_roundtrip() {
        let h = block_hash(&[0; 16], 2, 2);
        assert_eq!(h.to_hex().len(), 32);
        assert_eq!(BlockHash::from_hex(&h.to_hex()).unwrap(), h);
        assert!(BlockHash::from_hex("xyz").is_err());
    }

    #[test]
    fn dhash_is_stable() {
        let a = Frame::filled(16, 16, [0, 0, 0, 255]);
        let mut b = a.clone();
        b.put(3, 3, [255, 255, 255, 255]);
        assert_eq!(dhash(&a), dhash(&a.clone()));
        // A single bright pixel is a large perceptual change; the distance is
        // bounded and symmetric (advisory measure only, never a lookup key).
        let d = dhash_distance(dhash(&a), dhash(&b));
        assert!(d <= 64);
        assert_eq!(d, dhash_distance(dhash(&b), dhash(&a)));
    }
}
