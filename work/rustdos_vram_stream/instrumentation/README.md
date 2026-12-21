# rust-dos VRAM 写入探针（源码快照）

`D:\Lab\_tools\rust-dos-src` 是上游源码拷贝，本身没有 `.git`。这里保存本轮
实际编译并运行过的 6 个改动源文件，保证本仓库能追溯这些探针来自哪里。

快照文件（相对 `rust-dos-src/`）：

- `src/image_probe.rs`：新增。`VramOp` 有序队列；计数 dirty/write/palette；
  write_8 原始 `(offset,value)`、copy content hash、可选 content dump。
- `src/main.rs`：`HRC_IMAGE_LOG` JSONL、`HRC_IMAGE_BINLOG` copy stream、
  `HRC_VRAM_STREAM` 有序 VRAM stream、`HRC_PALETTE_BINLOG` DAC 快照、
  `HRC_CONTENT_DUMP`；以及 `changed_pixels` / diff bbox。
- `src/bus.rs`：在 `move_to_vga` / `fill_vga` / `write_planes_plainly` 的
  mode-13 linear 写入处记录 `VramOp`；`write_8` VGA 分支记录 Store8；
  去除 copy log 每个区间 256 条的截断。
- `src/video/vga.rs`：dirty/full/rows 计数；DAC 0x3C9 写计 palette_writes。
- `src/bus/video_bus.rs`：`charge_video_writes` 的 video_write 计数。
- `src/lib.rs`：注册 `image_probe` 模块；为 rustc 1.94 加
  `#![feature(if_let_guard)]` 兼容（完整构建还需要 `RUSTC_BOOTSTRAP=1`）。

不是完整源码树：其余文件沿用 `D:\Lab\_tools\rust-dos-src` 的上游版本。
完整构建在 `D:\Lab\_tools\rust-dos-src` 下执行：

```powershell
$env:CARGO_TERM_PROGRESS_WHEN='never'
$env:RUSTC_BOOTSTRAP='1'
$env:LIB='D:\Lab\_tools\SDL3-devel\SDL3-3.4.20\lib\x64;' + $env:LIB
cargo build --bin rust-dos --no-default-features --features sdl --ignore-rust-version
Copy-Item 'D:\Lab\_tools\SDL3-devel\SDL3-3.4.20\lib\x64\SDL3.dll' 'target\debug\SDL3.dll' -Force
```

运行时环境变量（见 `run_sword_capture.py`）：
`HRC_IMAGE_LOG`, `HRC_IMAGE_BINLOG`, `HRC_VRAM_STREAM`, `HRC_PALETTE_BINLOG`,
`HRC_CONTENT_DUMP`。有序 stream 的记录格式见 `../sword/memory_assets/README.md`。

Additional mode-independent **display frame** stream: `HRC_FRAME_BINLOG` appends
records `icount:u64, width:u32, height:u32, rgba_len:u32, rgba` for changed
composed frames (inside the `HRC_IMAGE_LOG` block). `HRC_FRAME_MIN_MS` throttles
the snapshots. This covers EGA (RICHW 640×350) and planar VGA (CMDJ2 after
TITLE), where `HRC_VRAM_STREAM`'s linear mode13 writes stop. It is a display
snapshot, not a reconstruction of planar VRAM memory blocks.

## Planar snapshot: `HRC_PLANE_BINLOG`

Set `HRC_PLANE_BINLOG=<path>` together with `HRC_FRAME_BINLOG`. On the same
display-present tick and with the same `HRC_FRAME_MIN_MS` throttle, whenever
`video_mode == Graphics320x200` it appends a raw four-plane VRAM snapshot plus
the latched display registers and DAC palette. Record layout (little endian):

| bytes | field |
|---:|---|
| 8 | `icount` u64 |
| 4 | `canvas_w` u32 (display frame width, 640 here) |
| 4 | `canvas_h` u32 |
| 4 | `src_w` u32 (native width, 320) |
| 4 | `src_h` u32 (native height, 200) |
| 4 | `latched_start_addr` u32 |
| 4 | `display_address_mask` u32 |
| 2 | `stride` u16 (bytes per plane per scanline, 80) |
| 2 | `split` u16 (`split_row()`) |
| 1 | `pan` u8 (`pixel_panning()`) |
| 1 | `split_pan` u8 |
| 1 | `dac_mask` u8 |
| 1 | `dac_8bit` u8 |
| 4 | `plane_size` u32 (65536) |
| 768 | raw DAC palette (256 × RGB) |
| 4 × `plane_size` | the four VGA planes (`vram_graphics`) |

This is the **intermediate path**: a raw memory snapshot at present time, not
write-mode decoding. The Python decoder in
`work/lazy_router/run_plane_diff.py` reconstructs the 256-colour planar index
image exactly as `render_graphics_mode` does (`plane = px & 3`,
`offset = (row + (px >> 2)) & mask`, with latched start/pan/split and 6-bit
DAC) and reproduces the display frame. On the CMDJ2 replay it matched
**308 / 308** `HRC_FRAME_BINLOG` frames exactly. `start_addr` took two values
(0 and 17600) and changed 23 times; that is why the latched start address is
part of the record.
