# SAM 3.1 与可选变体（2026-12-18 调研）

决策：**GPU 服务器（RTX 4060 8GB / driver 570.181 / Ubuntu 20.04）上先试 `SAM3-LiteText-S0`（无需 gated 授权）；
官方 SAM 3.1 目前拿不到权重（需要 HF 授权 + token，服务器上未找到 token）。**
数值来自公开资料（标注 V=有官方来源），除特别说明外我们**尚未**在本机验证效果。

## 为什么官方 SAM 3.1 现在装不了

- 官方 `facebook/sam3.1`（HF）与 `facebook/sam3` 都是 **gated: manual**。从服务器访问 `hf-mirror.com/facebook/sam3.1/resolve/main/config.json`
  返回 **HTTP 403 “not in the authorized list”**；账号既没授权，也没有找到 HF token（`~/.cache/huggingface/token` 不存在、
  `huggingface-cli whoami` Not logged in，环境变量/配置文件里也没有；`api_keys.json` 里是 minimax/glm 的 key）。
  需去 <https://huggingface.co/facebook/sam3.1> 申请，再用 token 下载。许可：Meta SAM License（非 MIT）。
- 官方包安装：`git clone https://github.com/facebookresearch/sam3 && pip install -e sam3`（PyPI 的 `sam3` 是 Roboflow 的，不是 Meta）。
  README：Python≥3.12、torch≥2.7、**CUDA≥12.6**。
- 版本区别（V）：SAM 3 是 848M 的图像+文本+视频模型（`sam3.pt`，一个尺寸，没有 tiny/small/base 变体）；
  **SAM 3.1（2026-03-27）主要是 Object Multiplex 视频加速**（`sam3.1_multiplex.pt`，3.50GB，官方称 128 对象/H100 约 7× 快）。
  官方 3.1 builder 是 video predictor；单图仍可用 SAM 3 的 `build_sam3_image_model` + `Sam3Processor`（text prompt / box prompt）。
  没有官方 VRAM 数字；社区 issue #235 报告官方 SAM 3 单图约 6GB（8GB 比较紧），批处理更大（UNVERIFIED）。

## 首选替代：SAM3-LiteText-S0（ungated，已开始安装）

- HF **`vil-uob/sam3-litetext-s0`**：`Sam3LiteTextModel`，Transformers（`sam3_lite_text`，transformers ≥5.6 有）；
  卡上 license **apache-2.0**、ungated。**2.117GB** 权重（`model.safetensors`），保留 SAM3 ViT-H 图像编码器，
  把 353.7M 的 text encoder 换成 42.5M 的 MobileCLIP（总参数约 537M）。
  论文报告 SA-Co/Gold 平均 F1 53.61 vs 官方 SAM3 54.10（V，作者数据）。
- 用法（官方模型卡）：`AutoModel.from_pretrained("vil-uob/sam3-litetext-s0", device_map="auto")`；
  `AutoProcessor.from_pretrained(...)`；`inputs = processor(images=image, text="ear", return_tensors="pt")`；
  `outputs = model(**inputs)`；`processor.post_process_instance_segmentation(outputs, threshold=0.5, mask_threshold=0.5, target_sizes=...)`。
  与原 SAM3 同一 prompting 接口。注意：它是 SAM3 的派生（虽自称 Apache-2.0，原 SAM3 许可义务可能仍适用，需自行评估）。
- 我们的用途：**只作 matte**，之后仍走 native 的 1x 去污 + 平滑 alpha 放大。
  当前 worker 的 `sam` 后端按「小 tile + prompt」调官方 Sam3Processor；接 LiteText 需要新加一个 `sam3_litetext` 适配/配置，
  而且最好把输入改成**整帧/带上下文区域**（16×16 的块上做文本分割没意义）。

## 其他可选（按优先级）

| 方案 | 量级/权重 | 是否文本 prompt | 许可/授权 | 备注 |
|---|---|---|---|---|
| SAM 2.1 (Hiera tiny/small/base+/large) | 38.9M/46M/80.8M/224.4M；156/184/324/898MB | ❌ 点/框/掩码 | Apache-2.0，ungated | `SAM2ImagePredictor.from_pretrained`；torch≥2.5.1；A100 图/秒 91.2/84.8/64.1/39.5；8GB 几乎肯定可跑（UNVERIFIED），无文本 |
| HQ-SAM 2 beta | 224.7M，899MB（SAM2.1-Large + HQ head） | ❌ 点/框 | Apache-2.0 | 边缘质量更好（COCO AP 50.9 vs 50.0）；beta |
| SAM 1 ViT-B/L/H | 93.7/312.3/641.1M | ❌ | Apache-2.0 ungated | 老 baseline，`segment-anything` |
| EfficientSAM-Ti/S | 9.8M/25M | ❌ | Apache-2.0 ungated | 快（A100 54 img/s），精度略低；有 ONNX |
| MobileSAM | 9.66M | ❌ | Apache-2.0 | ~12ms/图 GPU；CPU ~3s；ONNX |
| SlimSAM uniform-50 / 77 | 27.96M / 9.72M | ❌ | Apache-2.0 | transformers 可载，精度下调 |
| EdgeSAM | 9.6M | ❌ | 自定义 NTU S-Lab 1.0 | 2080Ti 164 FPS；CPU 可用 |
| FastSAM | 68M | ⚠️ 只是 CLIP rerank | repo AGPL-3.0 / 模型卡 Apache-2.0（矛盾） | 不建议作为默认 |
| EfficientSAM3 | 0.68–22.4M 图像编码器 | ? | (实验) | 只发布了 Stage-1 蒸馏权重，2–3 未发布 |

