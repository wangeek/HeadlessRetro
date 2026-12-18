# HeadlessRetro · 无头复古游戏高清资产编译容器

> 把 AI 的重活留在离线编译期，让玩家端只做「低清像素块哈希 → 透明高清 PNG 查表叠画」。

这是把 **无头模拟器 + 自动游玩 + 离线抠图 / 矢量化 → 哈希驱动运行期叠加** 落成一整套可运行工程的实现：Rust 编排 CLI `hrc`、统一容器协议 `hrc/1`（5 个原子原语）、Python 离线 HD Worker、资产规范（`raw/` · `hd/` · `meta.json` · `auto_draft` / `manual_verified`）以及零 AI 运行期合成器与热重载。

仓库内置一个 160×120 的确定性像素小游戏 **Moss Knight**（`builtin-demo` 参考容器），所以全链路不需要任何 ROM / 模拟器二进制就能真实跑通并验收；DOSBox 等真实模拟器只需要实现同一套协议（见 [docs/DOSBOX_ADAPTER.md](docs/DOSBOX_ADAPTER.md)）。

![HD overlay preview](preview/play/hd.png)

*玩家端输出（640×480，4×，纯软件合成）。完整对比见 [preview/comparison.png](preview/comparison.png)。*

---

## 现在能跑什么（2026-12-18 本机实测）

| 能力 | 状态 | 证据 |
|---|---|---|
| `hrc/1` 协议 + 5 原语（`builtin-demo`） | ✅ 通过 8/8 黑盒一致性检查 | `hrc conformance` |
| `save_state` / `load_state` 树搜索自动游玩 | ✅ 36 个状态，发现招牌 / 宝箱 / 金币 / 商店分支 | `hrc compile` |
| 块哈希去重 + `raw/` 沉淀 | ✅ 一次编译得到 **1173** 个唯一块（tile 16×16） | `assets/moss_knight/meta.json` |
| Python Worker：蒙版 → 平滑放大 → 透明 PNG | ✅ native 后端 1173/1173 成功，0 失败 | `hrc compile` |
| 运行期零 AI 哈希查表合成 | ✅ 场景命中率 100%（80 块/帧）；400 帧压测均值 **3.54 ms**，约 **282 FPS**（640×480，CPU） | [preview/bench.json](preview/bench.json) |
| `auto_draft` / `manual_verified` 锁 | ✅ 外部修改 HD PNG → 自动锁定 + 同进程热重载 | [scripts/hot_reload_demo.py](scripts/hot_reload_demo.py) · [preview/hot_reload/result.json](preview/hot_reload/result.json) |
| 自动化测试 | ✅ Rust 31 项 + Python 19 项 | `cargo test --workspace`；`python -m unittest discover -s worker/tests` |
| 真实 DOSBox Staging 适配器 | 🧭 已完成源码级调研 + Hook 设计，尚未实现（上游缺 save state / 输入 / framebuffer 接口） | [docs/DOSBOX_ADAPTER.md](docs/DOSBOX_ADAPTER.md) |
| SAM 3.1 / VTracer 可选后端 | 🧩 适配代码已写，本机未安装权重/依赖，未实测 | [worker/README.md](worker/README.md) |

> 冷启动编译（36 状态 → 1173 块 → Worker 全量 HD）在本机约 **29 秒**，其中爬取 10.2 秒，Worker 1173 次 `/compile` 约 16 秒。算力全部在编译期消耗；运行期只做整数倍最近邻底图 + 按哈希叠画。

### 2026-12-19 续：真实 DOS 样本、rust-dos 桥、GPU 服务器

- **更正**：用户实机核验 RICHW 的截图**就是那个游戏本来的设计**（满屏字模点阵 + 部分标题），不是 rust-dos bug；
  之前“rust-dos EGA 渲染错乱”的判断已撤回。现在的主样本换成 **SWORD**（`assets/SWORD`，478 文件 / 10.9MB，
  `SWORD.EXE` → `GAME.EXE`，漢堂 logo → 计时过场 → 对话框）：见 [docs/SWORD.md](docs/SWORD.md)。RICHW 记录在
  [docs/RICHW.md](docs/RICHW.md)、[docs/RUSTDOS_EVAL.md](docs/RUSTDOS_EVAL.md)（已更新）。
