# 真实模拟器适配 · DOSBox Staging 0.83.1 调研与 Hook 设计

> 状态：**调研 + 设计**。本仓库尚未包含 DOSBox Staging 的 patch 分支（编译/运行它需要外部源码树与工具链），因此
> Step 1 的闭环目前由 `builtin-demo` 参考容器 + `hrc serve` TCP 桥 + `hrc conformance` 承担。
> 下面每一条上游结论都在 2026-12-18 读源码/发布 API 核实过（无法确认的标 **UNVERIFIED**），
> 用于把「往 DOSBox 接 hrc/1」从猜测变成一张施工图。

## 0. 先看结论

1. **DOSBox Staging v0.83.1（2026-11-14 发布）没有 save state。** 全仓无 state 模块；issue #313 已以 `won't do` 关闭。
   `save_state` / `load_state` 必须原创新写（工作量最大：CPU、内存、PIC/timer、VGA、键盘、DOS 结构、设备…），或改用有 savestate 的 DOSBox-X。
2. **有 HTTP API，但只有内存/CPU/DOS 探针**：`/api/v1/cpu/state`、`/api/v1/dos/internals`、`/api/v1/memory/...`（读写）、`/api/v1/dosbox/info`。
   **没有 framebuffer / 输入 / 单步 / 存读档** 路由。它有个很好的特性：HTTP 线程的命令通过 `Webserver::Bridge::ProcessRequests()` 在**模拟线程**里执行
   （`normal_loop()` 和 `paused_tick()` 会泵它）。这是新控制原语的天然挂载点。
3. **有 `[render] dedithering`**（off / on / 0-100；仅 OpenGL 输出路径生效），这部分你的预期正确。
4. **没有专门的无头开关**。SDL3 自带 `dummy` 和 `offscreen` 视频驱动，可以在 `SDL_VIDEODRIVER` 里指定；
   但「DOSBox Staging 在它们上面能否创建窗口 + 软件渲染器」**UNVERIFIED**（需要实验）。音频可 `nosound=on`。
5. **真正的难点是确定性单步**：主循环 `normal_loop()` 用墙钟（`increase_ticks()` 从 `steady_clock` 回填 tick 预算）、
   呈现节流也在墙钟上。必须把 `timer.h` 的时钟函数虚拟化、绕过呈现计时门、固定 cycles、`nosound`，
   在 `RENDER_EndUpdate(false)` 里计帧，并在第 n 帧后让出回控制面。
6. **备选 DOSBox-X（2026.12.01）**：有 savestate（`src/misc/savestates.cpp`），有 agent/debugger JSON-RPC（`src/agent/*`，named pipe/Unix socket）
   和 Monitor TCP；但仍未发现 framebuffer / 输入的外部接口，也没有明确的无头模式。它可能是「save_state 不用写」的捷径，其余 4 个原语仍得加 hook。

---

## 1. 上游事实（DOSBox Staging v0.83.1；main = 0.84.0-alpha，2026-12-17 的 dev-latest）

