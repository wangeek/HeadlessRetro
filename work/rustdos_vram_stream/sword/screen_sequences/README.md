# Screen sequences（linear fill → 2-D layer）

12 个 `linear` variant / 17 个 occurrence 没有各自的 2-D crop：它们的 destination
区间连续覆盖 `[0,64000)` 一次，构成一次 320×200 的整屏填充。`build_linear_sequences.py`
把这 17 段合并成一个 `screen_sequence`，而不是伪造 12 个矩形 HD。

- `sequences.jsonl`：sequence 元数据与 palette→HD 映射
- `membership.jsonl`：occurrence_index → sequence_id
- `native_index/<seq>.bin`：`<HH width,height>` + mask(64000) + payload(64000)
- `native_rgba/<seq>__<pal>.png`：按状态调色板渲染的 320×200
- `hd9/<seq>__<pal>.png`：9× ScaleFX，2880×1800；该 sequence 成员可见的所有
  27 个 palette 全部有（包含写完之前只显示部分 linear 填充的那个状态）
- `hd_renders.jsonl`：这 27 个 HD 的后端中立的渲染记录

`seq_0baa9bed2264`：first_icount=241500228，last_icount=243000014，17 occurrences /
12 variants，64000 bytes。Linear 层在 13.5s 最终帧仍占 18,612 / 64,000 像素
（29.1%），所以不能丢弃；它由本 sequence 的整屏 HD 提供这部分的 HD 像素。

重建：`build_linear_sequences.py` 需要 `memory_assets/native_linear/`（每个 linear
variant 的原始 payload）与已完成的分析窗口 `render_plan/plans.jsonl`（用来找
sequence 完成后仍可见的调色板）。