- **`hrc rustdos` 桥已接通**（`crates/hrc-cli/src/rustdos.rs`）：启动 rust-dos v1.10.2 无头+确定性（`SDL_VIDEO_DRIVER=dummy`,
  `--deterministic --cycles 30000`, `--debug-server`），把 `/api/screenshot?format=raw`、`/api/input/key|mouse`、
  `/api/control/resume+wait`、`/api/state/save|load` 映射成 hrc/1 的 5 原语（`inject_overlay` 用宿主 `composite_frame`）；
  小模式 2× 放大还原为 native 320×200。`hrc probe` → `rust-dos-1.x / sword / 320×200 / frame_index=250`；
  `hrc capture` 得到真实 320×200 PNG；`hrc conformance` 在 boot=2500 静止 logo 上 **7/8**（“Enter 后 4 帧内画面变化”是
  Moss Knight 专用假设，SWORD 的 logo 是计时动画），步进到 frame=769 intro 后复跑 **8/8 PASS**。`step_frame(n)` 目前 = n×10ms 模拟时间，不是 VBlank 帧数。
- **GPU 服务器分体 Worker 已部署并通过本地 HTTP 直连验证**（`http://172.17.10.17:8787`，无需隧道）：samenv Python 3.12、
  torch 2.11.0+cu128（先装 cu132 不可用，改装 cu128 成功）；worker 新增 `POST /sam3/matte`（整帧 + 文本 prompt，
  返回蒙版 PNG/score/bbox；/health 的 `backends.sam3_litetext.available=true`）。
  官方 `facebook/sam3.1` 是 gated 且服务器上没找到 HF token（403）；用 ungated 的 **SAM3-LiteText-S0**（2.1GB）实测：
  640×480 moss_knight 截图 `prompt="character"` + threshold 0.5 → 1 个 score 0.785 的蒙版精确框住骑士，冷加载约 1s、推理约 0.4s，峰值 VRAM 1.49GB。
  详见 [docs/SAM_VARIANTS.md](docs/SAM_VARIANTS.md)、[work/sam_worker_test/](work/sam_worker_test/)。现已通过 `hrc ingest` / `hrc sam-ingest` 接入资产流程（见下）。

### 2026-12-19 续 2：SWORD 的资产库、SAM 蒙版接入与预览

- **SWORD 资产库已产出**：`assets/SWORD/`（Windows 大小写不敏感，`assets/sword` 同一目录；在原游戏文件旁新增 `raw/`、`hd/`、
  `meta.json`，原游戏文件未改）。`hrc ingest --game-id sword --assets assets\sword --dir work\sword\frames_sample --tile 32 --scale 4`
  从 11 张 native 320×200 采样帧（`work/sword/frames_sample/`：logo→黑屏→红底→对话框→人物/庭院插画）得到 **361 个唯一块**；
  再经远端 GPU worker native 后端 **361/361 编译成功**（约 11.8 s，`hd/` 共 0.57MB）。**tile=32、scale=4**（10×7 块/帧）。
- **预览**：`hrc overlay --container tcp://127.0.0.1:7802 --assets assets\sword --actions "wait:1" --out preview\sword_sam`
  → 1280×800，`tile hits 140/140 (100%)`，mean 16.7ms/帧 → [preview/sword_sam/hd.png](preview/sword_sam/hd.png)
  （同目录有 raw.png / nearest.png / report.json）。注意：HD 与 nearest 只有 **1.5%** 像素相差 >8/255（平均 0.74）——
  仍是“边缘平滑”级别，不是肉眼很明显的美术重绘。
- **整帧 SAM 蒙版已接进编译**：新增 `hrc sam-ingest`（`crates/hrc-cli/src/main.rs`、`worker.rs::sam3_matte`）。
  按帧调用 GPU worker `POST /sam3/matte` → 取最高分蒙版 → 与 32×32 tile 相交的块用蒙版 alpha 做 **pre-cut RGBA** →
  发 `/compile`（worker 识别 `precut_alpha`，只做 bleed+平滑放大）→ `set_hd(worker.backend="sam3_litetext+native")`。
  实测（`--limit 3 --prompt character --threshold 0.5 --max-masks 4`）：3 帧 8 个 masks（scores 0.914/0.875/0.703/0.566）、
  46 次 tile 命中、written 26 / unchanged 20 / failed 0。之后库中 **23 个资产**是 `sam3_litetext+native`（SAM 蒙版），338 个是 `native`；
  同帧多 mask 的重复 tile 已按最高分 mask 认领去重（跨帧重复 hash 仍是同一资产）。输入 `work/sword/frames_sample/emu_30000.png` 时 mask #0 score 0.914 area 3210 bbox[68,8,138,105]（9 tiles），
  #1 score 0.875 area 5397 bbox[113,25,233,139]（13 tiles），#2 score 0.703（1 tile）。
