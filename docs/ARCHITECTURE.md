# 架构 · Architecture

> **⚠️ 2026-12-19 更正（以此为准）**：本文的“低清块哈希 → tile 透明 PNG 资产库”是**早期未经验证的设计**。
> 真实 SWORD 实测表明任意 32×32 tile 会把汉字/人物/边框切碎，tile 资产库已弃用并删除生成物；
> 当前方向是**整帧 ScaleFX(+可选 VTracer) 渲染**，资产侧才用 SAM 对整帧语义对象抠图（资源 ID/哈希问题未解）。
> 见 [CURRENT_DIRECTION.md](CURRENT_DIRECTION.md)。本文仅保留为历史档案。

> 目标：把「复古游戏高清化」的重计算**只做一次**（离线、不限帧率、可用重型 AI），
> 玩家端只剩「低清块哈希 → 查表 → 叠透明 PNG」的固定开销，零 AI、零闪烁。

## 1. 两个时钟

| | Phase 1 编译期 | Phase 2 运行期 |
|---|---|---|
| 谁在跑 | `hrc compile` + `hrc_worker` | `hrc overlay` / 未来的轻量容器渲染器 |
| 帧率 | 不限，可暂停、回档、反复重放 | 每个显示帧一次合成，O(块数) |
| AI | 允许（离线抠图 / 分割 / 矢量化） | **零**：没有模型、没有网络、没有随机数 |
| 产出 | `raw/` · `hd/` · `meta.json` | 当前帧的 HD RGBA 输出 |
| 输入 | 无头容器 + 动作脚本 / 状态树 | 低清 Framebuffer + 内存 HD 表 |

确定性是分界线：运行期输出只由「当前低清帧的像素」和「`hd/<hash>.png` 的字节」决定。
相同帧 + 相同表 → 永远逐字节相同的输出帧。

## 2. 流水线

```
 无头容器（5 原语）
      │  read_frame() → RGBA8 低清帧
      ▼
 [1] 切块 + 指纹            tile_grid(frame, 16) → BLAKE3-128 / 块，得到 80 个 hash
      │  已存在 → touch(seen_count++, last_seen)
      ▼  新 hash
 [2] raw/<hash>.png         原始块 PNG（encode）→ meta.json 记录来源帧/坐标/尺寸
      │  只有“没见过的 hash”进入下一步（天然去重队列）
      ▼
 [3] Worker /compile        matte@1x → bleed@1x → upscale → RGBA PNG
      │  hd/<hash>.png 写入（原子 rename），meta.hd_digest 更新
      ▼
 [4] 运行期 OverlayRuntime
      │  缓存 hd 解码后的 Frame
      │  每帧：对当前帧切块 → 查表 → source-over 叠画到 nearest 底图
      ▼
    HD 输出帧
      ▲
      └─ scan_external_changes()：发现 hd 文件字节与 meta 记录不符 → 自动锁 + reload
```

对应代码：

| 步骤 | 位置 |
|---|---|
| 切块 / hash / 帧指纹 | `crates/hrc-core/src/hash.rs` |
| `raw/` 记录、锁状态机、外部修改检测 | `crates/hrc-core/src/assets.rs` |
| 合成器 / 热重载 runtime | `crates/hrc-core/src/overlay.rs` |
| BFS 爬取 + Harvester + Worker 驱动 | `crates/hrc-cli/src/explore.rs` |
| 视觉爬取巡回、benchmark、预览输出 | `crates/hrc-cli/src/runtime.rs` |
| Python 编译管线 | `worker/hrc_worker/{matte,vectorize,pipeline,backends,server}.py` |

## 3. hrc-core：数据结构与不变量

### Frame
- 规范形式：**straight-alpha RGBA8，行主序，top-down**，长度必须为 `w*h*4`。
- emulator 适配器负责把 indexed8+palette / RGB565 / BGRX32 / 翻转 scanline 转换到它。
- `blend()` 是 source-over；`put()` 是覆盖。`scale_nearest(k)` 是底图放大。

