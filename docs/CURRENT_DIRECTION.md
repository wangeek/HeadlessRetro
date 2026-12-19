# 当前方向（2026-12-19 用户校正后的最终理解）

> 下一步的策略设计草案（帧间 diff → 脏区/滚动/整帧分流；YOLO 与 SAM 的取舍）：
> [ADAPTIVE_PIPELINE.md](ADAPTIVE_PIPELINE.md)。

> 这份文件覆盖早先的 `ARCHITECTURE.md` / `ASSET_FORMAT.md` 里“低清块哈希 → tile 资产库 → 叠透明 PNG”的设想。
> 那只是**设计阶段、尚未验证**的方案；本次真实 SWORD 数据证明它不可用。以本文件为准。

## 两条线必须分开

### 1. 渲染路线（默认，整帧）

RustDOS 抓到的**整帧原生像素**（例如 SWORD 320×200）直接：

```
整帧低清 RGBA
  └─ ScaleFX-rs（9× → Lanczos 4×）──► 平滑高清整帧
  └─ 可选：VTracer spline（必须对 ScaleFX 之后的图，不要直接喂 1×）──► 更矢量的整帧
```

- 不做任意 tile 切块、不做 32×32 哈希查表、不做整帧 alpha。
- 已实测的选型数据保留在 `preview/upscale_lab/`、`docs/UPSCALE_LAB.md`：
  - SWORD 320×200→1280×800、RICHW 640×350→2560×1400、moss_knight 160×120→640×480 三种风格；
  - ScaleFX / xBRZ 保真最稳；ScaleFX→VTracer 更矢量；VTracer 直接 1× 坏；anime6B 改细节、仅可选；NMKD 有伪影；
  - rjalfa/depixelize 可作可选矢量工具（moss 上 SIGSEGV）。
- **RustDOS 仍是主力真实 DOS 容器与抓帧源**（`hrc rustdos` 桥：无头、确定性、原生 320×200 帧、真实输入、
  save/load、inject_overlay；conformance intro 状态 8/8 通过）。这次的问题是用它抓到的帧做了错误的 tile 资产切分，
  不是 RustDOS 路线有问题；也没有换回 DOSBox-X。RICHW 人物头像界面就是经 RustDOS 真实输入走到的（frame 2520）。
- 整帧渲染路线还没有接成正式 `hrc` 子命令/worker 接口；现在的验证脚本在 `scripts/upscale_lab/`。

### 2. 资产侧（需要时，SAM 抠图）

- 真正要提取资产时，用 **SAM 模型**在**整帧、语义对象层面**找 mask，而不是按 32×32 任意切块：
  - `SAM3-LiteText-S0`：文本 prompt（已实测：SWORD 30000ms 角色 mask）；
  - `SAM2.1 Hiera-small`：box/点（已实测 box prompt，对 SAM3 mask IoU 0.91，可作后备）；
  - 确定性帧差/中值背景、边界泛洪只能作简单情况的辅助，不覆盖全部场景。
- **开放问题（尚未解决）**：跨帧复用的是哪个“资源”以及**资源 ID / 哈希怎么定义**。
  相同角色在不同动画帧的 mask/像素不同；整帧 mask 的 bbox/内容哈希不稳定。不能拍脑袋把
  “某帧 mask 的哈希”当成稳定资产 ID；需要专门的 ID/跟踪设计（例如 mask 语义、时序跟踪、人工确认等）和验证。
- 当前没有把 SAM 资产流程接成正式命令。之前 `hrc sam-ingest` 的 tile 资产产物已经删除。

## 生成物目录约定（用户要求）

- **绝不往游戏原始素材目录 `assets/<GAME>/` 里写生成物**。SWORD 原始目录已恢复成 478 个原始游戏文件
  （Git vs c68003b 的差异为 0）；先前写入的 `assets/SWORD/{raw,hd,meta.json}`（723 文件）已全部移除。
- 之后的实验输出放独立目录（如 `work/...` 或独立 output 目录），不要混进 `assets/SWORD` / `assets/RICHW`。
- 只保留之前**方案对比的验证数据**：`preview/upscale_lab/`、`preview/sword_sam/`、`preview/sword/`、
  `work/upscale_lab_*`、`work/upscale_methods/`、`work/sword/` 采样帧/截图等；`work/sword_scalefx_test/`、
  `preview/sword_scalefx/`、`preview/sword_xbrz/` 已删。

## 为什么 tile 方案被弃用（实测观察到的事实）

- 32×32 网格是任意截取，不是游戏原生的 tile：在 SWORD 里能看到汉字被从中间切成两半、人物/袖口/边框跨块断裂；
  这些块即使有透明 alpha，也不是可复用的资产，只是把整帧剪碎。
- `hrc sam-ingest` 的 23 个 `sam3_litetext+...` HD 也是按 tile 认领生成的；无法解决跨 tile 的完整字/完整角色。
- “先 tile matte 再每个 tile 独立放大”是早期文档的设计理论，没有经过真实画面验收；RGBA/透明 PNG 的边缘
  只在少数 tile 上抽查过（xBRZ/ScaleFX 在 1x bleed 的 precut 上），没有证明整库可靠。因此整套 tile 资产产物不要保留。
- 旧 `docs/ARCHITECTURE.md` / `docs/ASSET_FORMAT.md` 继续留作历史档案，但已有顶部警告；不要按它们继续产出 tile 库。
