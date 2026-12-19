# 路线图落地状态 · Roadmap status

> **⚠️ 2026-12-19 方向更正**：tile 哈希资产库路线（包括“续 3/续 6”的资产产物）已弃用并删除生成物；
> 渲染 = 整帧 ScaleFX(+可选 VTracer)，资产侧 = SAM 整帧对象抠图。见 [CURRENT_DIRECTION.md](CURRENT_DIRECTION.md)。

对照决策摘要里的 MVP Step 1–5（2026-12-18 本机实测状态）。

| Step | 摘要要求 | 状态 | 说明 |
|---|---|---|---|
| 1 | DOSBox Staging 容器封装，打通 5 原语（先 read_frame/send_input/step_frame/save_state/load_state），用 Rust CLI 验证开场 + 移动帧 | 🟡 **协议/控制面闭环完成；真实 DOSBox hook 为设计** | `hrc/1` 5 原语、`hrc serve` TCP 桥、`hrc conformance` 8/8、`hrc capture` 都已在 `builtin-demo`（Moss Knight）上真实跑通；**DOSBox Staging v0.83.1 没有 savestate / 输入 / framebuffer / 单步接口**，上游核实与施工图见 [DOSBOX_ADAPTER.md](DOSBOX_ADAPTER.md)。`hrc` 侧不需要改一行就能接它。 |
| 2 | 低清块指纹去重 + `inject_overlay` 查表；手改 1 张导出 PNG → 实时热替换生效 | ✅ 完成 | BLAKE3-128 精确块哈希、`raw → hd` 去重、`inject_overlay`（conformance #7）、`OverlayRuntime` 热重载 + 外部编辑自动 `manual_verified`；[scripts/hot_reload_demo.py](../scripts/hot_reload_demo.py) 在真实 `hrc overlay` 进程渲染期间改 `hd/*.png`，同进程下一帧生效；[result.json](../preview/hot_reload/result.json) `same_process_hot_reload: true`。 |
| 3 | Python AI Worker 接入：未命中 raw 块 → IPC/HTTP → `SAM 3.1 抠图 → 矢量化平滑放大 → 透明 PNG` | ✅ native 闭环完成；SAM / VTracer 可选适配已写未实测 | HTTP `POST /compile`（协议 1）；native 后端（边界泛洪蒙版 → 1x 去污 bleed → bicubic alpha 对比曲线平滑放大）实跑 1173/1173 成功；SAM 3.1（文本提示蒙版，官方 `facebookresearch/sam3` 源码 API）与 VTracer 1.0 适配已写好但本机没安装（gated 权重/CUDA≥12.6 约束、无 vtracer 包）→ 被请求时给出清晰错误或回退。**并非本次实际跑了 SAM 3.1**。 |
| 4 | AI 自动游玩爬虫：视觉 + 状态探针 + save_state/load_state 分支遍历 | 🟡 部分完成（确定性 BFS，无 LLM 策略） | `hrc compile` 用 `save_state/load_state` 做 BFS 树搜索，36 个状态覆盖招牌对话/宝箱/金币/商店分支，逐帧 harvest 出 1173 块；种子是固定动作集而非视觉/LLM Agent。`GameState.tick` 的 `%48` 动画相位让同语义状态指纹一致（demo 专用）；真实游戏需要内存探针/状态摘要（协议外可选，未实现）。 |
| 5 | 86Box / QEMU Win98 容器，复用同一套上层 | ⬜ 未开始（设计备忘） | 只写了接口方向（QMP stop/cont、screendump(PPM)、savevm/loadvm、sendkey/input-send-event、HMP xp…）见 [DOSBOX_ADAPTER.md §5](DOSBOX_ADAPTER.md)，**UNVERIFIED**。协议 trait 与资产规范不需要改。 |

---

## 本次实际交付

### Rust（31 tests）

- `hrc-core`（18 tests）：RGBA Frame、PNG 编解码、BLAKE3-128 块哈希 / 帧指纹 / dhash、`AssetStore`（schema/tile/scale 校验、原子写、digest、touch/seen、set_hd、锁、外部修改扫描、meta 合并）、`OverlayRuntime`（合成、热重载、自动锁）、palette、时间。
- `hrc-protocol`（5 tests）：hrc/1 wire 类型、`HeadlessContainer` trait、`RemoteContainer`、`serve_io`/`serve_tcp`、错误信封。
- `hrc-reference`（8 tests）：Moss Knight 状态机 + 像素画渲染（font 5×7、ASCII sprites）、5 原语、保存/加载、覆盖提示/对话/商店流的测试。
- `hrc-cli`：`probe / serve / conformance / capture / crawl / compile / overlay / assets / bench`。

