//! Canonical in-memory frame representation used by every layer.
//!
//! Frames are always **straight-alpha RGBA8, row-major, top-down**. Adapters for
//! emulators are responsible for converting whatever the emulator produces
//! (indexed 8-bit + palette, RGB565, BGRX32, flipped scanlines, ...) into this
//! representation. Everything above the container protocol only ever sees RGBA.

use anyhow::{bail, Result};

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Frame {
    pub width: u32,
    pub height: u32,
    /// `width * height * 4` bytes, RGBA, straight alpha.
    pub rgba: Vec<u8>,
}

impl Frame {
    pub fn new(width: u32, height: u32, rgba: Vec<u8>) -> Result<Self> {
        let expected = (width as usize)
            .checked_mul(height as usize)
            .and_then(|n| n.checked_mul(4))
            .ok_or_else(|| anyhow::anyhow!("frame dimensions overflow: {width}x{height}"))?;
        if width == 0 || height == 0 {
            bail!("frame dimensions must be non-zero, got {width}x{height}");
        }
        if rgba.len() != expected {
            bail!(
                "frame buffer length mismatch: expected {expected} bytes for {width}x{height} RGBA, got {}",
                rgba.len()
            );
        }
        Ok(Self { width, height, rgba })
    }

    /// Build a frame from raw bytes without the shape checks (used by image decoders
    /// that already validated dimensions).
    pub fn from_raw(width: u32, height: u32, rgba: Vec<u8>) -> Self {
        debug_assert_eq!(rgba.len(), width as usize * height as usize * 4);
        Self { width, height, rgba }
    }

    pub fn filled(width: u32, height: u32, color: [u8; 4]) -> Self {
        let mut rgba = Vec::with_capacity(width as usize * height as usize * 4);
        for _ in 0..(width as usize * height as usize) {
            rgba.extend_from_slice(&color);
        }
        Self { width, height, rgba }
    }

    #[inline]
    pub fn in_bounds(&self, x: i32, y: i32) -> bool {
        x >= 0 && y >= 0 && (x as u32) < self.width && (y as u32) < self.height
    }

    #[inline]
    fn offset(&self, x: u32, y: u32) -> usize {
        ((y as usize) * (self.width as usize) + (x as usize)) * 4
    }

    /// Returns the pixel at (x, y), or fully transparent black when out of bounds.
    #[inline]
    pub fn pixel(&self, x: u32, y: u32) -> [u8; 4] {
        if x >= self.width || y >= self.height {
            return [0, 0, 0, 0];
        }
        let o = self.offset(x, y);
        [
            self.rgba[o],
            self.rgba[o + 1],
            self.rgba[o + 2],
            self.rgba[o + 3],
        ]
    }

    /// Overwrite a pixel (no blending). Out-of-bounds writes are ignored.
    pub fn put(&mut self, x: i32, y: i32, px: [u8; 4]) {
        if self.in_bounds(x, y) {
            let o = self.offset(x as u32, y as u32);
            self.rgba[o..o + 4].copy_from_slice(&px);
        }
    }

    /// Source-over alpha composite of one pixel onto this frame.
    /// Both source and destination use straight (non-premultiplied) alpha.
    #[inline]
    pub fn blend(&mut self, x: i32, y: i32, src: [u8; 4]) {
        if !self.in_bounds(x, y) || src[3] == 0 {
            return;
        }
        if src[3] == 255 {
            self.put(x, y, src);
            return;
        }
        let o = self.offset(x as u32, y as u32);
        let dst = [
            self.rgba[o],
            self.rgba[o + 1],
            self.rgba[o + 2],
            self.rgba[o + 3],
        ];
        let sa = src[3] as u32;
        let da = dst[3] as u32;
        let out_a = sa * 255 + da * (255 - sa);
        if out_a == 0 {
            return;
        }
        let w_src = sa * 255;
        let w_dst = da * (255 - sa);
        for c in 0..3 {
            let v = (src[c] as u32 * w_src + dst[c] as u32 * w_dst + out_a / 2) / out_a;
            self.rgba[o + c] = v.min(255) as u8;
        }
        self.rgba[o + 3] = ((out_a + 127) / 255) as u8;
    }

