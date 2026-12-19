# SWORD 6000–13500 ms：内存 block 资产表（sword_v13）

这份资产表完全由 **写显存之前的内存写入流** 构建。它不读取 SFM/CMP、
`assets/SWORD` 或任何磁盘资源；唯一的输入是带 `HRC_*` 插桩的 rust-dos
在一次 `GAME.EXE` 运行里写出的日志。

## 1. 数据源与本轮结果

| 文件 | 内容 |
|---|---|
| `../sword_v13.jsonl` | 每个日志区间的状态、计数与渲染 diff |
| `../sword_v13_vram.bin` | 有序的 VRAM 写入流：write_8 `(offset,value)` + RAM→VRAM copy |
| `../sword_v13_palette.bin` | 调色板变化时的 DAC 256×3 快照 |
| `../content/` | 每次 copy 时从 RAM 读到的原始字节（按 FNV hash+len 命名） |

- 分析窗口：`icount 180,000,000–405,000,000`，按 30,000 cycles/ms 即约
  **6000–13500 ms**；窗口内 349 个 `HRC_IMAGE_OP` 状态。
- 窗口内 stream 共 **5,887,767** 个事件：
  **5,877,429** 个 write_8 原始写入 + **10,338** 个 copy 调用。
- 重建验证：窗口内所有渲染过画面变化的 **86/86** 个状态，用 stream 重建
  的 320×200 原生帧调色板差值，与 emulator 记录的 `changed_pixels / 4`
  **完全一致**（0 个 mismatch）。见 `stream_validation.json`。
- 整个 stream 共 411 个非空记录（含 6 秒之前），593 万个事件。

写入流二进制记录格式（`sword_v13_vram.bin`，little-endian）：

```
record = icount:u64, count:u32, count × event
event tag 1: tag:u8, offset:u32, value:u8
event tag 2: tag:u8, src:u64, dst:u32, len:u32, fnv1a64:u64
event tag 3: tag:u8, offset:u32, len:u32, unit:u8, value:u32
```

本窗口没有 tag 3；tag 1 就是这一轮接上的 `write_8 (offset,value)` 原始流。

## 2. 资产表文件

| 文件 | 说明 |
|---|---|
| `variants.jsonl` | 每个 variant 一行：`variant_id`、shape、尺寸、mask hash、出现/状态数、调色板 id、HD 路径 |
| `occurrences.jsonl` | 每个 block occurrence 一行：`variant_id`、icount、约 ms、state_index、dest、palette、HD 路径 |
| `asset_table.csv` | variant 级简表（79 行） |
| `native_index/*.bin` | 调色板无关的块内容：`<HH width,height>` + `w*h` 字节 mask + `w*h` 字节 index payload |
| `native_rgba/` | 按某次出现时的调色板渲染的原生 RGBA（透明处 α=0） |
| `hd9/` | 对应的 **9× ScaleFX** HD RGBA PNG（当前默认后端的产物） |
| `hd_renders.jsonl` | 后端中立的 HD 渲染注册表：`variant_id, palette_id, backend_id, params, path` |
| `hd_backends.json` | 已注册 HD 后端及其参数；当前只有 `scalefx_rs_9x` |
| `summary.json` | 本轮 totals、validation 指针 |
| `stream_validation.json` | stream 重建对帧差验证的结果 |
| `placement_check.json` + `placement_check_185699993.png` | 一个 block 按记录的目的地贴回 9× 帧的检查（只贴该 block，其余区域 nearest 底图） |

## 3. 三类 block（都来自同一有序写入流）

1. **`rect`**：RAM 里紧密排布的 `W×H` 行主序矩形，按屏幕 stride=320 写入；
   跨越多次 copy（行可以被拆成多段），未复制的像素保留为透明 mask。
   85 个 occurrence → **43 个 variant**。
2. **`linear`**：跨越屏幕行的连续 RAM→VRAM 复制段（延续到下一次源/目的不连续为止）；
   17 个 occurrence → **12 个 variant**。它们没有独立的 2-D 矩形裁切；
   这 17 段首尾相接，恰好覆盖 `[0,64000)` 一整屏。详见 §4.1 的
   screen sequence。
3. **`write8`**：没有 CPU copy 源地址的字节写。对每个状态把原始 `(offset,value)`
   流折叠成「该状态写过哪些 offset，以及每 offset 的最后一个 value」的稀疏
   mask block；原始 5,877,429 条写事件仍完整保留在二进制 stream 里。其中：
   - 16×16 区域（offset x=150..165, y=130..145）的 83 像素写入，**212** 个
     状态共享同一最终 mask/value variant；
   - 前半段 town 的稀疏 HUD/过渡写入大多在 216×173 的 bbox 内（约 782 个像素）；
   - 271 个 occurrence → **24 个 variant**。

合计：**373 个 block occurrence → 79 个 variant**。

### 身份与 mask

- `variant_id = "mb_" + sha256(...)[:12]`；`block_hash` 是完整 SHA-256。
- `rect`/`write8` 的 hash 包含 `width,height,mask,payload`；`linear` 包含
  `len,payload`。所以同内容但 mask 不同，或同 mask 但 index 不同，都是不同 variant。
- mask 中的 1 表示该像素来自本 block；透明孔不假造内容。
- `payload` 是 VGA 调色板 index，不是 RGB。RGB/HD 需要 occurrence 的 palette。
- 同一个 block 可以在不同 state、不同 `src_base` 出现；`src_base` 不是身份，
  只是一个出现记录。身份是内容+mask。

## 4. 调色板与 HD

窗口内 349 个状态中统计到 56 个不同 DAC; 与 block occurrence 相关联的有 19 个。
对每个 `rect`/`write8` variant × 它实际出现时的 palette，生成：

