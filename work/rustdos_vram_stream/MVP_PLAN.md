# HeadlessRetro 工程化 MVP 方案 v0.3（讨论稿）

> 状态：方案评审稿，不含实现变更。范围为“把已有实验串成可重复的一键离线流水线”，
> 不扩展语义命名、不接实时 overlay、不做前端。
>
> **v0.2 新增目标（用户要求）**：用户用正常 rust-dos 窗口从游戏开头亲手玩时，
> MVP 同时打开另一个窗口，以尽可能高的刷新率显示最新的 **2880×1800 HD 帧**。
> 这条 Live Mirror 路径是独立的观察/展示通道，不改变离线资产目录与 Render Plan 的边界。
>
> **v0.3 修正（用户要求）**：Live 第一版就要复用离线 **catalog + render_plan +
> block-HD** 的增量算法；整帧 ScaleFX 不属于起点（那等同于 shader 插件）。

## 1. 现状：软件、包、二进制

### 1.1 模拟器：rust-dos（本地探针 fork）

- 上游：`dividebysandwich/rust-dos`，`rust-dos 1.10.2`，edition 2024，
  许可证 `GPL-2.0-or-later`。
- 源码位置：`D:\Lab\_tools\rust-dos-src`（**没有 .git**）。本轮改动快照见
  `work/rustdos_vram_stream/instrumentation/rust-dos-src/`。
- 工具链：`rustc 1.94.0` / `cargo 1.94.0`；上游要求较新，当前用
  `RUSTC_BOOTSTRAP=1`、`#![feature(if_let_guard)]`、`--ignore-rust-version` 编译。
- 构建命令：
  ```
  cargo build --bin rust-dos --no-default-features --features sdl --ignore-rust-version
  ```
  依赖 SDL3 3.4.20 的 `SDL3.lib`/`SDL3.dll`。运行时 `SDL_VIDEO_DRIVER=dummy`、
  `--audio-output null`，不依赖真实窗口/声卡。
- 当前二进制：`D:\Lab\_tools\rust-dos-src\target\debug\rust-dos.exe`（约 126 MB，
  **debug** 构建）。MVP 可以先继续用 debug，后续再做 release + feature gate 的构建。
- 启动参数见 `run_sword_capture.py`：
  `--no-config -d <game-dir> --debug-server 127.0.0.1:PORT --deterministic
   --cycles 30000 --start-time ... --no-run-lock`。
- 探针开关通过环境变量：`HRC_IMAGE_LOG`、`HRC_VRAM_STREAM`、
  `HRC_PALETTE_BINLOG`、`HRC_CONTENT_DUMP`、`HRC_IMAGE_BINLOG`。

### 1.2 ScaleFX

- `scalefx-rs 0.1.0`，作者 chrishulbert（README 引用
  `github.com/chrishulbert/scalefx-rs`），CPU 实现，不是 GPU shader；
  原始 shader 算法归 Sp00kyFox。
- 依赖只有 `png 0.18.0`；edition 2024。
- CLI：`scalefx-rs in.png out.png`。`main.rs` 读取 RGBA8 PNG，调用两次
  `scale3x` 得到 **9×**，再写 RGBA PNG。它处理的像素是 `0xRRGGBBAA`。
- 本机二进制：`work/upscale_methods/scalefx-rs/target/release/scalefx-rs.exe`
  （378,880 字节，SHA-256 `AD391DAA...85736C`）。
- 源码拷贝在 `work/upscale_methods/scalefx-rs/` 和
  `scripts/upscale_lab/scalefx-rs/`；**拷贝里没有发现 LICENSE 文件，
  Cargo.toml 也没有 license 字段**，分发前必须核实上游许可。
- 当前用途：block/sequence native RGBA → 9× HD；一次调用一个文件。

### 1.3 编排与数据处理

- Python 3.11.14；`numpy 2.4.6`、`Pillow 12.3.0`；其余是标准库
  （`http.server`/`urllib`、`subprocess`、`json`、`zlib`、`struct`）。
