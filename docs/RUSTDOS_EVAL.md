# rust-dos 考察（2026-12-18/19）

结论先说：**rust-dos 的调试/控制 API 非常契合 hrc/1，是目前最有潜力的“不用自己 patch 模拟器”的容器候选；
但它在本机 v1.10.2 上把 RICHW 的 EGA 640×350 图形显示成乱码，所以暂时不能作为这个真实游戏的适配器。**
主力仍是 DOSBox-X（[RICHW.md](RICHW.md) 的启动截图 + [DOSBOX_ADAPTER.md](DOSBOX_ADAPTER.md) 的 hook 设计）。

## 它是什么（源码核实）

- 仓库：<https://github.com/dividebysandwich/rust-dos>（唯一活跃的同名 DOS 模拟器；rust-dos.com）。
  2026-12-18 时 123★，main 最新提交 27bcd2b，release **v1.10.2（2026-12-13）**；License **GPL-2.0-or-later**。
  README 自述 “work in progress, and some games and programs may not run yet.”
- 用 Rust 写，edition 2024；模拟 386/486（默认）/Pentium/K6-2/PPro/PII/PIII，FPU、保护模式、分页、v8086；
  **不含 8086/186/286 模式**。自带 BIOS/DOS，不需系统镜像；可用 `BOOT` 启动真实 MS-DOS（未提 FreeDOS，UNVERIFIED）。
  支持 `INT 10h`、`INT 16h`、`INT 21h`、`INT 33h`；VGA mode 13h、Mode X、VESA VBE2 到 1024×768。
- 构建：Rust 2024；默认 features 含 `sdl`（SDL3 + axum 调试服务器）；库入口 `rust_dos::...` 不是稳定 API；不在 crates.io。
  有 Windows x64 zip（其 exe 还带 SDL3.dll、mt32emu 等）；Linux 有 tar/deb/AppImage；也可 libretro/web。
- 其他 Rust“DOS” 项目的防混淆：`Lichtso/DOS-Emulator`（MIT，2020 停更，只保证少数游戏）；
  `o8vm/rust_dos` 与 `Serentty/rusty-dos` 是【用 Rust 写 DOS 程序】的模板不是模拟器；`dustbox-rs` 很早期。

## 为什么令人心动：自带 HTTP/WebSocket 调试服务器

启动示例（来自官方 README / docs/llm-debugging.md）：

```sh
SDL_VIDEO_DRIVER=dummy rust-dos --no-config -d DIR --debug-server 127.0.0.1:8086
# 端口 0 让系统挑；输出行 "[DEBUG] Debug server listening on http://127.0.0.1:<port>/"
# deterministic:  --deterministic --cycles 30000 --start-time "1995-04-11 12:34:56" [--unpaced]
```

| hrc/1 原语 | rust-dos 的现成对应（debug server） |
|---|---|
| `hello` | `GET /api/status`：`video`（mode/name/frame/width/height…）、`paused`、`program`、`memory`、`cpu`、`deterministic`… |
| `read_frame(raw)` | `GET /api/screenshot?format=raw` → **RGB24** 加响应头 `x-width`/`x-height`/`x-pixel-format`；默认 PNG 且含鼠标光标。**小模式被 2× 绘制**（mode 13h 报 640×400 实际 320×200，`video.frame.doubled` 之类信息要判断）；纯文本模式可用 `/api/screen/text`。`/api/vga/dac` 有 256 项调色板。 |
| `send_input` | `POST /api/input/key` `{"key":"enter","action":"down"}` / `"up"` / `hold_ms`；`POST /api/input/type {"text":"1\n"}`；`/api/input/mouse`；`/api/input/batch`。**默认按真实时间/帧节奏输入**；确定性模式下输入只在 paused 时接受（输入点按 10 ms 的 emulated tick）。`?wait=false` 不等送达。 |
| `step_frame(n)` | `--deterministic` 下机器只在模拟时间运行：`POST /api/control/resume {"until_ms":N}` → 返回 `op`，`GET /api/control/wait?op=N&timeout_ms=…` 等到暂停。还有 `/api/control/pause`、`/api/control/step {"count":5}`（指令级 step）、`/api/frame/hash` 帧同步。**是按 emulated-ms 推进，不是“一次一帧”的 VBlank 精确步**；需要把 n 个“帧”定义成 ×ms 或按屏幕哈希变化来数。 |
| `save_state(id)` / `load_state(id)` | `POST /api/state/save {"path":"/abs/x.state"}` / `/api/state/load`。整个机器：CPU、内存、画面、声音、DOS 打开的文件；`strict_match` 要求 paused + 无排队输入，并保证从该状态起的确定性重放（`--deterministic` 下成立）。**不包含宿主机目录内容**（文件夹盘只记录路径；被写过的文件保持在磁盘上；磁盘镜像的 delta 存在 state 旁边）；有 10 分钟超时。 |
| `inject_overlay` | 没有；宿主 `OverlayRuntime` 做（把 raw 帧经协议拿回来叠）。 |