- **文本提示**是核心需求时，可用的选择其实只有 SAM 3 系列（官方/3.1/LiteText）与 3.1 的 Unsloth 转换
  `unsloth/sam3.1`（BF16 1.68GB / INT8 0.99GB / FP8 1.05GB，宣称平均 mask IoU≈0.997 vs BF16——UNVERIFIED，且模型许可复杂）。
- 点数/框提示够用时，**SAM 2.1-Large 或 HQ-SAM2** 是 8GB 更稳的通用 fallback；**EfficientSAM-Ti / MobileSAM** 可做 CPU/快速 fallback。
- 这些模型**都没有**针对像素画/图标的公开 benchmark（UNVERIFIED 质量）；小精灵和贴边 UI 需要自己测试。

## 本机/服务器的实际状态

- GPU 服务器：Ubuntu 20.04.6，12 核，15GB 内存，`/home/gyl/miniconda3`；原 Python 3.8/conda base 3.7。
  新建 `~/hrc_tools/samenv`（Python 3.12.16）。**踩坑**：pip 默认的 torch 2.16.0+cu132 在这台 driver 570.181 上
  `torch.cuda.is_available()==False`（driver 只支持到 CUDA 12.8）；改装 **torch 2.11.0+cu128 / torchvision 0.26.0+cu128** 后可用。
  transformers 5.27.1、Pillow 13.0.0、numpy 2.5.5。**加载时必须 `use_kernels=False`**，否则 transformers 要下载 `kernels-community/activation` 并索要 `trust_remote_code`。
- SAM3-LiteText-S0 权重已下载到 `~/hrc_tools/models/sam3-litetext-s0`（2.117GB，`hf-mirror.com`，约 24 分钟）。
- **推理已实测**（2026-12-19）：`preview/play/hd.png`（640×480，moss_knight）→ `text="character"`、threshold 0.5 → n_masks=1，score 0.785，
  bbox [68,343,103,416] = 骑士，area 1842。bf16、峰值 VRAM **1.49GB**；冷加载约 1.1s；之后每条 prompt 约 0.4s。
  `knight`/`the knight`/`knight helmet`/`gold coin` logits 高但 presence 为负 → threshold 0.5 不出 mask；`tree`、`moon` 需要 0.2 左右。
  `work/richw/sam3lt_character_vis.png` 是实际蒙版可视化。
- **已接进 worker**：`worker/hrc_worker/sam_litetext.py` + `POST /sam3/matte`（整帧 PNG + prompt → masks base64 PNG / score / bbox / timings / VRAM）。
  部署：`~/hrc_tools/hrc_worker_deploy` 复制自本仓库 `worker/`，服务器上 **0.0.0.0:8787** 直接监听（用户允许直连，无需隧道），
  以 `HRC_SAM3_LITETEXT_DIR=~/hrc_tools/models/sam3-litetext-s0 ~/hrc_tools/samenv/bin/python -m hrc_worker serve --host 0.0.0.0 --port 8787` 启动。
  本地 `scripts/test_sam_worker.py http://172.17.10.17:8787` 直连验证成功：
  wall 3.8s（含冷加载；load 945ms，inference 841ms），返回 1 个 mask/score 0.785/bbox 骑士；`/health` 的 `backends.sam3_litetext.available=true`。
  也验证了 `/compile`（native）经同一远端端口：原始 moss_knight 块 → 200，64×64 透明 PNG。
  **未接**：从整帧 SAM 蒙版 → 切块 → `hd/<hash>.png` → `set_hd` 的 compile 流程（下一步）；官方 SAM 3.1 仍未装（gated，缺 token）。
- 网络：PyPI TUNA 快（~1.4MB/s+，torch 依赖从 TUNA 下）；download.pytorch.org 单连接 ~0.19MB/s，aliyun PyTorch 镜像并行可分片下载
  （torch 820MB 用 16 线程约 8 分钟）；GitHub release 下载慢（用 gh-proxy + 8 路 range，~44MB 用 6–8 分钟；source tar 还没成功）。
- 服务器上的状态目录：`~/hrc_tools/samenv`（env）、`~/hrc_tools/models/sam3-litetext-s0`（weights）、`~/hrc_tools/hrc_worker_deploy`（worker 代码）、
  `~/hrc_tools/hrc_worker_deploy/worker.pid` + `worker.log`（运行中的 worker 进程）。
