# 真实 DOS 样本：RICHW（幻想世界）

用户提供的真实 DOS 游戏，位置：`assets/RICHW/`（22 个文件，约 0.52 MB）。它不是 HeadlessRetro 的产物，
是第一个**真实目标**（此前所有数字均来自合成的 `moss_knight` 参考游戏）。

## 文件

```
PLAY.BAT          13 bytes   ->  RICHVGA.EXE\r\n
RICHVGA.EXE      165,758    主程序（MZ；内含 QuickBASIC/编译 BASIC 的运行时错误字符串）
RICHVGA.24P       28,194    24-pixel 字体/图形数据
VGA.DAT          195,624    图形数据
WORLD.PUT         36,484    \
WHO.PUT           42,952     |  .PUT 数据文件（精灵/地图/界面）
KEY.PUT、BOX.PUT、DICE.PUT、MARK.PUT、MO.PUT、PCPIC.PUT、PIC.PUT、PLS01..04.PUT、ROLL.PUT
RICH1.DAT..RICH4.DAT  各 120 bytes   角色表：TAYLOR CHANG / MAN / WOMAN / BOY / GIRL + 数值
```

没有安装器、没有压缩包，直接可运行；`play.bat` 只有一行 `RICHVGA.EXE`。

## 游戏是什么

- 启动画面是繁体中文的桌面/棋盘游戏：顶部一排国家/地区格子（英国 $2500、德国 $1800、法国 $2000、
  义大利 $1500、西班牙 $1000、挪威 $800、瑞典 $1000、苏俄 $3000 …），左侧是一列国家格，右下是一个
  黑底绿字的对话框，写着：
  **「歡迎進入幻想世界，請輸入遊戲人數（1~4）」**
  底部是一排功能键说明：`F1 音樂切換  F2 執行  F3 結束  F4 語言查詢  F5 …`
- 因此 RICHW = “Rich World / 幻想世界”，大富翁式棋盘游戏；角色名 Taylor Chang 等来自 `RICH*.DAT`。
- 图形模式：**EGA 640×350，16 色**（模式 16）。rust-dos 的 `/api/status` 报告 `video.name = "Ega640x350"`、
  `video.frame = 640×350`、`video.mode = 16`；DOSBox-X 窗口截图也显示 640×350 的 16 色 EGA 画面。
- 第一个需要输入的交互：游戏人数 `1~4`（后续还有 F 功能键）。
- 源文件里的参考证据：`work/richw/dosboxx_boot.png`（DOSBox-X 下真实启动画面，640×350 的窗口截图）、
  `work/richw/run1.out`（DOSBox-X 日志）、`work/richw/rustdos/status_*.json`、`work/richw/rustdos/screen_*.png`。

## 在 DOSBox-X 2026.12.01 下

用官方 Windows x64 portable 发行（`dosbox-x-vsbuild-win64-2026.12.01-portable.zip`，解压到
`D:\Lab\_tools\dosbox-x\bin\x64\Release SDL2\dosbox-x.exe`）可以正常启动到上面的「幻想世界」画面。

配置（`work/richw/dosbox-x.conf`，最小化）：

```ini
[sdl]
output=surface
showmenu=false
showbasic=false
titlebar=RICHW - DOSBox-X
[render]
aspect=true
frameskip=0
[dosbox]
machine=svga_s3
memsize=16
[cpu]
core=auto
cycles=auto
[mixer]
nosound=true
[sblaster]
sbtype=none
[autoexec]
mount c "D:\Lab\HeadlessRetro\assets\RICHW"
c:
cd \
RICHVGA.EXE
```

启动日志见 `work/richw/run1.out`（`DOSBox-X version 2026.12.01 Commit 9a9f97e (Visual Studio SDL2 64-bit)`），
窗口标题 `DOSBox-X: RICHW - DOSBox-X`，运行正常。

> 本机 CUA 对 DOSBox-X 窗口的访问授权超时未授予（`APP_ACCESS_TIMED_OUT`），所以没有用 CUA。为了看一眼启动画面，
> 用 Win32 `PrintWindow` 取了**我们自己启动的** DOSBox-X 窗口截图（`scripts/_win_capture.ps1`，一次性调试工具）。
> 目前只看到了启动画面；还没有在 DOSBox-X 里用程序化输入走完「输入人数」之后的流程 —— 那需要适配器的
> `send_input`，或短期的 Win32 消息注入实验。

## rust-dos 1.10.2 的尝试（“考察”第一批结论）

**API 面非常理想**（见 [RUSTDOS_EVAL.md](RUSTDOS_EVAL.md)）：自带 debug HTTP server：
`/api/screenshot?format=raw`、`/api/input/key|type|mouse|batch`、`/api/state/save|load`、
`/api/control/resume {"until_ms":N}` + `/api/control/wait`、确定性模式（`--deterministic --cycles N --start-time ...`）、
无头 `SDL_VIDEO_DRIVER=dummy`；几乎正好是我们的 5 个原语。

但**这个游戏现在不能正常显示**：

1. 把 RICHW 复制到 `work/richw/rustdos/c/`，加了一个 `AUTOEXEC.BAT`（`@ECHO OFF` / `RICHVGA.EXE`），不改原目录。
2. `rust-dos.exe --no-config -d <dir> --debug-server 127.0.0.1:18086 --deterministic --cycles 30000 --audio-output null --no-run-lock`，
   环境变量 `SDL_VIDEO_DRIVER=dummy`。
3. 启动即 paused（`reason: startup`）。`POST /api/control/resume {"until_ms":2000}` 后 `program=RICHVGA.EXE`，
   `video.name=Ega640x350` 640×350 mode 16，`shell_idle=false`。
4. 但 `/api/screenshot` 得到的是**乱码**：满屏重复的字符点阵（`$` 状），顶上只叠出部分标题文字
   （`screen_16000.png`，`emulated_ms=4890`；`screen1.png`/`screen_5000.png` 相同）。`activity.flips=0`。
   DOSBox-X 同一时刻显示正常的 16 色图形画面。→ **rust-dos 1.10.2 的 EGA 640×350 图形渲染有 bug**（不是游戏的问题，
   它甚至报对了 mode/name）。这一轮把它视为「可参考的上游 API / 未来候选」，不作为 RICHW 的容器；
   如果作者修掉，它可能成为比打 DOSBox-X hook 更省事的方案。

复现材料（截图与 status JSON）在 `work/richw/rustdos/`。

## 对管线的直接影响

- 游戏原生分辨率是 **640×350** 而不是 320×200：若沿用 `tile=16`，一帧是 40×22=880 块，是 moss_knight（80 块）的 11 倍；
  真实编译前要重新评估 tile 大小（例如 32/48）或先做块筛选（背景/变化块）。
- 16 色 EGA 的调色板固定；画面以中文文字 + 扁平图标/棋盘格为主，蒙版/矢量化应以「文字与 UI 面板」为主场景。
- 这些都要等真实适配器（DOSBox-X hook）抓到帧之后才能开始做；本轮没有生成 RICHW 的资产库或 shim。
