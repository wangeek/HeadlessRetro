# 上游核实记录（2026-12-18）

所有“事实”都来自直接抓取官方仓库源码/发布 API/包索引；没有用记忆。`UNVERIFIED` = 未能确认。
Web 搜索工具本次不可用，大部分直接读 GitHub API / jsDelivr / PyPI / Hugging Face API（HF 走 hf-mirror）。

## DOSBox Staging

- 最新稳定：**v0.83.1**，2026-11-14；v0.83.0 2026-08-27；main 标 0.84.0-alpha（dev-latest 滚动）。
  <https://api.github.com/repos/dosbox-staging/dosbox-staging/releases/tags/v0.83.1>
- **无 save state**：全仓无 state 模块；issue #313 (`Save States support`) closed `won't do`（2024-09-29）。
  <https://github.com/dosbox-staging/dosbox-staging/issues/313>
- `[render] dedithering`（off/on/0-100）与 `deinterlacing`：`src/gui/render/render.cpp` `set_dedithering()`（OpenGL 输出生效）。
- HTTP API：`[webserver] webserver_enabled`（默认 off）、bind 127.0.0.1、port 8086；`src/webserver/webserver.cpp` 的 `setup_api_handlers()`。
  路由：`GET /api/v1/cpu/state`、`GET /api/v1/dos/internals`、`GET/PUT /api/v1/memory/:offset/:len`（及 segment 变体）、
  `POST /api/v1/memory/allocate|free`、`GET /api/v1/dosbox/info`（main 加 shutdown）+ 静态挂载。**没有 framebuffer / 输入 / 单步 / 存档**。
  在线程模型：`Webserver::Bridge::ProcessRequests()` 在模拟线程被 `normal_loop()`/`paused_tick()` 泵。
  <https://github.com/dosbox-staging/dosbox-staging/tree/v0.83.1/src/webserver>
- 调试器：`-DOPT_DEBUGGER=ON`（默认 OFF），产物 `dosbox_with_debugger`；是 ImGui GUI（`src/debugger/debugger.cpp`），
  `mem_readb_checked` / `mem_writeb_checked` / `CBreakpoint::AddBreakpoint` 等存在。
- 渲染/帧：`RENDER_EndUpdate(false)`（`src/gui/render/render.cpp`，由 `src/hardware/video/vga_draw.cpp` 的 VGA_Draw* 在 vretrace 调用）；
  v0.83.1 的原始缓存 `render.scale.cache`、`render.scale.cache_pitch`、`render.src`、`render.palette.rgb`；
  main 才有 `render.last_complete_source` + `RENDER_GetCurrentImage()`；`RenderedImage` 在 `src/misc/rendered_image.h`；
  参考 `compress_raw_frame()`（`src/capture/capture_video.cpp`）的 double-scan / pixel-doubling 去除。
- 主循环/计时：`src/dosbox.cpp` 的 `normal_loop()` / `paused_tick()` / `increase_ticks()` / `DOSBOX_RunMachine()`；
  `src/hardware/timer.h` 的 inline `GetTicks*, std::chrono::steady_clock`；`PIC_FullIndex()`（`pic.h`）= `PIC_Ticks + PIC_TickIndex()`；
  `PIC_AddEvent()` 按 emulated ms 排程；`dosbox_pause_fsm.h` 与 `DOSBOX_Request*Pause*`；混音线程 `mixer_thread_loop()`（`src/audio/mixer.cpp`）。
- 输入：`KEYBOARD_AddKey(key, pressed, KeyTranslation)`（`src/hardware/input/keyboard.h`）；
  `MAPPER_CheckEvent(SDL_Event*)` + `CKeyEvent::Active`（`src/gui/mapper.cpp`）；
  `MOUSE_EventMoved(x_rel,y_rel,x_abs,y_abs)` / `MOUSE_EventButton(MouseButtonId, pressed)` / `MOUSE_EventWheel(float)`（`src/hardware/input/mouse.h`）；
  窗口不活跃会丢鼠标事件（`MOUSE_NotifyWindowActive`）。
- 无头：源码里没有 headless/dummy 选项；`GFX_InitSdl()` `SDL_Init(SDL_INIT_VIDEO)` 失败 `E_Exit()`；`create_renderer()` 在 GL 失败时回退 `SdlRenderer`；
  `GFX_GetHostRefreshRate()` 失败仅 warnings 返回 60。SDL3 的 `dummy`（`src/video/dummy/SDL_nullvideo.c`）/`offscreen`（`src/video/offscreen/SDL_offscreenvideo.c`）存在，
  由 hint/SDL_VIDEODRIVER 激活；**DOSBox Staging 在其上的窗口/渲染器可行性 UNVERIFIED**。
