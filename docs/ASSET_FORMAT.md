# 资产库规范 · `assets/<game_id>/`

> **⚠️ 2026-12-19 更正**：本 tile-hash 资产库规范来自**未经验证的早期设计**；任意 32×32 块会切碎汉字/人物，
> 生成物已从 `assets/SWORD` 全部移除。当前方向见 [CURRENT_DIRECTION.md](CURRENT_DIRECTION.md)。
> 本文只作历史记录，不要按它继续产出 tile 资产库，也不要写入游戏原素材目录。

一次 `hrc compile` 产出的一整个游戏 HD 资产库。所有 key 都是**低清块的精确哈希**，所以库是可重跑、可去重、可热替换的。

```
assets/<game_id>/
├─ meta.json            # 库级索引：schema、tile_size、scale、hash 方案、全部资产记录
├─ raw/<hash>.png       # 原始未改动的低清块（RGBA PNG，w×h 可小于 tile：边缘块）
└─ hd/<hash>.png        # 透明高清 PNG（straight-alpha RGBA8，通常 (w×scale)×(h×scale)）
```

`<hash>` = 32 位小写十六进制（16 字节，见 §2）。文件缺失/损坏会被运行时当作 miss（保留 nearest 底图），不会崩溃。

---

## 1. `meta.json`（schema = 1）

顶层（真实样例，2026-12-18 的 `assets/moss_knight/meta.json`）：

```json
{
  "schema": 1,
  "game_id": "moss_knight",
  "tile_size": 16,
  "scale": 4,
  "hash_scheme": "hrc-block-v1/blake3-128",
  "created_at": "2026-12-18T14:11:04Z",
  "updated_at": "2026-12-18T14:11:32Z",
  "assets": { "<hash>": { ...AssetMeta... } }
}
```

一个 `assets` 条目：

```json
{
  "hash": "00005e947cb96b463cb75ccd120d156a",
  "width": 16, "height": 16,
  "scale": 4,
  "pivot": { "x": 0.0, "y": 0.0 },
  "status": "auto_draft",
  "source": { "game_id": "moss_knight", "frame": 204, "x": 48, "y": 80 },
  "first_seen_frame": 204,
  "last_seen_frame": 287,
  "seen_count": 144,
  "raw_digest": "0f08a953…d405d8c8f",
  "hd_digest": "1c1e2a38…6b8070e8",
  "hd_width": 64, "hd_height": 64,
  "worker": {
    "backend": "native", "version": "0.1.0", "elapsed_ms": 3,
    "alpha_coverage": 0.295898,
    "notes": ["smooth matte upscale: bicubic alpha + contrast curve; foreground colour bleed at 1x"]
  },
  "verified": null,
  "created_at": "2026-12-18T14:11:08Z",
  "updated_at": "2026-12-18T14:11:15Z"
}
```

### 字段

| 字段 | 类型 | 含义 |
|---|---|---|
| `hash` | string(32 hex) | 条目 key 的副本；`BlockHash::to_hex()` |
| `width` / `height` | u32 | **低清块**的像素尺寸（一般 = `tile_size`；右/下边缘块更小） |
| `scale` | u32 | 该库的整数放大倍率；通常 `hd_width == width*scale`，`hd_height == height*scale` |
| `pivot` | `{x,y}` 浮点，0..1 归一化 | 锚点。`(0,0)` = 块左上角，`(0.5,1.0)` = 底部中心。tile 网格叠加固定按格子左上角对齐；`pivot` 为后续自由摆放/精灵合并保留 |
| `status` | `"auto_draft"` \| `"manual_verified"` | 状态锁（见 §4） |
| `source` | `{game_id, frame, x, y}` | 该块**首次**被采集时的游戏 id、容器 `frame_index`、在整帧中的低清坐标 |
| `first_seen_frame` / `last_seen_frame` | u64 | 首次 / 最近一次在爬取中出现的容器帧号 |
| `seen_count` | u64 | 在爬取过程中该 hash 被统计到的总次数 |
| `raw_digest` | hex | `raw/<hash>.png` **文件字节**的 BLAKE3（256 bit） |
| `hd_digest` | hex \| null | `hd/<hash>.png` 文件字节的 BLAKE3；`null` = Worker 尚未产出（pending） |
| `hd_width` / `hd_height` | u32 \| null | 解码后的 HD PNG 尺寸（也是外部编辑被接受后更新） |
| `worker` | object \| null | 生成 HD 的 Worker 信息：`backend`（`native` / `vtracer+hrc-alpha` / `sam+hrc-vector`）、`version`、`elapsed_ms`（Worker 侧 total）、`alpha_coverage`（HD 中 alpha>127 的像素占比）、`notes[]` |
| `verified` | object \| null | 人工锁定信息：`{by: "external_edit" \| "command", at: RFC3339, note?: string}`；`auto_draft` 时为 `null` |
| `created_at` / `updated_at` | RFC3339 UTC | 记录创建 / 最后修改时间 |

