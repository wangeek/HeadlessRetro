# rust-dos 考察与接入（2026-12-18/19）

**结论：rust-dos v1.10.2 的调试/控制 API 非常契合 hrc/1，且实际可用 —— 它现在是真实游戏（SWORD）的容器。
`hrc rustdos` 桥已经写好并在 SWORD 上抓到原生 320×200 帧；`hrc conformance` 在 boot=2500 的静止 logo 上是 7/8（唯一一项是
Moss Knight 专用的 "Enter 后 4 帧内画面必须变化" 假设），继续推进到 intro 画面（frame 769）后复跑 **8/8 PASS**（`work/sword/rustdos/conformance_after_intro.txt`）。**

> **撤回一个误判**：此前我们看 RICHW 的 `/api/screenshot` 是满屏字符点阵、与 DOSBox-X 截图不同，便猜测是 rust-dos 的
> EGA 640×350 渲染 bug。2026-12-19 用户实机核验：**RICHW 的画面本身就是那个设计，不是 bug**。rust-dos 的显示正确。
> 随后用户提供了新样本 SWORD，并明确可以走 rust-dos 路线。

## 它是什么（源码核实，2026-12-18）

- 仓库 <https://github.com/dividebysandwich/rust-dos>（唯一活跃的同名 DOS 模拟器；rust-dos.com）；
  2026-12-18 时 123★，main 最新提交 27bcd2b；release **v1.10.2（2026-12-13）**；License **GPL-2.0-or-later**。
  README 自述 “work in progress, and some games and programs may not run yet.”（SWORD 目前跑起来了）。
- Rust (edition 2024)；模拟 386/486（默认）/Pentium/K6-2/PPro/PII/PIII，FPU、保护模式、分页、v8086；**没有 8086/186/286 模式**；
  自带 BIOS/DOS，不需系统镜像；`BOOT` 可启动真实 MS-DOS；支持 INT 10h/16h/21h/33h；VGA mode 13h、Mode X、VESA VBE2 到 1024×768。
- 不在 crates.io；源码是 lib+bin workspace，`sdl` feature 才带 SDL3 + axum debug server。Windows/Linux/macOS 有发行包。
  本地解压：`D:\Lab\_tools\rust-dos\rust-dos\rust-dos.exe`（v1.10.2），附带 REFERENCE.md / CONFIGURATION.md / TUTORIALS.md。
- 其他同名项目：`Lichtso/DOS-Emulator`（MIT，2020 后期停）；`o8vm/rust_dos`、`Serentty/rusty-dos` 是“用 Rust 写 DOS 程序”的模板，不是模拟器。

## 为什么是它：自带 HTTP/WebSocket debug server

启动例子（官方 docs/llm-debugging.md）：

```sh
SDL_VIDEO_DRIVER=dummy rust-dos --no-config -d DIR --debug-server 127.0.0.1:8086
# 可选 --deterministic --cycles 30000 --start-time "1995-04-11 12:34:56"
# 端口 0 让系统挑；stdout 给 "[DEBUG] Debug server listening on http://127.0.0.1:<port>/"
```

| hrc/1 原语 | rust-dos debug API（实际用过） |
|---|---|
| `hello` | `GET /api/status` → `video.width/height`（native）、`video.frame.width/height`（截图尺寸，小 mode 会翻倍，例如 320×200 → 640×400）、`video.name/mode`、`paused`、`deterministic.emulated_ms`、`program`… |
| `read_frame(raw)` | `GET /api/screenshot?format=raw` → RGB24 + headers `x-width` / `x-height` / `x-pixel-format`。小模式被 2× 绘制：`video.width*2==x-width` 时每 2×2 取左上角即还原 native；桥会这样做（SWORD: 320×200）。`GET /api/screenshot` 默认 PNG（含光标）。`/api/frame/hash`、`/api/vga/dac` 等也有。 |
| `send_input` | `POST /api/input/key?wait=false` `{"key":"enter"}`（默认 press）/ `{"action":"down"}` / `"up"`；`/api/input/mouse`（`action: move|down|up|click`，`dx/dy`）；`/api/input/type`；`/api/input/batch`。确定性模式下输入只在 paused 时接受。 |
| `step_frame(n)` | `POST /api/control/resume {"until_ms": absolute_ms}` → `{ok,op}`，再 `GET /api/control/wait?op=N&timeout_ms=…` 等到暂停。还有 `/api/control/pause`、`/api/control/step {"count":5}`（指令级）。这是**模拟毫秒**，不是 VBlank 帧（见下）。 |
| `save_state` / `load_state` | `POST /api/state/save|load {"path":"/abs/x.state"}`；整机（CPU、内存、画面、声音、DOS 打开文件）；有 strict_match 版本（须 paused、要求媒体一致、会给确定性重放）；**不含宿主目录内容**（被写过的文件保留在磁盘）。 |
| `inject_overlay` | 没有；桥用 `hrc_core::composite_frame` 在宿主端为 `read_frame(view=present)` 合成（与参考容器相同语义）。 |

无头：`SDL_VIDEO_DRIVER=dummy`（无窗口无 GL）；声音 `--audio-output null`；`--no-config -d DIR`（DIR 里放 AUTOEXEC.BAT）；
`--no-run-lock`（避免与其它实例抢机器级 run lock）；`--exit-with-parent` 让父进程退出时一并退出。
调试服务器无认证、只应用 loopback；我们的桥也在本机 `127.0.0.1`。

## v1.10.2 实测（Windows）：SWORD