- 可复现命令：
  `hrc ingest --game-id sword --assets assets\sword --dir work\sword\frames_sample --tile 32 --scale 4 --worker http://172.17.10.17:8787 --backend native`
  → `hrc sam-ingest --game-id sword --assets assets\sword --dir work\sword\frames_sample --worker http://172.17.10.17:8787 --prompt character --threshold 0.5 --max-masks 4 --limit 3`
  → 启动 `hrc rustdos … --boot-ms 30000` 后 `hrc overlay … --assets assets\sword --actions "wait:1" --out preview\sword_sam`。

---

## 快速开始

需要 Rust（stable）+ Python ≥3.10（`numpy`、`Pillow`）。Windows 下可执行文件为 `target/release/hrc.exe`，下面统一写 `hrc`。

```powershell
# 1) 构建 Rust 控制面（仅首次需要网络；依赖已在本机缓存）
cargo build --release -p hrc-cli

# 2) 启动 Python Worker（另一个终端；worker/ 目录下）
cd worker
python -m hrc_worker serve --port 8787

# 3) 探针 / 协议自检
hrc probe
hrc conformance
hrc serve --bind 127.0.0.1:7801        # 可选：把内置容器以 TCP 暴露给别的客户端
hrc probe --container tcp://127.0.0.1:7801
hrc conformance --container tcp://127.0.0.1:7801

# 4) 一键编译：自动游玩 → 块指纹去重 → Worker → HD 草稿
hrc compile                             # 默认 36 状态上限、tile 16、scale 4
hrc assets stats --assets assets/moss_knight
hrc assets list --status manual_verified

# 5) 运行期预览（零 AI，逐帧刷新表）
hrc overlay --actions "tap:Enter,wait:36" --out preview/play
hrc bench --frames 400

# 6) 人工精修热重载实证（复制资产库到 preview/hot_reload/library，原库不动）
python scripts/hot_reload_demo.py

# 7) 测试
cargo test --workspace
cd worker && python -m unittest discover -s tests
```

更细的命令、全部参数见各命令 `--help`；协议细节见 [docs/PROTOCOL.md](docs/PROTOCOL.md)。

### 一次真实的预览巡游

```powershell
# 标题 → 开场（等待 36 帧来到稳定的动画相位）
hrc overlay --actions "wait:1" --out preview/title
hrc overlay --actions "tap:Enter,wait:36" --out preview/play

# 走到路牌旁按 Enter → 对话
hrc overlay --actions "tap:Enter,hold:ArrowRight:11,tap:Enter,wait:2" --out preview/dialog

# 走到宝箱按 Enter（+7 金币）→ 关对话 → 走到门口 → 进商店 → 选择 SHIELD
hrc overlay --actions "tap:Enter,hold:ArrowRight:46,tap:Enter,wait:1,tap:Enter,wait:1,tap:Enter,wait:1,hold:ArrowRight:12,tap:Enter,wait:3,tap:ArrowDown,wait:2" --out preview/shop
```

每个输出目录含 `raw.png`（160×120 原始帧）、`nearest.png`（最近邻 4× 基线）、`hd.png`（叠加合成结果）和 `report.json`（命中率、耗时、刷新事件）。

| 场景 | 预览 |
|---|---|
| 标题 | ![title](preview/title/hd.png) |
| 路牌对话 | ![dialog](preview/dialog/hd.png) |
| 商店 | ![shop](preview/shop/hd.png) |
| 最近邻基线 vs HD 叠加 | ![comparison](preview/comparison.png) |

---

## 架构