`raw_digest` 与 `hd_digest` 是**文件字节**的哈希（不是像素哈希）；用于检测外部改动。像素哈希是文件名的 `<hash>`（§2）。

---

## 2. `<hash>` 是怎么算的

```
BlockHash = BLAKE3( "hrc-block-v1\0" ‖ width_le_u32 ‖ height_le_u32 ‖ RGBA8 原始字节 )[0..16]
```

- 输入是**直通道 RGBA8**（straight alpha）的原始块（行主序，top-down）。低清 raw 块通常是 alpha=255 全不透明。
- **尺寸参与哈希**（所以 16×16 的块与 16×8 的边缘块即使字节相同也是不同 hash）。
- `width/height` 是这个块的**真实**尺寸（一般 16×16，边缘块可能 16×7、9×16 ……）。
- 取 BLAKE3 前 128 bit，十六进制小写 32 位。
- 方案名 `hrc-block-v1/blake3-128` 写在 `meta.json.hash_scheme`；`AssetStore::open` 会拒绝不认识的 scheme。
- 同名 hash 必然同像素（除 2⁻¹²⁸ 级碰撞概率）；运行期只查精确 hash，不用感知近似。

Rust API：`hrc_core::{block_hash, tile_grid, frame_digest, dhash}`。`dhash` 只是 64-bit 感知参考（供近似查重），不参与查表。

---

## 3. `raw/` 与 `hd/` 的 PNG 约定

| | raw | hd |
|---|---|---|
| 颜色 | RGBA8（straight alpha，raw 通常 a=255） | RGBA8 straight alpha（**必须**带透明通道） |
| 尺寸 | `width × height` | 通常 `width*scale × height*scale` |
| 内容 | 原始低清块，逐像素未改 | 已抠出的透明精灵/UI；实际内容由 Worker 或人工决定 |
| 写入者 | `Harvester`（`insert_raw`，原子 rename） | Worker → `set_hd`；或人工编辑后自动锁定 |
| 缺失时 | 编译会报错跳过该块 | 运行期 miss：保留 nearest 底图 |

Worker 在 `matte` 阶段可能把纯背景块抠成全透明（alpha 全 0）——这没问题：叠加后看到的正是 nearest 底图。`alpha_coverage` 会告诉你。

`meta.json`、raw、hd 全部用「同目录临时文件 + rename」原子写入（`hrc_core::util::write_atomic`）。

---

## 4. 状态锁：`auto_draft` ↔ `manual_verified`

- **`auto_draft`**：Worker 自动草稿。后续编译（`hrc compile --refresh-drafts`、模型升级重跑）可以覆盖；`set_hd` 正常写入。
- **`manual_verified`**：人工定稿锁定。
  - `AssetStore::set_hd` 立刻返回 `HdOutcome::Locked`，**不写文件**；compile 计入 locked-skipped（且不会把该 hash 发给 Worker）。
  - 人工再次修图 → 仍保持锁定，只是热更新像素。
  - `hrc assets unlock` 才回到 `auto_draft`。

### 怎么「人工精修」并自动锁定

