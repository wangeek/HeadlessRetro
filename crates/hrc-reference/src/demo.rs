//! The reference headless container: a small deterministic pixel-art "game".
//!
//! It proves every protocol primitive without an emulator: the clock is a
//! counter, every frame is a pure function of the game state, save/load is a
//! state clone, and the overlay is the same block-hash compositor the runtime uses.
//!
//! World: "Moss Knight" — 160x120, a knight walks a dusk meadow, can read a sign,
//! open a chest (+7 coins), collect a floating coin, talk to a slime, and enter a
//! shop where potions and a shield can be bought. Every branch is reachable with
//! four keys; this is the tiny playground used by the crawler and tests.

use crate::art::*;
use crate::font::{draw_text, draw_text_shadow, text_width};
use hrc_core::util::now_rfc3339;
use hrc_core::io::decode_png;
use hrc_core::{composite_frame, Frame, OverlayTable};
use hrc_protocol::{
    ButtonAction, Capabilities, ContainerInfo, FramePayload, FrameView, HeadlessContainer,
    InputEvent, StateInfo, StepInfo, WireOverlay, PROTOCOL_VERSION,
};
use std::collections::{BTreeMap, BTreeSet, VecDeque};

pub const SCREEN_W: u32 = 160;
pub const SCREEN_H: u32 = 120;

const GROUND_Y: i32 = 104;
const STAND_Y: i32 = GROUND_Y - 18; // feet rest on the grass line
const SIGN_X: i32 = 36;
const SIGN_Y: i32 = 89;
const SIGN_CX: i32 = 43;
const CHEST_X: i32 = 100;
const CHEST_Y: i32 = 92;
const CHEST_CX: i32 = 107;
const SLIME_X: i32 = 70;
const SLIME_CX: i32 = 75;
const DOOR_CX: i32 = 135;
const COIN_X: i32 = 62;
const COIN_Y: i32 = 76;

const START_COINS: u32 = 2;
const CHEST_GOLD: u32 = 7;
pub const SHOP_ITEMS: [(&str, u32); 2] = [("POTION", 3), ("SHIELD", 6)];

const SIGN_LINES: [&str; 3] = ["THE OLD SIGN READS:", "MOSS KEEP LIES EAST.", "MIND THE SLIME."];
const CHEST_FOUND_LINES: [&str; 2] = ["YOU OPEN THE CHEST...", "FOUND 7 GOLD COINS!"];
const CHEST_EMPTY_LINES: [&str; 1] = ["THE CHEST IS EMPTY."];
const SLIME_LINES: [&str; 1] = ["SLIME: BLIP BLOOP!"];

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Mode {
    Title,
    Play,
    Shop,
}

#[derive(Clone, Debug, PartialEq, Eq)]
struct Player {
    x: i32,
    y: i32,
    vy: i32,
    facing_left: bool,
    on_ground: bool,
    walking: bool,
}

#[derive(Clone, Debug, PartialEq, Eq)]
struct Dialog {
    lines: Vec<&'static str>,
    index: usize,
}