### BlockHash
- `BlockHash([u8;16])`，32 hex 字符，serde 序列化为字符串，作为 `meta.json` 的 key 与运行期表的 key。
- `block_hash(rgba, w, h) = BLAKE3("hrc-block-v1\0" ‖ w_le32 ‖ h_le32 ‖ rgba)[0..16]`。
- 边缘块按真实尺寸 hash（`tile_grid` 产出 `BlockTile{x,y,width,height,hash}`）。
- `frame_digest(frame)` 用于爬取状态去重（帧尺寸 + 全部 RGBA 的 BLAKE3 前 128 bit）。
- `dhash(frame)` 是 64-bit 感知 hash，只作为近似查重参考，**不参与查表**。

### AssetStore
磁盘布局：

```
assets/<game>/meta.json      LibraryMeta { schema, game_id, tile_size, scale, hash_scheme, assets: {hash → AssetMeta} }
assets/<game>/raw/<hash>.png
assets/<game>/hd/<hash>.png
```

`AssetStore` 在内存里持有 `LibraryMeta` 与两张「本进程上次看到的文件签名」表：
`hd_sigs: hash → (len, mtime_ns)` 和 `meta_sig`。所有写入先写同目录 temp 再 `rename`（Windows 上 Rust `fs::rename` 可覆盖），读者不会看到半写文件。

关键方法：

| 方法 | 作用 |
|---|---|
| `create` / `open` / `open_or_create` | 建库（校验 schema、hash scheme、tile/scale 与请求一致）；打开已有库 |
| `insert_raw` | 新 hash：写 `raw/<hash>.png` + 插入 `AssetMeta{status: AutoDraft, hd: None}`；已存在走 `touch` |
| `touch` | `seen_count += 1`，推进 `last_seen_frame`（纯内存） |
| `set_hd` | Worker 回写：校验 PNG、若 `manual_verified` 则返回 `Locked`；若磁盘字节已与记录不符 → 先自动锁，返回 `Locked`；相同字节 `Unchanged`；否则原子写入 + 更新 digest/尺寸/worker/timestamp，`Written` |
| `scan_external_changes` | 热重载核心：见下 |
| `set_status` | 显式 lock/unlock（`hrc assets lock|unlock`） |
| `flush` | 原子写 `meta.json`；若发现 meta 在未被我们观察时被别人改过，会先把磁盘上的 `manual_verified` 锁合并进来，避免并发编译丢锁 |

### 锁状态机

```
                    worker set_hd(新字节)
       ┌──────────┐ ────────────────────────►  hd/<hash>.png  (auto_draft)
       │ auto_draft│ ◄────── hrc assets unlock ─────┐
       └────┬─────┘                                 │
            │ 外部字节 != meta.hd_digest             │
            │ （hd 被手改 / 首次观察时字节已不符）      │
            ▼                                        │
     manual_verified ───────────────────────────────┘
      · worker set_hd → Locked（拒绝，磁盘字节保留）
      · 再次外部修图 → 仍是 manual_verified，但会 Reloaded 热更新
      · 文件被删 → Removed（hd_digest=None，pending；锁状态保留）
```

`scan_external_changes()` 每轮做的事（很便宜，主要是 `stat`）：

1. 若 `meta.json` 的 (len, mtime) 与自己记录的不同 → 重读 meta（另一个进程/Worker 编译或 runtime 自动锁写回的）；不匹配 schema/game 则忽略。
2. 对每个资产 `stat hd/<hash>.png`；签名没变 → 跳过（绝大多数情况）。
3. 签名变了（或第一次见到）：读文件算 BLAKE3 digest：
   - digest == meta.hd_digest → 合法更新（另一个编译进程写的 Worker 更新、新资产、首次加载）→ 发 `AssetChange::Reloaded{auto_locked:false}`。
   - digest != meta.hd_digest → 外部人工修改：解码校验 PNG → 若为 `auto_draft` 则置 `manual_verified` + `verified{by:"external_edit",at}`；更新 digest/宽高 → `Reloaded{auto_locked:true}` → `flush` meta。
   - 解码失败（绘图软件正在写）→ 不发事件、不记签名 → 返回可重试的 `ReloadError` 事件，下一次轮询再看。
   - 文件消失 → `hd_digest=None` → `Removed{hash}`。
