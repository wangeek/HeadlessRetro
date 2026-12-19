# 自适应高清管线设计草案：帧间差异 + 整帧/脏区/滚动 + YOLO/SAM

日期：2026-12-19。本文是**设计草案与小型实测**；不是已实现管线，也不沿用被否的 32×32 tile 资产库。

## 1. 目标

离线用脚本/AI 游玩（RustDOS + `save_state/load_state` 重放），采集原生整帧序列：
**用帧间判断决定高清处理策略**，产出整帧 HD 缓存和（可选的）对象级透明资产；
玩家运行时只查找/合成预编译结果，不现场跑 ScaleFX/SAM。

## 2. 帧间分类器（策略引擎）

对相邻低清帧（`dir = os`）：

| 类别 | 判据（建议，需样本校准） | 高清处理 |
|---|---|---|
| **无变化** | `rgba_i == rgba_{i-1}` | 直接复用上一张整帧 HD，0 成本 |
| **局部脏区** | 变化像素的连通域/包围盒很小，或变化落在对象掩码内 | 只更新脏 ROI：按连通域/对象 bbox（不是固定 tile）扩边；对 ROI 外扩 halo 做 ScaleFX/VTracer，只贴回中心，避免拼缝；更好的是复用已有对象资产 |
| **背景横移** | 变化范围大，但 `frame_i(x,y) == frame_{i-1}(x-dx,y-dy)` 在主体/背景大部分区域成立 | 直接平移上一张 HD（位移乘 scale）复用；只重渲染新露出的边条；检查接缝 1–2px 是否要重算；视差多层需逐层求位移 |
| **整帧重绘/大改** | 以上不成立 / 变化比例大 / 转场、淡入淡出 | **整帧 ScaleFX（→可选 VTracer）**；结果按整帧 `frame_key` 写入 HDD 缓存，重复帧命中后直接读 |
| **对象级** | 变化被识别为某个已知对象（YOLO/SAM mask/跟踪 ID） | 优先更新该对象变体；对象边界外从上一帧 HD 复用 |

- **阈值必须按实际数据校准**。不能照搬“变化比例 < X%”这类拍脑袋阈值；先测量分布再设。
- 脏区不能用固定网格切：必须是差异连通域 + 对象/边界扩张；否则又会把字切开。
- 滚动检测在原生像素上做整数位移搜索；通过匹配率（如 >90%）与主方向判定；未命中则回退整帧。
- 运行时只做 `frame_key → recipe/frame_cache` 的查表（以及可选 YOLO/跟踪）。

## 3. 对 `captures/sword_idle` 450 帧的实测统计

（用当前本地捕获；之前记录 450 帧→70 张 distinct 图）

- 相邻帧完全相同：**380 / 449** 次；有变化：**69 / 449** 次（15.4%）。
- 变化帧的变化像素比例：min **4.78%**，median **19.7%**，p90 21.6%，max **21.6%**。
- 没有 <1% 的小变化；1–10% 有 6 次，10–30% 有 63 次，>=30% 0 次。
- 例：frame 365 的变化 bbox 为 x 3..316, y 156..199（底部文字行，3059 px，4.8%）。
- 注意：相邻帧最大通道差恰为 **8**；若 diff 用 `>8` 的阈值会把 69 次变化全部漏掉（第一次测试就踩了这个坑）。
  阈值应使用 palette/index 或 `>0`，或另行校准。
- 简单 ±8px 整数平移测试（前若干变化帧的匹配率 ~0.79–0.87）没有给出“整帧横移”证据；该序列主要是对话/画面切换。
  **滚动场景尚未验证**，需要另找滚动序列（例如场景移动时的抓帧）再做检测器。

## 4. YOLO 对象识别/追踪 vs SAM：小型实测

环境：`ultralytics 8.4.248`，`yolo11n.pt` (5.4MB) / `yolo11n-seg.pt` (5.9MB) 从 HF 镜像下载，
RTX 4060 8GB，`imgsz=640, conf=0.05, device=0`。计时为预热后单次 predict（含预处理）。

