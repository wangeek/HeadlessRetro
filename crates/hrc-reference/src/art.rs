//! Pixel-art sprites for the reference "Moss Knight" test game, authored as
//! small ASCII maps over a fixed 16-colour dusk palette (plus two browns).

use hrc_core::Frame;

pub type Rgb = [u8; 3];

pub const NIGHT: Rgb = [0x1a, 0x1c, 0x2c];
pub const PURPLE: Rgb = [0x5d, 0x27, 0x5d];
pub const RED: Rgb = [0xb1, 0x3e, 0x53];
pub const ORANGE: Rgb = [0xef, 0x7d, 0x57];
pub const GOLD: Rgb = [0xff, 0xcd, 0x75];
pub const LIME: Rgb = [0xa7, 0xf0, 0x70];
pub const GREEN: Rgb = [0x38, 0xb7, 0x64];
pub const TEAL: Rgb = [0x25, 0x71, 0x79];
pub const NAVY: Rgb = [0x29, 0x36, 0x6f];
pub const BLUE: Rgb = [0x3b, 0x5d, 0xc9];
pub const SKY: Rgb = [0x41, 0xa6, 0xf6];
pub const CYAN: Rgb = [0x73, 0xef, 0xf7];
pub const WHITE: Rgb = [0xf4, 0xf4, 0xf4];
pub const LIGHT: Rgb = [0x94, 0xb0, 0xc2];
pub const STEEL: Rgb = [0x56, 0x6c, 0x86];
pub const DARK: Rgb = [0x33, 0x3c, 0x57];
pub const WOOD: Rgb = [0x8a, 0x52, 0x2f];
pub const WOOD_D: Rgb = [0x5a, 0x33, 0x24];
pub const SHADOW: Rgb = [0x0e, 0x0f, 0x1a];

pub const SPRITE_PALETTE: &[(char, Rgb)] = &[
    ('o', SHADOW),
    ('h', LIGHT),
    ('w', WHITE),
    ('d', STEEL),
    ('r', RED),
    ('q', PURPLE),
    ('y', GOLD),
    ('f', GOLD),
    ('b', WOOD_D),
    ('g', LIME),
    ('e', GREEN),
    ('t', TEAL),
    ('k', NIGHT),
    ('c', CYAN),
    ('n', WOOD),
];

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Sprite {
    pub width: u32,
    pub height: u32,
    pixels: Vec<Option<[u8; 4]>>,
}

impl Sprite {
    /// Parse rows of equal length. `.` is transparent; every other character
    /// must exist in [`SPRITE_PALETTE`].
    pub fn parse(rows: &[&str]) -> Self {
        let height = rows.len() as u32;
        let width = rows[0].chars().count() as u32;
        let mut pixels = Vec::with_capacity((width * height) as usize);
        for (y, row) in rows.iter().enumerate() {
            let chars: Vec<char> = row.chars().collect();
            assert_eq!(
                chars.len() as u32,
                width,
                "sprite row {y} has {} columns, expected {width}: {row:?}",
                chars.len()
            );
            for (x, c) in chars.into_iter().enumerate() {
                if c == '.' {
                    pixels.push(None);
                } else if let Some((_, rgb)) = SPRITE_PALETTE.iter().find(|(p, _)| *p == c) {
                    pixels.push(Some([rgb[0], rgb[1], rgb[2], 255]));
                } else {
                    panic!("sprite row {y} column {x}: unknown palette char {c:?}");
                }
            }
        }
        Self {
            width,
            height,
            pixels,
        }
    }

    pub fn draw(&self, frame: &mut Frame, x: i32, y: i32, flip: bool) {
        for sy in 0..self.height {
            for sx in 0..self.width {
                if let Some(px) = self.pixels[(sy * self.width + sx) as usize] {
                    let dx = if flip { self.width - 1 - sx } else { sx } as i32;
                    frame.put(x + dx, y + sy as i32, px);
                }
            }
        }
    }
}