impl Dialog {
    fn new(lines: &[&'static str]) -> Self {
        Dialog {
            lines: lines.to_vec(),
            index: 0,
        }
    }
    fn advance(&mut self) -> bool {
        self.index += 1;
        self.index < self.lines.len()
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
struct GameState {
    mode: Mode,
    tick: u64,
    player: Player,
    dialog: Option<Dialog>,
    chest_opened: bool,
    coin_taken: bool,
    coins: u32,
    potions: u32,
    has_shield: bool,
    shop_index: usize,
    shop_msg: Option<String>,
}

impl GameState {
    fn title() -> Self {
        let mut state = Self::playing();
        state.mode = Mode::Title;
        state.tick = 0;
        state
    }

    fn playing() -> Self {
        Self {
            mode: Mode::Play,
            tick: 0,
            player: Player {
                x: 16,
                y: STAND_Y,
                vy: 0,
                facing_left: false,
                on_ground: true,
                walking: false,
            },
            dialog: None,
            chest_opened: false,
            coin_taken: false,
            coins: START_COINS,
            potions: 0,
            has_shield: false,
            shop_index: 0,
            shop_msg: None,
        }
    }

    fn center_x(&self) -> i32 {
        self.player.x + 6
    }

    fn near(&self, target_cx: i32, radius: i32) -> bool {
        (self.center_x() - target_cx).abs() <= radius
    }

    fn loot(&mut self) {
        if !self.coin_taken {
            let overlap = self.player.x < COIN_X + 6
                && self.player.x + 12 > COIN_X
                && self.player.y < COIN_Y + 6
                && self.player.y + 18 > COIN_Y;
            if overlap {
                self.coin_taken = true;
                self.coins += 1;
            }
        }
    }

    fn step(&mut self, held: &BTreeSet<String>, just: &BTreeSet<String>) {
        let any = |names: &[&str]| names.iter().any(|k| just.contains(*k));
        let enter = any(&["Enter", "NumpadEnter"]);
        let space = any(&["Space", "KeyZ"]);

        match self.mode {
            Mode::Title => {
                if enter || space {
                    let tick = self.tick;
                    *self = GameState::playing();
                    self.tick = tick;
                }
            }
            Mode::Play => {
                if let Some(mut dialog) = self.dialog.take() {
                    if enter || space {
                        if dialog.advance() {
                            self.dialog = Some(dialog);
                        }
                    } else {
                        self.dialog = Some(dialog);
                    }
                    return;
                }

                if enter {
                    if self.near(SIGN_CX, 11) {
                        self.dialog = Some(Dialog::new(&SIGN_LINES));
                        return;
                    }
                    if self.near(CHEST_CX, 13) {
                        if !self.chest_opened {
                            self.chest_opened = true;
                            self.coins += CHEST_GOLD;
                            self.dialog = Some(Dialog::new(&CHEST_FOUND_LINES));
                        } else {
                            self.dialog = Some(Dialog::new(&CHEST_EMPTY_LINES));
                        }
                        return;
                    }
                    if self.near(DOOR_CX, 13) {
                        self.mode = Mode::Shop;
                        self.shop_index = 0;
                        self.shop_msg = None;
                        return;
                    }
                    if self.near(SLIME_CX, 12) {
                        self.dialog = Some(Dialog::new(&SLIME_LINES));
                        return;
                    }
                }

                // Jump + walk.
                if space && self.player.on_ground {
                    self.player.vy = -5;
                    self.player.on_ground = false;
                }
                let left = held.contains("ArrowLeft") || held.contains("KeyA");
                let right = held.contains("ArrowRight") || held.contains("KeyD");
                if left && !right {
                    self.player.x -= 2;
                    self.player.facing_left = true;
                    self.player.walking = true;
                } else if right && !left {
                    self.player.x += 2;
                    self.player.facing_left = false;
                    self.player.walking = true;
                } else {
                    self.player.walking = false;
                }
                self.player.x = self.player.x.clamp(4, 142);

                if !self.player.on_ground {
                    self.player.y += self.player.vy;
                    self.player.vy += 1;
                    if self.player.y >= STAND_Y {
                        self.player.y = STAND_Y;
                        self.player.vy = 0;
                        self.player.on_ground = true;
                    }
                }
                self.loot();
            }
            Mode::Shop => {
                if any(&["Escape", "Backspace"]) {
                    self.mode = Mode::Play;
                    self.shop_msg = None;
                    return;
                }
                if any(&["ArrowUp", "KeyW"]) || any(&["ArrowDown", "KeyS"]) {
                    self.shop_index = (self.shop_index + 1) % SHOP_ITEMS.len();
                    self.shop_msg = None;
                }
                if enter || space {
                    let (name, price) = SHOP_ITEMS[self.shop_index];
                    if name == "SHIELD" && self.has_shield {
                        self.shop_msg = Some("YOU ALREADY HAVE IT.".into());
                    } else if self.coins >= price {
                        self.coins -= price;
                        if name == "POTION" {
                            self.potions += 1;
                        } else {
                            self.has_shield = true;
                        }
                        self.shop_msg = Some("THANK YOU!".into());
                    } else {
                        self.shop_msg = Some("NOT ENOUGH COINS.".into());
                    }
                }
            }
        }
    }
}

/// The headless reference container.
///
/// `GameState::tick` IS the frame index: stepping increments it and loading a
/// snapshot restores it (like an emulator's video frame counter). Every animated
/// detail is a function of `tick % 48` only, so a state sampled at a canonical
/// phase (tick % 48 == 0) is pixel-identical regardless of how it was reached.
/// The crawler exploits this to deduplicate states despite sprite animation.
pub const ANIMATION_PERIOD: u64 = 48;

pub struct DemoGame {
    state: GameState,
    states: BTreeMap<String, GameState>,
    held: BTreeSet<String>,
    prev_held: BTreeSet<String>,
    pending_taps: VecDeque<String>,
    overlay: Option<(OverlayTable, u32, u32)>,
}

impl Default for DemoGame {
    fn default() -> Self {
        Self::new()
    }
}

impl DemoGame {
    pub fn new() -> Self {
        Self {
            state: GameState::title(),
            states: BTreeMap::new(),
            held: BTreeSet::new(),
            prev_held: BTreeSet::new(),
            pending_taps: VecDeque::new(),
            overlay: None,
        }
    }

    /// Render the current raw frame in-process (no base64 round-trip).
    pub fn current_frame(&self) -> Frame {
        render_state(&self.state)
    }

    pub fn state_count(&self) -> usize {
        self.states.len()
    }

    fn overlay_table(&self) -> Option<(&OverlayTable, u32, u32)> {
        self.overlay.as_ref().map(|(t, tile, scale)| (t, *tile, *scale))
    }
}

impl HeadlessContainer for DemoGame {
    fn hello(&mut self) -> anyhow::Result<ContainerInfo> {
        Ok(ContainerInfo {
            protocol: PROTOCOL_VERSION.to_string(),
            container: "builtin-demo".to_string(),
            game_id: "moss_knight".to_string(),
            width: SCREEN_W,
            height: SCREEN_H,
            frame_index: self.state.tick,
            capabilities: Capabilities {
                read_frame: true,
                send_input: true,
                step_frame: true,
                save_state: true,
                load_state: true,
                inject_overlay: true,
            },
            notes: vec![
                "deterministic 160x120 reference game (Moss Knight) for pipeline tests".into(),
                "arrow keys / WASD move, Space or Z jumps, Enter interacts, Esc leaves the shop".into(),
            ],
        })
    }

    fn read_frame(&mut self, view: FrameView) -> anyhow::Result<FramePayload> {
        let raw = render_state(&self.state);
        match view {
            FrameView::Raw => Ok(FramePayload::from_frame(&raw)),
            FrameView::Present => {
                let Some((table, tile, scale)) = self.overlay_table() else {
                    anyhow::bail!("present view requested before inject_overlay installed a table");
                };
                let (out, _) = composite_frame(&raw, table, tile, scale)?;
                Ok(FramePayload::from_frame(&out))
            }
        }
    }

    fn send_input(&mut self, event: InputEvent) -> anyhow::Result<()> {
        match event {
            InputEvent::Key { key, action } => match action {
                ButtonAction::Down => {
                    self.held.insert(key);
                }
                ButtonAction::Up => {
                    self.held.remove(&key);
                }
                ButtonAction::Tap => {
                    self.pending_taps.push_back(key);
                }
            },
            InputEvent::MouseMove { .. } | InputEvent::MouseButton { .. } => {
                // The demo has no pointer UI. Mouse events are accepted and ignored.
            }
        }
        Ok(())
    }

    fn step_frame(&mut self, n: u32) -> anyhow::Result<StepInfo> {
        for _ in 0..n {
            let taps: Vec<String> = self.pending_taps.drain(..).collect();
            let mut just: BTreeSet<String> = self
                .held
                .difference(&self.prev_held)
                .cloned()
                .collect();
            just.extend(taps);
            self.state.tick += 1;
            let held = self.held.clone();
            self.state.step(&held, &just);
            self.prev_held = self.held.clone();
        }
        Ok(StepInfo {
            frame_index: self.state.tick,
            stepped: n,
        })
    }

    fn save_state(&mut self, id: &str) -> anyhow::Result<StateInfo> {
        self.states.insert(id.to_string(), self.state.clone());
        Ok(StateInfo {
            id: id.to_string(),
            frame_index: self.state.tick,
        })
    }

    fn load_state(&mut self, id: &str) -> anyhow::Result<StateInfo> {
        let Some(state) = self.states.get(id).cloned() else {
            anyhow::bail!("no saved state named {id:?}");
        };
        self.state = state;
        // Input buffers are part of "where the player is": a restored snapshot
        // must not inherit keys held before the restore.
        self.held.clear();
        self.prev_held.clear();
        self.pending_taps.clear();
        Ok(StateInfo {
            id: id.to_string(),
            frame_index: self.state.tick,
        })
    }

    fn inject_overlay(&mut self, overlay: WireOverlay) -> anyhow::Result<usize> {
        if overlay.tile_size == 0 || overlay.scale == 0 || overlay.scale > 32 {
            anyhow::bail!(
                "invalid overlay geometry: tile_size={} scale={}",
                overlay.tile_size,
                overlay.scale
            );
        }
        let mut table = OverlayTable::default();
        for (hash, bytes) in hrc_protocol::decode_overlay_entries(&overlay)? {
            let frame = decode_png(&bytes)?;
            table.insert(hash, frame);
        }
        let accepted = table.len();
        self.overlay = Some((table, overlay.tile_size, overlay.scale));
        Ok(accepted)
    }
}

// ============================================================================
// Rendering: low-resolution pixel art, pure function of GameState
// ============================================================================

#[inline]
fn c(rgb: Rgb) -> [u8; 4] {
    [rgb[0], rgb[1], rgb[2], 255]
}

fn fill_rect(f: &mut Frame, x: i32, y: i32, w: i32, h: i32, rgb: Rgb) {
    for yy in y..y + h {
        for xx in x..x + w {
            f.put(xx, yy, c(rgb));
        }
    }
}

fn outline(f: &mut Frame, x: i32, y: i32, w: i32, h: i32, rgb: Rgb) {
    fill_rect(f, x, y, w, 1, rgb);
    fill_rect(f, x, y + h - 1, w, 1, rgb);
    fill_rect(f, x, y, 1, h, rgb);
    fill_rect(f, x + w - 1, y, 1, h, rgb);
}

fn fill_circle(f: &mut Frame, cx: i32, cy: i32, r: i32, rgb: Rgb) {
    for dy in -r..=r {
        for dx in -r..=r {
            if dx * dx + dy * dy <= r * r {
                f.put(cx + dx, cy + dy, c(rgb));
            }
        }
    }
}

fn triangle_right(f: &mut Frame, x: i32, y: i32, size: i32, rgb: Rgb) {
    for i in 0..size {
        fill_rect(f, x, y + i, i + 1, 1, rgb);
        fill_rect(f, x, y + (size * 2 - 2 - i), i + 1, 1, rgb);
    }
}

const BAYER: [[i32; 4]; 4] = [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]];

const SKY_STOPS: &[(i32, Rgb)] = &[
    (0, NIGHT),
    (14, NAVY),
    (28, PURPLE),
    (40, RED),
    (52, ORANGE),
    (64, GOLD),
    (80, GOLD),
];

fn draw_sky(f: &mut Frame) {
    for y in 0..84 {
        for x in 0..SCREEN_W as i32 {
            let mut color = SKY_STOPS.last().unwrap().1;
            for pair in SKY_STOPS.windows(2) {
                let (y0, c0) = pair[0];
                let (y1, c1) = pair[1];
                if y >= y0 && y < y1 {
                    let t = (y - y0) as f32 / (y1 - y0) as f32;
                    let threshold = (BAYER[(y % 4) as usize][(x % 4) as usize] as f32 + 0.5) / 16.0;
                    color = if t > threshold { c1 } else { c0 };
                    break;
                }
            }
            f.put(x, y, c(color));
        }
    }
}

fn draw_stars(f: &mut Frame) {
    const COLORS: [Rgb; 3] = [WHITE, CYAN, LIGHT];
    for i in 0..34i32 {
        let x = (i * 53 + 11) % 160;
        let y = (i * 29 + 7) % 34;
        let rgb = COLORS[(i % 3) as usize];
        f.put(x, y, c(rgb));
        if i % 5 == 0 {
            f.put(x + 1, y, c(rgb));
            f.put(x, y + 1, c(rgb));
            f.put(x + 1, y + 1, c(rgb));
        }
    }
}

fn draw_moon(f: &mut Frame) {
    let (cx, cy, r) = (130, 24, 10);
    for dy in -r..=r {
        for dx in -r..=r {
            if dx * dx + dy * dy <= r * r {
                let shade = if dx + dy < -8 { WHITE } else { GOLD };
                f.put(cx + dx, cy + dy, c(shade));
            }
        }
    }
    fill_circle(f, 126, 20, 2, ORANGE);
    fill_circle(f, 133, 27, 2, ORANGE);
    fill_circle(f, 128, 30, 1, ORANGE);
    // soft halo dither
    for dy in -r - 3..=r + 3 {
        for dx in -r - 3..=r + 3 {
            let d2 = dx * dx + dy * dy;
            if d2 > r * r && d2 <= (r + 3) * (r + 3) && (dx + dy + 40) % 3 == 0 {
                let x = cx + dx;
                let y = cy + dy;
                let existing = f.pixel(x as u32, y as u32);
                if existing[..3] == NIGHT || existing[..3] == NAVY || existing[..3] == PURPLE {
                    f.put(x, y, c(LIGHT));
                }
            }
        }
    }
}

fn draw_cloud(f: &mut Frame, cx: i32, cy: i32, rgb: Rgb) {
    fill_circle(f, cx, cy, 7, rgb);
    fill_circle(f, cx - 11, cy + 3, 5, rgb);
    fill_circle(f, cx + 12, cy + 3, 6, rgb);
    fill_rect(f, cx - 16, cy + 3, 34, 5, rgb);
    // lit top edge
    for x in cx - 6..cx + 4 {
        if (x + cy) % 2 == 0 {
            f.put(x, cy - 7, c(ORANGE));
        }
    }
}

fn ridge(x: i32, period: i32, amp: i32, phase: i32) -> i32 {
    let m = (x + phase).rem_euclid(period);
    let d = (m - period / 2).abs();
    (period / 2 - d) * amp / (period / 2).max(1)
}

fn draw_hills(f: &mut Frame) {
    for x in 0..SCREEN_W as i32 {
        let far_top = 82 - ridge(x, 104, 22, 15) - ridge(x, 46, 8, 3);
        for y in far_top..GROUND_Y + 12 {
            f.put(x, y, c(TEAL));
        }
        if x % 5 < 2 {
            f.put(x, far_top, c(GREEN));
        }
        let near_top = 91 - ridge(x, 70, 9, 5) - ridge(x, 31, 4, 12);
        for y in near_top..GROUND_Y + 12 {
            f.put(x, y, c(GREEN));
        }
        if x % 3 != 0 {
            f.put(x, near_top, c(LIME));
        }
    }
}

fn draw_ground(f: &mut Frame) {
    for x in 0..SCREEN_W as i32 {
        let edge = 108 + ((x * 13 + x / 7) % 4);
        for y in GROUND_Y..SCREEN_H as i32 {
            let rgb = if y < edge {
                if y == GROUND_Y && x % 4 < 2 {
                    LIME
                } else if y == edge - 1 {
                    TEAL
                } else {
                    GREEN
                }
            } else if y == edge {
                WOOD
            } else if (y - edge) % 4 == 0 && (x + y * 3).rem_euclid(11) < 4 {
                WOOD
            } else {
                WOOD_D
            };
            f.put(x, y, c(rgb));
        }
    }
    // a few grass blades poking above the ledge
    for x in (2..158).step_by(9) {
        let h = 1 + (x / 9) % 2;
        for k in 0..h {
            f.put(x, GROUND_Y - 1 - k, c(if k == 0 { LIME } else { GREEN }));
        }
    }
}

fn draw_tree(f: &mut Frame, cx: i32, base: i32) {
    fill_rect(f, cx - 2, base - 26, 5, 26, WOOD_D);
    fill_rect(f, cx - 1, base - 26, 1, 26, WOOD);
    fill_circle(f, cx, base - 30, 12, TEAL);
    fill_circle(f, cx - 10, base - 24, 8, TEAL);
    fill_circle(f, cx + 10, base - 25, 8, TEAL);
    fill_circle(f, cx, base - 32, 9, GREEN);
    fill_circle(f, cx - 6, base - 28, 6, GREEN);
    fill_circle(f, cx + 7, base - 29, 6, GREEN);
    fill_circle(f, cx - 2, base - 34, 4, LIME);
    f.put(cx + 5, base - 32, c(LIME));
    f.put(cx - 9, base - 28, c(LIME));
}

fn draw_bush(f: &mut Frame, cx: i32) {
    fill_circle(f, cx, GROUND_Y - 3, 5, TEAL);
    fill_circle(f, cx - 6, GROUND_Y - 3, 4, TEAL);
    fill_circle(f, cx + 6, GROUND_Y - 3, 4, GREEN);
    fill_circle(f, cx - 1, GROUND_Y - 5, 3, GREEN);
    f.put(cx, GROUND_Y - 7, c(LIME));
}

fn draw_castle(f: &mut Frame) {
    // main wall + wall battlements
    fill_rect(f, 119, 80, 41, 24, PURPLE);
    for i in 0..6 {
        fill_rect(f, 119 + i * 7, 76, 4, 4, PURPLE);
    }
    for (row, y) in (86..102).step_by(5).enumerate() {
        for x in (121 + (row as i32 % 2) * 6..158).step_by(13) {
            f.put(x, y, c(DARK));
            f.put(x + 1, y, c(DARK));
        }
    }
    // shadowed base
    fill_rect(f, 119, 100, 41, 4, DARK);
    // main tower
    fill_rect(f, 140, 56, 16, 48, PURPLE);
    fill_rect(f, 140, 56, 2, 44, DARK);
    fill_rect(f, 140, 51, 6, 5, PURPLE);
    fill_rect(f, 150, 51, 6, 5, PURPLE);
    // pennant
    fill_rect(f, 149, 39, 2, 14, WOOD_D);
    fill_rect(f, 151, 40, 7, 5, RED);
    fill_rect(f, 151, 45, 4, 2, RED);
    // lit windows
    fill_rect(f, 146, 64, 4, 7, GOLD);
    fill_rect(f, 147, 65, 2, 5, WHITE);
    fill_rect(f, 146, 71, 4, 1, DARK);
    fill_rect(f, 124, 84, 4, 6, GOLD);
    fill_rect(f, 125, 85, 2, 4, ORANGE);
    fill_rect(f, 132, 80, 3, 4, GOLD);
    // bricks
    f.put(144, 78, c(DARK));
    f.put(152, 84, c(DARK));
    f.put(146, 92, c(DARK));
}

fn draw_door(f: &mut Frame) {
    let cx = DOOR_CX;
    for y in 87..104 {
        let hw = if y < 90 { 5 + (y - 87) } else { 9 };
        fill_rect(f, cx - hw, y, hw * 2, 1, SHADOW);
    }
    for y in 88..104 {
        let hw = if y < 91 { 4 + (y - 88) } else { 7 };
        let rgb = if (y - 91) % 4 == 0 { WOOD_D } else { WOOD };
        fill_rect(f, cx - hw, y, hw * 2, 1, rgb);
    }
    for x in [cx - 4, cx, cx + 4] {
        fill_rect(f, x, 92, 1, 12, WOOD_D);
    }
    fill_rect(f, cx + 2, 98, 2, 2, GOLD);
    // little window light in the door
    fill_rect(f, cx - 2, 90, 4, 3, GOLD);
    // lamp
    fill_rect(f, cx - 9, 85, 3, 4, DARK);
    f.put(cx - 8, 84, c(GOLD));
    f.put(cx - 8, 86, c(ORANGE));
}

fn draw_backdrop(f: &mut Frame, tick: u64) {
    draw_sky(f);
    draw_stars(f);
    draw_moon(f);
    // All animation lives inside one 48-frame loop (see ANIMATION_PERIOD).
    let k = (tick % ANIMATION_PERIOD) as i32;
    let drift = if k <= 24 { k } else { 48 - k };
    draw_cloud(f, 30 + drift, 30, PURPLE);
    draw_cloud(f, 118 - drift, 46, DARK);
    draw_hills(f);
    draw_ground(f);
    draw_tree(f, 18, GROUND_Y);
    draw_bush(f, 55);
    draw_bush(f, 152);
}

fn draw_hud(f: &mut Frame, s: &GameState) {
    // coin count
    fill_rect(f, 2, 2, 33, 11, NIGHT);
    outline(f, 2, 2, 33, 11, DARK);
    coin().draw(f, 4, 4, false);
    draw_text(f, 12, 4, &format!("{:02}", s.coins), WHITE, 1);
    // potion count top-right
    let t = format!("POT {}", s.potions);
    let w = text_width(&t, 1) as i32;
    fill_rect(f, 158 - w - 4, 2, w + 4, 11, NIGHT);
    draw_text_shadow(f, 158 - w - 2, 4, &t, GOLD, SHADOW, 1);
    if s.has_shield {
        draw_text_shadow(f, 62, 4, "SHIELD", CYAN, SHADOW, 1);
    }
}

fn draw_dialog(f: &mut Frame, tick: u64, dialog: &Dialog) {
    fill_rect(f, 4, 82, 152, 34, NIGHT);
    outline(f, 4, 82, 152, 34, GOLD);
    outline(f, 5, 83, 150, 32, DARK);
    let line = dialog.lines[dialog.index.min(dialog.lines.len() - 1)];
    draw_text_shadow(f, 12, 94, line, WHITE, DARK, 1);
    if (tick % ANIMATION_PERIOD) / 12 % 2 == 0 {
        triangle_right(f, 148, 104, 3, GOLD);
    }
}

fn draw_play(f: &mut Frame, s: &GameState) {
    draw_backdrop(f, s.tick);
    draw_castle(f);
    draw_door(f);

    // chest
    let chest_x = CHEST_X;
    chest(s.chest_opened).draw(f, chest_x, CHEST_Y, false);
    if s.chest_opened {
        let spark = (s.tick % ANIMATION_PERIOD) / 8 % 3;
        f.put(105, 94 + spark as i32, c(WHITE));
        f.put(110, 97 - spark as i32, c(GOLD));
        f.put(112, 93, c(CYAN));
    }

    sign().draw(f, SIGN_X, SIGN_Y, false);

    if !s.coin_taken {
        let bob = ((s.tick % ANIMATION_PERIOD) / 12 % 2) as i32;
        coin().draw(f, COIN_X, COIN_Y + bob, false);
    }

    // slime hops in place
    let hop = ((s.tick % ANIMATION_PERIOD) / 6 % 2) as usize;
    slime(hop).draw(f, SLIME_X, GROUND_Y - 8 - hop as i32 * 2, true);

    // knight
    let pose = if !s.player.on_ground {
        5
    } else if s.player.walking {
        1 + ((s.tick % ANIMATION_PERIOD) / 4 % 4) as usize
    } else {
        0
    };
    knight(pose).draw(f, s.player.x, s.player.y, s.player.facing_left);

    draw_hud(f, s);

    if let Some(dialog) = &s.dialog {
        draw_dialog(f, s.tick, dialog);
    }
}

fn draw_title(f: &mut Frame, s: &GameState) {
    draw_backdrop(f, s.tick);

    let title1 = "MOSS";
    let w1 = text_width(title1, 3) as i32;
    draw_text_shadow(f, (160 - w1) / 2, 10, title1, GOLD, PURPLE, 3);
    let title2 = "KNIGHT";
    let w2 = text_width(title2, 3) as i32;
    draw_text_shadow(f, (160 - w2) / 2, 35, title2, WHITE, DARK, 3);
    let sub = "A HEADLESS TALE";
    let ws = text_width(sub, 1) as i32;
    draw_text_shadow(f, (160 - ws) / 2, 62, sub, CYAN, SHADOW, 1);

    knight(0).draw(f, 67, STAND_Y, false);
    slime(((s.tick % ANIMATION_PERIOD) / 6) as usize % 2).draw(f, 84, GROUND_Y - 8, true);

    if ((s.tick % ANIMATION_PERIOD) / 16) % 2 == 0 {
        let prompt = "PRESS ENTER";
        let wp = text_width(prompt, 1) as i32;
        draw_text_shadow(f, (160 - wp) / 2, 109, prompt, GOLD, SHADOW, 1);
    }
}

fn draw_bottle(f: &mut Frame, x: i32, y: i32, rgb: Rgb) {
    fill_rect(f, x + 1, y, 3, 1, LIGHT);
    fill_rect(f, x + 1, y + 1, 3, 2, LIGHT);
    fill_rect(f, x, y + 3, 6, 6, rgb);
    fill_rect(f, x + 1, y + 4, 1, 2, WHITE);
    fill_rect(f, x + 1, y + 8, 4, 1, DARK);
}

fn draw_shop(f: &mut Frame, s: &GameState) {
    // wall with vertical stripes and wainscot line
    fill_rect(f, 0, 0, 160, 92, DARK);
    for x in (0..160).step_by(16) {
        fill_rect(f, x, 0, 5, 66, NAVY);
    }
    fill_rect(f, 0, 66, 160, 2, GOLD);
    // floor planks
    fill_rect(f, 0, 92, 160, 28, WOOD_D);
    for y in (98..120).step_by(7) {
        for x in 0..160 {
            f.put(x, y, c(WOOD));
        }
    }
    for x in (0..160).step_by(23) {
        fill_rect(f, x, 92, 1, 28, SHADOW);
    }

    draw_text_shadow(f, 8, 8, "MOSS MART", GOLD, SHADOW, 1);

    // shelf + bottles
    for (i, rgb) in [RED, CYAN, GREEN, RED, GOLD].iter().enumerate() {
        draw_bottle(f, 9 + i as i32 * 10, 22, *rgb);
    }
    fill_rect(f, 6, 36, 52, 3, WOOD);
    fill_rect(f, 6, 39, 52, 1, SHADOW);

    // shopkeeper behind the counter
    shopkeeper().draw(f, 24, 58, false);

    // counter
    fill_rect(f, 4, 74, 94, 5, WOOD);
    fill_rect(f, 4, 74, 94, 1, LIGHT);
    fill_rect(f, 4, 79, 94, 14, WOOD_D);
    for x in (10..96).step_by(14) {
        fill_rect(f, x, 80, 1, 12, WOOD);
    }
    fill_rect(f, 4, 90, 94, 1, SHADOW);
    draw_text_shadow(f, 38, 82, "OPEN", GOLD, SHADOW, 1);

    // menu panel
    let px = 102;
    let py = 18;
    fill_rect(f, px, py, 56, 92, NIGHT);
    outline(f, px, py, 56, 92, LIGHT);
    let head = "SHOP";
    let hw = text_width(head, 1) as i32;
    draw_text(f, px + (56 - hw) / 2, py + 5, head, GOLD, 1);
    for (i, (name, price)) in SHOP_ITEMS.iter().enumerate() {
        let iy = py + 22 + i as i32 * 24;
        let selected = s.shop_index == i;
        if selected {
            triangle_right(f, px + 4, iy + 1, 3, GOLD);
        }
        let name_color = if selected { GOLD } else { LIGHT };
        draw_text(f, px + 12, iy, name, name_color, 1);
        let price_text = format!("{price}G");
        let pw = text_width(&price_text, 1) as i32;
        draw_text(f, px + 52 - pw, iy + 9, &price_text, if selected { WHITE } else { STEEL }, 1);
    }
    let coins_text = format!("COINS {}", s.coins);
    draw_text(f, px + 4, py + 76, &coins_text, WHITE, 1);
    if s.has_shield {
        draw_text(f, px + 4, py + 84, "SHIELD OWNED", CYAN, 1);
    }

    // footer / message bar
    fill_rect(f, 0, 110, 160, 10, NIGHT);
    fill_rect(f, 0, 110, 160, 1, DARK);
    let msg = s.shop_msg.as_deref().unwrap_or("ENTER:BUY  ESC:EXIT");
    let mw = text_width(msg, 1) as i32;
    let is_msg = s.shop_msg.is_some();
    draw_text(f, (160 - mw) / 2, 112, msg, if is_msg { GOLD } else { LIGHT }, 1);
}

/// Render the complete low-resolution frame for a game state.
fn render_state(s: &GameState) -> Frame {
    let mut f = Frame::filled(SCREEN_W, SCREEN_H, c(NIGHT));
    match s.mode {
        Mode::Title => draw_title(&mut f, s),
        Mode::Play => draw_play(&mut f, s),
        Mode::Shop => draw_shop(&mut f, s),
    }
    f
}

/// Touch an unused helper so the `now_rfc3339` import stays honest for future
/// debug logging (kept for adapters that timestamp snapshots).
#[allow(dead_code)]
pub fn utc_now() -> String {
    now_rfc3339()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn frame_of(game: &mut DemoGame) -> Frame {
        game.read_frame(FrameView::Raw).unwrap().to_frame().unwrap()
    }

    fn tap(game: &mut DemoGame, key: &str, settle: u32) {
        game.send_input(InputEvent::tap(key)).unwrap();
        game.step_frame(settle).unwrap();
    }

    #[test]
    fn title_then_enter_starts_the_game() {
        let mut g = DemoGame::new();
        let title = frame_of(&mut g);
        tap(&mut g, "Enter", 2);
        let play = frame_of(&mut g);
        assert_ne!(title, play);
        assert_eq!(g.state.mode, Mode::Play);
        assert_eq!(g.state.tick, 2);
    }

    #[test]
    fn save_and_load_restore_exact_frames() {
        let mut g = DemoGame::new();
        tap(&mut g, "Enter", 1);
        g.save_state("start").unwrap();
        let before = frame_of(&mut g);
        g.send_input(InputEvent::key_down("ArrowRight")).unwrap();
        g.step_frame(30).unwrap();
        g.send_input(InputEvent::key_up("ArrowRight")).unwrap();
        tap(&mut g, "Space", 20);
        let moved = frame_of(&mut g);
        assert_ne!(before, moved);
        g.load_state("start").unwrap();
        assert_eq!(frame_of(&mut g), before);
        assert_eq!(g.state.mode, Mode::Play);
        assert!(!g.state.player.facing_left);
        assert!(g.load_state("missing").is_err());
    }

    #[test]
    fn same_inputs_same_frames() {
        let mut a = DemoGame::new();
        let mut b = DemoGame::new();
        for g in [&mut a, &mut b] {
            tap(g, "Enter", 1);
            g.send_input(InputEvent::key_down("ArrowRight")).unwrap();
            g.step_frame(15).unwrap();
            g.send_input(InputEvent::key_up("ArrowRight")).unwrap();
            g.step_frame(3).unwrap();
        }
        assert_eq!(frame_of(&mut a), frame_of(&mut b));
        assert_eq!(a.state.tick, b.state.tick);
    }

    #[test]
    fn walking_right_reaches_sign_and_dialog() {
        let mut g = DemoGame::new();
        tap(&mut g, "Enter", 1);
        g.send_input(InputEvent::key_down("ArrowRight")).unwrap();
        g.step_frame(11).unwrap(); // x 16 -> 38, center 44: by the sign (43)
        g.send_input(InputEvent::key_up("ArrowRight")).unwrap();
        assert!(g.state.near(SIGN_CX, 11));
        tap(&mut g, "Enter", 2);
        assert!(g.state.dialog.is_some());
        tap(&mut g, "Enter", 2);
        tap(&mut g, "Enter", 2);
        tap(&mut g, "Enter", 2);
        assert!(g.state.dialog.is_none());
    }

    #[test]
    fn chest_coins_shop_flow() {
        let mut g = DemoGame::new();
        tap(&mut g, "Enter", 1);
        // Teleport-ish: walk right to the chest (x 100..112).
        g.send_input(InputEvent::key_down("ArrowRight")).unwrap();
        g.step_frame(42).unwrap(); // x 16+84=100
        g.send_input(InputEvent::key_up("ArrowRight")).unwrap();
        assert!(g.state.near(CHEST_CX, 13), "x={}", g.state.player.x);
        tap(&mut g, "Enter", 3);
        assert!(g.state.chest_opened);
        assert_eq!(g.state.coins, START_COINS + CHEST_GOLD);
        tap(&mut g, "Enter", 3);
        tap(&mut g, "Enter", 3);
        assert!(g.state.dialog.is_none());
        // Walk to the door: x 100 -> 129 needs 15 ticks (unless wall/edges)
        g.send_input(InputEvent::key_down("ArrowRight")).unwrap();
        g.step_frame(15).unwrap();
        g.send_input(InputEvent::key_up("ArrowRight")).unwrap();
        assert!(g.state.near(DOOR_CX, 13), "x={}", g.state.player.x);
        tap(&mut g, "Enter", 2);
        assert_eq!(g.state.mode, Mode::Shop);
        tap(&mut g, "Enter", 2); // buy potion (3 coins)
        assert_eq!(g.state.potions, 1);
        assert_eq!(g.state.coins, START_COINS + CHEST_GOLD - 3);
        tap(&mut g, "ArrowDown", 2);
        assert_eq!(g.state.shop_index, 1);
        tap(&mut g, "Enter", 2); // shield 6 coins: 6 left -> 0
        assert!(g.state.has_shield);
        tap(&mut g, "Escape", 2);
        assert_eq!(g.state.mode, Mode::Play);
    }

    #[test]
    fn overlay_roundtrip_presents_hd() {
        let mut g = DemoGame::new();
        let raw = frame_of(&mut g);
        let w = raw.width;
        let h = raw.height;
        let hd = Frame::filled(w * 2, h * 2, [0, 0, 0, 0]);
        let entries = vec![hrc_protocol::OverlayEntry {
            hash: "0".repeat(32),
            png: base64::Engine::encode(
                &base64::engine::general_purpose::STANDARD,
                hrc_core::io::encode_png(&hd).unwrap(),
            ),
        }];
        let accepted = g
            .inject_overlay(WireOverlay {
                tile_size: 16,
                scale: 4,
                entries,
            })
            .unwrap();
        assert_eq!(accepted, 1);
        let present = g.read_frame(FrameView::Present).unwrap().to_frame().unwrap();
        assert_eq!((present.width, present.height), (w * 4, h * 4));
        assert!(g.read_frame(FrameView::Present).is_ok());
        assert!(g.inject_overlay(WireOverlay { tile_size: 0, scale: 4, entries: vec![] }).is_err());
    }
}
