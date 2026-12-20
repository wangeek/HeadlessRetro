# Live 增量 block-HD（原型）

`live_render.py` + `live_view.py` 是从 emulator 环境变量文件到独立 HD 窗口的
**文件 watch** 路径。它**不启动 rust-dos**，**不调用 debug HTTP**，**不抓屏**，
也没有 Capture 阶段。rust-dos 的窗口由用户自己正常打开并操作。

## 一键启动（推荐手工试）

双击本目录的 `start_live.bat`。它做这些事情：

1. 新建独立运行目录 `live_runs/run_<时间戳>/`，设置
   `HRC_IMAGE_LOG` / `HRC_VRAM_STREAM` / `HRC_PALETTE_BINLOG` / `HRC_CONTENT_DUMP`；
2. 用最小化控制台启动 `live_render.py --follow`（带 `--seed-root sword`，
   复用已有 block/sequence HD）；
3. 打开 `live_view.py` 的独立 Tk 窗口（初始显示 waiting，等第一张 HD 图）；
4. 用正常实时参数启动 rust-dos 的 SWORD 窗口：
   `--no-config -d work\sword\rustdos\c --cycles 30000 --audio-output null --no-run-lock`；
   **不用 `--deterministic`，不用 `--debug-server`，不抓屏。**

它会开三个窗口：rust-dos（玩这里）、HRC live-view（看 2880×1800 HD）、
最小化的 HRC live-render 控制台（看日志/报错）。关闭 live-view 不影响游戏。
`live_render` 会一直 follow，直到你在它控制台里 Ctrl+C / 关闭窗口；每次运行的输入
输出都在 `live_runs/run_*/` 下，不会和旧 run 混淆。

一次实际启动冒烟：批处理成功拉起三个进程；live-view 窗口标题显示
`HeadlessRetro HD Live | source 2880x1800 | icount ... | ... fps`；
rust-dos 正常启动；在无人操作、只停在开头的短窗口内已经写出了 10 个 HD 帧。

## 启动

流程是三个进程：

```
用户自己的 rust-dos 窗口
   │ 环境变量写出的追加文件
   ▼
live_render.py --follow  （catalog + owner + block HD 增量状态机）
   │ live_out/frames/latest.png（原子写）、live_index.jsonl
   ▼
live_view.py --hd-dir live_out  （独立 Tkinter 窗口，只 watch HD PNG）
```

在启动 rust-dos 的同一环境里设置（路径按实际改）：

```powershell
$in = 'D:\Lab\HeadlessRetro\work\rustdos_vram_stream\live_in'
$env:HRC_IMAGE_LOG      = "$in\states.jsonl"
$env:HRC_VRAM_STREAM    = "$in\vram.bin"
$env:HRC_PALETTE_BINLOG = "$in\palette.bin"
$env:HRC_CONTENT_DUMP   = "$in\content"
# 然后用你自己的正常 rust-dos 命令/窗口启动（不需要 --deterministic，也不用 --debug-server）
```

先开两个独立终端（`--prefix` 为空时文件名就是上面的 `states.jsonl` 等）：

```powershell
python work\rustdos_vram_stream\live_render.py `
  --input-dir  $in `
  --out-dir    D:\Lab\HeadlessRetro\work\rustdos_vram_stream\live_out `
  --follow
```

```powershell
python work\rustdos_vram_stream\live_view.py `
  --hd-dir D:\Lab\HeadlessRetro\work\rustdos_vram_stream\live_out
```

可选 `--seed-root work\rustdos_vram_stream\sword` 复用之前离线目录中相同的
`(variant_id,palette_id)` HD，不会改变身份。可选 `--compose-all` 是回归/测试用；
实时默认是 **latest-wins**（一次 poll 读到多个 state 时只合成最新画面）。

## Live 增量算法（不是整帧 ScaleFX）

长期状态：
- `native_index[64000]`、`owner[64000]`、`palette`
- 只追加的 `variants` / `occurrences`（`variant_id` 与离线一样按 payload+mask hash）
- 未完成 linear sequence 缓冲
- block/sequence HD cache