// ----------------------------------------------------------------------------
// Knight — 12 x 18. Upper body is shared, legs animate.
// ----------------------------------------------------------------------------

const KNIGHT_UPPER: [&str; 14] = [
    "....yy......",
    "...yyyy.....",
    "...ooo......",
    "..ohhhho....",
    ".ohwhhhho...",
    ".ohhhhhhho..",
    ".oddhffho...",
    ".oddhfkho...",
    "..ohhhho....",
    "..orrrro....",
    ".orrrrrro...",
    ".ohrrrrrro..",
    ".ohrryyrro..",
    "..orrrrrro..",
];

const LEGS_IDLE: [&str; 4] = [
    "..odd..dd...",
    "..odo..odo..",
    "..obo..obo..",
    "..ooo..ooo..",
];

const LEGS_WALK_1: [&str; 4] = [
    "..odd..dd...",
    ".odo....do..",
    ".obo....obo.",
    ".ooo....ooo.",
];

const LEGS_WALK_2: [&str; 4] = [
    "...oddddo...",
    "...odo.do...",
    "...obo.obo..",
    "...ooo.ooo..",
];

const LEGS_WALK_3: [&str; 4] = [
    "..odd..dd...",
    "..od....odo.",
    ".obo....obo.",
    ".ooo....ooo.",
];

const LEGS_JUMP: [&str; 4] = [
    "..odd..dd...",
    ".odo....odo.",
    ".obo....obo.",
    "..oo....oo..",
];

/// pose: 0 = idle, 1..=4 = walk cycle, 5 = jump.
pub fn knight(pose: usize) -> Sprite {
    let legs = match pose {
        0 => &LEGS_IDLE,
        1 => &LEGS_WALK_1,
        2 => &LEGS_WALK_2,
        3 => &LEGS_WALK_3,
        4 => &LEGS_WALK_1,
        5 => &LEGS_JUMP,
        _ => &LEGS_IDLE,
    };
    let mut rows: Vec<&str> = KNIGHT_UPPER.to_vec();
    rows.extend_from_slice(legs);
    Sprite::parse(&rows)
}

pub fn knight_width() -> u32 {
    12
}
pub fn knight_height() -> u32 {
    18
}

// ----------------------------------------------------------------------------
// Slime — 10 x 8, two-frame squash.
// ----------------------------------------------------------------------------

const SLIME_A: [&str; 8] = [
    "...oooo...",
    "..oeeeeo..",
    ".oegggeeo.",
    ".oegwkkeo.",
    ".oeggggeo.",
    "oeggggggeo",
    "oeggggggeo",
    ".oooooooo.",
];

const SLIME_B: [&str; 8] = [
    "..........",
    "...oooo...",
    "..oeeeeo..",
    ".oeggggeo.",
    ".oegwkkeo.",
    ".oegggggeo",
    "oeggggggeo",
    ".oooooooo.",
];

pub fn slime(frame: usize) -> Sprite {
    Sprite::parse(if frame % 2 == 0 { &SLIME_A } else { &SLIME_B })
}

// ----------------------------------------------------------------------------
// Chest — 14 x 12.
// ----------------------------------------------------------------------------

const CHEST_CLOSED: [&str; 12] = [
    "..oooooooooo..",
    ".oyyyyyyyyyyo.",
    ".onnnnnnnnnno.",
    ".onnnnnnnnnno.",
    ".onnnbbbbnnno.",
    ".onnnnyynnnno.",
    ".onnnnyynnnno.",
    ".onnnbbbbnnno.",
    ".onnnnnnnnnno.",
    ".oyyyyyyyyyyo.",
    ".oooooooooooo.",
    "..............",
];

const CHEST_OPEN: [&str; 12] = [
    ".oyyyyyyyyyyo.",
    ".onnnnnnnnnno.",
    ".onnnnnnnnnno.",
    ".oooooooooooo.",
    "..............",
    ".oyyyyyyyyyyo.",
    ".onnnnnnnnnno.",
    ".onnnnyynnnno.",
    ".onnnnyynnnno.",
    ".onnnnnnnnnno.",
    ".oyyyyyyyyyyo.",
    ".oooooooooooo.",
];