- 现有脚本（均在 `work/rustdos_vram_stream/`，不是正式包，没有 `pyproject.toml`/
  `requirements.txt`）：
  - `run_sword_capture.py`：启动/驱动 rust-dos，产出原始文件
  - `validate_stream.py`：写入流重建验证
  - `build_memory_assets.py`：variant/occurrence 目录
  - `build_render_plan.py`：last-writer owner
  - `build_linear_sequences.py`：linear → 整屏 sequence
  - `build_hd_registry.py`：HD 后端注册表
  - `compose_frame.py` / `compose_batch.py`：单状态/批量合成
  - `make_contact_sheet.py` / `make_placement_demo.py`：检查图
- 当前结果规模：79 variant / 373 occurrence / 330 plan 状态 / 330 张
  2880×1800 HD 帧 / 175 block HD + 27 sequence HD。
- 当前没有数据库、没有常驻服务、没有依赖锁定；这些是 MVP 要补的工程点。

### 1.4 GPU worker（可选，不是当前流水线依赖）

- `hrc-worker 0.1.0`，protocol 1，运行在 `172.17.10.17:8787`，
  Python 标准库 `ThreadingHTTPServer`。
- `GET /health`：后端能力；当前 `vtracer`/`xbrz`/`scalefx`/
  `sam3_litetext` available；官方 `sam` 不可用。
- `POST /compile`：base64 PNG → base64 HD PNG；字段 `raw_png`、`scale`、
  `backend`、可选 `prompt` 等；返回 `ok`、`hd_png`、`width`、`height`、
  `backend`、`matte`、`timings_ms`。
- `POST /sam3/matte`：`protocol:1, image_png, prompt, threshold, mask_threshold,
  max_masks` → masks {score,bbox,area,mask_png}。
- 当前本机内存 block 管线**不调用 worker**。MVP 不把它作为依赖；以后作为
  可选 HD 后端/SAM 后端即可。

## 2. 当前通讯协议

### 2.1 控制面：rust-dos debug HTTP（本机）

驱动脚本不是改代码/插桩内存，而是通过 rust-dos 自带的 debug server：
`--debug-server 127.0.0.1:PORT`。**全部是 HTTP + JSON（或 PNG），没有消息队列、
WebSocket 依赖。**

1. `POST /api/control/resume  {"until_ms": N}`  
   → `{"ok": true, "op": k, ...}`，按**模拟时钟**运行到 N 毫秒并暂停。
2. `GET /api/control/wait?op=k&timeout_ms=...`  
   等该操作结束；返回 `paused/op/state_seq` 等。
3. `POST /api/input/key?wait=false  {"key":"enter"}`  
   或 `POST /api/input/batch?wait=false` 批量事件：
   `{"type":"key","key":"down"}`、`{"type":"wait","ms":150}`。
4. `GET /api/status`、`GET /api/screenshot`（640×400 PNG）。

特点：以 emulator 的虚拟时钟为准（30,000 cycles/ms）；不靠宿主 `sleep`；
每个“运行到某时刻”的动作有 op 编号，超时/失败应 fail-fast。端口当前由脚本写死
（如 18091），MVP 应改为自动选空闲端口。

### 2.2 数据面：文件，而不是网络

控制面只负责“运行到哪/按键”；真正的像素轨迹由 emulator 通过环境变量指定的
文件输出：

- `HRC_IMAGE_LOG` → `HRC_IMAGE_OP {...}` JSONL（状态/计数/render diff）
- `HRC_VRAM_STREAM` → 有序 VRAM 二进制流：
  `icount:u64,count:u32,count×event`；tag 1=Store8 `(offset:u32,value:u8)`，
  tag 2=Copy `(src:u64,dst:u32,len:u32,hash:u64)`，tag 3=Fill。