### Python（17 tests）

- matte 边界泛洪/预抠/全不透明/颜色外扩；vectorize alpha 平滑/scale 1/soft/错误输入；
  pipeline 端到端 PNG；payload 校验；SAM 缺 prompt 清晰报错；HTTP `/health`、`/compile` 往返、坏请求 JSON 错误。

### 运行实测产物（本机，Windows 11 x64 / RTX 4060 Laptop / Rust release）

- 资产库 `assets/moss_knight`：1173 blocks（全部 `auto_draft`、全部有 hd），2.7 MB，`tile=16`、`scale=4`，耗时：爬取约 10.2 s，Worker 1173 次调用约 16 s，总计约 29 s。
- `preview/{title,play,dialog,shop}/{raw,nearest,hd}.png + report.json`：640×480；play 场景 38 帧 3040/3040 块命中（100%）；shop 巡游 6320 块 98.4% 命中（部分过程中间帧的块未在编译期见过 → 保留 nearest 底图，属预期）。
- `preview/bench.json`：400 帧，均值 3.54 ms/帧，p50 3.73，p95 4.60，p99 5.53，max 6.52，**282 FPS 等效**，表 1173 精灵 / 17.99 MiB，最近邻基线 0.83 ms。
- `preview/hot_reload/*`：同进程热重载实证（见 Step 2）。
- `preview/comparison.png`：最近邻基线 vs HD 叠加的带标签对比图。

### 复现

```powershell
cargo test --workspace --offline
cd worker; python -m unittest discover -s tests; cd ..
hrc probe; hrc conformance
# terminal A: cd worker; python -m hrc_worker serve --port 8787
hrc compile                                   # 10–30 s，得到 ~1173 个资产
hrc overlay --actions "tap:Enter,wait:36" --out preview/play
hrc bench --frames 400
python scripts/hot_reload_demo.py
```

---

## 下一步（建议排序）

1. **让真实游戏跑起来（Step 1 收尾）**：在 DOSBox Staging v0.83.1 fork 上按 [DOSBOX_ADAPTER.md §4](DOSBOX_ADAPTER.md) 顺序：
   `src/hrchook` TCP bridge → read_frame（latch at `RENDER_EndUpdate(false)`）→ send_input（`MAPPER_CheckEvent`/`MOUSE_Event*`）
   → 虚拟时钟 `step_frame`（`timer.h` + `normal_loop`）→ conformance 逐条转绿。先做「无快照」的版本，验证 read/input/step。
   完整 save_state 单独排期，或并行开 DOSBox-X 分支（已有 `src/misc/savestates.cpp`）。
2. **爬虫策略**：真游戏上先跑手写/录制动作序列做 warm-up；再把「规范相位」换成状态探针（DOSBox webserver memory / DOSBox-X DebuggerAdapter / QEMU gdbstub）；
   再接视觉策略（可用多模态模型决定动作，或直接强化脚本）。
3. **质量/成本**：尝试 block 选择（只对非背景/变化块派发 Worker）、更大 tile、tile 间重叠避免边界缺口；
   在可安装 VTracer + 光栅器的机器上验证可选后端；SAM 3.1 需要 CUDA ≥12.6 环境（升级 torch/CUDA）与接受 gated 许可。
4. **运行期**：如果目标 320×200@4x 或更大，可把合成器做成行/块级快路径或 GPU 叠图（当前 CPU 640×480 已经 ~280 FPS）；
   宿主 runtime 加`--watch` 播放循环（目前 `hrc overlay` 是一次 tour 然后退出；`OverlayRuntime` API 本身可循环调用/热刷新）。
5. **Step 5**：QEMU QMP 适配器（先做 screenshot + stop/cont + input），86Box 再看其远程接口是否可行。

---

## 2026-12-19 续（真实 DOS 样本 + GPU 服务器）

- **RICHW（幻想世界）** 放进 `assets/RICHW/`：22 个文件 / 0.52 MB，`PLAY.BAT` → `RICHVGA.EXE`；EGA 640×350 16 色，
  繁体中文大富翁式棋盘游戏。DOSBox-X 2026.12.01 Windows portable 用 `work/richw/dosbox-x.conf` 已成功启动到
  「歡迎進入幻想世界，請輸入遊戲人數（1~4）」画面（`work/richw/dosboxx_boot.png`）。详见 [RICHW.md](RICHW.md)。
  → Step 1 的“真实游戏”素材到位；**下一步仍是在 DOSBox-X v2026.12.01 源码上加 `hrchook`**（源码下载受网络影响尚未拿到）。