pub fn chest(open: bool) -> Sprite {
    Sprite::parse(if open { &CHEST_OPEN } else { &CHEST_CLOSED })
}

// ----------------------------------------------------------------------------
// Signpost — 14 x 15.
// ----------------------------------------------------------------------------

const SIGN: [&str; 15] = [
    "..oooooooooo..",
    "..oyyyyyyyyo..",
    "..owwwwwwwwo..",
    "..owwwwwwwwo..",
    "..oyyyyyyyyo..",
    "..oooooooooo..",
    "......ow......",
    "......ow......",
    "......ow......",
    "......ow......",
    "......ow......",
    "......ow......",
    "......ow......",
    "......ow......",
    ".....oooo.....",
];

pub fn sign() -> Sprite {
    Sprite::parse(&SIGN)
}

// ----------------------------------------------------------------------------
// Tiny UI sprites — coin 6 x 6, heart 7 x 6.
// ----------------------------------------------------------------------------

const COIN: [&str; 6] = [
    ".oooo.",
    "oyyyyo",
    "oywyyo",
    "oyyyyo",
    "oydddo",
    ".oooo.",
];

pub fn coin() -> Sprite {
    Sprite::parse(&COIN)
}

const HEART: [&str; 6] = [
    ".rr.rr.",
    "rrrrrrr",
    "rrrrrrr",
    ".rrrrr.",
    "..rrr..",
    "...r...",
];

pub fn heart() -> Sprite {
    Sprite::parse(&HEART)
}

// ----------------------------------------------------------------------------
// Shopkeeper — 12 x 16 (hooded merchant).
// ----------------------------------------------------------------------------

const SHOPKEEPER: [&str; 16] = [
    "....oooo....",
    "..oottttoo..",
    "..otttttto..",
    "..otkttkto..",
    "..otkffkto..",
    "..otttftto..",
    ".oyttttttyo.",
    ".otttttttto.",
    ".ottyyyytto.",
    ".otttttttto.",
    ".otttttttto.",
    "..otttttto..",
    "..oddddddo..",
    "..odd..dd...",
    "..ooo..ooo..",
    "....oooo....",
];

pub fn shopkeeper() -> Sprite {
    Sprite::parse(&SHOPKEEPER)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn all_sprites_parse_and_have_expected_sizes() {
        assert_eq!((knight(0).width, knight(0).height), (12, 18));
        assert_eq!((knight(5).width, knight(5).height), (12, 18));
        for p in 0..=5 {
            assert_eq!(knight(p).width, 12);
        }
        assert_eq!((slime(0).width, slime(0).height), (10, 8));
        assert_eq!((slime(1).width, slime(1).height), (10, 8));
        assert_eq!((chest(false).width, chest(false).height), (14, 12));
        assert_eq!((sign().width, sign().height), (14, 15));
        assert_eq!((coin().width, coin().height), (6, 6));
        assert_eq!((heart().width, heart().height), (7, 6));
        assert_eq!((shopkeeper().width, shopkeeper().height), (12, 16));
    }

    #[test]
    fn draw_places_pixels_and_respects_flip() {
        let s = coin();
        let mut a = Frame::filled(10, 10, [0; 4]);
        let mut b = Frame::filled(10, 10, [0; 4]);
        s.draw(&mut a, 0, 0, false);
        s.draw(&mut b, 0, 0, true);
        assert_eq!(a.pixel(0, 1), [SHADOW[0], SHADOW[1], SHADOW[2], 255]);
        // Coin is horizontally symmetric; use knight instead for flip check.
        let k = knight(0);
        let mut c = Frame::filled(20, 20, [0; 4]);
        k.draw(&mut c, 0, 0, false);
        assert_ne!(c.rgba, {
            let mut d = Frame::filled(20, 20, [0; 4]);
            k.draw(&mut d, 0, 0, true);
            d.rgba
        });
    }
}
