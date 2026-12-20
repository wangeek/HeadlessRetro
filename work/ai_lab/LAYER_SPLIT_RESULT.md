# 非语义粗拆分 → 两分支 AI → mask 合成（第一次试）

> **更正（2026-12-20 晚）**：本文件的“raw block”实际是从 `frame_185699993`
> 的 **9× ScaleFX 合成帧**缩回 176×144 的，不是 `native_index` 的原始低清像素；
> 且 state 185699993 的可见 block 是 `mb_139672c4e4b8`，不是文中写的
> `mb_d61f4daa2f53`。因此这里的“raw 分支”实际上喂的是 ScaleFX 平滑后缩回的图。
> 真实 native 输入的 corrected 版本见 `TRUE_LAYER_SPLIT.md` 和
> `inputs/layer_split_true/`；本文件保留作错误记录。

## 做法

不使用 SAM / VLM / 语义分类器。对 `mb_d61f4daa2f53` 的 176×144 raw block：

- 取 raw block 的完整 176×144 图（从 `frame_185699993` 的 block 裁剪，填上原 block mask
  的 12 个透明孔，这是组件像素而不是语义分割）。
- 用已有橙土色阈值生成 **ground mask**（`r>105, r>1.22g, g>1.05b, b<145, r-b>55`
  以及 3×3 close）。ground 比例 68.4%。
- 在 mask 边界外留 8 px 上下文环，其他区域填中灰 (128)。
  - `ground_layer_input_1024x840.png`：只有 ground 区域（+8px 环）保留 raw bilinear，
    其余灰。
  - `structure_layer_input_1024x840.png`：只有非 ground 区域（+8px 环）保留
    ScaleFX 的 block HD，其余灰。
- 分支参数（均 SDXL base + SDXL tile ControlNet，24 steps，dpmpp_2m/karras，
  seed 12345）：
  - ground branch：d=0.50, CN=0.50, cfg=8.5，dry-soil prompt
  - structure branch：d=0.30, CN=0.80, cfg=7.5，stone/roof/swordsman prompt
- 合成用原始 ground mask（binary 与 1px feather 两版）。

## 结果

`results/layer_split/layer_split_comparison.png`：raw、ScaleFX、ground 分支、
structure 分支、binary composite、feather composite。

- **隔离成立**：地面 prompt 没有把牌坊/人物变成泥地，structure 分支没有把地面拉回
  ScaleFX 蠕虫；ground 分支只在 ground mask 被采用。
- **ground 分支**：粗颗粒土地，色彩接近原始橙棕；没有粗虫/熔岩，但仍是较规律的
  细密纹理；结构区域在 ground 分支里保留灰色，这是预期的分层输入状态。
- **structure 分支**：以 ScaleFX 为底，低重绘保持牌坊/瓦片/人物形状；白/灰结构仍
  是较平涂。
- **composite**：整图在视觉上消除了 ScaleFX 的橙色蠕虫；边缘有少量颜色轮廓/模糊，
  仍不是手绘质感终稿。

## 粗特征路由：目前不成立

按 16×16 单元统计梯度均值，ground 单元均值 11.64，structure 单元 11.75——
对这个小 block 基本相等；简单的 "gradient mean 高=地面" 不能做可靠路由。
颜色阈值在这里能拆出 ground（因为辣色/橙土很鲜明），但这不是通用规则。
下一步要测更合适的纹理统计（局部熵 / 拉普拉斯方差 / 边缘方向一致性），或者接受
先用手工/颜色 mask，而不是声称纯数学 router 已可用。

## 文件

- `prep_layer_split.py`：mask + layer 输入 + mask 预览
- `run_layer_split.py`：两分支提交 + 合成
- `inputs/layer_split/`：raw、SFX、两个 masked input、ground mask
- `results/layer_split/`：分支输出、composite、comparison、result.json

## Full-context A/B（后续检查）

为判断灰底 mask 边界是不是主要瓶颈，另跑了两张**不挖灰洞**的分支输入，prompt 与
参数和 masked-input 版相同：

- ground branch 输入为完整 `raw_bilinear_1024x840.png`（ground prompt）；
- structure branch 输入为完整 `sfx_lanczos_1024x840.png`（structure prompt）；
- 仅在最终合成时用 ground mask，各分支未隔离输入区域。

两者均成功（约 28.3 秒）。`fullcontext_vs_masked_comparison.png` 展示了对比：

- 两种合成分的平均绝对差只有 3.55/255，肉眼是同一档结果；
- 全上下文版没有明显改善牌坊/人物细节，也没有消除边界轮廓；
- ground 颜色保持（masked composite 均值 ~[200,135,72]，full-context ~[203,134,72]，
  原 ScaleFX ~[203,137,70]）。

所以灰底/上下文环并不是主瓶颈；两个分支无论是否先做物理隔离都受当前 SDXL+
Tile+prompt 的纹理倾向限制。**下一步 AI 纹理精修建议暂停**，不把这条实验路径放进
默认 HD registry。若继续 AI，应转去更直接资产管理的语义标签/分组；纹理精修
留到有更合适的风格底座或 LoRA 后再做。
