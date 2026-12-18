# hrc-worker · 离线 HD 资产 Worker

Python 3.10+（测试环境：3.12.14 / NumPy 2.3.5 / Pillow 12.3.0），只依赖 `numpy` + `Pillow`。
重型后端（SAM 3.1 / VTracer）是可选的，import 是懒加载的 —— 不装也能启动并跑 native 管线。

```powershell
cd worker
python -m hrc_worker serve --host 127.0.0.1 --port 8787 --backend native
python -m hrc_worker info                    # 可选后端可用性 JSON
python -m hrc_worker compile --raw tile.png --out tile.hd.png --scale 4 [--backend native|vtracer|sam] [--prompt "the knight"]
python -m unittest discover -s tests         # 17 项：管线 + HTTP
```

（也可以 `pip install -e .`；`pyproject.toml` 提供 `hrc-worker` 控制台脚本。Windows 上的 cairosvg 还可能缺 cairo 运行库。）

## HTTP 契约（worker protocol 1）

| 路由 | 说明 |
|---|---|
| `GET /` · `/health` · `/info` | `{"status":"ok","service":"hrc-worker","version":"0.1.0","protocol":1,"default_backend":"native","backends":{...}}` |
| `POST /compile` | 一次编译一个 raw 块 → HD PNG（JSON，base64）；同一连接可复用（HTTP/1.1，Content-Length） |

请求体：

```json
{
  "protocol": 1,
  "asset_id": "00005e94…",          // 仅用于日志/诊断（可省）
  "game_id": "moss_knight",
  "tile_size": 16,                   // 信息字段
  "scale": 4,                        // 1..16
  "raw_png": "<base64 of low-res RGBA PNG>",
  "backend": "native",               // 可选：native | vtracer | sam；缺省=server --backend
  "style": "flat",                   // 可选：flat（默认，清晰色块）| soft（双三次内部颜色）
  "prompt": "the knight",            // 仅 sam：文本提示
  "tolerance": 8,                    // 可选：边界泛洪颜色容差 0..128，默认 8
  "sharpness": 1.6                   // 可选：alpha 对比曲线斜率 0.5..4.0，默认 1.6
}
```

成功响应（HTTP 200）：

```json
{
  "ok": true,
  "hd_png": "<base64 RGBA PNG>",     // 宽高 = raw 宽高 × scale
  "width": 64, "height": 64, "scale": 4,
  "backend": "native", "matte": "border_floodfill",
  "alpha_coverage": 0.295898,
  "timings_ms": {"matte": 0, "upscale": 2, "total": 3, "encode": 1},
  "notes": ["smooth matte upscale: bicubic alpha + contrast curve; foreground colour bleed at 1x"],
  "version": "0.1.0"
}
```

错误：HTTP 400（坏 JSON / 长度/格式问题）、413（body >16 MiB）、422（`WorkerError`：缺 `raw_png`、scale 越界、未知 backend/style、SAM 缺 prompt/依赖）、500（内部）。错误体 `{"ok":false,"error":"..."}`。

`hrc` 编译器（`crates/hrc-cli/src/worker.rs`）只需要 `GET /health` 与 `POST /compile`；`--worker http://127.0.0.1:8787` 可改地址。
`hrc compile --backend vtracer` 之类会把 `backend` 发进请求；未指定时用 server 的默认值。

## 管线顺序（不可调换）

```
raw RGBA (低清)
  └─[1] matte @ 原分辨率 (1x) ───────────────  matte.py::extract_matte
        · 已有 alpha → 直接用（precut_alpha）
        · 边界众数色占比 <22% → 满幅块，不抠（opaque_full_tile）
        · 否则 4-邻域泛洪（默认容差 8，min_border_share 0.22）→ alpha=0 背景
        · bleed_colours：透明区 = 最近前景颜色（1x 去污）
  └─[2] upscale（对「蒙版 + 前景色」）─────────  vectorize.py::upscale_native
        · alpha 双三次（Pillow）→ contrast: clip((a-0.5)*sharpness+0.5,0,1) → 平滑 AA 边
        · flat：颜色最近邻复制；soft：颜色双三次
        · RGBA8 straight alpha，alpha=0 处 RGB 清零
  └─[3] PNG encode（optimize）
```