- `HRC_PALETTE_BINLOG` → palette 变化时 `icount + dac8 + 768B`。
- `HRC_CONTENT_DUMP` → copy 源字节，`{fnv:016x}_{len}.bin`。
- 派生层：`render_plan/owners/*.i16.z` = zlib(i16le[64000]，0=unowned，
  其余 `occurrence_index+1`)；JSONL 里的 manifest 指向 owner 文件。
- 这套数据面是**当前最稳定的接口**，MVP 继续沿用，不改成 HTTP 大数据传输。

### 2.3 worker HTTP（可选）

`/compile` 和 `/sam3/matte` 都是 JSON，图片/掩码以 base64 内嵌，body 上限
16 MiB。它没有 TLS、鉴权；只适合可信内网/本机。MVP 不依赖。

## 3. 最小 MVP：一条命令做完整离线 run

### 3.1 目标

**一台 Windows 机器 + 现有 rust-dos 探针版 + ScaleFX 二进制，一条命令：**

```
python -m hrc_mvp run --config profiles/sword_6000_13500.json --out runs/sword_demo
```

把 SWORD `GAME.EXE` 从 6000ms 跑到 13500ms，产出：

1. raw 事件流 / palette / content / state log
2. 对 stream 的 86/86 render-diff 验证
3. memory asset catalog（79 variant / 373 occurrence）
4. render plan（330 个状态的 owner map）
5. 175 block HD + 27 sequence HD（HD registry）
6. 330 张 2880×1800 的 HD 帧 + 每帧 manifest
7. `summary.json` 与静态联系表/索引；一条命令回传成功/失败与耗时

**Live Mirror（新增，纯文件 watcher）**：

```
python -m hrc_mvp live-render --input-dir runs/live_in --out-dir runs/live_hd
python -m hrc_mvp live-view   --hd-dir runs/live_hd
```

用户**自己**打开并操作 rust-dos 的窗口。Live Mirror **不启动 emulator、不用 debug HTTP、
不抓屏、不做 Capture**；它只从 offset 0 开始 watch rust-dos 通过环境变量写出的追加文件，
把最新画面 HD 化后写出 PNG，再由另一个 GUI 窗口 watch 这些 HD PNG 并显示最新一张。
从游戏开头（用户启动 rust-dos 时）就开始，不依赖固定的 6000ms 窗口或预录输入脚本。
详见 §3.9。

### 3.2 明确不做的（防止 MVP 膨胀）

- 不做游戏内 overlay、修改器、动态 hooking；Live Mirror 只开独立的查看窗口，
  不覆盖、不修改 rust-dos 窗口；
- live 不做录制/回放系统；离线 raw 记录可以并行打开，但不作为显示依赖；
- 不做 web 服务/多用户/任务队列；
- 不接 SAM / 语义命名（先保留独立标注层）；
- 不做多游戏、多模式、多机并行；
- 不接远端 worker 作为必需依赖；
- 不在 MVP 里解决“HD 画质最优”；先保留可切换 backend + 可比较的 manifest。

### 3.3 组件与数据流

```
config (run profile)
  │
  ├─ Preflight: emulator hash, game dir hash, ScaleFX hash, python packages
  │
  ▼
Capture adapter (Python subprocess + loopback HTTP)
  │  rust-dos.exe --deterministic --debug-server 127.0.0.1:auto
  │
  ▼
runs/<run_id>/raw/
  states.jsonl  vram.bin  palette.bin  content/*  stdout/stderr  capture.json
  │
  ▼
validate_stream (gate: 86/86 changed-render matches)
  │
  ├─ build_memory_assets → memory_assets/ (内容身份，不读 render_plan)
  ├─ build_render_plan   → render_plan/   (可视性优化，只读 catalog)
  ├─ build_linear_sequences → screen_sequences/
  ├─ HD backends → hd_renders.jsonl (backend-neutral)
  └─ compose_batch → compositions/ (帧 + manifests)
  │
  ▼
report: run.json / summary / validation + contact sheet + optional HTML index
```

