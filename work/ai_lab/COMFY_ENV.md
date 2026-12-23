# ComfyUI GPU environment (prepared 2026-12-20)

## Service

- URL: `http://172.17.10.17:8188` (reachable from the Windows workstation).
- GPU server user `gyl`; service is a **user-level systemd service**:
  `/home/gyl/.config/systemd/user/comfyui.service`
- Verified from SSH:
  - `ActiveState=active`, `SubState=running`
  - `ExecMainPID=2008058`, ActiveEnterTimestamp `Sun 2026-12-20 12:50:34 CST`
  - `Linger=yes` (so the user service can run without an interactive login)
  - `/queue` was empty after verification; port 8188 answers on 0.0.0.0.
- `start_comfy.sh` runs:
  `samenv/bin/python main.py --listen 0.0.0.0 --port 8188 --lowvram --disable-cuda-malloc --use-pytorch-cross-attention --cache-none`
- GPU: NVIDIA GeForce RTX 4060, 8,188 MiB total; idle after smoke test used ~2.1 GB,
  ~5.7 GB free. System RAM 16 GB; host disk ~557 GB free.
- ComfyUI **0.49.0**, Python 3.12, PyTorch **2.11.0+cu128**. The server logs a
  CUDA 12.8 vs 13.0 performance warning; the prior agent/user judged it non-blocking.

## Installed models (`/home/gyl/hrc_tools/ComfyUI/models`)

| Type | Files |
|---|---|
| Checkpoints | `sd_xl_base_1.0.safetensors` (6.94 GB), `sd-v1-5.safetensors` (2.13 GB) |
| ControlNet | `controlnet-tile-sdxl.safetensors` (2.50 GB), `controlnet-lineart-sdxl.safetensors` (2.50 GB) |
| LoRA | `Eboy_Pixelart_Style_XL.safetensors`, `Pixel_Art_SDXL.safetensors`, `pixel-art-xl-v1.1.safetensors` |
| Upscalers | `RealESRGAN_x4plus.pth`, `RealESRGAN_x4plus_anime_6B.pth` |
| VAE | `vae-ft-mse-840000-ema-pruned.ckpt` (SD1.5 VAE; SDXL checkpoint carries its own VAE) |
| Outside ComfyUI models dir | `upscale_cmp/models/4x_NMKD-Superscale-SP_178000_G.pth` (not registered in ComfyUI) |

No Flux checkpoint is installed. The three available LoRAs are pixel-art style;
there is **no painterly/wuxia hand-painted style LoRA** in the installed set.
For the proposed "fixed style LoRA" experiment we should either use prompt-only
SDXL, try these as a deliberate contrast, or choose/download a style LoRA first.

## Nodes

- `custom_nodes/` has only ComfyUI's `websocket_image_save.py`; no third-party
  preprocessor pack. This is fine for a reproducible core-node workflow.
- Confirmed core nodes via `/object_info`:
  `CheckpointLoaderSimple`, `ControlNetLoader`, `ControlNetApplyAdvanced`,
  `LoraLoader`, `CLIPTextEncode`, `VAEEncode`, `VAEDecode`, `KSampler`,
  `LoadImage`, `ImageScale`, `ImageScaleBy`, `SaveImage`, `Canny`,
  `ImageInvert`, `ImageBlur`, `UpscaleModelLoader`, `ImageUpscaleWithModel`.
- No dedicated ControlNet preprocessor node for lineart. Core `Canny` +
  `ImageInvert` can produce a line hint; alternatively preprocess a lineart image
  offline with OpenCV/Pillow before upload. `cv2`, `numpy`, `Pillow`, `scipy`,
  `skimage`, `transformers` are installed in `samenv`.

## Smoke test (this prep)

`comfy_env_smoke.py` in this folder submits a 512×512 SDXL + Tile-ControlNet job
using only core nodes (8 steps, denoise 0.35, CN strength 0.5) to
`http://172.17.10.17:8188`:

- prompt id `92f01859-2779-4396-9199-8ea9e38d9181`
- result: `status=success`, **14.2 s** end-to-end
- output: `output/envcheck_tile_sdxl_00001_.png` (512×512)
- local copy: `comfy_preview/envcheck_tile_sdxl_00001_.png`

The service remained `active` after the job and its queue was empty.

## Existing experiment assets on the server

Prior agent experiments are already present in
`/home/gyl/hrc_tools/ComfyUI/input` and `output` (and copied to
`./comfy_preview/` for local viewing):

- inputs: `wuxia_target.png` (960×980), `wuxia_ground_clean.png`, `wuxia_zoned.png`,
  `raw.png` (320×200) and `example.png`
- outputs: `wuxia_d45_00001_.png`, `wuxia_d55_c50_*`, `wuxia_d60_c35_*`,
  `wuxia_d65_c50_*`, `wuxia_final_hd_00001_.png`, `wuxia_final_grain.png`
- scripts in `/home/gyl/hrc_tools/ComfyUI/`: `prep_ground*.py`,
  `preprocess_hints.py`, `smoke_test*.py`, `final_render.py`, `add_ground_grain.py`

These are prior/experimental artifacts, not part of the current tracked repo.

## Notes / gaps before the two tests

1. The described "ground raw (no ScaleFX) → Tile CN" test needs the original
   low-res ground input; the existing `wuxia_ground_clean.png` is the blurred
   ground after ScaleFX, not the raw 176×144 memory block. We have the raw SWORD
   block assets locally if we want to prepare a new crop/input.
2. No Flux and no hand-painted style LoRA are installed (see above).
3. `/home/gyl/hrc_tools/ComfyUI/comfyui.log` contains a startup error saying
   `comfyui-workflow-templates is not installed`; it is a UI templates package
   issue only, API inference works. No action taken.
4. 8 GB VRAM with `--lowvram` means run jobs sequentially; do not parallelize
   large SDXL jobs.

## Update 2026-12-22: SwinIR-S x4 installed

`ComfyUI-SwinIR` custom node (alexcong) was installed under
`custom_nodes/ComfyUI-SwinIR` and official
`002_lightweightSR_DIV2K_s64w8_SwinIR-S_x4.pth` was placed in
`models/upscale_models/`; `systemctl --user restart comfyui.service` loaded
`SwinIRLoader` / `SwinIRRun` (object_info node count 1160 → 1162).
Weight: 17.2 MB / 4,173,660 params. Probe results and comparison sheets:
`work/ai_lab/SWINIR_S_RESULT.md`, `results/swinir_probe/`.

## Update 2026-12-23: HDcube weights installed for direct-use probe

Uploaded Venomalia/HDcube weights (main @ `3c54c27`) to
`models/upscale_models/HDcube_*.pth`:
`HDcube_4xHDCube4Compact.pth`, `HDcube_4xHDcubeDigitalCompact.pth`,
`HDcube_4xHDcubeDigital-A.pth`, `HDcube_4xHDcubeDigital-B.pth`,
`HDcube_4xHDcube3_500k.pth`, `HDcube_2xHDCubeCompact_500k.pth`; all load
through standard `UpscaleModelLoader` → `ImageUpscaleWithModel` (spandrel).
For PyTorch weights_only safe load we also made plain-state-dict copies
`HDcube_4xHDcube3_500k_safe.pth` and
`HDcube_2xHDCubeCompact_500k_ema_safe.pth` (the latter uses `params_ema`).
Review and measurements: `work/ai_lab/HDCUBE_REVIEW.md`,
`results/hdcube_probe/`.