1. 找到要修的高清图：`hrc assets list --assets assets/<game>`（或直接看 `hd/` 目录 / 预览）。文件是普通 RGBA PNG。
2. 用 Aseprite / Photoshop / GIMP / 任意编辑器打开 `assets/<game>/hd/<hash>.png`，改完**保存/导出为 PNG RGBA**。
3. 任一在跑的热重载 runtime（`hrc overlay`）每帧 `scan_external_changes()`；或者手动
   `hrc assets verify --assets assets/<game>`：
   - 它读取 `hd` 文件字节，与 `meta.hd_digest` 对比 → 不一致 → 解码校验 → 状态从 `auto_draft` 改成 `manual_verified`；
   - 写 `verified: {by:"external_edit", at:<UTC>, note:"hd PNG was modified outside the compiler"}`，更新 `hd_digest` / `hd_width` / `hd_height` / `updated_at`；
   - 行内 runtime 立即把新帧载入内存表（同进程生效，不必重启）。
4. 之后 Worker 的 `set_hd` 对这个 hash 返回 `Locked`。
5. 想交还给 AI：`hrc assets unlock --assets assets/<game> --hash <8位以上前缀>`；也可以 `hrc assets lock ... --note "..."` 显式锁。
6. 模型升级全量重绘草稿：`hrc compile --no-crawl --refresh-drafts`（只遍历 `auto_draft`，`manual_verified` 不会发请求）。

### `scan_external_changes` 的精确规则

- 用 `(len, mtime_ns)` 作廉价签名；未变则跳过（1 次 stat/文件）。
- 若 `meta.json` 的签名变了 → 重读它（另一个编译进程或 runtime 写回的更新）。
- `hd` 签名变了 → 计算文件 BLAKE3：
  - `== meta.hd_digest`：合法更新（Worker 的写入 / 新资产 / 首次观察）→ 事件 `Reloaded{auto_locked:false}`；
  - `!= meta.hd_digest`：外部编辑 → 尝试解码 PNG（失败 = 绘图软件正在写：事件 `ReloadError`，**不更新签名**，下一次轮询自动重试）→ 成功则自动锁 + `Reloaded{auto_locked:true}` → `flush()` 持久化；
  - `hd` 文件消失 → `hd_digest=null`（pending）→ 事件 `Removed`；状态锁不自动解除。
- 首次打开一个库时，所有「一致」的 HD 也会各发一次 `Reloaded{auto_locked:false}` —— `OverlayRuntime::new` 就是用这串事件加载整张表。
- 如果手工删掉 `hd` 想重跑：直接 `hrc compile --no-crawl`（pending 会被重新编译），或删掉整个 `assets/<game>` 重新 `hrc compile`。

### 不要手改的东西

- 不要手工编辑 `meta.json`（schema / digest 要自洽）。要锁用命令，要解锁用 `hrc assets unlock`。
- 不要修改 `raw/<hash>.png`（文件名字节与像素也不再一致会影响复现）：raw 是重跑基准。若源头改了，换新的 `--assets` 目录重爬。
- 不要把 `hd` 存成带色彩管理/索引色的 PNG；必须是 RGBA8。运行期若图尺寸不对会 nearest 缩放到格子尺寸（不崩，但不建议依赖）。

### 并发假设

本仓库没有跨进程文件锁：假定一个编译器进程，加上若干只读 runtime（runtime 自动锁会写回 meta）。`flush()` 在写前发现 meta 被别人改过时，会把磁盘上的 `manual_verified` 锁合并回来，避免编译器丢锁；但「两个编译器同时写」不受支持。

---

## 5. 自检与查看

```powershell
hrc assets stats  --assets assets/moss_knight [--json]
hrc assets list   --assets assets/moss_knight [--json] [--status auto_draft|manual_verified|pending]
hrc assets verify --assets assets/moss_knight [--json]     # 检测外部修改并锁定；报告缺失 HD
hrc assets lock   --assets assets/moss_knight --hash <前缀> [--note "..."]
hrc assets unlock --assets assets/moss_knight --hash <前缀>
```

本机预置库：**1173 个资产**（全部 `auto_draft`，全部有 HD），`tile_size=16`、`scale=4`。