4. 首次打开 store 后第一次 scan 也会对「一致性正常」的现有 HD 发 `Reloaded{auto_locked:false}` —— `OverlayRuntime::new` 正是靠这些事件把全表加载进内存。

### 合成器

`composite_frame(base, table, tile, scale)`：

1. `out = base.scale_nearest(scale)`（整数倍最近邻，底图）。
2. `for t in tile_grid(base, tile)`：查 `table[t.hash]`；未命中 → 底图像素保留，计 miss。
3. 命中 → 把 HD 帧按 `t.x*scale, t.y*scale` 迭到 `out`：逐像素 source-over 混合（`alpha==0` 跳过，`alpha==255` 直接拷贝）。
4. 若 HD 帧尺寸不等于 `t.width*scale × t.height*scale`（Worker 返回了别的倍率），防御性 nearest 缩放到格子大小，绝不越界画到邻格。
5. `RenderStats{tiles_total,hits,misses,pixels_blended}`。

`OverlayRuntime` 持有 `store + table`，`refresh()` 把 `scan_external_changes()` 的事件转成表格增删：
`Reloaded` → `store.load_hd(hash)` 解码并 `table.insert`；`Removed` → 删；`Error` → 报告但不中断。**没有全量重扫描**：
未变文件只有一次 `stat`。

基准（`hrc bench --frames 400`，640×480，1173 个 HD 精灵，17.99 MiB 解码表）：
均值 **3.54 ms/帧**（p50 3.73，p95 4.60，p99 5.53，max 6.52），约 282 FPS；
只做最近邻底图是 0.83 ms/帧。这是合成器的局部 CPU 耗时，不含模拟器、PNG 解码或显示上屏。

已知折衷：`smooth_alpha` 是逐块里的 bicubic；跨块边界的精灵在每个 tile 的边缘处轮廓可能有一个像素级的缺口。要彻底消除需要相邻块联合抠图/重叠 tile（见 ROADMAP）。

## 4. hrc-protocol：一个 trait，三种传输

- `messages.rs` 定义 `HeadlessContainer: Send`：7 个方法，其中 5 个是原语（read/send/step/save+load/inject），另两个是 `hello`、`ping`。
- 所有返回都是 wire 结构（`FramePayload` 的 rgba 已 base64）→ 同一实现既可以本地调用也可以 TCP。`RemoteContainer` 就是 trait 的 TCP 实现。
- `server.rs`：`serve_io(reader, writer, container)`（每行一个 JSON 请求↔响应），`serve_stream`，`serve_tcp`（每连接一个线程，`Arc<Mutex<Box<dyn HeadlessContainer>>>` 共享唯一的一台机器）。
- 错误信封：`{"error":{"code":"bad_request"|"container_error"|"encode_error","message":"..."}}`。
- `hrc conformance` 是 8 项黑盒检查：hello/五能力、raw 帧尺寸、step 计数与 step(0)、注入输入有效、save/load 像素与 frame_index 还原、两次重放逐字节一致、`inject_overlay` 单块对齐（present == raw 最近邻 2×）、未知 state 报错。它只需要协议、不需要知道内部实现，适配器拿去直接跑（见 [PROTOCOL.md](PROTOCOL.md)）。

## 5. hrc-reference：Moss Knight（确定性参考容器）

