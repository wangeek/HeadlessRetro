# containers/dosbox

真实 DOSBox 适配器**尚未包含实现**（见 [docs/DOSBOX_ADAPTER.md](../../docs/DOSBOX_ADAPTER.md) 的源码核实与施工单）。
本目录现有内容是一个只读指针 + 「接入前需要知道的最小事实」。

## 核实摘要（DOSBox Staging v0.83.1，2026-12-18）

- 有：`[webserver]` HTTP API（memory / cpu / dos 探针，无 framebuffer/input）、`[render] dedithering`、内存可读写、映射器/键盘/鼠标函数、CMake 构建。
- **没有**：save state（必须自研或换 DOSBox-X）、专门的 headless 选项、framebuffer / 输入注入 / 单步的远程接口。
- `normal_loop()` 的 `increase_ticks()` 用 `steady_clock` 回填 tick → step_frame 需要虚拟时钟（`src/hardware/timer.h` 的 `GetTicks*` 是 choke point）。
- `RENDER_EndUpdate(false)`（`src/gui/render/render.cpp`，由 `vga_draw.cpp` 调用）是「一帧完成」的挂点；原始缓冲 `render.scale.cache` / `render.palette.rgb`。
- 输入：`KEYBOARD_AddKey` / `MAPPER_CheckEvent`、`MOUSE_EventMoved` / `MOUSE_EventButton`（`src/hardware/input/*`）。
- 无头：SDL3 的 `dummy`/`offscreen` driver 存在，但 DOSBox Staging 在其上能否建窗口/renderer **UNVERIFIED**；`nosound=on`；GL 失败会回退 `SdlRenderer`。
- DOSBox-X（2026.12.01）：有 `src/misc/savestates.cpp` 与 `src/agent/*` debugger JSON-RPC（memory read/write、breakpoints、step），但没找到 framebuffer/输入的外部接口。

## 接入时你要实现的

只有 `hrc/1` 的 5 个原语（外加 `hello`）。完成后：

```powershell
hrc probe       --container tcp://127.0.0.1:<port>
hrc conformance --container tcp://127.0.0.1:<port>     # 8 项全部 PASS 才算通过
hrc compile     --container tcp://127.0.0.1:<port> --assets assets/<your_game>
```

协议：[docs/PROTOCOL.md](../../docs/PROTOCOL.md) · 适配器 Checklist 在文末 · 上游引用链接：[docs/RESEARCH.md](../../docs/RESEARCH.md)。
