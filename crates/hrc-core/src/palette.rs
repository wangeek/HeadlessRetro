//! Optional 256-colour palette helpers for indexed-mode emulator adapters.
//!
//! `read_frame` may return an optional palette (768 bytes, RGB triples) next to
//! the RGBA frame for archival/debugging. The compiler itself always works on
//! RGBA; these helpers let a DOS adapter turn a VGA indexed buffer into a frame.

use crate::frame::Frame;
use anyhow::{bail, Result};

pub const PALETTE_BYTES: usize = 256 * 3;

/// Convert an 8-bit indexed buffer plus RGB palette to a canonical opaque frame.
pub fn indexed_to_frame(indices: &[u8], width: u32, height: u32, palette: &[u8]) -> Result<Frame> {
    if indices.len() != width as usize * height as usize {
        bail!(
            "indexed buffer length {} does not match {}x{}",
            indices.len(),
            width,
            height
        );
    }
    if palette.len() != PALETTE_BYTES {
        bail!("palette must be exactly {PALETTE_BYTES} bytes, got {}", palette.len());
    }
    let mut rgba = Vec::with_capacity(indices.len() * 4);
    for &i in indices {
        let p = i as usize * 3;
        rgba.extend_from_slice(&[palette[p], palette[p + 1], palette[p + 2], 255]);
    }
    Frame::new(width, height, rgba)
}

/// Convert a 6-bit DAC component (VGA: 0..=63) to 8-bit.
pub fn dac6_to_8(v: u8) -> u8 {
    ((v.min(63) as u16 * 255 + 31) / 63) as u8
}

/// Expand a 768-byte VGA DAC palette (6-bit values) into an 8-bit RGB palette.
pub fn dac6_palette_to_8(dac6: &[u8]) -> Result<Vec<u8>> {
    if dac6.len() != PALETTE_BYTES {
        bail!("DAC palette must be exactly {PALETTE_BYTES} bytes");
    }
    Ok(dac6.iter().map(|&v| dac6_to_8(v)).collect())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn indexed_conversion_uses_palette() {
        let mut palette = vec![0u8; PALETTE_BYTES];
        palette[3..6].copy_from_slice(&[10, 20, 30]);
        let f = indexed_to_frame(&[0, 1, 1, 0], 2, 2, &palette).unwrap();
        assert_eq!(f.pixel(1, 0), [10, 20, 30, 255]);
        assert_eq!(f.pixel(0, 1), [10, 20, 30, 255]);
        assert_eq!(f.pixel(1, 1), [0, 0, 0, 255]);
        assert!(indexed_to_frame(&[0, 1, 1], 2, 2, &palette).is_err());
    }

    #[test]
    fn dac_conversion_is_monotonic() {
        assert_eq!(dac6_to_8(0), 0);
        assert_eq!(dac6_to_8(63), 255);
    }
}
