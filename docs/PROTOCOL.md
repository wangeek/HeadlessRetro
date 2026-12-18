# hrc/1 · 统一 Headless 游戏容器协议

一个换行分隔 JSON（NDJSON）的请求/响应协议，承载 **5 个原子原语**，外加 `hello` 能力发现和 `ping`。
任何能实现这 5 个原语的容器（内置参考游戏、DOSBox Staging 的 Hook 分支、未来的 86Box/QEMU 桥）都可以被
未修改的 `hrc` 控制面驱动；`hrc conformance --container tcp://HOST:PORT` 可以直接做黑盒验收。

- 传输：TCP（默认 `127.0.0.1:7801`，`hrc serve --bind` 可改）或任意二进制流（`serve_io` 测试）。
- 帧格式：**一行一个 JSON 对象，UTF-8，`\n` 结尾**。每条请求恰好一条响应（保持顺序）。
- 版本：`protocol = "hrc/1"`（`hello` 返回；不匹配 CLI 会拒绝继续）。
- 字节序无关：所有二进制字段都 base64（标准字母表，带 padding）。

> 实现见 `crates/hrc-protocol`：`messages.rs`（wire 类型 + `HeadlessContainer` trait）、
> `client.rs`（`RemoteContainer`）、`server.rs`（`serve_io/serve_stream/serve_tcp`）。
> Rust 的 `Request` 枚举就是下表的全部 `op` —— 没有隐藏命令。

## 1. 能力发现 `hello`

```json
→ {"op":"hello"}
← {"result":{
    "protocol":"hrc/1",
    "container":"builtin-demo",
    "game_id":"moss_knight",
    "width":160, "height":120,
    "frame_index":0,
    "capabilities":{"read_frame":true,"send_input":true,"step_frame":true,
                    "save_state":true,"load_state":true,"inject_overlay":true},
    "notes":["deterministic 160x120 reference game (Moss Knight) for pipeline tests", "..."]
  }}
```

- `frame_index`：当前帧号（u64，容器内单调递增的「已经过的视频帧」；`load_state` 会连同它一起还原）。
- 新建连接的第一条请求应当是 `hello`。能力缺项时为 `false`。

`ping`：`→ {"op":"ping"}` ← `{"result":{"pong":true}}`（仅存活检查，不改状态）。

## 2. 五个原子原语

### 2.1 `read_frame()` — 读取 Framebuffer

```json
→ {"op":"read_frame"}                       // view 默认 "raw"
→ {"op":"read_frame","view":"present"}

← {"result":{"width":160,"height":120,"rgba":"<base64>","palette":"<base64, optional>"}}
```

- `view:"raw"`：**当前原始未缩放**的 Framebuffer。`rgba` 是 `width*height*4` 字节，**straight alpha RGBA8、行主序、top-down**。
  `width/height` 必须等于 `hello` 报告的游戏分辨率（conformance 检查）。
- `palette`（可选）：768 字节 RGB（256 项）base64，仅作存档/调试；默认不带。带索引色的适配器可用
  `hrc_core::palette::indexed_to_frame` / `dac6_palette_to_8` 之类的帮助函数。
- `view:"present"`：在 `inject_overlay` 安装了表之后，返回**已经叠画 HD 的输出帧**（通常为 `scale` 倍）。
  未安装表就请求 present → `container_error`。

**适配器职责**：把内部格式（indexed8 + palette、RGB555/565、BGR24、BGRX32、翻转 scanline、double-scan…）转成 RGBA8。
DOSBox Staging 的原生渲染缓冲在 `src/gui/render` 的 `render.scale.cache`；参考 [DOSBOX_ADAPTER.md](DOSBOX_ADAPTER.md)。

### 2.2 `send_input(event)` — 注入输入

```json
→ {"op":"send_input","event":{"type":"key","key":"Enter","action":"tap"}}
→ {"op":"send_input","event":{"type":"key","key":"ArrowRight","action":"down"}}
→ {"op":"send_input","event":{"type":"key","key":"ArrowRight","action":"up"}}
→ {"op":"send_input","event":{"type":"mouse_move","dx":2,"dy":-1}}
→ {"op":"send_input","event":{"type":"mouse_button","button":"left","action":"tap"}}
← {"result":null}
```

