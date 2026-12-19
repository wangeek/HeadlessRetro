# SWORD — 当前真实 DOS 实机样本

> **⚠️ 2026-12-19 后续更正**：本文件中间“采样→资产库→SAM→预览”的 32×32 tile 资产库产物已全部清理，
> `assets/SWORD` 恢复为原始 478 个游戏文件。tile 方案弃用；当前方向见 [CURRENT_DIRECTION.md](CURRENT_DIRECTION.md)。
> 抓帧/输入等 rust-dos 证据仍有效。

用户在 2026-12-19 提供的新样本（取代 RICHW 作为主适配对象；RICHW 的截图经用户实机核验是游戏本身的设计，记录在
[RICHW.md](RICHW.md)）。位置：`assets/SWORD/`，478 个文件 / **10.9 MB**。原目录保持不动；所有运行都在 `work/sword/` 的拷贝里做。

## 文件与启动

```
GAME.EXE      343,220    实际游戏（MZ；内含 PKWARE decompression library、sdemo.exe、sdemo.dat、mainicon.dat 等字符串）
GAME.ORI      343,220    同尺寸的原始/备份
SWORD.EXE      20,156    启动器（PKWARE decompress、title.exe、pic\httit.lzc；会报 "error in exploding…"）
PARTY1.DAT        495    ; PASS 2,048
BGM/    31 个 PCM + MZK  音乐/音效
CMP/     6 个 .CMP       1.6 MB 图形
DAT/   105 个 .DAT/.BOX/.FNT/.DBF/.HDR 等
DMO/    39 个 .LNK/.FON/.TXT/.DAT/.MZK/.PAL/.PIC 演示/动画数据
PIC/   292 个 .LZA/.LZC/.BZC ... 6.0 MB 图片
```

`AUTOEXEC.BAT` 里执行 **`SWORD.EXE`**（在拷贝目录 `work/sword/rustdos/c/` 中写入；没有改 `assets/SWORD`）。

## rust-dos v1.10.2 实跑（无头、确定性）

启动方式：`hrc rustdos --rustdos D:\Lab\_tools\rust-dos\rust-dos\rust-dos.exe --game-dir work\sword\rustdos\c
--bind 127.0.0.1:7802 --game-id sword --boot-ms 2500`。它内部用：

```
SDL_VIDEO_DRIVER=dummy  rust-dos.exe --no-config -d <copy> --debug-server 127.0.0.1:<port>
   --deterministic --cycles 30000 --start-time "1995-04-11 12:34:56"
   --audio-output null --no-run-lock --log <log> --exit-with-parent
```

实测时间线（emulated_ms，rust-dos 状态）：

| emu ms | 状态 / 画面 |
|---|---|
| 0 | `paused=true`（reason startup），文本模式 `Text80x25Color` 640×400，`program=""`。`AUTOEXEC.BAT` 还没跑 |
| 2500 | `program=SWORD.EXE`, `video.name=Graphics320x200`, `video.width/height=320×200`, `video.frame=640×400`, `video.mode=19`。画面是 **漢堂 Dynasty International Information Co.,LTD** logo（640×400 截图 = 320×200 翻倍）→ `work/sword/rustdos/screen_2500.png` |
| 5000 | 还是 logo（logo 是按时间推进的动画；没有响应 Enter，见 RUSTDOS_EVAL / conformance 输入项） |
| ~7370 | 纯黑背景 + 底部灰白对话框条（`captures/sword_idle/frame_0449.png`，320×200 原生帧） |
| 20000 | 红色画面 + 底部白框对话框（`work/sword/rustdos/screen_20000.png`，640×400） |

`hrc capture --container tcp://127.0.0.1:7802 --out captures/sword --frames 3` → 3 帧 **320×200** PNG（logo 静态，1 distinct）。
`--frames 450` 纯等待 → 70 个 distinct 图（帧间变化的过场动画）。真帧已能通过桥进入 hrc 的资产分析路径。

## hrc/1 桥（`hrc rustdos`）

代码：`crates/hrc-cli/src/rustdos.rs`（`RustDosBridge: HeadlessContainer`）+ `main.rs` 的 `Command::Rustdos`。

- `read_frame(raw)`：`GET /api/screenshot?format=raw`（RGB24）→ RGBA8；当 `video.width*2 == screenshot width` 且高度同理时
  每 2×2 取左上角 → **native 320×200**（否则用原尺寸）。`video.width/height` 由 `/api/status` 给出。
- `send_input`：key→rust-dos 键名映射（Enter→enter, ArrowLeft→left, Space→space, KeyA→a, Digit1→1, F1→f1 …），
  `tap` 省略 action（rust-dos 默认 press）、`down`/`up` 显式；鼠标 move/button 用 `/api/input/mouse`。
