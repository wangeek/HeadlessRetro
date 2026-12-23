# OpenDLSS-NR 社区案例与实测效果调研（2026-12-23）

只看文档/截图/公开数据，**没有下载权重、没有构建、没有在本机部署**。
原始调研笔记：`OPEN_DLSS_NR_REVIEW.md`。

## 1. 最有参考价值的：Uzbekunknown/dlss-nr-on-intel 真实游戏案例

<https://github.com/Uzbekunknown/dlss-nr-on-intel>（master，README 与
`docs/DEVS.md#what-it-looks-like-measured`）。把 DLSS-NR 当作 Intel Xe2
(Arc 140V) 的旁路神经网络运行，给 Tekken 7、DoA5 Last Round、Mortal
Kombat 1 等游戏把 DLSS-NR 和原游戏画面并排输出。**不是 OpenDLSS-NR 的
Vulkan Ada 后端**，但跑的是同源 DLSS5 NR 网络/同一套数学，也验证了 NVIDIA
RTX 5060 Ti 在同样帧上产生相同方向的变化（18 帧覆盖 3 个游戏，与他们的
变化相关系数 0.989–0.997，两图 43–50 dB 差异）。细节见上述 `docs/DEVS.md`。

社区实测不是“纯加细节”：

| 游戏 / 区域 | 相对纹理（高频能量、对亮度归一） | 亮度变化 | 颜色变化（文档表格数值） |
|---|---:|---:|---:|
| Tekken 7 脸 | **+28%** | 78 → 59 | 22.0 |
| Tekken 7 夹克织纹 | **+61%** | 90 → 70 | 20.9 |
| Tekken 7 刺绣 | +43% | 135 → 115 | 21.0 |
| Tekken 7 背景 | −9% | 35 → 34 | 4.5 |
| DoA5 close-up 脸 | +10% | 107 → 93 | 17.9 |
| DoA5 close-up 背景 | −24% | — | 4.7 |
| DoA5 by-fire 脸 | +16% | 96 → 84 | 15.3 |
| MK1 Omni-Man 脸 | **−10%** | 131 → 131 | 14.8 |
| MK1 Homelander 脸 | **−19%** | 131 → 130 | 13.8 |
| MK1 整个战斗帧 | −2% | 56 → 57 | 6.8 |

原文结论：**“three games do not get the same treatment”**。
Tekken 7 和 DoA5 的人物更暗、纹理增加（Tekken 的布纹增加很多）；背景
几乎不变。MK1 原本已有细致的面部，纹理反而下降，变化主要是颜色（去掉
暖色调与皮肤辉光）。**“Whether any of it is better is taste, not
measurement — it is photographic where the games are stylized.”**

有 OCR/目视可达的效果图（外部链接，未复制进仓库）：
- Tekken 7 Dragunov 脸+外套：
  <https://raw.githubusercontent.com/Uzbekunknown/dlss-nr-on-intel/media/comparisons/tekken7-dragunov.jpg>
  左侧 Game 平滑，右侧 NR 能看到毛孔、更明显的胡茬、布料织纹和刺绣。
- DoA5 close-up：更暗、更灰、脸部斑驳纹理更多；背景纹理减少。
- MK1 faces：原本已经细的脸在 NR 后变化偏柔和/少细节，暖色调丢失。
- DEVS.md 还有 `doa5-fire.jpg`、`mk1-fight.jpg` 对比图链接。
- 这是 3D 游戏 1920×1080 / 1600×900 的帧，不是像素画。

性能：作者 Intel Arc 140V（Lunar Lake，iGPU）在 Tekken 7、渲染分辨率
0.35、800×450 时 30 fps、0.6 时 27 fps；全分辨率仍很慢。NVIDIA 4060
不能直接从这些数据推断（作者也测了 5060 Ti 对同一帧的效果，但没给全速）。

## 2. AirDryingFish/opendlss-nr-client 14 张真实权重对比图

<https://github.com/AirDryingFish/opendlss-nr-client>（Linux/X11 客户端），
README 的 “效果” 段给出 14 个案例、每组左 NR OFF / 右 NR ON，
`temporal=1`、同一模型/材质/相机/光照/动画时间、**960×720 每格**，
且 `docs/verification/nr-comparisons-2026-11-11.json` 记录了
“每对线性 HDR 输入逐字节一致、相机矩阵一致”，在 RTX 4080 SUPER +
驱动 595.99.02 上，使用从自有 RTX Remix 1.6.1 DLL 提取的权重。
权重不随仓库分发。

14 个案例的 8-bit 输出平均绝对差（MAD）：**1.19–9.35 / 255，均值 5.37，
中位 5.59**。分组：写实场景 5.57–8.61；公开测试模型（Lantern/Fox/
AlphaBlendModeTest/TransmissionTest）1.19–5.61；人物正/侧/背
3.36–4.75；四 HDR 环境 6.84–9.35。记录的 network GPU 时间 2.62–4.76 ms
（文件注明 last sample，不是严格 benchmark）。

