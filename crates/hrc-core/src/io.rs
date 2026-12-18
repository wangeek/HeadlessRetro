//! PNG encode/decode for the canonical RGBA8 frame representation.

use crate::frame::Frame;
use anyhow::{Context, Result};
use image::{DynamicImage, ImageFormat};

pub fn encode_png(frame: &Frame) -> Result<Vec<u8>> {
    let img = image::RgbaImage::from_raw(frame.width, frame.height, frame.rgba.clone())
        .ok_or_else(|| anyhow::anyhow!("could not build RGBA image from frame"))?;
    let mut out = Vec::new();
    DynamicImage::ImageRgba8(img)
        .write_to(&mut std::io::Cursor::new(&mut out), ImageFormat::Png)
        .context("PNG encode failed")?;
    Ok(out)
}

pub fn decode_png(bytes: &[u8]) -> Result<Frame> {
    let img = image::load_from_memory_with_format(bytes, ImageFormat::Png).context("PNG decode failed")?;
    let rgba = img.to_rgba8();
    let (width, height) = rgba.dimensions();
    Ok(Frame::from_raw(width, height, rgba.into_raw()))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn png_roundtrip_preserves_alpha() {
        let mut f = Frame::filled(3, 2, [10, 20, 30, 255]);
        f.put(1, 0, [200, 100, 50, 0]);
        f.put(2, 1, [1, 2, 3, 128]);
        let bytes = encode_png(&f).unwrap();
        assert_eq!(&bytes[..8], b"\x89PNG\r\n\x1a\n");
        let back = decode_png(&bytes).unwrap();
        assert_eq!(back, f);
    }
}