| 上游能力 | 结论 | 依据（文件 / 标识符） |
|---|---|---|
| 最新稳定 | **v0.83.1**，2026-11-14（v0.83.0 2026-08-27；main 标 0.84.0） | GitHub releases/tags |
| save state | **无** | 无 state 模块；issue #313 closed `won't do` |
| 去抖动 | `[render] dedithering`：off/on/0-100 | `src/gui/render/render.cpp` 的 `set_dedithering()`；OpenGL 输出才生效。另有 `[render] deinterlacing` |
| HTTP API | 有，默认关；`[webserver] webserver_enabled / webserver_bind_address(127.0.0.1) / webserver_port(8086)` | `src/webserver/webserver.cpp` 的 `setup_api_handlers()` + `run()`。路由：`GET /api/v1/cpu/state`、`GET /api/v1/dos/internals`、`GET/PUT /api/v1/memory/:offset/:len`（及 `/:segment/:offset/:len`）、`POST /api/v1/memory/allocate|free`、`GET /api/v1/dosbox/info`；main 多 `POST /api/v1/dosbox/shutdown` 与静态文件根。**没有** framebuffer/input/step/save 路由 |
| webserver 在线程安全 | `Webserver::Bridge::ProcessRequests()` 在模拟线程执行；被 `normal_loop()` 和 `paused_tick()`（`src/dosbox.cpp`）泵 | `src/webserver/bridge.{h,cpp}`；cpp-httplib + nlohmann::json，独立线程收请求 |
| 调试器 | 构建开关 `-DOPT_DEBUGGER=ON`（默认 OFF；还有 `OPT_HEAVY_DEBUGGER`），产物 `dosbox_with_debugger`；是 ImGui 窗口（显示绑定） | `src/debugger/debugger.cpp`；`mem_readb_checked`/`mem_writeb_checked`（SM 命令）、`CBreakpoint::AddBreakpoint`（INT3/内存/中断）、`SaveMemory`。调试器不是远程接口 |
| 无头 | **无专门选项/环境变量**；`GFX_InitSdl()` 调用 `SDL_Init(SDL_INIT_VIDEO)`，失败则 `E_Exit()` | `src/gui/sdl_gui.cpp`（不在 headless 环境下运维的硬前提） |
| 发布构建 | CMake ≥3.25 + C++23；Windows 预设有 VS2022（需 “C++ Clang tools for Windows” + vcpkg）；Linux 预设用系统库（SDL3、SDL3_image、FluidSynth、MT32Emu、SpeexDSP、zlib-ng、libpng、IIR、asio、OpusFile、ALSA、OpenGL、GTest）或 vcpkg | `CMakeLists.txt`、`docs/build-linux.md`、`docs/build-windows.md`；构建耗时 **UNVERIFIED**（vcpkg 首次配置/build 全部依赖可能很久） |
| 存档其他线索 | 无官方 PR/fork；历史上只有第三方 DOSBox 0.74 的 savestate 实验（bladeSk/DOSBox-pixel-perfect、ACTPic/savestatesdosbox，已归档/很旧） | GitHub 搜索；不能直接用于 Staging |

---

## 2. 五个原语分别怎么接（基于 v0.83.1 / main 的代码位置）

### 2.1 `read_frame()` — 从渲染器抓「游戏原生分辨率」

- v0.83.1 的帧输出在 `src/gui/render/render.cpp`：VGA scanline 回调 → `RENDER_DrawLine` 函数指针 → 逐行写；
  **每帧结束**处是 `RENDER_EndUpdate(false)`，由 `src/hardware/video/vga_draw.cpp` 的 `VGA_DrawSingleLine` / `VGA_DrawEGASingleLine` / `VGA_DrawPart` 在垂直回扫时调用；
  `RENDER_EndUpdate(true)` 是 aborted scanout（不要当帧）。
- 原始（已转成 32-bit/索引格式，未放大）像素在 `render.scale.cache`（`std::vector<uint32_t>`），
  pitch = `render.scale.cache_pitch`，几何在 `render.src`（`ImageInfo`），调色板在 `render.palette.rgb`（`std::array<Rgb888,256>`）。
  数据模型见 `src/misc/rendered_image.h` 的 `RenderedImage { params, pitch, image_data, palette, is_flipped_vertically }`。
- **main 分支**新加了 `render.last_complete_source` 与 `RENDER_GetCurrentImage()`（非拥有者 `RenderedImage`）；
  v0.83.1 **没有** 这个 latch → 在 `RENDER_EndUpdate(false)` 里自己把 cache 拷出一份（或在回调里直接序列化）。
- 像素格式 `enum PixelFormat`（`src/misc/video.h`）：`Indexed8`（1 字节索引 + palette）、
  `RGB555_Packed16` / `RGB565_Packed16`（host endian u16）、`BGR24_ByteArray`、`BGRX32_ByteArray`。
  很多 VGA/EGA/文本模式**已经是 BGRX32**（调色板在绘制时已应用）→ 你的适配器至少需要 BGRX32→RGBA8；Indexed8 则查 palette。
- **游戏分辨率**：`compress_raw_frame()` 的逻辑（`src/capture/capture_video.cpp`）可照抄：
  `rendered_double_scan` 时跳过隔行（只取每 2 行），`rendered_pixel_doubling` 时跳过隔列（只取每 2 列）。
  例：160×120 的原生画面在 320×240 的 cache 上要这样压回来。
- 现有可参考的截图路径：`CAPTURE_AddFrame(RenderedImage, fps)` → `src/capture/image/image_capturer.{h,cpp}`（raw/upscaled/rendered）；
  以及 `handle_capture_frame()`（v0.83.1 读 live `render.scale.cache`）。
