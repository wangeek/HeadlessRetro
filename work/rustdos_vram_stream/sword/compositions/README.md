# 完整 HD 帧合成（Render Plan 下游）

`compose_frame.py` 用 `render_plan/` 的每像素最后 owner，从 HD registry 选择层，
按 owner mask 把每层的 **原生分辨率 owner 像素** 扩展为 9×9 像素格后放到 canvas。
它不按 occurrence 列表重放原始写入，因此不会把已被覆盖的像素重新画出来。

## 已合成

| 状态 | 时间 | palette | 层 | 结果 |
|---|---:|---|---|---|
| `243000014` | 8.100 s | `pal_3dc1427ad5cb` | linear sequence 20,224 px + rect 43,776 px | `frame_243000014__pal_3dc1427ad5cb.png` |
| `404999993` | 13.5 s | `pal_96dadc741bd7` | linear sequence 18,612 px + rect 43,693 px + write8 1,612 px + write8 83 px | `frame_404999993__pal_96dadc741bd7.png` |

两者都是 2880×1800。各自 `.json` 是 `manifest`：
- `owner_file`：`render_plan/owners/<icount>.i16.z`
- `layer_groups`：每层的 `variant_id/occurrence` 或 `sequence_id`、可见像素数、HD 路径
- `verification`：校验了 64,000 个 native 像素，mismatch=0

13.5s 最终帧的层：

1. `screen_sequences/hd9/seq_0baa9bed2264__pal_96dadc741bd7.png` → 18,612 px（linear layer）
2. `memory_assets/hd9/mb_c8273455ee9e__pal_96dadc741bd7.png` → 43,693 px（288×152 rect）
3. `memory_assets/hd9/mb_eb93c8e616da__pal_96dadc741bd7.png` → 1,612 px（write8）
4. `memory_assets/hd9/mb_c8a8921d9042__pal_96dadc741bd7.png` → 83 px（16×16 write8）

其中第 2、3 个 HD 在 catalog 初始产物里没有该调色板（catalog 只按 occurrence 调色板
生成）；composer 在首次需要时按需渲染，写入 `hd_renders_extra.jsonl`，随后
`build_hd_registry.py` 把它们并入 `hd_renders.jsonl`。variant 身份未改。

## 边界

- 当前 composer 要求 `unowned_pixels == 0`；窗口早期（243000014 之前）需要另加
  帧 baseline/之前状态 HD。当前只合成了上述两个完整状态。
- 每一层的 HD 仍是 ScaleFX 9× 的一种实现；换后端只需要改 registry 选择，
  `render_plan` 的 owner 编号、variant、occurrence 均不变。
- 本合成是按 owner mask 的像素块层叠，不是把整画面再次整帧 ScaleFX；因此它验证的是
  “可见块可被精确贴回 + 覆盖已去除”，不是最终画质最优方案。整帧 ScaleFX 仍可作 baseline。