- 160×120、16 色调色板像素画（dusk 天空 dither、月亮、山丘、城堡、树木、招牌、宝箱、金币、史莱姆、骑士、商店 UI）。
- **状态全部在一个 `GameState` 里**：`mode`（Title/Play/Shop）、`tick`、`player{x,y,vy,facing_left,on_ground,walking}`、`dialog{lines,index}`、`chest_opened`、`coin_taken`、`coins`、`potions`、`has_shield`、`shop_index`、`shop_msg`。
- `save_state(id)` = `states.insert(id, state.clone())`；`load_state(id)` = 还原 + 清空 held / prev_held / pending taps。`GameState.tick` 同时就是 `frame_index`（step 递增、load 还原），像模拟器的视频帧计数。
- `send_input` 只认识几类键：`ArrowLeft/ArrowRight/ArrowUp/ArrowDown`、`KeyA/D/W/S`、`Space/KeyZ`、`Enter/NumpadEnter`、`Escape/Backspace`。Tap 入队并在下一个 tick 的 `just` 集合消费；`Down/Up` 维护 held 集合并通过 `prev_held` 求「本 tick 刚按下」。
- 玩法：Enter 开始；左右走 2px/帧（夹在 x∈[4,142]）；Space 跳（vy=-5，重力 1/帧）；靠近招牌/史莱姆/宝箱按 Enter 进入对话（Enter/Space 翻页）；宝箱第一次打开 +7 金币；跳起来碰到金币 +1；门口 Enter → 商店：Up/Down 选项、Enter 购买（POTION 3G / SHIELD 6G）、Esc 退出。
- 所有动画（云飘、史莱姆跳、金币浮动、对话箭头闪、标题闪烁、宝箱火花）只依赖 `tick % 48` —— 这样任何到达相位 0 的同一语义状态输出逐字节相同。

初始金币 2；因此爬取天然会碰到「买不起（NOT ENOUGH COINS）」与「买得起（THANK YOU!）」两种商店分支。

## 6. 自动游玩爬虫（BFS + save/load）

```text
canonicalize 到 phase 0 → 读帧、harvest、save_state("hrc-s0") → nodes=[root], seen={digest(root)}
重复直到 nodes ≥ max_states:
  从队头取 node:
    for action in 动作集:
        load_state(node.state_id)                 # 输入缓冲被清空
        Down/Wait n/Up 或 Tap → 期间每 step 1 帧都 harvest
        step settle (12) 帧 → 再 step 到 frame_index % 48 == 0
        读帧 → digest
        if digest ∉ seen: save_state("hrc-s<N>")，记为 node 的子节点加入队列
```

- 动作集（默认）：`tap:Enter`、`hold:ArrowRight:8`、`tap:Space`、`tap:ArrowUp`、`tap:ArrowDown`、`tap:Escape`。
  只向右走即可遍历全部互动点（招牌 x=32/48、史莱姆 64/80、金币跳 64、宝箱 96/112、门 128/142）；Up/Down/Esc 在野外为空操作但驱动商店 UI。去掉 Left 是因为它只产生镜像朝向的重复状态。
- 每次 `load_state` 回到父节点再尝试下一个动作 → 这就是「树搜索」：只有 `save_state/load_state` 保证一致时，结果才可重复（conformance 会检）。
- `Harvester.harvest(frame, frame_number)`：`tile_grid` → 对每个块：已存在 `touch`；否则 `frame.crop` → PNG → `insert_raw`（首次坐标/帧号入库）。`frames_harvested / blocks_seen / new_blocks` 记录工作量。

**为什么需要规范相位**：否则每个 tick 的动画云/史莱姆/闪烁都会产成“新状态”，BFS 爆炸且同一逻辑状态被反复发现。对齐到 `tick % 48 == 0` 之后，`save_state` 的 tick 恰好是 48 倍数，同语义状态的帧指纹一致。真实游戏没有这个性质时，需要内存探针/状态摘要（见下）。

## 7. Worker 管线（零依赖 native 后端）

1. **matte @1x**（`matte.py`）
   - 已有 alpha（任何像素 <250 的比例 >2%）→ 直接作为 matte（`precut_alpha`）。
   - 否则：取四边像素的众数颜色为 background seed；若它覆盖边界 <22%（`min_border_share`）→ 整块视为满幅场景，不抠（`opaque_full_tile`，alpha 全 1）。
   - 否则在**低清**像素上从边界做 4 邻域泛洪（|Δc| ≤ tolerance=8）→ 泛洪到的是背景，其余 alpha=1。
   - `bleed_colours`：在 1x 把每个透明像素填成最近的前景颜色（4 邻域迭代膨胀，NumPy）。