- 把读到的像素封装成 hrc `FramePayload`（RGBA8 + base64）。建议在 hook 里缓存一块「上一完整帧」，`read_frame` 只 memcpy，不要跨线程直接碰 `render` 成员。

> 不要直接抓最终窗口的 texture：那已经经过输出缩放/着色器/去抖动；协议要的是原始未缩放帧。

### 2.2 `send_input(event)` — 从模拟线程注入

- **键盘**：`KEYBOARD_AddKey(key, pressed, ...)`（`src/hardware/input/keyboard.h/.cpp`，第二参数 `KeyTranslation`；AUTOTYPE 内部用 `add_autotyped_key()`）。
  也可以合成一个 `SDL_Event` 后调用 `MAPPER_CheckEvent(SDL_Event*)`（`src/gui/mapper.cpp`）——这样会尊重用户的键位重映射与 mapper 的绑定
  （`CKeyEvent::Active` → `KEYBOARD_AddKey(KBD_KEYS, is_pressed)`）。推荐：协议 key → SDL scancode → 合成 SDL keydown/keyup → `MAPPER_CheckEvent`；fallback 直接 `KEYBOARD_AddKey`。
- **鼠标**：`MOUSE_EventMoved(x_rel, y_rel, x_abs, y_abs)`、`MOUSE_EventButton(MouseButtonId{Left,Right,Middle,Extra1,Extra2}, pressed)`、
  `MOUSE_EventWheel(float)`（`src/hardware/input/mouse.h`）。这些由 `handle_mouse_motion` / `handle_mouse_button` / `handle_mouse_wheel`（`sdl_gui.cpp`）正常调用。
  注意：窗口不活跃时事件会被丢（`MOUSE_NotifyWindowActive`），在无头驱动下要确保 active 状态正确。
- 以上都必须在**模拟线程**执行（借 `Webserver::Bridge::ProcessRequests()` 的队列，或者自己的 command queue 由 `normal_loop` 泵）。

### 2.3 `step_frame(n)` — 最贵的一块：确定性虚拟时钟

现状（`src/dosbox.cpp`）：`DOSBOX_RunMachine()` → `normal_loop()`（每 emulated ms：`(*cpudecoder)(); PIC_RunQueue(); TIMER_AddTick()`）；暂停时进 `paused_tick()`（只泵事件，不模拟）。

- `increase_ticks()`：用墙钟（`steady_clock`）把 `ticks.remain` 补到 1–20 ms 的预算；**这就是你先要替换的东西**。
- `src/hardware/timer.h` 的 `GetTicks()` / `GetTicksUs()` / `GetTicksDiff()` / `GetTicksSince()` / `GetTicksUsSince()` 全是 inline 的 `std::chrono::steady_clock` 读表
  （`system_start_time` 在 `timer.cpp`）→ **一个 choke point**，可加 `hrc_virtual_clock` 分支统一改成虚拟时间。
- 其他读表/节流的调用点：`normal_loop`/`rebase_wall_clock_on_resume`/`paused_tick`（`SDL_DelayPrecise(1ms)`）；
  `sdl_gui.cpp` 的 `GFX_MaybePresentFrame()`、`adjust_ticks_after_present_frame()`、`GFX_PollAndHandleEvents()`（20 ms joystick poll）、窗口 resize quiet period。
  → step 模式下要绕过「呈现才推进时间」的门。
- `PIC_FullIndex() = PIC_Ticks + PIC_TickIndex()`（`src/hardware/pic.h`）：仿真时间本身已经是确定性的；
  VGA scanout 用 `PIC_AddEvent()`（模拟 ms）调度 → 保持它。
- **CPU 速率**：`CPU_CycleAutoAdjust` 是由墙钟推导的（快慢调节）→ step 模式下关掉自动调节，固定 `cycles`（config/`CPU_Cycles`）。
- **声音**：`mixer_thread_loop()`（`src/audio/mixer.cpp`）被 SDL 音频实时驱动，块长来自 `PIC_AtomicIndex()` → 用 `nosound = on`（或替换 pacing）。
- **暂停**：`DOSBOX_RequestUserPause/Resume`、`DOSBOX_RequestAutoPause/Resume`、`DOSBOX_IsPaused`（`src/dosbox_pause_fsm.h`、`dosbox.cpp`）。
  暂停 FSM 本身不能「跑 n 帧」再停；要实现自己的 `hrc_step_loop(n)`：在模拟线程上反复调用正常的 emulated-ms 推进，计 `RENDER_EndUpdate(false)` 次数，到 n 后把控制权还给 bridge 并唤醒等待的 HTTP 请求。