- `action`: `"down"`（按住，跨后续 step 保持）、`"up"`（释放）、`"tap"`（本 tick 内按下即抬起，短暂）。
- `key` 用可打印的逻辑键名（例如 `Enter`、`Escape`、`ArrowLeft`、`Space`、`KeyZ`、`KeyA`）；如何映射到虚拟键码是适配器的事。
- `mouse_move`: `dx/dy` 为原生低分辨率像素的相对位移；`mouse_button.button`: `left|right|middle`。
- 成功统一返回 `{"result":null}`。不支持的输入种类可以接受并忽略（参考游戏忽略鼠标）。

### 2.3 `step_frame(n)` — 冻结时钟的单步步进

```json
→ {"op":"step_frame","n":1}
← {"result":{"frame_index":1,"stepped":1}}
```

- 语义：**让模拟器恰好推进 n 个视频帧**，期间不依赖真实墙钟、不因主机快慢丢帧或抢跑；n=0 必须不改变任何状态。
- 返回新的 `frame_index` 与 `stepped`。
- `send_input` 事件在下一次 `step_frame` 的 tick 生效（tap 在恰好一个 tick 内消费）。
- 确定性要求（conformance 会用 save/load 重放验证）：同样的状态、同样的输入、同样的 n → 逐字节同样的帧。

在没有该原语的原生模拟器上，这是最贵的一块：需要虚拟化 `timer.h` 的时钟、绕过墙钟呈现节流、固定 cycles、关掉实时混音器。
参考 [DOSBOX_ADAPTER.md](DOSBOX_ADAPTER.md)。

### 2.4 `save_state(id)` / `load_state(id)` — 快照与回溯

```json
→ {"op":"save_state","id":"hrc-s3"}
← {"result":{"id":"hrc-s3","frame_index":144}}

→ {"op":"load_state","id":"hrc-s3"}
← {"result":{"id":"hrc-s3","frame_index":144}}
```

- `id` 任意字符串（参考游戏允许重名覆盖；上限 = 内存能装下）。`load_state` 不存在的 id → `container_error`。
- **load 必须还原 `frame_index`**，以及画面相关的全部状态（输入缓冲视为状态的一部分：参考实现会清空 held/taps/prev_held）。
- 保存的是内存/画面快照，不是磁盘文件（磁盘路径是实现细节）。快照的完整性、覆盖哪些设备由适配器负责。
- 参考实现：`GameState` 的 clone；参考游戏的边界说明见 [DOSBOX_ADAPTER.md](DOSBOX_ADAPTER.md)（上游没有 save state，需要自己实现或换 DOSBox-X）。

### 2.5 `inject_overlay(hash_table)` — 运行期查表叠画

```json
→ {"op":"inject_overlay","overlay":{
    "tile_size":16, "scale":4,
    "entries":[{"hash":"<32 位小写 hex>", "png":"<base64 RGBA PNG>"}, ...]
  }}
← {"result":{"accepted":1173}}

→ {"op":"read_frame","view":"present"}    → 叠画后的 RGBA 帧（scale 倍大小）
```

- 安装/替换当前容器内的整张表（空 `entries` = 清空表）。返回接受的条目数。
- 每个 entry 的 `hash` 是 `hrc-core` 的 `BlockHash::to_hex()`（32 hex）；`png` 用 base64 传 RGBA8 PNG。
- 安装后 `read_frame view="present"` 的语义：`out = nearest_scale(raw, scale)`；
  对 raw 的每个块按 `tile_size` 网格算同样的 hash 查表，命中则把 PNG **source-over** 叠到 `tile.x*scale, tile.y*scale`。
  未命中保留底图。与 `hrc-core::composite_frame` 完全一致（参考容器直接调用它）。
- 因为 PNG 以字节形式经协议传输，容器不需要文件系统访问；「运行期零 AI」由这条保证。
- 热重载（重新 inject 新 PNG）是宿主 runtime 的职责（本仓库的 `OverlayRuntime` 在宿主进程叠画，不依赖容器的 present 视图）；
  `inject_overlay` 主要用于让容器可以**独立**产出 HD 帧，以及未来「容器内渲染」的适配器。

## 3. 响应信封与错误

成功：`{"result": <上面各原语的结果>}`
失败：`{"error":{"code":"container_error","message":"..."}}`