每个 state：
1. 施加 `HRC_VRAM_STREAM` 到 native buffer，更新 palette。
2. 用与离线 `build_blocks` / `build_write8_overlays` **同一实现**抽出该 state 的
   `rect` / `linear` / `write8`；计算 `variant_id`，追加 catalog 与 occurrence。
3. 用与离线 `build_render_plan` 同一事件→occurrence 映射更新 `owner`；
   被覆盖的 occurrence 不从 catalog 删除。
4. 累积 linear 片段；当它覆盖 `[0,64000)` 时得到完整 320×200 sequence 及它的
   palette HD。未完成时不伪造矩形方块。
5. 可见 occurrence = owner 计数。只对可见的 `(variant_id, palette_id)` 查/生成
   HD；新内容走同一个 ScaleFX backend，命中缓存时不再调用。
6. **增量合成 2880×1800**：
   - palette 未变：只把 owner 变化的 native 像素从自己的层 HD 复制 9×9 tile；
   - palette 改变/新 sequence 完成/第一帧：按 owner 从可见 block/sequence HD 全量拼一次；
   - 其余像素保留上次 canvas。
7. `frames/latest.png` 由临时文件 atomic rename；`frames/frame_<ic>__<pal>.png` 是
   同 inode hardlink；`owners/<ic>.i16.z` 保存 owner map；`live_index.jsonl` 记录
   `icount/palette/visible_owner_count/compose_ms`。

`live_view.py` 只监视 `frames/latest.png` 的 mtime/inode，用 Tkinter + Pillow 更新
窗口；默认等比 fit 到屏幕（可 `--no-fit`）。标题显示 icount 与实际 fps。

## 本轮验证（开发文件名为 sword_v13，从 icount 15 的完整文件开始）

- 完整文件 replay（不指定窗口）：`states_seen=664, states_graphics=411,
  variants=327, occurrences=633, sequences=3`；owner 覆盖 64,000。
- 离线 window 的 79 个 variant 全部是 live 327 个 variant 的子集。
- live 与离线 `render_plan` 共同覆盖的 231 个“离线已完整覆盖”状态：
  把 occurrence 索引映射回 `variant_id` 后，**231/231 个状态逐像素 owner 完全一致**。
- 最终 13.5s 帧 `live_test_out/frames/latest.png` 与离线
  `sword/compositions/frame_404999993__pal_96dadc741bd7.png` **逐像素相等**。
- `--compose-all` 回归：504 张 2880×1800，合成时间（含 HD 生成、PNG/owner 写盘）
  中位 **187 ms**、平均约 **4.5 帧/s**；这是从 0 到 13.5s 的 664 个状态 / 504 个
  qualifying 状态的总处理时间约 120s。
- 一次 poll 读到全部文件（latest-wins）时：只出 1 帧（最后状态），9.4s 完成。
- `test_live_follow.py`：先开 `live_render --follow`，再分三批发 append 文件；
  得到 5 个最新帧 `[46499999, 165299993, 213299993, 338399993, 404999993]`，
  最终帧仍与离线相等；`live_view --timeout-ms 1500` 冒烟退出码 0。

汇总见 `LIVE_VALIDATION.json`。测试输出（`live_test_out/`, `live_follow_out/`,
`live_coalesce_out/`）是本地大目录，不建议作为源码提交；它们可由上面的命令重建
（或传 `--seed-root sword` 复用 HD）。

## 已知范围

- 当前 stream 插桩只记录 mode-13h 线性 320×200 的 `Store8/Copy/Fill`；
  其他显示模式/系统 boot 文本画面在出现有效 stream 前 GUI 显示 waiting。
- `owner==-1` 区域保持黑色/上一帧（没有整帧 ScaleFX fallback）。
- `HRC_IMAGE_LOG` 的 `changed_pixels` 等字段只用于触发/筛选；真正显示来源是
  `HRC_VRAM_STREAM + palette + content` 重建的 block/sequence。
- 性能不是 60fps 承诺；411 个 graphics 状态/504 帧的完整回放约 2 分钟（本轮机器）。
  原因是块内仍然做 numpy 遮罩和 2880×1800 PNG 写盘；不是整帧 ScaleFX。
- `linear` sequence builder 仅处理从 0 连续覆盖 64000 字节的完整整屏；不完整
  或异常的 linear 会 pending 不上色（当前数据 3 组均完整）。
