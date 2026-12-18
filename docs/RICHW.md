# 真实 DOS 样本之一：RICHW（幻想世界）

> **2026-12-19 更正**：用户用真实硬件核验后确认，RICHW 的画面**本身就是那个设计**（满屏重复字符点阵 + 部分标题），
> 不是模拟器渲染 bug。此前根据 DOSBox-X 截图与本机截图不同而怀疑 rust-dos 有 EGA bug 的判断是**误判，已撤回**。
> rust-dos v1.10.2 对 RICHW 的画面显示与实机一致，可用。
> 之后用户提供了新的实机样本 **SWORD**，后续以它为主适配对象，见 [SWORD.md](SWORD.md)。本文件保留 RICHW 的摸底记录。

RICHW 位置：`assets/RICHW/`（22 个文件，约 0.52 MB），是 HeadlessRetro 的第一个真实 DOS 目标。

## 文件

```
PLAY.BAT          13 bytes   ->  RICHVGA.EXE\r\n
RICHVGA.EXE      165,758    主程序（MZ；内含 QuickBASIC/编译 BASIC 的运行时错误字符串）
RICHVGA.24P       28,194    字体/图形数据
VGA.DAT          195,624    图形数据
WORLD.PUT / WHO.PUT / KEY.PUT / BOX.PUT / DICE.PUT / MARK.PUT / MO.PUT / PCPIC.PUT /
PIC.PUT / PLS01..04.PUT / ROLL.PUT
RICH1.DAT..RICH4.DAT  各 120 bytes   角色表：TAYLOR CHANG / MAN / WOMAN / BOY / GIRL + 数值
```

没有安装器、没有压缩包，直接可运行；`play.bat` 只有一行 `RICHVGA.EXE`。

## 游戏是什么

- 启动画面是繁体中文的桌面/棋盘游戏：顶部一排国家/地区格子（英国 $2500、德国 $1800、法国 $2000、
  义大利 $1500、西班牙 $1000、挪威 $800、瑞典 $1000、苏俄 $3000 …），左侧是一列国家格，右下是
  黑底绿字的对话框：**「歡迎進入幻想世界，請輸入遊戲人數（1~4）」**；底部一排功能键提示。
- RICHW = “Rich World / 幻想世界”，大富翁式棋盘游戏；角色名 Taylor Chang 等来自 `RICH*.DAT`。
- 图形模式：**EGA 640×350，16 色**（mode 16）。rust-dos `/api/status` 报告 `video.name="Ega640x350"`、
  `video.frame=640×350`、`video.mode=16`。画面里重复的字符点阵是设计的一部分（实机一致）。

## 在 DOSBox-X 2026.12.01 下

官方 Windows x64 portable（`dosbox-x-vsbuild-win64-2026.12.01-portable.zip` → `D:\Lab\_tools\dosbox-x\bin\x64\Release SDL2\dosbox-x.exe`）
可以启动到「幻想世界」画面；配置 `work/richw/dosbox-x.conf`（`mount c "…\assets\RICHW"`, `RICHVGA.EXE`, `output=surface`, `nosound=true`, svga_s3/16MB）。
启动日志 `work/richw/run1.out`，窗口截图 `work/richw/dosboxx_boot.png`。
（本机 CUA 对 DOSBox-X 窗口的访问授权超时未授予；截图来自 Win32 `PrintWindow`，对象是我们自己启动的窗口。）

## 在 rust-dos 1.10.2 下（可用）

把 RICHW 复制到 `work/richw/rustdos/c/` + `AUTOEXEC.BAT`（`@ECHO OFF` / `RICHVGA.EXE`）→
`rust-dos --no-config -d <dir> --debug-server … --deterministic --cycles 30000 --audio-output null --no-run-lock` 无头启动；
`resume {"until_ms":2000}` 后 `program=RICHVGA.EXE`, `video.name=Ega640x350` 640×350 mode 16。
`/api/screenshot` 的画面与实机一致（`work/richw/rustdos/screen_*.png`、`status_*.json`）。
**之前称为“乱码/bug”的部分已撤回**：用户实机核验它就是游戏画面。

## 对管线的提示（RICHW，供参考）

- 原生分辨率 640×350；若 tile=16，一帧 40×22=880 块（moss_knight 的 11 倍）；要评估更大的 tile 或块筛选。
- 16 色 EGA；画面以中文文字 + 扁平图标/棋盘格为主。
- 未对 RICHW 生成资产库。现在主目标是 SWORD（[SWORD.md](SWORD.md)）。