- `step_frame(n)`：`POST /api/control/resume {"until_ms": emu_ms + n*frame_ms}` → 用返回的 `op` 调
  `/api/control/wait?op=…`，等暂停后读 `/api/status` 的 `deterministic.emulated_ms`。
  **frame_ms 默认 10 ms**；`frame_index = emulated_ms / 10`。这不是 VBlank 帧数（见下）。
- `save_state/load_state`：`POST /api/state/save|load {"path": 临时目录/<blake3(id)>.state}`；state 按 id 记在进程内；
  `load_state` 后重新读 status 还原 `frame_index`。退出时删临时目录并 kill 子进程。
- `inject_overlay`：把表存进桥，`read_frame(present)` 用 `hrc_core::composite_frame` 合成（同一算法）。
- 子进程 `--exit-with-parent` + Rust `Drop` 兜底。

### 实测（`hrc conformance --container tcp://127.0.0.1:7802`，boot_ms=2500）

**boot=2500（静止 logo）时 7/8 PASS；继续 `hrc capture` 步进到 frame=769（intro 画面）后复跑 8/8 PASS**
（`work/sword/rustdos/conformance_after_intro.txt`）。

- PASS：hello（`rust-dos-1.x`, hrc/1, sword, 320×200, frame=250）；read_frame 原生 320×200；
  step_frame +1 / step(0) 稳定；save_state↔load_state 像素逐字节还原（frame=255，index 一致）；
  确定性重放 bit-identical；inject_overlay 单块对齐（present 640×400 == raw nearest 2×）；未知 state 报错。
- FAIL：`send_input: injected Enter is processed after stepping` —— 它沿用 Moss Knight 的假设（tap Enter 后 4 帧内画面必须改变）。
  SWORD 的 logo/过场是计时动画（在 2500ms 的 logo 上 tap Enter 后 30 帧=300ms 画面不变），所以 40ms 内无变化；
  输入调用本身 HTTP 200 被接受。需要或等找到 SWORD 菜单键盘响应处，或把这检查改成「一段时间/多键内出现变化」。

### 观察与待办

- deterministic 运行**不是免费加速**：从 21000 → 31000 emu ms 花了 ~11.4s 墙钟（≈0.88×实时）；v1.10.2 的 help 里没找到 `--unpaced`。
  一步一帧经 HTTP 更慢（`hrc capture` 450 帧 ≈31s）。`step_frame(n)` 可以一次 n 大，但 `hrc capture` 为逐帧 PNG 才每帧 step 1。
- 继续接 `hrc compile` 之前需要为 SWORD 设计输入/等待策略（长过场；目前看到 logo→黑→红底过场），确认菜单/开始游戏的按键。
- 有了原生 320×200 帧，就可以正式开始 `hrc compile` 的采样：tile=16 → 20×13=260 块/帧（若用 32 → 10×7=70）。**尚未对 SWORD 生成资产库/HD**。
- 备选：DOSBox-X 2026.12.01 也能跑 SWORD（未测），但我们已选择 rust-dos 路线。

## 2026-12-19 续：采样 → 资产库 → SAM 蒙版 → 预览

### 关键帧与交互

在 rust-dos 里用 `hrc rustdos --boot-ms 30000` 直接到 30000ms，得到一张 **320×200 的插画对话页**（蓝色武士等，对话文字
「妖魔有邪異之力保護…」）。在 30000ms 画面 `tap Enter` 后文本变化（说明点击/按键有效）。继续用 `scripts/_sword_press.py`
（debug helper）在 30000ms 后重复 tap Enter + step，就看到更多插画：红底妖魔、楊承武庭院练剑等；到 emu 98600ms 仍在剧情
对话（`work/sword/enterloopB_159.png`）。**还没走到游戏主菜单/可玩场景**；过场非常长。

`scripts/hrc_remote.py` 是 hrc/1 的小命令行客户端（hello / step / shot / key / save / load），用于这些手动探索。

### 采样与资产库

从已保存的 320×200 native 帧中挑了 11 张到 `work/sword/frames_sample/`，然后：

```powershell
hrc ingest --game-id sword --assets assets\sword --dir work\sword\frames_sample --tile 32 --scale 4
# -> 11 frames, 361 new blocks, library 361 assets pending
hrc ingest ... --worker http://172.17.10.17:8787 --backend native
# -> 361/361 written, 0 failed, 约 11.8s (GPU 服务器上的 worker native 后端)
```

⚠️ Windows 大小写不敏感：`assets\sword` 就是 `assets\SWORD`。资产库的 `raw/`、`hd/`、`meta.json` 被加在**原游戏目录里**
（原游戏文件一个字节没改；`assets/SWORD` 仍是 rust-dos -d 用的源——但我们的运行副本在 `work/sword/rustdos/c`，不受影响）。
`meta.json`: tile_size=32, scale=4, 361 assets（全员 auto_draft，hd 0.57MB）。
pixels: 每帧 10×7=70 块（320×200）。