- **随机性**：`src/misc/support.cpp` 里 `create_randomizer()` 可能使用 `std::random_device` —— 全量确定性审计 **UNVERIFIED**；对 conformance（`save → step 2 → replay`）而言，只要求固定种子/状态内随机数。

> 验收：`hrc conformance` 的第 3、5、6 条（step 计数、save/load 往返、两次重放逐字节相同）会把上面的错误都抓出来。

### 2.4 `save_state(id)` / `load_state(id)` — 上游没有，必须自己实现或换 DOSBox-X

**在 Staging 上自己写需要覆盖**（游戏无关、全机器快照）：
CPU 寄存器+标志、段/保护模式相关状态（DOS 下多半是 real mode/Unreal/P-mode 混合）、
全部内存（常规/UMB/XMS/EMS/DOS 分配链）、PIC 与 PIT/timer 的事件队列（`PIC_AddEvent` 已排的事件）、
VGA 寄存器/显存/调色板/渲染器状态、键盘控制器与 LED、鼠标、DMA/声卡（若 `nosound` 可忽略声卡）、
DOS 内核结构（PSP、SFT、当前目录、设备驱动…）、随机数发生器状态。
这是一个「把 emulator 序列化」的大项目 —— 不要低估。可先做「同帧内 save/load」的受限版，满足 conformance 的 roundtrip 检查即可；
真实游戏的树搜索需要完整状态。

**更现实的捷径：DOSBox-X（2026.12.01）**

- **有 savestate**：`src/misc/savestates.cpp`；`AddSaveStateMapper()` 由 `src/dosbox.cpp` 调用（mapper 热键，具体键位 UNVERIFIED）。
  `[dosbox]` 设置：`autosave`（间隔+槽）、`saveslot`（1–100）、`savefile`、`saveremark`、`forceloadstate`、`compresssaveparts`。
  **设备覆盖范围与 C++ 内部 API UNVERIFIED**（文件两次抓取超时）；要实验验证 VGA/声音/鼠标是否都还原。
- **外部控制**（无 HTTP API，三条通道）：
  1. **agent/debugger JSON-RPC 服务**：`src/agent/{bridge,debugger,parser,protocol,server,trace,transport}` + `include/agent/*.h`；
     `AgentServer::StartFromConfigFile/Start/HandleJsonRpc`；传输 `AgentTransport::NamedPipe | UnixSocket`；
     在 `Normal_Loop()` 里由 `dosbox_agent::AGENT_BridgePump()` 泵（需编译 `C_DEBUG && C_DOSBOX_AGENT`）。
     `DebuggerAdapter`：Pause、Continue、Step(Into/Over)、ReadMemory/WriteMemory（分段/线性/物理）、GetRegisters、CreateBreakpoint/DeleteBreakpoint、
     StartTrace/ReadTrace、ExecuteDiagnosticCommand、StartTargetAtEntry、TerminateTarget。
     `[dosbox] mcp_server = "…TCP port of the external debugger MCP server on 127.0.0.1, 0 = disabled"`（与 agent server 的对应关系 UNVERIFIED）。
  2. **Monitor**：`src/monitor/monitor.h`，`Monitor::StartMonitor()`（TCP，默认 4444；Linux 可 Unix socket），
     命令只有 `system_restart / system_reboot / kill / info / config(get|set) / change / help`。没有内存/framebuffer/输入。
  3. **调试器内存读写** 走上面的 DebuggerAdapter 或 Monitor 的 `change`（具体形式 UNVERIFIED）→ 可作未来「内存探针」的状态摘要来源。
- **没有找到 framebuffer / 键盘输入的外部接口**（UNVERIFIED：可能我没读全）；**没有 headless/dummy 选项**（源码 grep）。
  第三方有人在 Xvfb 下跑它。
- 构建：autotools（configure.ac/Makefile.am/autogen.sh）+ Windows VS 工程（`vs/`）；源码大小/构建耗时 UNVERIFIED。

**建议**：若目标是「先有一个真实 DOS 游戏能跑通」，DOSBox-X 的 savestate 省掉最危险的一步，但需要给它补
framebuffer / input / step 三个 hook；若目标是「现代代码 + 干净 fork」，就在 Staging v0.83.1 上按 §2.1–2.3 加 `src/hrchook/` 并把 §2.4 当作独立项目排期。