| 输入 | YOLO11n 检测 | YOLO11n-seg 分割 |
|---|---|---|
| SWORD 320×200 | 10 boxes：`person 0.436`、`person 0.199`，及若干 false positive（umbrella/car/handbag…） | 3 masks：**person 0.765 (area 5615)**、person 0.274 (4182)、baseball bat 0.05；~0.118s（首次） |
| SWORD ScaleFX 1280×800 | `person 0.75`、`person 0.275` 等 9 boxes；约 **0.019s** | `person 0.869`、`person 0.734`；约 **0.017s** |
| RICHW 头像页 640×350 | 3 个 `clock` (0.27/0.10/0.067)，**没有 person** | 5 个 clock/tv，**没有人物**；0.017s |
| moss_knight play 160×120 / 640×480 | 只有 car/traffic light/clock 误报；**无正确对象** | 640 上只有 `person 0.051`；几乎没有用 |

- **SWORD 上令人意外地可用**：COCO `person` 抓到了主角和左侧人物；`yolo11n-seg` 的主 person mask 与 SAM3-LiteText 的
  主角色 mask **IoU 0.878**（第二个 0.761）。但仍有误报，mask 精度/边缘尚未细审。
- **RICHW、moss 的像素/头像风格下 COCO 预训练完全对不上**：把头像当 clock、把 moss 小精灵当 car。
  所以**开箱 YOLO 不能当通用游戏对象识别器**；需要**按游戏/画风微调**（SAM 的 mask 可以自动生成伪标签）。
- YOLO 的速度优势明确：GPU 暖机后单帧 7–46ms（主要 17–19ms），权重 5–6MB；SAM3-LiteText 的 SWORD 推理约 0.57s、
  VRAM 1.49GB（模型 2.1GB）。YOLO 的 CPU 速度/追踪稳定性还没测。
- **识别与抠图应拆开**：
  - YOLO（detect/track，也可用 ByteTrack/BoTSORT）负责 **bbox + 类别 + track ID**，适合离线标注、可选运行时检测；
  - SAM（文本/box prompt，或 SAM2.1）负责 **像素级 matte / 训练标签**，不要求它在运行时跑；
  - YOLO-seg 的 mask 可作粗 mask/预筛，但边缘要用 SAM 或经典 matte 精修（或离线人工验）。
- 训练成本：YOLO 的检测微调比 SAM 类视觉基础模型简单（需要标注框；可用 SAM 自动 mask → bbox 做伪标签，再人工抽检）。
  一个类别“角色/UI/道具”每类几十张标框就能开始试；跨画风/跨游戏要重新训练。
- 对“资源 ID/哈希”：YOLO track ID 可解决**同段镜头内的追踪**；跨场景/跨帧的语义身份仍需
  `asset_id`（类别/人工名）与 `variant_hash`（具体外观）分开管理。不要用任意 tile/像素哈希当语义 ID。

## 5. 建议的下一阶段（未实现）

1. **先做只读的帧间分析器**（对 captures 序列输出 static/local/full/scroll 分类 + 统计）——验证阈值和收益；
   需要一个含横向滚动的真实序列（SWORD 进游戏后或其它 DOS 游戏）才能测 scroll 检测。
2. **整帧 HD 缓存闭环**：`frame_key`（低清整帧哈希）→ ScaleFX/VTracer 结果；运行时查找；先测命中率与存储。
3. **局部更新原型**：差异连通域 → 扩边 ROI → 用带 halo 的 ScaleFX 重渲染局部，验证接缝（不可见即通过）。
4. **YOLO 微调试验**：从已标 SAM mask 自动生成框，训练 yolo11n-detect；分风格比较召回/误检 vs SAM；再决定是否进运行时。
5. 运行时 recipe（frame_key → 预编译物体摆放）暂不从零实现；等上述数据决定是否值得。

## 6. 结论

- **帧间差异驱动的策略分流是正确方向**；但 450 帧 `sword_idle` 的情况主要是“重复帧 + 19% 左右的大变化”，真正的小脏区没有出现。
  所以需要更多真实 gameplay 序列，不能先验假设“总是小 diff”。
- **YOLO 值得做**：速度/模型大小优势大，SWORD 上 COCO `person` 有一定泛化；但必须按游戏微调，
  UI/像素头像会失败。最合理的分工是 **YOLO 识别/追踪 + SAM/经典 matte 精抠**；不是直接用 YOLO-seg mask 当最终 alpha。
- 旧的 32×32 tile 库已弃用；本设计里的键是**整帧 frame_key** 和**对象 variant_hash/asset_id**，语义不同。

---

## 7. 补充（2026-12-19）：frame_key 只是缓存键，不是资产 ID；对象身份要单独设计