因为第 1 步的泛洪/去污完全在低清像素上做，背景色不会参与第 2 步的颜色插值 →
**半透明边缘的 RGB 一定是前景颜色**（`tests/test_pipeline.py` 有对应断言）。这是「先抠出 Alpha，再矢量化放大」的强制顺序在代码上的体现。

## 可选后端

| 名 | 做什么 | 依赖 | 本机状态 |
|---|---|---|---|
| `native`（默认） | 上面的原生管线 | numpy + Pillow | ✅ 实测 1173/1173 |
| `vtracer` | 先用 `vtracer.convert_pixels`（spline）把已抠好的 1x 图转 SVG → cairosvg/resvg_py 栅格化 → 取其 RGB，**alpha 仍用 native 的平滑蒙版** | `vtracer>=1.0`（MIT/Apache；Windows py3.13 有 abi3 轮子）+ `cairosvg`（LGPL）或 `resvg_py` | 🧩 代码已写（`backends.py::vtracer_upscale`），本机未安装；缺依赖自动回退 native 并写 notes |
| `sam` | SAM 3.1 **仅作蒙版**：文本提示（或 box）分割 → matte → 仍走 native 平滑放大 | `git clone https://github.com/facebookresearch/sam3 && pip install -e sam3`（**不要用同名 PyPI 包，那是 Roboflow 的**）；权重 `facebook/sam3.1`（gated，需申请）；README 要求 CUDA≥12.6、torch≥2.7（本机 cu118 不符合） | 🧩 适配已写（`backends.py::sam_matte`），本机未安装/未实测 |

SAM 3.1 的 API（`build_sam3_image_model(...)` → `Sam3Processor(...).set_image/set_text_prompt/add_geometric_prompt`）来自官方仓库 main 的源码核实（`docs/RESEARCH.md` 有细节）。
视频/时序的 memory 接口（`handle_request` / `handle_stream_request propagate_in_video`）也存在于上游，但本 worker 尚未把「多帧时序蒙版」接进 compile 协议（每个资产仍是一次单块请求）。
需要 `prompt` 时：`hrc compile --no-crawl --refresh-drafts --backend sam --prompt "the knight"`（只对 `auto_draft` 生效；`manual_verified` 永不动）。
若 SAM 不可用，会返回 422 且 `error` 里带安装提示；之前的 native 草稿不会被破坏。

## 文件

- `hrc_worker/matte.py` — 阶段 1（低清蒙版 + bleed）
- `hrc_worker/vectorize.py` — 阶段 2（alpha 平滑放大）
- `hrc_worker/pipeline.py` — `CompileOptions` / `compile_png` / `encode_png` / 请求校验
- `hrc_worker/backends.py` — SAM 3.1 与 VTracer 适配 + 能力探测
- `hrc_worker/server.py` — `ThreadingHTTPServer` 实现（标准库）
- `hrc_worker/cli.py`, `__main__.py` — `serve` / `compile` / `info`
- `tests/test_pipeline.py` — 17 个 unittest

## 已知边界

- 泛洪蒙版假设边界主色是背景；对满幅纹理是安全的「不抠」，但贴边精灵需要 SAM 蒙版或调 `tolerance`。
- alpha 双三次 + 对比曲线是抗锯齿的平滑边缘，不是真正的 Bezier 路径（VTracer 才给 spline）。flat 风格的内部色块仍是最近邻（保持像素质感）。
- 每个块独立处理：跨块边界的精灵轮廓在网格线上可能有很小的缺口（tile 方案固有）。
- 输入必须是 **RGBA PNG 且 ≤ 2048×2048**；scale 1..16。`encode_png` 的 optimize 对大块会稍慢。
- SAM/vtracer 适配未在本机实跑（缺依赖/权重）；若上游 API 有变动，`BackendUnavailable`/`WorkerError` 会把原因带回来。
