# 非语义粗拆分 → 两分支 AI → mask 合成（第一次试）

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