目视（看 README 的 `docs/images/comparisons/*.png`）：
- 大部分是**更干净/更平滑**、颗粒减少，脸部/衣服更柔；Gothic Cloister 与
  HDR 场景略偏暖或亮度变化；和“加纹理”并不总同向。
- 作者自己写 “Pixel differences verify effect, without claiming numerical
  parity or universal quality improvement.”
- 这些也都是 **3D 渲染**（写实 glTF 场景、扫描/公开测试模型或人物），
  没有一例是 320×200 DOS 点阵或像素画。
- 重点看：`docs/images/comparisons/realistic-scenes.png`、
  `case-gallery.png`、`character-views.png`、`environment-presets.png`。

## 3. 其他社区的进展（可信度不同）

- **bhouston/three-dlss-nr**（77★）：Three.js WebGPU 端口，可实现 live demo；
  但仓库明确说 demo 用的是 **synthetic weights**，输出无意义（红块）。
  证明“能跑、逐字节同构”，**不是画质证据**。
- **SamG-Coder/OpenDLSS-NR-WebCuda**（11★）：CUDA 重写/WebGPU，报告用
  本地提供的 `nvngx_dlssnr.dll` 310.8.0.0 在 RTX 5080 Edge 通过了真实权重
  推理（720p/1080p，529 dispatches）；支持图片或 GLB 的 still-frame 工作区。
  没有原始捕获 parity 对比、没有质量指标/样例图。能证明“真实权重能跑”，
  不证明“能补像素画面”。
- **zhaoxiaofeng44/open-dlss5-nr-webgpu**：把 HF 上
  `alpindale/open-dlss5-nr` 的 safetensors 转成 OpenDLSS-NR directory，
  报告已能出图（2048×1152，macOS WebGPU 4.9 秒）；但**残余横向条纹、
  偏暗**（FP8 行序未完全确定），且不是 official parity。
- **serbru20066666/bruno-OpenDLSS5**：目标 AMD RDNA2 + RPCS3/PCSX2
  （口称 PS2/PS3 游戏）。目前 AMD backend 第一步只用 **synthetic weights**
  smoke，未数值验证、无 temporal feedback，不是成功案例。
- **sorche942/VkHook**：Linux Vulkan 注入层；README 说需从自己的
  NVIDIA DLL 提取权重；无效果图/评测。
- **romangalaxys10-spec/OpenDLSS-NR-MetalFX**：跨平台/视频/游戏的大杂烩，
  默认 demo 权重是 **untrained demo weights**，个人 0★，未见可靠对比。
- **RianGoossens/reshade-dlss5-linux**：Linux ReShade add-on，强调
  **Pass Count 1–4 次模型叠加**、滑块控制；是更多实验性接入方式，
  没有公开可核对的统一质量评测（应警惕连续多遍可能漂移）。
- **zortos293/Lichii**：Switch 模拟器 PR 提到 Linux 原生 DLSS-NR；
  只是 PR/集成动向，不是画质样本。

## 4. 这些社区结果对我们问题的回答

1. **它能“加细节”，但强度依画面而变**：在 3D 游戏本就打算呈现皮肤/织纹
   的脸/布料上，高频纹理能提高 10–61%；原本已经很细的脸（MK1）反而
   下降 10–19%，且颜色/色调被改。**没有“稳定把不存在的东西补成正确
   细节”的证据**。
2. **所有公开真实权重案例都是 3D 渲染游戏/glTF/扫描场景**：分辨率
   720p–1080p，已有大量像素/几何语义信息。找不到 320×200 DOS 像素画、
   个位数像素人脸被 NR 重建成完整五官的案例。
3. **它主要改观感（photographic 化）而不是语义补全**：色调/亮度/对比
   会明显变化，颜色变化表值 4.5–22（文档口径）、亮度变暗/变饱和等。
   对像素画、文本/UI 选区可能是灾难；必须局部 mask + 验收，不能全帧
   直接跑。
4. **基础设施上可行**：社区已证明在 Ada/RDNA/Intel 多后端真实权重可
   运行（AirDryingFish RTX 4080S 960×720 GPU 2.6–4.8ms；Intel iGPU
   很慢但能跑 30fps at 800×450）。但这不等于对像素画效果好。
5. 我的候选路线仍成立（`ScaleFX2→SwinIR4` 8× → NR 同分辨率 post-pass），
   但社区证据把它定位为 **“可试验的观感增强层”**、不是确定能产生“重制级
   语义细节”的魔法；若使用，应为局部/受控 pass，并严格保留 UI/文字/构图。
   不需要也不建议现在本机部署。

## 5. 本轮未做 / 未下载

没有下载或提取 NVIDIA 权重、没有 clone/build 这些项目、没有在本机运行
任何 OpenDLSS-NR。只读取了公开 README/docs/JSON，并在临时目录看了
公开对比截图。社区图片版权归各游戏/模型作者，未复制进本仓库。