### 3.4 最小模块职责

| 模块 | 职责 | 现有复用 |
|---|---|---|
| `profile` | 输入游戏、时间窗、输入脚本、HD 后端、路径 | 把当前 `run_sword_capture.py` 的固定时间线外置 |
| `capture` | 启动进程、自动端口、运行/等待/输入、超时/清理 | `run_sword_capture.py` |
| `stream` | 解析 `vram.bin` / palette / content；重建帧 | `build_memory_assets.py` 的读取函数 |
| `catalog` | variant/occurrence，**不依赖 visibility** | 当前 build scripts |
| `plan` | owner resolve，**不修改 catalog** | `build_render_plan.py` |
| `hd` | `HDRequest → HDRender`；首个后端 ScaleFX CLI | `build_hd_registry.py`、现有 `hd9/` |
| `compose` | owner map + HD registry → frame + manifest | `compose_batch.py` |
| `report` | run 状态、验证摘要、产物路径、耗时 | 现 JSON + contact sheet |
| `live-read` | **只读环境变量文件**：增量 tail state/stream/palette/content | 现 stream 解析器 + 增量记录解析 |
| `live-render` | native frame → HD → 原子写 `latest.png`（latest-wins） | ScaleFX CLI + numpy/Pillow |
| `live-view` | 独立 Tkinter 窗口，只 watch HD PNG 并 fit 显示 | Python 标准库 `tkinter` 8.6 + Pillow ImageTk |

### 3.5 工程边界（必须保持）

1. **raw 不可变**：`raw/` 只读；校验失败时后续 stage 不得报成功。
2. **catalog 与 render plan 正交**：可见性解析不删除 variant/occurrence；
   换 HD 后端不改 `variant_id`/`occurrence_index`/owner map。
3. **HD backend 只是实现**：`HDRequest`/`HDRender` 只要
   `target + palette + backend_id + params + output + metrics`；不把 ScaleFX 写进
   身份或 owner 编号。后续可加 `xbrz`、`vtracer`、GPU worker，甚至 `nearest_9x`
   做快速对照。
4. **配置里给 backend 命名和参数**，并记录 binary sha / 版本 / timing；质量指标空字段。
5. **文件路径相对 run root**，不把 `D:\...` 写进产物 manifest。
6. **一个 stage 一个 manifest**（输入哈希、输出哈希、状态、耗时）；支持幂等重跑与
   失败后从 stage 续跑。
7. **确定性 run**：run id 可由 (emulator build hash, game tree hash, input script,
   config) 计算；同输入应得到相同 raw/ID/owner。

### 3.6 最小 CLI（建议）

```text
hrc-mvp run   --profile sword_6000_13500 --out runs/sword_demo [--only ...]
hrc-mvp validate runs/sword_demo
hrc-mvp report runs/sword_demo
hrc-mvp hd-backends
hrc-mvp live-render --input-dir runs/live_in --out-dir runs/live_hd
hrc-mvp live-view   --hd-dir runs/live_hd
```

MVP 先做 `run` + `validate` + `live-render` + `live-view`；`report` 只生成 JSON/联系表，
不做浏览器。

### 3.7 建议的目录布局（run 不入库）

```
runs/sword_demo/
  run.json                # run_id/config/hashes/status
  raw/                    # capture 原始输出
  validation.json
  memory_assets/          # variants/occurrences/native_index/hd/...
  render_plan/            # plans/owners/summary/orthogonality_check
  screen_sequences/
  compositions/           # 330 frames + manifests + batch_validation
  stage_logs/             # 每 stage stdout/stderr/timing
  index.html  (可选)      # 只读索引/联系表
```

建议 `runs/` 加入 `.gitignore`；仓库只保留脚本、profiles、小的 golden fixture。
当前 `work/rustdos_vram_stream/sword` 的 committed 成果可以继续保留作为样本/对照。

### 3.8 验收标准（MVP 的 Definition of Done）