- **rust-dos v1.10.2 已实测**：其自带 HTTP debug server 覆盖截图/输入/状态/确定性 resume/savestate，几乎就是 hrc/1 的现成实现。
  **更正**：用户实机核验，RICHW 的字符点阵截图就是游戏本身的设计（不是 rust-dos bug，之前“乱码”判断撤回）。
  用户随后提供新的实机样本 **SWORD**（`assets/SWORD`），并确定走 rust-dos 路线。详见 [RUSTDOS_EVAL.md](RUSTDOS_EVAL.md) · [SWORD.md](SWORD.md)。
- **GPU 服务器**（gyl@172.17.10.17，Ubuntu 20.04，RTX 4060 8GB，driver 570.181）：新建 `~/hrc_tools/samenv`（Python 3.12）。
  踩坑：pip 默认装的 torch 2.16+cu132 在这台 driver 上 `cuda.is_available()==False`；改装 torch 2.11.0+cu128（aliyun PyTorch 镜像并行下载）后
  CUDA 可用。
  服务器上**未找到 HF token**（`~/.cache/huggingface/token` 不存在，`huggingface-cli whoami` 未登录，环境变量/配置无），
  `facebook/sam3.1` 与 `facebook/sam3` 在 hf-mirror 返回 403（gated）→ 官方 SAM 3.1 尚未安装/实测。
  已从 hf-mirror 下载 ungated `vil-uob/sam3-litetext-s0`（SAM3 + MobileCLIP 轻量文本编码器，2.117GB）并在 640×480 的 `preview/play/hd.png` 上跑通：
  `text="character"` → threshold 0.5 得 1 个 score 0.785 的蒙版（bbox 68,343–103,416 = 骑士），bf16 单图约 0.4s（加载约 1.1s），峰值 VRAM 1.49GB。
  `text="knight"` 的 logits 高但 presence 为负，默认 threshold 0.5 不出蒙版；`tree/moon` 需要更低 threshold。
  详见 [SAM_VARIANTS.md](SAM_VARIANTS.md)；蒙版可视化 `work/richw/sam3lt_character_vis.png`。**还没有接进 worker 的 HTTP 协议**。
- 下一步：(a) 拿到 DOSBox-X 源码后加 hook（现在降为备选）；(b) 把 SAM3-LiteText 接进 `hrc compile` 的资产流程；
  官方 SAM3.1 等用户给 gated token 或授权；(c) 用 `hrc rustdos` 桥跑 SWORD 的采样。

## 2026-12-19 续 2（rust-dos 桥接通 · GPU Worker 已分体部署）

- **`hrc rustdos` 桥**（`crates/hrc-cli/src/rustdos.rs`）：`RustDosBridge: HeadlessContainer` 启动 `rust-dos.exe --no-config -d <copy>
  --deterministic --cycles 30000 --debug-server 127.0.0.1:<port> --audio-output null`（`SDL_VIDEO_DRIVER=dummy`），
  映射 `/api/screenshot?format=raw` → RGBA8（2× 小模式采样回 native 320×200）、`/api/input/key|mouse`、
  `/api/control/resume {until_ms} + /api/control/wait` → `step_frame(n)=n×10ms`，`/api/state/save|load`，
  `inject_overlay` 用宿主 `composite_frame`。CLI: `hrc rustdos --rustdos <exe> --game-dir <copy> --bind 127.0.0.1:7802 --game-id sword --boot-ms 2500`。
  **SWORD 实测**：`hrc probe` → `rust-dos-1.x / sword / 320×200 / frame_index=250`；`hrc capture` → 320×200 PNG（真实帧）；
  `hrc conformance` 在 boot=2500 静止 logo 上 **7/8**（输入检查的 Moss Knight 4 帧假设不适用），步进到 frame=769 的 intro 后复跑 **8/8 PASS**（输入、read/step、save+load 还原、重放 bit-identical、overlay 对齐全过）。
  已知局限：step 以模拟 ms 计（非 VBlank）；deterministic 不是加速（21000→31000ms 约 11.4s 墙钟；v1.10.2 无 `--unpaced`）。
- **GPU 服务器**：worker 拷贝到 `~/hrc_tools/hrc_worker_deploy`，在 **0.0.0.0:8787** 直接监听（用户同意直连，不开隧道）。
  新增 **`POST /sam3/matte`**（整帧 PNG + prompt → masks PNG/score/bbox）与 `backends.sam3_litetext` 健康项；
  本地 `scripts/test_sam_worker.py http://172.17.10.17:8787` 实测成功：`character` → 1 mask，score 0.785，bbox 是 moss_knight 骑士，
  wall ≈3.8s（冷加载 945ms + 推理 841ms），VRAM 1.49GB；`/compile`（native）经同一端口用真实 raw 块返回 64×64 PNG。
  （torch 2.11.0+cu128 / torchvision 0.26+cu128 / transformers 5.27.1；`use_kernels=False` 必须；官方 SAM3.1 仍 gated + 无 token。）