### 预览

在同一桥（boot 30000）上：

```powershell
hrc capture --container tcp://127.0.0.1:7802 --out work\sword\frames_30000 --frames 5   # 30000..30040ms，1 distinct（静态）
hrc overlay --container tcp://127.0.0.1:7802 --assets assets\sword --actions "wait:1" --out preview\sword_sam
# -> 2 frames rendered, 361 HD sprites in table, tile hits 140/140 (100%), mean 16.7ms
```

输出 `preview/sword_sam/{hd,raw,nearest}.png`（hd 1280×800）与 report.json。**HD 相比 nearest 只有 1.5% 像素差 >8
（mean abs 0.74/255）**——与 moss 一样，目前只是边缘平滑级的提升，不是明显重绘。之前（SAM 写入前）在 30000 同状态用 native
HD 预览曾为 72.9% 命中（因为步进到的 30050/30070 帧不在当时样本里）；把 `frames_30000`（0 新块——说明与样本相同）加进来并
重跑后 100%。现在 `preview/sword`（旧 native 版）与 `preview/sword_sam`（SAM 蒙版写入后）都保留。

### 整帧 SAM 蒙版 → tile HD（`hrc sam-ingest`）

流程（`main.rs::cmd_sam_ingest` + `worker.rs::sam3_matte`）：

1. 对每帧 PNG → `POST /sam3/matte {image_png, prompt, threshold=0.5, mask_threshold=0.5, max_masks=4}`；
2. 返回的 masks 已按 score 降序；按 mask 对 `tile_grid(frame, 32)` 做像素命中（mask red ≥16）；每个 tile 只被最高分 mask 认领；
3. 对认领的 tile 构造 **pre-cut RGBA**：RGB=原块，alpha=该像素的 mask 值；encode PNG；
4. `POST /compile`（backend native）：worker 的 `extract_matte` 看到 alpha<250 → 走 `precut_alpha` → bleed + 平滑放大；
5. `AssetStore::set_hd` 写 `hd/<hash>.png`，WorkerInfo.backend=`sam3_litetext+native`，notes 带 prompt/score/area/bbox；
6. flush meta。

实测（`--limit 3`：after_enter_30600, emu_20000, emu_30000）：

```
frame 0 after_enter_30600: 4 masks [0.914, 0.875, 0.703, 0.566]
   #0 bbox[68,8,138,105] area3210 -> 9 tiles
   #1 bbox[113,25,233,139] area5397 -> 13 tiles
   #2 ... -> 1 tile
frame 1 emu_20000: 0 masks
frame 2 emu_30000: 4 masks (same bboxes) -> 23 tiles
sam-ingest: 3 frames | 8 masks | 46 tiles claimed | written 26 unchanged 20 locked 0 failed 0
```

之后 meta 统计：`sam3_litetext+native` **23** 个资产、`native` **338** 个（同帧重复 tile 只算一个 hash）。
（用 0.5 的 threshold + prompt `character`；emu_20000 的红色对话画面没被分出来。）

命令：
```powershell
hrc sam-ingest --game-id sword --assets assets\sword --dir work\sword\frames_sample ^
    --worker http://172.17.10.17:8787 --prompt character --threshold 0.5 --mask-threshold 0.5 --max-masks 4 --limit 3
```
`--limit` 可去掉；对全部 11 帧也可以跑（每帧约 0.5s 推理 + tile compile）。

**边界**：SAM 仅用于整帧找到 mask；tile 层还是 native 的 alpha 平滑放大。没有用 SAM 的时序/video 记忆。蒙版质量
没有 ground truth 校验，仅以 score/bbox 目视；`character` 在 SWORD 30000 帧分出 4 个候选，可信度中上。
下一步可以对 `work/sword/enterloopB_159.png` 等更多插画采样并调 prompt/阈值。

## 2026-12-19 续：matte-first 资产链接入 xBRZ / ScaleFX

> ⚠️ **已撤回**：本节产生的 `assets/SWORD` 资产与 preview/sword_scalefx、preview/sword_xbrz 已全部删除；
> tile 资产库方案被否。见 [CURRENT_DIRECTION.md](CURRENT_DIRECTION.md)。

`hrc sam-ingest` 新增 `--upscaler native|xbrz|scalefx|vtracer`。实际跑 `--upscaler scalefx --limit 3` 后，
`assets/SWORD` 361 个资产里 **23 个 `sam3_litetext+scalefx`、338 个 `native`**；
`hrc overlay --assets assets\sword` → 1280×800、`tile hits 140/140 (100%)`，输出
`preview/sword_scalefx/hd.png`（此前 xbrz 同款在 `preview/sword_xbrz/hd.png`）。
Worker `elapsed_ms` 均值：native 4.6ms、ScaleFX 10.3ms、xBRZ 76.9ms（32×32 SAM 前抠 tile）。