用一个固定 profile（SWORD 6000–13500）验收：

| 检查 | 预期 |
|---|---|
| capture 输出 | 状态 748 行；stream 411 个非空记录 / 5,931,270 事件 |
| stream render diff | 86/86 changed-render 状态完全一致，0 mismatch |
| catalog | 79 variant / 373 occurrence；21 个被完全覆盖 occurrence 仍保留 |
| render plan | 330 states；1,785,705 输入 mask 像素 → 1,494,305 可见，删除 291,400 |
| 线性 | 17 段 = 1 sequence (64,000 bytes，320×200)，27 个 palette HD |
| composition | 330/330 输出 2880×1800；21,120,000 像素检查 0 mismatch；232 complete + 98 baseline |
| backend swap | 除 HD 路径/指标外，variant/occurrence/owner/层级关系不变 |
| repro | 同一配置重跑，raw/IDs/owner 哈希相同；stage manifest 全部成功 |

### 3.9 Live Mirror：文件 → HD 图片 → GUI（v0.2 新增）

**边界（用户明确要求）**

- rust-dos 有它自己的渲染窗口，由用户正常启动并操作；Live Mirror **不是 capture**：
  不启动 emulator、不调用 debug HTTP、不抓屏、不需要 `--deterministic`。
- 唯一上游是 emulator 通过环境变量写出的追加文件。用户/一个最小环境脚本设置：
  `HRC_IMAGE_LOG`、`HRC_VRAM_STREAM`、`HRC_PALETTE_BINLOG`、`HRC_CONTENT_DUMP`，
  然后自己打开 rust-dos。
- Live 路径拆成两个解耦进程/窗口：

```
用户自己的 rust-dos 窗口（正常实时玩）
   │ 环境变量文件：states.jsonl / vram.bin / palette.bin / content/*
   ▼
live-render  （watch 文件 → 重建 native frame → ScaleFX/合成 → 写 HD PNG）
   │  live_hd/latest.png + state manifest（临时文件写完再原子替换）
   ▼
live-view    （独立 GUI 窗口，只 watch HD PNG，显示最新一张）
```

**从游戏开头**

- `live-render` 从文件 offset 0 开始盯；没有 `WINDOW_START=6000ms`、没有固定窗口、
  没有输入脚本。用户先开它或后开它都可以，它会从已有文件内容补起。
- 非 320×200 / text-mode 或尚未出现 `HRC_VRAM_STREAM` 时，viewer 显示等待/上次画面；
  等 `Graphics320x200` 的 stream 记录出现再更新。当前 stream 只覆盖 mode-13h
  linears 320×200。

**增量 watch 规则**

1. tail `HRC_IMAGE_LOG` 的完整 JSON 行，保留未完成尾部；它给出状态边界与
   `changed_pixels/diff`。
2. tail `HRC_VRAM_STREAM` 的完整记录（按 `icount,count` 读；不完整则等），
   把 Store8/Copy 依序施加到 `buf[64000]`；copy 源字节按
   `content/{fnv:016x}_{len}.bin` 按需读取。
3. tail `HRC_PALETTE_BINLOG` 的 777B 记录，更新当前 DAC。
4. 每条 render-changed 的 state 行到来后（此时同 `icount` 的 stream/palette
   文件已写完），以当前 buffer+palette 产生目标 native frame；无变化则跳过。
5. **latest-wins**：只保留一个“latest pending”槽；HD 渲染跟不上时丢弃中间版本，
   永远从最新 buffer 生成下一帧；不积压队列。

**Live 的 catalog / render_plan / block-HD 增量算法（MVP 必做）**

不是“native frame → 整帧 ScaleFX”。Live 首版就复用离线的内存 block 语义，
只是把 batch 的全量重算改成增量状态机。状态机长期持有：