2. **upscale**（`vectorize.py`）
   - alpha（低清 0/1）→ Pillow bicubic 放大 `scale` 倍 → `clip((a-0.5)*sharpness+0.5, 0, 1)`（默认 sharpness=1.6）→ 平滑抗锯齿轮廓；
   - 颜色：flat 风格用每像素复制（最近邻颜色），soft 风格 bicubic；
   - 合成 `RGBA8`，alpha=0 的像素 RGB 清零；`alpha_coverage` = 255 的 alpha >127 占比。
   - 因为颜色在 1x 已「去污」（透明区都填前景色），放大后半透明边缘的 RGB 一定是前景色，**不会有背景色毛边**。
3. 可选：`backend="vtracer"` → `vtracer.convert_pixels` 出 SVG（spline），cairosvg/resvg_py 栅格化，然后仍用 native 的平滑 alpha 作为最终 alpha（vtracer 只提供 RGB）；失败/缺依赖 → 回退 native 并在 notes 里说明。
   `backend="sam"` → SAM 3.1 文本提示（可选 box）出蒙版，然后走同一 upscale。详见 [worker/README.md](../worker/README.md) 与 [RESEARCH.md](RESEARCH.md)。

输出验证：`hrc compile` 收到的 PNG 必须能被 `hrc_core::decode_png` 解出并记录到 meta（尺寸、digest、alpha coverage、backend）。

4. **（已弃用）可选像素画放大器（2026-12-19 加入）**：`backend="xbrz"` / `"scalefx"` 在 **matte@1x + bleed** 之后对
   RGBA 做放大（xBRZ 是 alpha-aware 的 C++ reference driver；ScaleFX-rs 输出 9× 再 Lanczos 到目标倍率）。
   它们只替换 `upscale` 阶段，保留 matte/alpha 阶段；二进制缺失或运行失败会回退 native 并在 notes 记录。
   二进制查找顺序：`HRC_XBRZ_BIN` / `HRC_SCALEFX_BIN` → `worker/bin/xbrz_driver` / `worker/bin/scalefx-rs` → PATH。
   `hrc sam-ingest --upscaler scalefx|xbrz|native|vtracer` 选择 SAM 整帧 mask 切块后 `/compile` 的放大器；
   默认仍为 `native` 以保持零依赖可运行。**这些不是“无 matte 整帧放大”**——仍是资产库的透明精灵路径。
   ⚠️ tile 资产链已弃用；仅保留 xbrz/scalefx 通用放大器代码供整帧渲染复用。

## 8. 为什么不做感知哈希做运行期查表

- 2D 帧里没有 depth / motion vector / 稳定时序信息，实时超分在 2D 帧上容易闪烁、有延迟、有“塑料感”。
- 「低清块 → 高清了的一块」是确定性映射，只要主键是**精确哈希**，查表结果就逐帧稳定；感知近似会把“相似但不同”的块错配成同一张 HD 图（比如数字 8 与 9），所以 dHash 只作近似候选项提示，绝不放进 lookup。
- 代价：任何像素级动画/抖动都会生成新的块（本 reference 一次爬取产生 1173 块），但这是离线成本；运行期仍是 O(80) 次查表 + 80 次叠画。

## 9. 失败模式 / 边界

| 场景 | 现在行为 |
|---|---|
| 某块没有 HD | miss，保留 nearest 底图，统计 hit_rate；不会崩 |
| HD PNG 尺寸与格不符 | 运行时 nearest 缩放到格大小（防御） |
| 手改 hd 中途半写 | scan 返回 ReloadError，下一轮重试（不改签名） |
| 删除 hd | Removed，从表移除，meta.hd_digest=None，pending；锁状态保留 |
| 并发编译 + 运行期自动锁 | flush 前合并磁盘上的 manual_verified 锁（无文件锁；单写者假设） |
| load 不存在的 state | 报错（conformance 检查） |
| 超过 max_states | 停止扩展，保留已发现节点与全部已 harvest 块 |
| 未对齐动画相位（非 reference 游戏） | 状态可能重复发现；需内存探针/状态摘要（未实现） |
| 采样到不合法 frame payload | `Frame::new` 返回错误，不 panic |