- **还没做**：整帧 SAM mask → 切块 → HD PNG → `set_hd` 的 compile 接线；SWORD 的输入/等待策略与采样；conformance 输入检查的适配；
  DOSBox-X hook（降为备选，源码仍未下载成功）。**用户还在问如何在那台机器上获取 HF token。**

## 2026-12-19 续 3（SWORD 资产库 · SAM 蒙版接进编译 · 预览）

- 新命令 **`hrc ingest`**（PNG 帧目录 → 块去重 raw → 可接 `--worker` 编译）：SWORD 的 11 张 native 320×200 采样
  (`work/sword/frames_sample/`) → **361 个唯一块**（tile=32, scale=4，70 块/帧）；经远端 GPU worker native 后端
  **361/361 成功**（约 11.8s，hd 0.57MB）。库是 `assets/SWORD/`（= `assets/sword`，Windows 大小写不敏感；
  raw/hd/meta.json 加在原游戏目录内，原游戏文件未改）。
- 新命令 **`hrc sam-ingest`**：逐帧 POST `/sam3/matte`（SAM3-LiteText, prompt `character`）→ masks → 最高分 mask 认领 32×32 tile →
  tile 的 pre-cut RGBA（alpha=mask）→ worker `/compile`（precut_alpha 路径）→ `set_hd(backend="sam3_litetext+native")`。
  实测 `--limit 3`：3 帧、8 masks（scores 0.914/0.875/0.703/0.566）、46 tile hits、written 26/unchanged 20/failed 0；
  meta 最终 **23 个 sam3_litetext+native + 338 个 native** 资产。
- 预览：`hrc rustdos --boot-ms 30000` 的插画对话帧 → `hrc overlay --assets assets\sword --actions "wait:1" --out preview\sword_sam`
  → 1280×800，**tile hits 140/140（100%）**，mean 16.7ms/帧。HD vs nearest：1.5% 像素 >8（mean 0.74）→ 仍是平滑边缘级，
  不是明显重绘。输出 `preview/sword_sam/{hd,raw,nearest,report}`。
- 交互：在 30000ms 插画帧上 tap Enter → 文字推进（输入有效）；`scripts/_sword_press.py` 连续 tap Enter+step 到了 98600ms 仍处于
  剧情对话（红底妖魔 → 楊承武庭院等插画），**还没走到主菜单/可玩场景**。新增 `scripts/hrc_remote.py`（hrc/1 小客户端）。
- 仍待：找到 SWORD 主菜单/可玩状态（需更多采样或查按键）、更多帧的 SAM 采样、HD 效果还属边缘平滑级（是否要引入真正矢量/Trace 另议）。

## 2026-12-19 续 4（放大路线对比 · 整帧不抠图）

- 新增 `scripts/upscale_lab/` + `preview/upscale_lab/` + `docs/UPSCALE_LAB.md`：在 `preview/sword_sam/raw.png`（320×200）
  上实测 8 条 4×（1280×800）路线：nearest、当前 tile+SAM、ScaleFX-rs（9×→Lanczos 4×）、xBRZ 4×（0.11s）、
  VTracer 直接 1×（坏：文字乱码）、ScaleFX→VTracer spline（1.1s+0.4s）、RealESRGAN_x4plus_anime_6B（0.24s，0.75GB）、
  4x_NMKD-Superscale（0.15s，0.8GB）。depixelizer（Kopf-Lischinski Python）在真实帧报 `Unexpected diagonal format`；
  4x_PixelArt 未找到可下载权重；Anime4K/ControlNet 未做。
- 结论：**整帧无 matte 的 ScaleFX / xBRZ / ScaleFX→VTracer 明显好于当前 tile+alpha**；anime6B 改细节（抹掉眼睛），
  NMKD 有伪影。**抠图对整帧画质并非必需（⚠️ 仅限整帧 RGB 对比；按设计资产提取的 `hd/` 必须带透明 alpha，matte 是必需步骤，
  见 `docs/UPSCALE_LAB.md` 文末校正）**；已做 upscale→SAM mask alpha 示例（`*_then_matte_mask1.png`）。
  多方案脚本与源码已留档；worker/CLI `/compile` 仍是旧 tile 路径，整帧 HD 资产模式尚未实现。