其他相关：
- 无头：`SDL_VIDEO_DRIVER=dummy`（无窗口，无 GL）；要用 GL 可用 `--hidden`（窗口隐藏不显示）。
- 声音：`--audio-output null`（精确空输出）或 `--mute`；文档明确警告不要用 SDL 的 dummy 音频测量。
- 网络：没有认证，官方说只绑 localhost。我们可在同一台机上桥接成 hrc/1（不要再暴露到不可信网络）。
- 发行：Windows zip 34.3 MB（v1.10.2，我们下的 `rust-dos-v1.10.2-windows-x86_64.zip`），
  本地解压在 `D:\Lab\_tools\rust-dos\rust-dos\`。

## 本机实测（2026-12-19，Windows，RICHW）

复现步骤（均在工作目录里，不改原游戏）：

1. 复制 `assets/RICHW` → `work/richw/rustdos/c/`，添加 `AUTOEXEC.BAT`：`@ECHO OFF` / `RICHVGA.EXE`。
2. `SDL_VIDEO_DRIVER=dummy`，启动：
   `rust-dos.exe --no-config -d work\richw\rustdos\c --debug-server 127.0.0.1:18086 --deterministic --cycles 30000 --audio-output null --no-run-lock --log …\rustdos.log`
   → stdout `[DEBUG] Debug server listening on http://127.0.0.1:18086/`；`/api/status` 显示 initial `paused: true`, `reason: startup`, `video.name: "Text80x25Color"`, `program: ""`, `cycles_per_ms: 30000`。
3. `POST /api/control/resume {"until_ms":2000}` → 返回 `{ok:true, op:2, paused:false}`；约 2 秒（emu 2000 ms）后
   `paused:true, program:"RICHVGA.EXE", shell_idle:false, video.name:"Ega640x350", video.width:640, video.height:350, video.mode:16, emulated_ms:2000`。
   `activity.frames_drawn` 在 2000 ms 时为 52，5000ms 时 52，16000ms 时 60，`flips:0`。
4. `GET /api/screenshot`（PNG 640×350）得到的画面是**乱码**：满屏重复的 `$` 状字符点阵，只有顶部一部分中文标题
   （“大富翁 3”之类）可见。`work/richw/rustdos/screen1.png`、`screen_5000.png`、`screen_9000.png`、`screen_16000.png` 都如此。
   同一台机 DOSBox-X 对同一文件显示正常的 16 色图形画面（`work/richw/dosboxx_boot.png`）。
   → **rust-dos 1.10.2 的 EGA 640×350 渲染疑似 bug**（它正确识别了模式与尺寸，但像素内容错成了文本字模）。
   这看起来是 rust-dos 的问题，不是游戏问题；还没在 Linux 构建/其它版本上复测（UNVERIFIED 是否已修）。

## 取舍结论

- **现在**：DOSBox-X。它有 savestate、成熟调试功能与较多游戏兼容性；缺的 framebuffer/输入/单步需要我们自己 hook
  （[DOSBOX_ADAPTER.md](DOSBOX_ADAPTER.md)）；RICHW 已经能在它上面正常出图形。
- **后续**：rust-dos 作为“零 patch 的 HTTP 容器”重点观察：
  - 如果 EGA 显示被修（或只是我们构建/模式的细节问题），只要写一个 `hrc-rustdos` 的 HTTP 桥（在自己的进程里轮询它的 API，
    把 `/api/screenshot?format=raw` → `Frame::new(RGBA8)`，输入/状态/控制转发），就能接进现有 `hrc` 而不改 rust-dos 一行——
    比维护 DOSBox-X fork 省事得多。
  - 在真接入前要处理：`until_ms` 的“帧”语义、2× 小模式去重、screenshot 的 RGB24→RGBA 转换（及鼠标光标）、
    `--no-config` 的 AUTOEXEC/挂盘方式（`-d` + AUTOEXEC.BAT）、state 不含 host 目录内容、GPL。
  - 值得把上面的 EGA 复现（最小是 RICHW 目录 + AUTOEXEC.BAT + 命令）报告给作者；那对上游也是有用的 bug report。
- `rust-dos` 的文档（`REFERENCE.md`、`docs/llm-debugging.md`）在本地解压目录里；我们只引用了其中与 5 原语相关的部分。

## 引用

<https://github.com/dividebysandwich/rust-dos> · <https://github.com/dividebysandwich/rust-dos/blob/main/REFERENCE.md> ·
<https://github.com/dividebysandwich/rust-dos/blob/main/docs/llm-debugging.md> ·
<https://github.com/dividebysandwich/rust-dos/releases/tag/v1.10.2> ·
<https://github.com/Lichtso/DOS-Emulator> ·
<https://github.com/o8vm/rust_dos>