- `native_index[64000]`、`owner[64000]`（每个像素的最终 occurrence_index+1）
- `palette`（来自 DAC 快照）
- `variants`、`occurrences`（只追加，内容 hash 身份与离线 batch 相同）
- `linear sequence` 缓冲（按 destination 连续片段累积）
- `HD cache`：`(variant_id, palette_id) -> RGBA/PNG` 与 `(sequence_id, palette_id)`

每个新 state（由完整文件记录凑齐）做：

1. 把该 state 的 stream 事件施加到 `native_index`；更新 palette。
2. 用与离线 `build_blocks` 相同的规则，把该 state 的 copy 拆成
   `rect` / `linear` block，把 `Store8` 折叠成 `write8` overlay。
3. 从 block 的 `payload+mask` 算出 `variant_id`（与离线同一内容 hash，
   **同内容同 id**）；新内容加入 `variants`，旧内容不删除。分配新的
   `occurrence_index`，`occurrences` 只追加。
4. 用与离线 `build_render_plan` 相同的事件→occurrence 映射更新 `owner[64000]`：
   按 stream 顺序覆盖像素；被覆盖的旧块仍留在 catalog。
5. 维护 linear sequence：destination 连续片段累加；当 `[0,64000)` 的
   320×200 整屏片段完成时，生成 sequence 记录和它的 palette HD；未完成时保留
   pending，不把线性片段伪造成矩形 HD。
6. 当前可见集合 = `owner` 中各 occurrence 的像素计数（即离线 plan 的
   `visible_blocks`）。
7. HD 查找：对每个可见的 `(variant_id, palette_id)` 查 HD cache；
   缺失时调用同一个 ScaleFX backend 生成一次；sequence 同理
   `(sequence_id, palette_id)`。Hidden block 不必生成 HD，但仍在 catalog。
8. **增量合成 2880×1800**：
   - palette 未变：只把 `owner` 发生变化的 native 像素的 9×9 HD tile
     从新 owner 的 HD 图复制到 canvas；其余像素复用上一张 canvas。
   - palette 改变：用当前可见 block/sequence HD 重新按 owner 拼一遍
     （仍为 block-HD 合成，不是对整帧做 ScaleFX）。
   - 新 sequence 完成：把 sequence HD 按最终 owner mask 铺到对应像素。
   - 同一轮里若累计多个 state：以最新 state 为准；只保留一个 latest pending
     canvas 任务，不积压逐帧任务。所有 state 仍要更新 catalog/owner，
     因此“资产目录”与“显示优化”继续正交。
9. 写 `latest.png`（临时文件 + atomic rename），并写 `index.jsonl` 一行
   `{icount,palette_id,visible_blocks,path}` 给 GUI / 审计。

**起点（从游戏开头）**

- 从 offset 0 读文件；没有固定的 `WINDOW_START=180M`。当前 13.5s 回放里
  已有三组完整整屏 linear sequence（45599993–46499999、165299993–166200004、
  241500228–243000014），说明“从启动开始”的 sequence builder 不是新假设。
- 第一次 mode-13 写入前 / sequence 尚未覆盖前，GUI 显示 waiting/上一张；
  `owner==-1` 的区域不擅自做整帧 ScaleFX，保持上一张或黑色占位。
- block 来源仍然是写入流本身，不从截图取帧，也不调用 debug HTTP。

**性能预期**

- 新内容/新 palette 才生成 block HD；同一 palette 下的重复帧只复制被覆盖
  像素的 9×9 tile。不能承诺固定 fps：首次出现的 variant、调色板淡变和
  sequence 完成会触发 ScaleFX 调用；按 latest-wins 保证最终显示最新完成帧。
- 当前机器上整帧 9× ScaleFX CLI 约 0.25–0.27s，只是量级参照；block-HD 的
  实际刷新率在实现后用 log 中的 `compose_ms / hd_new_ms / state_to_display_ms`
  记录，不以整帧重算。

**HD 图片 / GUI 契约**