### 2.5 `inject_overlay(hash_table)` — 在容器内还是宿主？

两条路：

- **宿主 runtime 叠加（本仓库 `OverlayRuntime` 已实现）**：容器只需 `read_frame(raw)`，宿主按块 hash 查 `hd/*.png` 叠画。
  需要模拟器每帧把 raw 帧送出（本机同一进程/环回 TCP，带宽可控：160×120×4=76.8 KB/帧）。**推荐先用这条**。
- **容器内叠加**：容器实现 `inject_overlay` + `read_frame present`。若用 SDL 的 software/texture renderer 在最终输出前叠画，
  可把宿主从每帧数据通路里去掉；但协议 PNG 字节必须解码并驻留内存。参考容器直接复用 `hrc_core::composite_frame`（语义相同）。

---

## 3. 无头运行与构建注意

- SDL3 的 `dummy` 驱动（`src/video/dummy/SDL_nullvideo.c`）和 `offscreen`（`src/video/offscreen/SDL_offscreenvideo.c`）都存在；
  SDL 在 hint `SDL_VIDEODRIVER`（SDL3 的 hint 名 `SDL_HINT_VIDEO_DRIVER`）指定时激活。它们模拟一个 1024×768 XRGB8888 的窗口帧缓冲；
  `offscreen` 在启用 EGL 构建时还能给 GLES/EGL 上下文。**SDL_CreateWindow / SDL_CreateRenderer 在 dummy 上是否可用：UNVERIFIED**（SDL_video.c 抓取超时）。
- 在 Staging 里：`create_renderer()` 会捕获 OpenGL 初始化失败并回退到 `SdlRenderer`（texture/software 路径）；只有 SdlRenderer 也失败才 `E_Exit()`。
  `GFX_GetHostRefreshRate()` 查询失败只是打日志并返回 60 Hz → 不致命。所以「`SDL_VIDEODRIVER=offscreen` + 软件渲染 + 禁用 GL shader」值得首先实验。
- `[mixer] nosound = on`；`[sdl] window_size`/`fullscreen=false`；关闭 shaders。`[render] dedithering` 是编译期处理（不吃光栅 GPU 的运行时开销？——它仍是渲染链的一步，由 OpenGL shader 实现；Step 阶段可以关掉它）。
- 构建（Windows）比较重：VS2022 preset + vcpkg；本机没有 MSYS2 构建文档（UNVERIFIED）。Linux CMake preset 用系统依赖（SDL3 ≥?、SDL3_image、SpeexDSP…）。
- 版本锁定：**以 v0.83.1 为 fork 基线**（main 正在 0.84.0-alpha，API 在动；`RENDER_GetCurrentImage()` 只在 main 有）。

---

## 4. 如果写 `src/hrchook/`：文件级施工单（建议）