- 构建：CMake ≥3.25、C++23；Windows preset VS2022 + “C++ Clang tools for Windows” + vcpkg；Linux system/vcpkg preset；构建耗时 UNVERIFIED。
  <https://github.com/dosbox-staging/dosbox-staging/blob/main/docs/build-windows.md> · <.../docs/build-linux.md>
- 无 Staging 的 savestate fork/PR 可确认；顺带：`pmarreck/dosbox-staging-ANSI-server`（Staging fork，ANSI 画面/键盘 telnet，2025-10）——不同目标，仅记录。

## DOSBox-X（备选）

- 最新 release **2026.12.01**（2026-12-01）。<https://api.github.com/repos/joncampbell123/dosbox-x/releases/latest>
- **savestate**：`src/misc/savestates.cpp`；`AddSaveStateMapper()` 由 `src/dosbox.cpp` 调（键位 UNVERIFIED）；`[dosbox] autosave/saveslot(1-100)/savefile/saveremark/forceloadstate/compresssaveparts`；
  **覆盖的设备与 C++ API UNVERIFIED**（文件两次抓取超时）。
- agent/debugger JSON-RPC：`src/agent/*`、`include/agent/*.h`；`AgentServer::StartFromConfigFile/Start/HandleJsonRpc`；NamedPipe/UnixSocket；
  在 `Normal_Loop()` 由 `dosbox_agent::AGENT_BridgePump()` 泵（需 `C_DEBUG && C_DOSBOX_AGENT`）；`DebuggerAdapter`：Pause/Continue/Step、ReadMemory/WriteMemory、
  GetRegisters、CreateBreakpoint/DeleteBreakpoint、StartTrace/ReadTrace、ExecuteDiagnosticCommand、StartTargetAtEntry、TerminateTarget。
  `[dosbox] mcp_server` = TCP port（0 disabled）——和 agent server 的确切关系 UNVERIFIED。
- Monitor：`src/monitor/monitor.h` 的 `Monitor::StartMonitor()`，TCP 默认 4444 / Unix socket；命令 `system_restart/system_reboot/kill/info/config/change/help`，无内存/framebuffer/输入。
- **没有找到 framebuffer、键鼠输入的外部接口**（UNVERIFIED）；**没有 headless 选项**（grep `src/dosbox.cpp`）；有人在 Xvfb 下跑（第三方）。
- 构建：autotools + Windows VS 工程（`vs/`）；耗时 UNVERIFIED。

## SAM 3.1（Segment Anything，Meta）

- **存在**：`facebookresearch/sam3` 的 `RELEASE_SAM3p1.md`：“SAM 3.1 — March 27, 2026”；新增 Object Multiplex（128 对象时约 7× 快）。
- 权重：HF **`facebook/sam3.1`**（gated: manual；license “other”；`sam3.1_multiplex.pt` + `config.json`）。
- 安装：`git clone https://github.com/facebookresearch/sam3 && pip install -e .`；**PyPI 的 `sam3` 属于 Roboflow，不是 Meta 项目**。
- 主类/签名（main，源码核实）：
  - `build_sam3_image_model(bpe_path=None, device="cuda" if torch.cuda.is_available() else "cpu", eval_mode=True, checkpoint_path=None, load_from_HF=True, enable_segmentation=True, enable_inst_interactivity=False, compile=False)`
  - `build_sam3_video_predictor(*model_args, gpus_to_use=None, **model_kwargs)`；
    `build_sam3_multiplex_video_predictor(checkpoint_path=None, bpe_path=None, max_num_objects=16, multiplex_count=16, …)`；
    `build_sam3_predictor(checkpoint_path=None, bpe_path=None, version="sam3.1", …)`
  - 图像：`Sam3Processor(model, resolution=1008, device="cuda", confidence_threshold=0.5)` → `set_image(image, state=None)` → `set_text_prompt(prompt: str, state)`，
    `add_geometric_prompt(box=[cx,cy,w,h] 0..1, label=True, state)`；state 结果键 `masks, masks_logits, boxes, scores`。图像 API 没有公开的 point prompt 方法（UNVERIFIED：SAM1/2 风格 interactivity 可经 `enable_inst_interactivity`）。
  - 视频/时序（记忆）：`handle_request({"type":"start_session", "resource_path": …, "session_id": …})`、`add_prompt(session_id, frame_index, text, points, point_labels, clear_old_points, bounding_boxes, …)`、
    `handle_stream_request({"type":"propagate_in_video", session_id, propagation_direction:"both", …})`→流式 `{frame_index, outputs}`。