    /// Copy a rectangular region. Returns `None` when the rectangle is not fully inside.
    pub fn crop(&self, x: u32, y: u32, w: u32, h: u32) -> Option<Frame> {
        if w == 0
            || h == 0
            || x.checked_add(w)? > self.width
            || y.checked_add(h)? > self.height
        {
            return None;
        }
        let mut out = Vec::with_capacity(w as usize * h as usize * 4);
        for row in y..y + h {
            let start = self.offset(x, row);
            let end = start + w as usize * 4;
            out.extend_from_slice(&self.rgba[start..end]);
        }
        Some(Frame {
            width: w,
            height: h,
            rgba: out,
        })
    }

    /// Nearest-neighbour integer scale-up (the low-resolution base layer at runtime).
    pub fn scale_nearest(&self, scale: u32) -> Frame {
        if scale == 0 || scale == 1 {
            return self.clone();
        }
        let sw = self.width as usize;
        let dw = sw * scale as usize;
        let mut out = vec![0u8; dw * self.height as usize * scale as usize * 4];
        for sy in 0..self.height as usize {
            for sx in 0..sw {
                let s = (sy * sw + sx) * 4;
                let px = &self.rgba[s..s + 4];
                for dy in 0..scale as usize {
                    let row_base = ((sy * scale as usize + dy) * dw + sx * scale as usize) * 4;
                    for dx in 0..scale as usize {
                        let o = row_base + dx * 4;
                        out[o..o + 4].copy_from_slice(px);
                    }
                }
            }
        }
        Frame::from_raw(
            self.width * scale,
            self.height * scale,
            out,
        )
    }

    /// Nearest-neighbour arbitrary resize.
    pub fn resize_nearest(&self, width: u32, height: u32) -> Frame {
        if width == self.width && height == self.height {
            return self.clone();
        }
        let mut out = vec![0u8; width as usize * height as usize * 4];
        for y in 0..height {
            let sy = (y as u64 * self.height as u64 / height as u64) as u32;
            for x in 0..width {
                let sx = (x as u64 * self.width as u64 / width as u64) as u32;
                let s = self.offset(sx, sy);
                let d = (y as usize * width as usize + x as usize) * 4;
                out[d..d + 4].copy_from_slice(&self.rgba[s..s + 4]);
            }
        }
        Frame::from_raw(width, height, out)
    }

    pub fn pixel_count(&self) -> usize {
        self.width as usize * self.height as usize
    }

    /// Fraction of pixels with alpha > 0.
    pub fn coverage(&self) -> f32 {
        let n = self.pixel_count();
        if n == 0 {
            return 0.0;
        }
        let opaque = self.rgba.chunks_exact(4).filter(|p| p[3] > 0).count();
        opaque as f32 / n as f32
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn blend_transparent_is_noop() {
        let mut f = Frame::filled(2, 2, [10, 20, 30, 255]);
        f.blend(1, 1, [200, 200, 200, 0]);
        assert_eq!(f.pixel(1, 1), [10, 20, 30, 255]);
    }

    #[test]
    fn blend_half_alpha_over_opaque() {
        let mut f = Frame::filled(1, 1, [0, 0, 0, 255]);
        f.blend(0, 0, [200, 100, 0, 128]);
        assert_eq!(f.pixel(0, 0)[3], 255);
        let p = f.pixel(0, 0);
        assert!((p[0] as i32 - 100).abs() <= 2);
    }

    #[test]
    fn scale_nearest_doubles_pixels() {
        let f = Frame::new(
            2,
            1,
            vec![255, 0, 0, 255, 0, 255, 0, 255],
        )
        .unwrap();
        let s = f.scale_nearest(3);
        assert_eq!((s.width, s.height), (6, 3));
        assert_eq!(s.pixel(2, 1), [255, 0, 0, 255]);
        assert_eq!(s.pixel(3, 1), [0, 255, 0, 255]);
    }

    #[test]
    fn crop_out_of_bounds_is_none() {
        let f = Frame::filled(4, 4, [0; 4]);
        assert!(f.crop(3, 3, 2, 1).is_none());
        assert_eq!(f.crop(1, 1, 2, 2).unwrap().width, 2);
    }
}