| code | 来源 |
|---|---|
| `bad_request` | 行不是合法 JSON、未知 op、字段类型不对（serde 错误） |
| `container_error` | 原语执行失败：state 不存在、未 inject 就 present、容器内部错误 |
| `encode_error` | 返回结果序列化失败 |

坏请求不会断开连接；下一行继续服务。协议没有认证（只应绑 `127.0.0.1`）；webserver 同样需注意安全（上游自己的提示也这么说）。

## 4. 传输与示例会话

```powershell
hrc serve --container builtin --bind 127.0.0.1:7801
hrc probe        --container tcp://127.0.0.1:7801
hrc conformance  --container tcp://127.0.0.1:7801
hrc capture      --container tcp://127.0.0.1:7801 --out captures/demo --frames 8 --tap Enter --hold ArrowRight
hrc compile      --container tcp://127.0.0.1:7801 --assets assets/demo
hrc overlay      --container tcp://127.0.0.1:7801 --assets assets/demo --actions "tap:Enter,wait:8" --out preview/demo
```

原始 TCP 会话（每行一个 JSON）：

```
→ {"op":"hello"}
← {"result":{"protocol":"hrc/1",...}}
→ {"op":"read_frame"}
← {"result":{"width":160,"height":120,"rgba":"iVBORw0..."}}
→ {"op":"send_input","event":{"type":"key","key":"Enter","action":"tap"}}
← {"result":null}
→ {"op":"step_frame","n":4}
← {"result":{"frame_index":4,"stepped":4}}
→ {"op":"save_state","id":"hrc-s0"}
← {"result":{"id":"hrc-s0","frame_index":4}}
→ {"op":"step_frame","n":10}
← {"result":{"frame_index":14,"stepped":10}}
→ {"op":"load_state","id":"hrc-s0"}
← {"result":{"id":"hrc-s0","frame_index":4}}
→ {"op":"read_frame"}
← {"result":{"width":160,"height":120,"rgba":"..."}}   // 与 save 时的画面逐字节相同
```

注意示例里的 `rgba` 并不是 PNG（是原始 RGBA 的 base64）；`inject_overlay` 的 `entries[].png` 才是 PNG。

### 4.1 `hrc conformance` 的 8 项检查

| # | 检查 | 判定 |
|---|---|---|
| 1 | hello + 五个 primitive 能力 | protocol == hrc/1，宽高>0，6 个能力 true（read/send/step/save/load/overlay） |
| 2 | read_frame raw 尺寸 | `FramePayload::to_frame()` 成功且宽高 == hello 报告值 |
| 3 | step_frame | 步进 1 后 `frame_index == 之前+1`；`step(0)` 返回同 index 且 `stepped==0` |
| 4 | send_input 生效 | 注入 `tap Enter` 再 step 4，画面与之前不同（参考游戏标题→开场） |
| 5 | save/load 往返 | 保存帧 A → step 2 得帧 B → 加载 → 帧 A2 == A、frame_index 还原、A != B |
| 6 | 确定性重放 | 同一快照 step 2 两次，两次帧逐字节相同 |
| 7 | inject_overlay 对齐 | 表里放一块「最近邻 2× 的原始块」，`read_frame present` 必须等于 `raw.scale_nearest(2)`（320×240） |
| 8 | 未知 state 报错 | `load_state("...does-not-exist")` 返回错误而不是成功 |

全部通过才 `exit 0`。`--json` 输出 `{ok, passed, failed, checks:[{name, ok, detail}]}`。

## 5. 适配器 Checklist（DOSBox / 86Box / QEMU）

- [ ] `hello`：上报真实游戏分辨率、初始 frame_index、capabilities。
- [ ] `read_frame(raw)`：从模拟器原生渲染缓冲转换到 RGBA8；游戏分辨率（排除 scanline/pixel doubling）。
- [ ] `step_frame(n)`：确定性 —— 虚拟时钟、固定 cycles、无墙钟节流；n=0 不变。
- [ ] `send_input`：键盘 down/up/tap；鼠标 dx/dy；在模拟线程上下发。
- [ ] `save_state/load_state`：完整机器状态 + frame_index；错误 id 要报错。
- [ ] `inject_overlay` + `present`：如果宿主不做叠加，则实现块哈希表 + source-over 合成（可照搬 `hrc_core::composite_frame` 语义）。
- [ ] 跑 `hrc conformance --container tcp://...` 全绿，再跑 `hrc compile` 抓取。