- 硬件：README 写 Python ≥3.12、torch ≥2.7、**CUDA ≥12.6**（安装示例 torch 2.10+cu128）。本机 torch 2.7.1+**cu118** 低于其 CUDA 底线 → 风险。
  CPU fallback 代码路径存在，端到端性能 UNVERIFIED。模型 848M 参数（VRAM 未公布 → UNVERIFIED）。
- 许可：代码/权重是 **SAM License**（自定义；不是 MIT——PyPI classifier 是错的）。非独占、全球、免费、可再分发但需随附协议；禁止 ITAR/军事/核/间谍/武器等用途；无明确非商用限制（非法律意见）。
- 我们的用法：**只当 matte 阶段的文本提示分割器**（可选，`backend="sam"`，`worker/hrc_worker/backends.py::sam_matte`），后面仍走 native alpha 平滑放大。
- <https://github.com/facebookresearch/sam3> · <https://huggingface.co/facebook/sam3.1> · <https://pypi.org/pypi/sam3/json>

## VTracer

- PyPI `vtracer` **1.0.0**（Rust 重写），`MIT OR Apache-2.0`；旧 API 0.6.15 仍在。
- 1.0 `vtracer.pyi`：`convert_file(input_path, output_path, config=None)`；`convert_bytes(data, config=None, format=None) -> str`；
  `convert_pixels(rgba: bytes, width: int, height: int, config=None) -> str`；`Config(clustering, hierarchical, mode, filter_speckle, color_precision, layer_difference, corner_threshold, length_threshold, max_iterations, splice_threshold, simplify, path_precision, palette, max_colors, optimize, binary_threshold, adaptive, …)`；预设 `Config.bw()/poster()/photo()`。
- 旧 0.6.x：`convert_image_to_svg_py(inp, out, colormode='color', hierarchical='stacked', mode='spline', …)` 等。
- Windows/Python 3.13 有 abi3 轮子（`vtracer-1.0.0-cp38-abi3-win_amd64.whl`）。SVG→PNG：Pillow 不行；`cairosvg` 2.9.1（LGPL）或 `resvg-py`。
- <https://pypi.org/pypi/vtracer/json> · <https://github.com/visioncortex/vtracer>
- 在 worker 中为可选：`backends.py::vtracer_upscale`（缺依赖回退 native，notes 说明）。

## ScaleFX / Anime4K-CNN / xBRZ / potrace

- **ScaleFX**（Sp00kyFox）：GitHub 仓库今日 **HTTP 404**；没有 PyPI 包（`scalefx`,`pyscalefx`,`scalefx-py` 404）。第三方 Rust/TS 端口 `chrishulbert/scalefx-rs`（MIT）、`scalefx-js`（MIT）存在，是否有 CLI / 绑定 UNVERIFIED。**未集成**。
- **Anime4K-CNN**：`bloc97/Anime4K` 是 MIT；只有 GLSL shaders + TensorFlow 训练代码；没有官方 ONNX/TFLite/PyTorch 导出或 pip 包；要从 Python 用需 GLSL runtime（moderngl+EGL/OSMesa），**未集成**。
- **xBRZ**：没有 PyPI 包；`zeniko/xbrz` 仓库 404 → 没有可确认维护的 Python 绑定。**未集成**。
- **potrace**：CLI/lib，GPL v2-or-later；`pypotrace` 0.3 只有 cp37 manylinux 轮子，Windows/3.13 要自编译（UNVERIFIED）→ **未集成**（GPL 也有许可考量）。
- 结论：本次默认栈是 **native (NumPy/Pillow) + 可选 VTracer**；重型 ML 逐像素超分不在默认路径（与决策一致）。

## SDL3

- libsdl-org/SDL main：`dummy`（`src/video/dummy/SDL_nullvideo.c`，另有 evdev 变体）和 `offscreen`（`src/video/offscreen/SDL_offscreenvideo.c`）视频驱动存在；
  各自提供 1 个 1024×768 XRGB8888 的假显示，window framebuffer create/update hooks；dummy 无 GL；offscreen 在 `SDL_VIDEO_OPENGL_EGL` 构建下加 GLES/EGL + Vulkan。
- 在 dummy 上 `SDL_CreateRenderer` 走 software path 是否成功、`SDL_CreateWindow` 是否可用：**UNVERIFIED**（SDL_video.c 抓取超时）。
- <https://github.com/libsdl-org/SDL/blob/main/src/video/dummy/SDL_nullvideo.c> · <https://github.com/libsdl-org/SDL/blob/main/src/video/offscreen/SDL_offscreenvideo.c>