- `live-render` 写 `live_hd/latest.png`（先写 `latest.tmp.png` 再 atomic rename），
  同目录保留最近 N 张 `frame_<icount>__<palette>.png` 与 `index.jsonl`。
- `live-view` 用 Python 标准库 `Tkinter`（本机 8.6 可用）+ Pillow ImageTk；
  轮询文件 mtime/rename 或 inotify 替代，只加载最新完整 PNG。
- 2880×1800 是产物尺寸；窗口默认等比 fit 到屏幕（可切 1:1）。标题栏显示
  `icount / ms / 最近帧延迟 / 实际 fps`。关闭 GUI 不影响 emulator 或 live-render。
- Live 路径不依赖 GPU worker、SAM、debug HTTP 或网络；它只是三个本地东西：
  emulator（用户）、live-render、live-view。

**Live 验收**

1. 用户从启动 rust-dos 开始正常玩；live-view 在另一窗口显示更新，不接管/替换
   emulator 窗口；全程 live-render/live-view 不启动 rust-dos、不调 debug HTTP。
2. 对同一条离线回放做 live 重放时，增量得到的 `variant_id`、`occurrence_index`、
   `owner` map 与离线 batch 的 catalog/render_plan 一致（至少逐状态哈希一致）。
   被后写覆盖的 occurrence 仍在 catalog。
3. 连续变化的画面最终能看到最新状态；中间帧允许丢弃，但不能顺序错乱（HD 图上
   带 state icount 便于肉眼/日志核对）。
4. 不调用整帧 ScaleFX：日志中 HD 调用只在新的 `(variant_id,palette_id)` 或
   新 sequence/palette 出现时发生；静态区域只复制已缓存的 tile。
5. `latest.png` 始终是完整 2880×1800 PNG（原子 rename，半写不可见）。
6. 当流/调色板暂无数据或模式不支持时，GUI 不崩、明确显示 waiting/last frame。
7. 实测输出 fps、端到端延迟、ScaleFX 时间打印到日志；不要求 60 fps。

## 4. 建议的落地顺序

1. **包装层（不重写算法）**：把当前脚本抽成 `hrc_mvp` 包，加 profile 与
   `run manifest`；跑通 SWORD 单 profile，外部只需一条命令。
2. **Gate / idempotence**：每 stage 输入输出哈希、失败状态和再次运行逻辑；
   加 `orthogonality_check` 作为自动 gate。
3. **HD backend interface**：`scalefx_rs_9x` 作为第一个 backend；
   profile 可切换 `hd.backend`。先不加新算法，只保证替换不触碰身份/plan。
4. **Live Mirror v0（新增目标，block-HD 增量）**：只读环境变量文件 →
   增量 catalog + last-writer owner + block/sequence HD 缓存 → 增量合成
   `latest.png` → 独立 Tkinter viewer；不启动 emulator、不用 debug HTTP。
5. **报告**：从 manifests 生成 `report.json` + 一个联系表/索引（可选 HTML）。
6. 之后才考虑：`runs/` 放大、并行 HD、远 worker、SAM/语义标注层。

## 5. 需要你拍板的点

1. **MVP 就做单机离线、Python 包装**，还是要直接并入 `hrc` Rust CLI/服务框架？
   （我建议前者：最小、可验证、不改变现有流程。）
2. 首批 profile 是否就锁定 SWORD 6000–13500 这条时间线？（我建议是。）
3. 生成的 `runs/` 是否要脱离 git（只保留当前 `work/rustdos_vram_stream/sword`
   作为 golden sample）？（我建议 `runs/` gitignore。）
4. HD 后端在 MVP 是否只要求 ScaleFX 本地 CLI？（我建议是；worker/SAM 是后续插件。）
5. 如需把 Live 增量状态机产物持久化为与离线 batch **完全同构**的
   `variants/occurrences/render_plan` 文件（而不只是内存状态），是否要在 MVP
   一并落盘？我建议至少落盘 `live_index.jsonl` 作为审计，完整同构文件可后接。