1. 把 `assets/SWORD` 拷贝到 `work/sword/rustdos/c/` 并写 `AUTOEXEC.BAT`（`@ECHO OFF` / `SWORD.EXE`），不动原目录。
2. 原生 rust-dos 直接启动（`--debug-server 127.0.0.1:18087` 等）：启动 paused 在 `emu_ms=0`，`program=""`；
   `POST /api/control/resume {"until_ms":2500}`（等待）→ `program=SWORD.EXE`、`video.name=Graphics320x200`、
   `video.width/height=320×200`、`video.frame=640×400`、`video.mode=19`、`emulated_ms=2500`、`frames_drawn=37`。
   截图是「漢堂 Dynasty International Information Co.,LTD」logo（`work/sword/rustdos/screen_2500.png`，640×400）。
   继续推进（至 20000ms）能看到红色过场 + 底部对话框（`screen_20000.png`）。游戏在工作。
3. **新的 `hrc rustdos` 桥**（`crates/hrc-cli/src/rustdos.rs` + `Command::Rustdos`）：启动 rust-dos 子进程、等
   `/api/status`、可选 `--boot-ms` 预先推进、在 `--bind` 上以 hrc/1 TCP 提供服务。
   例：`hrc rustdos --rustdos D:\Lab\_tools\rust-dos\rust-dos\rust-dos.exe --game-dir work\sword\rustdos\c --bind 127.0.0.1:7802 --game-id sword --boot-ms 2500`
   然后 `hrc probe --container tcp://127.0.0.1:7802` → `rust-dos-1.x  hrc/1  sword  320x200  frame_index=250`，6 个 primitive 全 true。
4. **`hrc capture --container tcp://127.0.0.1:7802 --out captures/sword --frames 3`** → 320×200 PNG 三帧（1 个 distinct，logo 静态）。
   也 capture 过 450 帧无输入 → 期间 70 个 distinct（logo→过场计时动画），最后在 7370ms 是黑屏 + 底部对话框条；
   说明画面确由真机采样，并通过桥转换到了 native 320×200。
5. **`hrc conformance`（boot=2500 的 SWORD）**：**7/8 PASS**；用 `hrc capture` 继续步进到 frame=769（intro 画面）后复跑 **8/8 PASS**
   （`work/sword/rustdos/conformance_after_intro.txt`：输入、step、save/load 还原、确定性重放、overlay 对齐全部通过）。
   - PASS：hello / read_frame 尺寸 / step_frame 计数 (+1) & step(0) 不变 /
     save_state↔load_state 像素完全还原（frame=255，index 还原；2 帧间画面没变——静态屏被允许）/
     确定性重放 bit-identical / inject_overlay 单块对齐（present 640×400 == nearest 2×） / 未知 state 报错。
   - FAIL：`send_input: injected Enter is processed after stepping` —— 这项要求「tap Enter 后 4 帧内画面改变」（Moss Knight 标题的行为）。
     SWORD 的 logo/过场是**按时间推进的动画**：我们在 2500ms 的 logo 上通过桥 tap Enter 后 30 帧（300ms）画面不变；
     不是输入报错（`/api/input/key` 返回 200），而是这屏不响应 Enter / 或 40ms 内无变化。
     需要把 conformance 的输入检查改成「接受输入且在更长时间/试用多个键后观察到响应」，或等我们找到 SWORD 的菜单再验。
6. 局限/观察：
   - **`step_frame(n)` 在桥里 = `n × frame_ms`（默认 10ms）的模拟时间**。`frame_index = emulated_ms/10`，`load_state` 会还原它。
     这不是 VBlank 帧数。为了保持 hrc/1 的 `+1 后 frame_index +1` 检查，固定 10ms 步进；真实游戏帧率可高于/低于此。
   - 确定性**并不比实时快多少**：`resume until 31000` 从 21000 跑到 31000 花了约 **11.4s 真实时间**（约 0.88× 实时）；
     v1.10.2 `--help` 里没有找到 `--unpaced`（子代理提到的选项可能来自更新 main）；一帧一帧经 HTTP 往返会更慢
     （`hrc capture` 450 帧 ≈ 31s）。后续考虑合并大步进（`step_frame(n)` 已经一次调用；`hrc capture` 为了逐帧 PNG 才每帧一步）。
   - `save_state/load_state` 在 conformance 里成功；state 文件在 bridge 的临时目录（进程结束删除）。严格模式未用（plain）。
   - 还有 `/api/control/step {"count":N}` 是指令级，不用于 frame。

## 取舍结论

- **现在真实适配器采用 rust-dos**（用户 2026-12-19 决定：“rust dos 大概是可用的”）。不需要改 rust-dos 一行，桥是我们的代码。
  DOSBox-X 留作备选（此前已确认 DOSBox-X 也能启动 RICHW；但不再优先 build hook）。`assets/RICHW` 保留为记录。
- 之后要做：对接 hrc 的 `compile` 工作流到 SWORD（需要合适的动作集/等待策略——SWORD 是一个长过场动画的游戏）、
  修正/放宽 conformance 的输入检查、验证 rust-dos 里 SWORD 的输入响应（菜单/开始游戏）、评估步进开销，再接 AI Worker。
- 注意许可证 GPL-2.0-or-later（rust-dos）；我们的桥独立进程通过 HTTP 调用，没有链接其代码。

## 引用

<https://github.com/dividebysandwich/rust-dos> ·
<https://github.com/dividebysandwich/rust-dos/blob/main/REFERENCE.md> ·
<https://github.com/dividebysandwich/rust-dos/blob/main/docs/llm-debugging.md> ·
<https://github.com/dividebysandwich/rust-dos/releases/tag/v1.10.2> ·
<https://github.com/Lichtso/DOS-Emulator> · <https://github.com/o8vm/rust_dos>