| 步骤 | 文件 | 要做什么 | 验收 |
|---|---|---|---|
| A. 桥 | `src/hrchook/hrchook.{h,cpp}`；`src/dosbox.cpp` | TCP listener（loopback）；把收到的 JSON 命令抽成任务放入队列；复用 `Webserver::Bridge` 或自己的 `HrcBridge::ProcessRequests()`，在 `normal_loop()`/`paused_tick()` 里泵；模拟线程之外绝不碰 renderer 状态 | `hrc probe --container tcp://…` 打 `hello` |
| B. raw 帧 | `src/gui/render/render.cpp`（`RENDER_EndUpdate(false)` 之后）、`src/hardware/video/vga_draw.cpp` 调用链 | latch 一份 `RenderedImage`（copy `render.scale.cache`）；按 `rendered_double_scan` / `rendered_pixel_doubling` 取原生分辨率；`PixelFormat` → RGBA8；`Indexed8` 查 `render.palette.rgb` | conformance #2；`hrc capture` 看到 320×200 像素画 |
| C. 输入 | `src/hardware/input/keyboard.{h,cpp}`、`mouse.h`、`src/gui/mapper.cpp` | key down/up/tap → 合成 SDL_Event → `MAPPER_CheckEvent`（或 `KEYBOARD_AddKey`）；mouse move/button 调用 `MOUSE_Event*`；保证 window active 状态 | conformance #4；游戏里真的动了 |
| D. 虚拟时钟/单步 | `src/hardware/timer.h`（`GetTicks*` 家族）、`src/dosbox.cpp`（`increase_ticks`、`normal_loop`、`paused_tick`）、`src/gui/sdl_gui.cpp`（`GFX_MaybePresentFrame`、`adjust_ticks_after_present_frame`）；`src/gui/render/render.cpp`、`vga_draw.cpp` 计帧；`nosound` | step 模式：虚拟 ms 预算推进；关墙钟节流与自动 cycles；每 n 次 `RENDER_EndUpdate(false)` 后出循环返回；n=0 不变 | conformance #3、#6；重复跑同 n 帧字节相同 |
| E. 快照 | 新模块 `src/hrchook/state.{h,cpp}`（或 DOSBox-X `savestates.cpp`） | 完整机器状态（见 §2.4）+ `frame_index`；按 id 存内存/临时文件；load 后 renderer latch 也要替换 | conformance #5、#8；`hrc compile` 能 BFS |
| F. 叠表 | `hrchook` 解 base64 PNG → 内存表；在读取 final surface 前或输出 present 时按块 hash 叠画 | 可选；先用宿主 `OverlayRuntime` 即可（把 raw 帧经协议带回宿主） | present == raw 最近邻 2×（conformance #7） |
| G. 无头运行 | `SDL_VIDEODRIVER=offscreen` 或 `dummy`；`nosound=on`；关 shader；Linux: 容器内跑 Xvfb 作为 fallback | 让它真的无窗口/无前台跑 | 多次启动无人工介入；`hrc compile` 全流程 |

**不要做的**：不要抓最终窗口 texture（已经被缩放/滤波）；不要在 HTTP 线程碰 renderer；不要依赖 `paused_tick` 能模拟（它不模拟）；不要把普通 `GetTicks` 留着（n 步与实时混合会破坏确定性）。

---

## 5. 横向扩展：QEMU / 86Box（Win98，后续）

> 本次未对这些做源码级核实，下面是接口方向与注意点（**UNVERIFIED**，施工前须对目标版本验证）。

- **QEMU（Linux Docker 无头挂机）**：
  - QMP（`-qmp unix:/path,server,nowait`）：`stop` / `cont` 控时钟；`savevm <tag>` / `loadvm <tag>` 走 HMP `human-monitor-command`（或 `migrate` 到文件做快照）；`human-monitor-command` 里 `screendump <file> [device]` 得到 **PPM (P6)** 截图（可换成 PNG 需自己转）；`sendkey` 只支持按下+延时+抬起，键 down/up 分开要用 QMP `input-send-event`。
  - 内存探针：HMP `xp /…`（或 gdbstub）读 guest 物理内存——可做「状态摘要」。
  - 无头：`-display none` / `-vga std` 仍会渲染显存；`screendump` 可离线取当前 VGA 画面。快照是否覆盖你要的所有设备取决于机器配置（声音/加速）。
  - `qcow2` 内部快照与 QMP savevm 各有坑（overlay/外部快照）；测试前先验证。
- **86Box**：目前没查到稳定的 QMP 式远程 API（**UNVERIFIED**；可能有内置 `86box.cfg` / 自动化/调试选项）。大概率要走 UI 自动化或自己加 hook；本轮不建议优先。
- 无论哪个，适配器对外都只暴露 hrc/1 的 5 个原语，上层 Rust/Python/资产规范一行不改。

---

## 6. 风险与未知

- SDL3 `dummy`/`offscreen` 下 DOSBox Staging 能否创建 renderer/窗口（UNVERIFIED）。
- `save_state` 自研的覆盖完整性与工作量（很大）；DOSBox-X 的 savestate 是否覆盖 VGA/鼠标/音频（UNVERIFIED）。
- `std::random_device` 等非确定性来源的全量审计（UNVERIFIED）。
- 486/386 精确周期、浮点、自修改代码等对确定性 replay 的影响。
- C++ Hook 与上游的版本漂移（fork 需固定 tag；main 的 0.84.0-alpha API 在变）。
- 真实游戏里 2D 帧存在大量抖动/调色板循环 → 资产数量可能爆炸（参考游戏 1173 块已经不算小）；需要 block 策略（更大 tile、选取区域、背景跳过等）在真实数据上验证。
- 合法来源的 DOS 共享软件/自由游戏 ROM 需自备；本仓库不含任何 ROM。