### 7.1 降低 frame_key 的地位

- 游戏不是线性视频：`frame_key` 只对**逐字节相同的整帧**有意义。跨场景/新分支/新状态全部 miss；
  它不能代表一个资产，也不能假设“同一场景不同帧的 key 有意义”。
- 因此 frame_key 只保留为**临时 memoization**（同一段连续帧/重复画面时省一次 ScaleFX），不是核心数据模型。
  不能围绕它建“按帧 ID 查全局资产”的架构。
- 资源检索的正确入口应是**对象/变体身份**（见下），整帧缓存只是一个让重复帧免重算的优化层。

### 7.2 身份分层

| 层 | 含义 | 稳定性来源 |
|---|---|---|
| `class_id` | 语义类别（人形、对话框、道具、蝗虫） | prompt / 微调检测器；同类多个实例共用 |
| `asset_id` | **可复用资产族**：外观上属于同一角色/同一 UI 元素 | 跨帧聚类 + 人工确认；不是单帧哈希 |
| `variant_id` | 一个具体外观/姿态/颜色版本（同一角色的不同动画/调色） | 规范化后的 mask+RGBA 精确哈希；同 bitmap 必然同 variant |
| `track_id` | 同段镜头内同一个运动实例 | YOLO tracker / SAM2.1 video memory / IoU+外观 |
| `observation_id` | 某一帧某位置的 mask+bbox+像素 | 观测即产生，仅用于追溯 |

> “本质上是同一个对象”在只有像素可看时无法 100% 判定（两个相同 sprite 可以是不同实体）。
> 对**资产复用**来说，把同一 bitmap/同一外观归为同 variant 就足够；是否需要“游戏实体身份”是另一个问题，
> 若游戏能提供原生资源编号（sprite/pointer index），那才是 ground truth。

### 7.3 建议的去重机制（不靠 frame_key）

1. **观测规范化**：mask → bbox 对齐、补边、统一 mask；抠出 RGBA。计算 `variant_key = BLAKE3(size + mask + RGBA)`。
2. **精确变体去重**：同 variant_key 的观测直接归并（只对完全相同的遮罩+像素，不做模糊猜测）。
3. **近似观测归并**：平移/微小抗锯齿差异用 mask IoU、颜色直方图、pHash/嵌入相似度比较；
   只在高置信度合并，并记录 evidence；不要用单链式 union-find 把 A≈B≈C 连成一片（限制传递合并，cluster 代表/投票）。
4. **镜头内跟踪**：SAM2.1 video memory 或 YOLO tracker（ByteTrack）给连续帧同一实例 `track_id`；
   跟踪只覆盖 survives 的镜头段，跨 scene cut 会断，不等于 asset_id。
5. **跨镜头/跨场景 re-ID**：用外观嵌入 / 形状颜色 / 提示词 / 关键位置作候选边；低置信度进入待审队列，不自动认定为同一资产。
   训练数据不足时宁可多个候选 asset_id。人工可做 merge/split。
6. **资产族** = 观测 + 变体 + 跟踪 + re-ID 证据的聚合：`asset_id → variants[] → observations[]`。
   用户确认后可锁定 canonical 名称；后续推理给它加变体。

### 7.4 运行时如何用（不用 frame_key 也成立）

- 运行时如果做对象检测，用**检测/跟踪出来的 bbox/mask**去匹配已有 `variant`（内容哈希/特征），命中则贴 HD 资产；
- 若暂不做运行时检测，则按已有由离线探索得到的“场景/状态布局”使用预编译配方（recipe 检索需另设计，可考虑
  game state/场景语义而不是像素 frame hash）；
- 没有命中就回退（nearest）；**frame_key 缓存**只当“同一整帧重复”的快速路径。

### 7.5 必须做的验证

- 取同一角色 10–25 个不同动画帧 + 3–5 个相似/不同角色，人工标注「同一 asset / 不同 asset」；
- 比较 method：variant_key exact、mask IoU+pHash、颜色直方图、SAM/DINO 嵌入、SAM2.1 video track；
- 指标：同一 asset 被拆成多少 variant/asset（fragmentation）、错误合并率（false merge，必须极低）、人工确认工时。
- 若最终游戏原生 sprite index 可读（rust-dos 内存/资源），优先用它做 asset_id；没有时才走上述概率式 re-ID。
