# OpenDLSS-NR review (Venomalia not this; maanHimself/OpenDLSS-NR)

Source: <https://github.com/maanHimself/OpenDLSS-NR> (main), docs README /
docs/network.md / docs/frame.md / docs/weights.md / ports/browser-webgpu/README.md,
raw sources read 2026-12-23.

## What it is

- A Vulkan reimplementation of **NVIDIA DLSS 5 Neural Rendering (NR)** network
  build 310.8.0, bit-exact against captures. **It is not DLSS-SR and is not an
  upscaler.**
- 71-block Swin / ViT U-Net over six pooling levels, global ViT at the bottom,
  E4M3 FP8 activations + FP16 accumulation, 141 MiB weights (153 tensor
  records in 11 stage files, manifest.json). `upscale` does not exist in the
  network: input and output are the same resolution.
- Takes per frame: a low dynamic range display proxy (HDR render → soft
  shoulder → sRGB encode), three Gaussian noise lanes, reprojected previous
  frame output, and five conditioning scalars (style id, local tone,
  structure/skin/auto-mask triple). Output: RGB residual + temporal blend
  logit. Display = clamp(proxy + rgb/4, 0, 1) blended with reprojected history
  by sigmoid(logit)*blendScale.
- Single-frame use is supported in the reference tool: `dlss5vk parity` runs
  one frame with no history (history lanes copy current proxy; blend weight 0).
  History/motion vectors are only the temporal demo path; `dlss5vk`
  commands are parity/verify/bench/profile/shaderinfo.
- Docs say it re-renders the frame generating detail from injected noise and
  adjusting tone, structure and skin under a style setting. It is designed for
  modern real-time 3D game rendering (Filament demo, Bistro/Lone Monk, Fox),
  not pixel-art/2D game fonts/UI.

## Performance / platform

- README benchmark (RTX 4070 SUPER, 241 dispatches, minimum of 40 frames):
  768×768 2.8 ms, 1920×1080 7.8 ms, 2560×1440 12.6 ms, 3840×2160 29.3 ms.
- Needs Windows + NVIDIA Ada or newer + Vulkan extensions
  (VK_KHR_cooperative_matrix, VK_NV_cooperative_matrix2,
  VK_EXT_shader_float8, VK_NV_cuda_kernel_launch). RTX 4060 is Ada but needs
  actual driver/toolchain test; the repo is Windows-only verified.
- WebGPU port exists (pure browser, no tensor cores): ~465 ms at 1904×929
  (RTX 4070S), 72 ms at 512×512. Slower and not for production but useful for
  read/test.
- There is no generic PNG→PNG CLI in upstream: you must feed features through
  a preprocess/composite harness (parity fixtures / demo / community imgtest).
  Upstream models are supplied outside the repo; README explicitly says
  nothing in the repo produces such a directory.

## Weights / license

- Repo code is MIT. Weights are not in repo. README says user supplies them
  and no rights under NVIDIA IP are granted; user responsible for model-data
  licenses.
- Community HF model `alpindale/open-dlss5-nr` exists (as of 2026-12-23):
  `dlss5nr.safetensors` 147,943,434 B, HF card tags `license:openmdw-1.1`,
  created 2026-09-03. This is a community upload, not official NVIDIA.
- Community conversion repo `zhaoxiaofeng44/open-dlss5-nr-webgpu` converts that
  to OpenDLSS-NR's model dir; reports it runs (2048×1152 single frame 4.9 s
  on macOS WebGPU), but still has horizontal-stripe / overall-dark issues
  from unresolved FP8 row order; exact parity not established. A second
  WebCUDA repo awaited NVIDIA DLL weights. So weights are obtainable in
  community form but not turn-key and quality unverified in our hands.

## Relevance to our end-to-end path

Earlier answer proposed "deterministic 8× base + diffusion/ControlNet masked
re-render". OpenDLSS-NR is a second, much more targeted class:

1. **Same-resolution generative detail layer after our 8× base**:
   native → ScaleFX2× → SwinIR4× → 2560×1600 base → OpenDLSS-NR (same-res,
   no-history, seed fixed, proxy from base, style/conditioning) → 2560×1600
   final. It uses global attention (ViT over all tokens at level5) and noise,
   unlike HDcube/SwinIR texture-local models; may add detail consistently at
   frame level, and its native Vulkan path is very fast (RTX4070S
   ~8-13 ms at1080p-1440p).
2. It could also be a strong **teacher / data generator** if it produces
   plausible detail on our images.
3. It is **not** an upscaler: it does not solve 320×200 → 2560×1600 by itself.
   The 2×/4× base still needs ScaleFX/SwinIR (or another SR start). To get a
   face with more detail than 48×48, you still need local high-resolution
   generation or a bigger canvas; NR at 2560×1600 can only fill the 48×48
   face box.
4. Unknown whether a DLSS5 NR model trained on modern 3D games (skin, hair,
   stone, metal) handles DOS 320×200 pixel-art: it could add realistic skin/
   texture noise, alter tone/UI, alter palette; it might be more coherent than
   tile diffusion but could be stylistically wrong. Must test before any
   conclusion. Historical modelling, prior prompt/ControlNet plan, still valid
   but now incomplete — OpenDLSS-NR is a candidate that deserves a head-to-head
   on our 8× base.

## First test that would decide it

- Build Vulkan native on Windows Ada (or use WebGPU port for a first image),
  supply community weights after license check.
- Static single-frame, no history: 2560×1600 base for 4 native probes + blocks,
  fixed seeds, default/conditional style; mask or compare UI/text.
- Compare visually and with gradient/drift/low-frequency metrics against
  8× base, SwinIR, HDcube4Compact; inspect face, hand, grass, roof, title, HUD.
- If good: post-pass after deterministic 8×, with deterministic seed cache per
  asset; consider temporal history only if frames are continuous and motion can
  be supplied. If not: fall back to local diffusion/ControlNet plan.

Status: document review only; OpenDLSS-NR not built/run here. No weights
downloaded. Do not treat its capability on pixel-art as proven.