```
                    Phase 1 · 离线编译期（Headless，不限帧率）                    Phase 2 · 运行期（零 AI，满帧）
┌──────────────────────────────────────────────────────────────┐   ┌──────────────────────────────────────┐
│ hrc (Rust CLI)                                               │   │ hrc overlay / 未来的轻量容器渲染器     │
│  ├─ Session ── hrc/1 五原语客户端 ────────────────┐          │   │  raw frame                           │
│  ├─ explore：BFS + save_state/load_state 状态树     │          │   │    │   按块哈希查表               │
│  ├─ Harvester：块指纹去重 → raw/<hash>.png        │          │   │    ▼                                 │
│  ├─ compile_pending：只把“没见过的哈希”派给 Worker │          │   │  nearest 底图 + hd/<hash>.png 叠加   │
│  └─ AssetStore：meta.json + auto_draft 锁         │          │   │    │                                 │
└───────────────┬───────────────────────────────────┘          │   │    ▼                                 │
                │ HTTP POST /compile（JSON, base64 PNG）        │   │  HD frame (RGBA)                     │
                ▼                                              │   │    ▲                                 │
┌──────────────────────────────────────────────────────────────┘   │  AssetStore.scan_external_changes()  │
│ Python hrc_worker（离线）                                       │  │  → 人工修 PNG 立即自动锁定 + 热重载   │
│  1. matte @ 1x：边界泛洪 / 预抠 alpha / 可选 SAM 3.1 提示分割   │  └──────────────────────────────────────┘
│  2. bleed：把前景颜色外扩到透明区（在低清分辨率做去污）          │
│  3. upscale：alpha 双三次 + 对比曲线 → 平滑抗锯齿边              │
│  4. PNG RGBA（straight alpha），可切换 VTracer 矢量化           │
└──────────────────────────────────────────────────────────────┘
```

设计要点（与决策摘要一一对应）：

1. **编译期与运行期解耦**：`hrc compile` 才调用 Worker；`overlay` / `bench` 完全不含 AI、网络和随机数，输出只依赖当前低清帧与内存中的 HD 表。
2. **顺序锁死**：`matte.py` 先在 **原始低清分辨率** 求 alpha 并把前景色外扩；`vectorize.py` 只对「已抠出的 alpha + 前景色」做平滑放大 —— 背景色没有机会混入边缘。
3. **统一协议**：`hrc-protocol` 里只有 5 个原语（外加 `hello` 能力发现、`ping` 存活检查）。`builtin-demo` 走这个 trait；TCP 桥 `/hrc serve` 也只是把同一个 trait 包成换行分隔 JSON，所以未来的 DOSBox / 86Box / QEMU 适配器不改上层一行代码。
4. **人工干预闭环**：`hd/<hash>.png` 被外部改写的字节一旦被观察到，草稿立刻变 `manual_verified` 且热重载；Worker 永远不会覆盖它。

### 五个原子原语

| 原语 | `hrc/1` 消息 | 语义 | 参考实现（builtin-demo） |
|---|---|---|---|
| `read_frame()` | `{"op":"read_frame","view":"raw"\|"present"}` | 当前原始未缩放 Framebuffer（RGBA8），可选 256 色调色板；`present` 为叠加后输出 | 纯函数 `render_state(&state)` |
| `send_input(event)` | `{"op":"send_input","event":{...}}` | 注入键盘按下/抬起/tap、鼠标移动/按键 | 键位集合 + 单次 tap 队列，确定性地在下一 tick 消费 |
| `step_frame(n)` | `{"op":"step_frame","n":N}` | 冻结外部时钟、精确推进 N 帧；返回新的 `frame_index` | 状态机 tick，纯计数器；无墙钟 |
| `save_state(id)` / `load_state(id)` | `{"op":"save_state","id":"..."}` … | 快照 / 回档（含 frame_index）；`load` 清空输入缓冲 | `GameState` 的完整 clone（含 tick、金币、对话等） |
| `inject_overlay(hash_table)` | `{"op":"inject_overlay","overlay":{...}}` | 安装 hash → 透明 PNG 表，之后 `read_frame view=present` 直接输出叠画帧 | 复用 `hrc_core::composite_frame`，与宿主 runtime 同一实现 |

### 哈希与查表