- `native_rgba/{variant_id}__{palette_id}.png`
- `hd9/{variant_id}__{palette_id}.png`（ScaleFX-rs 9×）

初始目录生出 **88 个 (variant, palette) 对**，67 个有 2-D mask 的 variant 全部覆盖。
批量合成时又按需补了 **87 个**“同一 block 持续可见但调色板已变”的渲染
（`origin=compose_on_demand`，已并入 `hd_renders.jsonl`），所以当前目录的
`hd9` / `hd_renders.jsonl` 是 **175 个**（88 base + 87 on-demand），全部成功。
`variants.jsonl` 的 `hd` 字段仍是当前 ScaleFX 默认产物的便捷别名；
12 个线性 variant 没有独立矩形 HD（`hd={}`），它们通过 §4.1 的 sequence 覆盖。

### 4.1 12 个 linear variant 的整屏 sequence

17 个 linear occurrence 的 destination 区间依次是 `[0,4096), [4096,8192) …
[61440,64000)`，无重叠、无缺口，合计 64,000 字节。它们不是 12 张独立图，
而是同一次 320×200 screen layer 的流式写入片段：

- `screen_sequences/sequences.jsonl`：`seq_0baa9bed2264`，width=320, height=200，
  17 occurrence、12 variant，first_icount=241500228，last_icount=243000014。
- `screen_sequences/membership.jsonl`：occurrence_index → sequence_id。
- `screen_sequences/native_index/seq_0baa9bed2264.bin`：320×200 index snapshot
  （与 block 的 `native_index` 同格式：`<HH` + mask + payload）。
- `screen_sequences/hd9/seq_0baa9bed2264__<palette>.png`：**27 个调色板**下的
  2880×1800 9× HD；调色板集合来自该 sequence 成员可见的所有状态
  （包括 sequence 尚未写完、只有部分 linear 可见的状态）。
- 12 个 linear variant 本身保持 `shape=linear`、`hd={}`；它们的 2-D HD 与回贴
  通过 sequence 获得，不再把线性字节流硬切成假的矩形。

为什么 palette 单独挂：同一块 index 内容在淡入淡出时会经由不同 DAC 呈现，
所以不能把 index 资产的身份和它某一次的调色板渲染混成一个唯一颜色。

## 5. 回贴检查

`placement_check_185699993.png`：使用 `icount=185699993` 的 176×144 block
（`mb_139672c4e4b8`）对应的 `hd9/mb_139672c4e4b8__pal_04d54d919768.png`，
按 occurrence 的 `dest_x=23,dest_y=5` ×9 贴到 2880×1800 画布。
其余区域只是把该状态原生帧 nearest 放大，不是 HD 底图；这是用于证明几何对齐的检查图，
不是完整 HD 管线输出。opaque HD 像素 2,052,097 个，贴回后逐一相等，0 mismatch。

## 6. 复现

从仓库根目录依次运行（`D:\Lab\HeadlessRetro`）：

```powershell
python work\rustdos_vram_stream\run_sword_capture.py      # 启动 GAME.EXE，采 sword_v13.*
python work\rustdos_vram_stream\validate_stream.py         # 86/86 像素渲染验证
python work\rustdos_vram_stream\build_memory_assets.py     # 本目录（含 HD）
python work\rustdos_vram_stream\build_hd_registry.py       # hd_renders.jsonl + hd_backends.json
python work\rustdos_vram_stream\build_render_plan.py       # 独立 Render Plan 层
python work\rustdos_vram_stream\build_linear_sequences.py  # linear 17 段 → 整屏 sequence HD
python work\rustdos_vram_stream\compose_frame.py           # 最终状态完整 9× HD 帧
python work\rustdos_vram_stream\compose_batch.py            # 330 个 plan 状态（含 baseline）
python work\rustdos_vram_stream\build_hd_registry.py       # 合并按需补渲染的 HD
python work\rustdos_vram_stream\make_contact_sheet.py     # contact_sheet_top.png
python work\rustdos_vram_stream\make_placement_demo.py    # placement check
```

## 7. 未做的事（避免把这一轮说过头）

- 还没有给 block 起游戏语义名（`F00`、人物、地图等）；这轮是内存来源的
  **block/variant/occurrence/HD** 表，不是语义对象分类。
- `write8` 表里折叠的是每个状态最后一次 value；中间重复覆盖的完整历史仍在
  `sword_v13_vram.bin`，没有丢。
- 12 个 `linear` variant 已并入 `seq_0baa9bed2264` 整屏 layer，并获得 27 个
  调色板的整屏 HD（见 §4.1）；没有给它们各自制造假的矩形 HD。
- 已用 Render Plan 批量合成全部 **330** 个 plan 状态（2880×1800 HD）；
  232 个完整覆盖状态只用 owner 可见 block/sequence HD，98 个早期状态用整帧
  ScaleFX baseline + owned block overlay。逐 native 像素校验 0 mismatch；
  详见 `../compositions/README.md`、`batch_validation.json`。

## 8. 与 Render Plan、HD 后端的边界

- `../render_plan/` 是独立的 last-writer visibility 层（只读这里的数据）。
  它把 373 个 occurrence 解析成 330 个状态的每像素最终 owner；被覆盖的
  occurrence/variant 不会从本目录删除。本目录的身份与 occurrence 定义不因
  visibility 优化改变。
- HD 产物是派生注册表：`hd_renders.jsonl` 每行按
  `(variant_id, palette_id, backend_id, params, path)` 记录一次渲染；
  `hd_backends.json` 描述后端。`variants.jsonl` 里的 `hd` 字段只是当前
  ScaleFX 的便捷别名，不参与 identity。
- 换算法/调质量/测速度时新增 backend 和 render 行即可，不改 `variant_id`、
  `occurrence_index` 或 render plan 的 owner 编号。