- 块切分：一帧按 `tile=16` 切成网格（160×120 → 10×8 = 80 块；边缘块保持真实尺寸）。
- 主键：`BLAKE3("hrc-block-v1\0" || width || height || RGBA 字节)`，取前 128 bit，32 位小写 hex 即 `<hash>`。
  **必须精确**：同像素同 hash，不同像素不同 hash，不做感知近似（感知哈希 `dhash` 仅作近似查重参考，绝不会作为查表键）。
- 运行期：每帧对每块算 hash → 查 `OverlayTable` → 命中则把 `hd/<hash>.png` source-over 叠到最近邻放大的底图上 → 上屏。未命中就保留低清底图（不会崩、不会闪烁）。
- 去重是天然的：同一块无论出现在哪一帧、哪个坐标，都只对应一个 hash（`seen_count` 累积命中次数，`source` 记录首次来源帧号与坐标）。

更完整的规范：[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · [docs/ASSET_FORMAT.md](docs/ASSET_FORMAT.md)。

---

## 资产库规范与热重载

```
assets/<game_id>/
  meta.json         # 库级索引（schema=1）：tile_size / scale / 每个 hash 的元数据与状态锁
  raw/<hash>.png    # 原始低清块（RGBA PNG）—— 无污染重跑基准
  hd/<hash>.png     # Worker 生成的透明高清（straight alpha RGBA）或人工定稿
```

`meta.json.assets[hash]` 主要字段：`width/height`、`scale`、`pivot`、`status`（`auto_draft` | `manual_verified`）、`source{game_id,frame,x,y}`、`first_seen_frame/last_seen_frame/seen_count`、`raw_digest/hd_digest/hd_width/hd_height`、`worker{backend,version,elapsed_ms,alpha_coverage,notes}`、`verified{by,at,note}`。

### 人工精修 → 自动锁定 → 热重载

1. 用任意画图工具（Aseprite / Photoshop / GIMP…）直接编辑 `assets/<game_id>/hd/<hash>.png` 并保存（PNG，8-bit RGBA）。
2. 运行中的 `hrc overlay` 每帧刷新表：发现 `hd/<hash>.png` 的字节与 `meta.json` 记录的 `hd_digest` 不一致 →
   **自动把该资产改为 `manual_verified`**（`verified.by = "external_edit"`）并立刻把新图换入内存表；同一进程的后续帧直接生效。没有运行中的 runtime 时，`hrc assets verify` 做同样的检测与锁定。
3. Worker / `hrc compile` 从此永不覆盖它（`AssetStore::set_hd` 返回 `Locked`）。要交还给 AI 重跑：`hrc assets unlock --assets ... --hash <前缀>`。
4. 重新编译全部草稿（例如模型升级）：`hrc compile --no-crawl --refresh-drafts` —— 只遍历 `auto_draft`，`manual_verified` 连请求都不会发给 Worker。

本机实证（脚本运行中，在 `hrc overlay` 跑到第 ~0.9 s 时改写某个 `hd/*.png`）：

- [preview/hot_reload/result.json](preview/hot_reload/result.json)：`auto_lock_event_seen=true`、`status_after="manual_verified"`、`asset_manual_verified=1`、`same_process_hot_reload=true`
- [preview/hot_reload/edited_tile.png](preview/hot_reload/edited_tile.png)：人工改出来的洋红/青色棋盘标记
- [preview/hot_reload/after/hd.png](preview/hot_reload/after/hd.png)：同一进程最终帧，门口那块砖上能看到标记（说明是热重载而不是重启读盘）
- [preview/hot_reload/meta_entry_after.json](preview/hot_reload/meta_entry_after.json)：`status: manual_verified`，`verified.by: external_edit`

> 写入中途的半张 PNG 被轮询撞到时，会被当作可重试错误忽略，下一次轮询自动重试（由绘图中软件的保存方式决定）；完整规则见 [docs/ASSET_FORMAT.md](docs/ASSET_FORMAT.md)。

---

## 关于真实模拟器：先纠正三个上游事实（2026-12-18 源码核实）

决策摘要里对 DOSBox Staging 0.83.x 的预期有两处与上游现状不符；这直接影响了本仓库的实现顺序：

| 原先的预期 | 核实结果（DOSBox Staging v0.83.1，2026-11-14 发布） |
|---|---|
| 有 save state | **没有**。全仓无 state 模块，issue #313 已 closed `won't do`；`save_state` / `load_state` 必须自己 patch（CPU/paging、内存、PIC/timer、VGA、DOS 结构…），或换 DOSBox-X。 |
| 有 HTTP API 内存探针 | 有，但很薄：`[webserver] webserver_enabled`，路由只有 `/api/v1/cpu/state`、`/api/v1/dos/internals`、`/api/v1/memory/...`（读/写）、`/api/v1/dosbox/info`（main 加 shutdown）。**没有 framebuffer / 输入 / 单步接口**。webserver 的命令通过 `Webserver::Bridge::ProcessRequests()` 在模拟线程执行，是个很好的挂载点。 |
| 原生支持无头 / 棋盘格去抖动 | `[render] dedithering` 确实存在（on/off/0-100，OpenGL 输出才生效）。但**没有专门的无头选项**；SDL3 有 `dummy`/`offscreen` 视频驱动，是否能在 DOSBox Staging 里创建窗口 + 软件渲染器尚未实测。 |
| 5 原语“仅靠薄 Hook” | 除“薄 Hook”外，真正缺的是 **确定性单步时钟**：`normal_loop()` 里 `increase_ticks()` 用 `steady_clock` 回填 tick 预算，主循环的呈现节流也在墙钟上；需要把 `timer.h` 的 `GetTicks*` 虚拟化、绕过 `GFX_MaybePresentFrame` 的计时门、固定 cycles、`nosound`，在 `RENDER_EndUpdate(false)` 里计帧并让出。 |

因此本仓库先把**协议、Rust 控制面、资产规范、Worker、运行期与热重载全部用内置参考容器真实跑通**（这也正好对应路线图 Step 2/3 的验证目标），并把 DOSBox Staging 的 Hook 方案、精确源码位置与备选（DOSBox-X 的 `src/misc/savestates.cpp` + `src/agent/*` JSON-RPC、86Box/QEMU 的 QMP）写成可施工的设计：**[docs/DOSBOX_ADAPTER.md](docs/DOSBOX_ADAPTER.md)**。

---

## 目录结构

```
HeadlessRetro/
├─ crates/
│  ├─ hrc-core/        Frame · PNG · 块哈希 · AssetStore(meta/锁/外部修改扫描) · OverlayRuntime
│  ├─ hrc-protocol/    hrc/1 消息类型 · HeadlessContainer trait · RemoteContainer · serve_tcp
│  ├─ hrc-reference/   内置参考容器 Moss Knight：确定性像素游戏 + 5 原语实现
│  └─ hrc-cli/         hrc 二进制：probe/serve/conformance/capture/crawl/compile/overlay/assets/bench
├─ worker/
│  ├─ hrc_worker/      matte.py · vectorize.py · pipeline.py · backends.py · server.py · cli.py
│  ├─ tests/           17 项 unittest（含真实 HTTP 往返）
│  └─ README.md        Worker HTTP 契约与可选后端（SAM 3.1 / VTracer）安装说明
├─ assets/moss_knight/ 本机编译产物：1173 个 raw PNG + 1173 个 hd PNG + meta.json（2.7 MB）
├─ preview/            各场景 raw/nearest/hd 预览、对比图、bench.json、hot_reload 实证
├─ scripts/            hot_reload_demo.py（真实同进程热重载）· make_comparison.py
├─ containers/dosbox/  README（指向设计文档）
└─ docs/               ARCHITECTURE · PROTOCOL · ASSET_FORMAT · DOSBOX_ADAPTER · RESEARCH · ROADMAP
```

## 已知边界（不是宣传语）

- 参考游戏是**合成 test fixture**，不是从真实 DOS 游戏截图/ROM 编译的资产包；真实适配器尚待实现（见上）。
- 原生矢量化 = bicubic alpha + 对比曲线 + 低清前景色外扩（flat 填充）。它是「平滑的抗锯齿轮廓」，不是 potrace 那种真正 Bezier 路径；需要更“矢量”的线条时安装 VTracer 后端（已适配，未实测）。
- 按 16×16 网格切块，跨块边界的精灵会被逐块平滑，格线处轮廓可能出现极小缺口/台阶；这是 tile 方案的已知折衷，后续可做「相邻块联合抠图 / 重叠 tile」。
- 边界泛洪蒙版默认假设「边界主色 = 背景」；满幅场景块自动保持不透明（不误伤），但真正贴边的精灵需改用 SAM 文本提示蒙版（可选后端，未实测）。
- 状态去重依赖「规范动画相位」：内置游戏所有动画都是 `tick % 48` 的函数，爬虫在每个动作后对齐到相位 0 再取帧指纹。对真实游戏，应改用内存探针/状态摘要或可重复的静止帧。
- 没有 LLM 策略的自主游玩 Agent（Step 4 的“AI Agent”部分）；当前是确定性的动作集 + BFS 状态树，已经验证 `save_state/load_state` 搜索闭环与去重。
- `meta.json` 假定一个写入方（编译器）；运行期会为自动锁定写回 meta。并发多进程写入时只对「锁定」做了合并保护，没有文件锁。benchmark 是合成器的局部渲染耗时，不含模拟器/解码/显示。

### 2026-12-19 续 3：放大路线对比（整帧不抠图路线）

按“像素画 → 干净矢量平滑线条”的建议，用 `preview/sword_sam/raw.png`（320×200）做了一轮 1280×800 实测：
脚本在 [scripts/upscale_lab/](scripts/upscale_lab/README.md)，输出在 [preview/upscale_lab/](preview/upscale_lab/overview.png)，
详细报告 [docs/UPSCALE_LAB.md](docs/UPSCALE_LAB.md)。

- **整帧不 matte 的 ScaleFX / xBRZ / ScaleFX→VTracer** 明显优于当前 tile+alpha；ScaleFX 保真最稳，ScaleFX→VTracer 更矢量。
  **把 1× 原图直接喂 VTracer 会把文字毁掉**（印证“必须预平滑”）。
- ESRGAN `anime6B` 很圆滑但改细节（骑士的眼睛被抹平，像重画）；`NMKD-Superscale` 有伪影；`depixelizer` 对真实帧报错（只适合干净低色数像素画）。
- **分割/抠图对整帧画质不是必需**：上面全部是整帧无 matte；已附 “先 upscale 再用 SAM mask 加 alpha” 的示例
  （`preview/upscale_lab/*_then_matte_mask1.png`）。多条方案及源码保留在 `scripts/upscale_lab/`；**worker/CLI 的 `/compile` 仍是旧的 tile 路径**，
  “整帧 HD 资产（整帧 hash → 1 张 PNG）”模式尚未实现（下一步建议）。

### 2026-12-19 续 4：跨风格对比（RICHW 头像页 / moss_knight）+ soft-alpha 修复

- 已用 rust-dos 真实输入走到 **RICHW 人物头像选择界面**（frame 2520，640×350 EGA 16 色）：`work/richw/shot_after_enter2.png`。
- 在 `preview/upscale_lab/styles/{richw_avatar,moss_play,moss_title}/` 各跑了 5 条 4× 路线（nearest / ScaleFX / xBRZ /
  ScaleFX→VTracer / anime6B）：跨风格结论 **ScaleFX 或 xBRZ 最稳保真**；`ScaleFX→VTracer` 更矢量；**anime6B 风格漂移随素材而变**
  （SWORD 抹眼睛、RICHW 抹 dither/发丝、moss 天空变平滑渐变）→ 可选精修，不作默认。详见 [docs/UPSCALE_LAB.md](docs/UPSCALE_LAB.md)。
- **修复 “先 upscale 再抠图” 的毛刺**：不是放大器的错，是我把 bicubic 的软 mask 又阈值化成 0/255 了。
  现在直接使用 172 级软 alpha（10,779 个半透明像素）；cutout 已重生成；对照 `preview/upscale_lab/matte_soft_vs_hard.png`。

### 2026-12-19 续 5：rjalfa/depixelize 实测 + 抠图备选（SAM 2.1 / 帧差 / feather）

- **rjalfa/depixelize**（C++ GPL-3.0，CMake 构建）实测：SWORD 320×200→1280×800 成功（1.32s，SVG 29.7MB），
  RICHW 头像页→2560×1400 成功（5s，SVG 113MB）：线条真矢量、漂亮但偶有小白点瑕疵；**moss_knight 两个 160×120 帧
  直接 SIGSEGV (-11)**。保留为可选矢量路线，不作默认：`preview/upscale_lab/depixelize_sword_4x.png`、
  `preview/upscale_lab/styles/richw_avatar/depixelize.png`。
- **SAM 2.1 Hiera-small（Apache-2.0，ungated 184MB）** 服务器实测：box prompt → 0.35s forward；
  best mask 面积 5234，vs SAM3-LiteText（5398）IoU **0.9098**、一致率 99.22%；很好用但没有文本 prompt。
  选型：文本 prompt 仍用 **SAM3-LiteText-S0**；框/点或不需要 prompt 时用 **SAM2.1**。
- **零 AI 确定性路线的代码** 加进 `worker/hrc_worker/matte.py`：`median_background` + `diff_alpha`（帧差/中值背景）
  与 `feather_alpha`（Gaussian 软边）；用 SWORD 真实帧做了差分 mask demo（[preview/upscale_lab/diff_matte_demo.png](preview/upscale_lab/diff_matte_demo.png)）。
  `extract_matte` 的边界泛洪（确定性连通域）仍是 native 路线的 matte。新 helper 尚未接进 HTTP/CLI。worker 20 tests 通过。

> **架构提醒（对前面“整帧不抠图”结论的限定）**：按 [ARCHITECTURE.md](docs/ARCHITECTURE.md) §2/§7 与
> [ASSET_FORMAT.md](docs/ASSET_FORMAT.md) §3，资产库的 `hd/<hash>.png` **必须是已抠出的透明精灵/UI**，运行期是
> “低清块哈希 → 查表 → source-over 叠透明 PNG”；`Worker /compile` 固定是 **matte@1x → bleed@1x → upscale**。
> 所以 **matte 是必需的资产步骤**，整帧无 matte 的 ScaleFX/xBRZ/VTracer 只是 RGB 放大算法选型与整帧预览，不能替代资产库。
> （先 upscale 再加 alpha 的示例也会有背景彩边，违背 1× bleed 设计。）修正后的流水线选型见 [docs/UPSCALE_LAB.md](docs/UPSCALE_LAB.md) 文末
> “架构校正：为什么抠图是必需资产步骤”。

### 2026-12-19 续 6：matte-first 资产链接入 xBRZ / ScaleFX（完整链路实跑）

- Worker 新 backend：**`xbrz`**（alpha-aware C++ driver，2–6×）与 **`scalefx`**（ScaleFX-rs 9×→Lanczos 到目标倍率）。
  两者都在 **matte@1x → bleed@1x** 之后放大（不是无 matte 整帧路线）；缺二进制时回退 native 并在 notes 说明。
- `hrc sam-ingest` 新增 **`--upscaler native|xbrz|scalefx|vtracer`**，把“整帧 SAM3-LiteText mask → tile alpha →
  `/compile` 指定放大器 → `set_hd` → `hrc overlay`”接成一条链。Worker 已部署到 GPU 服务器并重启：
  `/health` 的 `xbrz`、`scalefx` 均为 `available=true`；二进制位于 `~/hrc_tools/hrc_worker_deploy/bin/`。
- **SWORD 实跑**（`work/sword/frames_sample` 前 3 帧，8 masks / 46 tile claims，written 26 / unchanged 20 / failed 0）：
  `hrc sam-ingest ... --upscaler scalefx` → `assets/SWORD` 中 **23 个 `sam3_litetext+scalefx` + 338 个 `native`**；
  `hrc overlay --assets assets\sword` → **tile hits 140/140（100%）**，1280×800 → [preview/sword_scalefx/hd.png](preview/sword_scalefx/hd.png)。
  xBRZ 版本的同款预览也留存：[preview/sword_xbrz/hd.png](preview/sword_xbrz/hd.png)。
- 单 tile Worker `elapsed_ms` 均值（同批 32×32 SAM 前抠块）：native 4.6ms、**ScaleFX 10.3ms**、xBRZ 76.9ms；
  3 帧 SAM-ingest 总耗时 scalefx 3.4s（暖机） vs xbrz 9.8s（含 SAM 调用与 HTTP 往返）。

## 许可

MIT（本仓库原创代码）。引用的上游项目（DOSBox Staging、DOSBox-X、SAM 3.1、VTracer…）各有自己的许可，见 [docs/RESEARCH.md](docs/RESEARCH.md)。
