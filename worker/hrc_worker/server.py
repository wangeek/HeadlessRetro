"""HTTP server exposing the worker compile contract (protocol 1).

    GET  /health   -> capability report (no heavy imports)
    POST /compile  -> {"raw_png": base64, "scale": 4, "backend": "native", ...}
                      -> {"ok": true, "hd_png": base64, "width": .., "height": .., ...}

Pure standard library (http.server.ThreadingHTTPServer); safe to run offline on
127.0.0.1. One HTTP request = one asset compile; the Rust compiler drives it.
"""

from __future__ import annotations

import base64
import io
import json
import sys
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlparse

from . import PROTOCOL, __version__
from .backends import backend_availability
from .pipeline import WorkerError, compile_png, decode_base64, encode_png, payload_to_options
from .sam_litetext import SamLiteUnavailable, sam_litetext_matte

MAX_BODY_BYTES = 16 * 1024 * 1024


class WorkerHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr: tuple[str, int], handler: type, default_backend: str = "native", quiet: bool = False):
        super().__init__(addr, handler)
        self.default_backend = default_backend
        self.quiet = quiet


class Handler(BaseHTTPRequestHandler):
    server_version = f"hrc-worker/{__version__}"
    protocol_version = "HTTP/1.1"

    # -- helpers -----------------------------------------------------------
    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        if not getattr(self.server, "quiet", False):
            sys.stderr.write("[hrc-worker] %s - %s\n" % (self.address_string(), fmt % args))

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _health_payload(self) -> dict[str, Any]:
        return {
            "status": "ok",
            "service": "hrc-worker",
            "version": __version__,
            "protocol": PROTOCOL,
            "default_backend": self.server.default_backend,
            "backends": backend_availability(),
        }

    # -- routes ------------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path in ("/", "/health"):
            self._send_json(200, self._health_payload())
        elif path == "/info":
            self._send_json(200, self._health_payload())
        else:
            self._send_json(404, {"ok": False, "error": f"unknown route GET {path}"})

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path not in ("/compile", "/sam3/matte"):
            self._send_json(404, {"ok": False, "error": f"unknown route POST {path}"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError:
            self._send_json(400, {"ok": False, "error": "invalid Content-Length"})
            return
        if length <= 0:
            self._send_json(400, {"ok": False, "error": "empty request body"})
            return
        if length > MAX_BODY_BYTES:
            self._send_json(413, {"ok": False, "error": "request body too large"})
            return
        raw_body = self.rfile.read(length)
        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except Exception as exc:
            self._send_json(400, {"ok": False, "error": f"invalid JSON body: {exc}"})
            return

        if path == "/sam3/matte":
            self._handle_sam3_matte(payload)
            return

        try:
            options = payload_to_options(payload if isinstance(payload, dict) else {}, self.server.default_backend)
            raw_b64 = payload.get("raw_png") or payload.get("raw_png_b64")
            if not isinstance(raw_b64, str) or not raw_b64:
                raise WorkerError("missing `raw_png`: base64-encoded raw low-res RGBA PNG")
            raw_png = decode_base64(raw_b64)
            t0 = time.perf_counter()
            result = compile_png(raw_png, options)
            hd_png = encode_png(result.rgba)
            encode_ms = int(round((time.perf_counter() - t0) * 1000)) - int(result.timings_ms.get("total", 0))
            encode_ms = max(0, encode_ms)
            timings = dict(result.timings_ms)
            timings["encode"] = encode_ms
            response = {
                "ok": True,
                "hd_png": base64.b64encode(hd_png).decode("ascii"),
                "width": result.width,
                "height": result.height,
                "scale": options.scale,
                "backend": result.backend,
                "matte": result.matte,
                "alpha_coverage": round(result.alpha_coverage, 6),
                "timings_ms": timings,
                "notes": result.notes,
                "version": __version__,
            }
            self._send_json(200, response)
        except WorkerError as exc:
            self._send_json(422, {"ok": False, "error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            if not getattr(self.server, "quiet", False):
                traceback.print_exc()
            self._send_json(500, {"ok": False, "error": f"internal worker error: {exc}"})

    def _handle_sam3_matte(self, payload: Any) -> None:
        """Frame-level, text-prompted matte via SAM3-LiteText-S0 (optional GPU model)."""
        try:
            if not isinstance(payload, dict):
                raise WorkerError("request body must be a JSON object")
            if payload.get("protocol", 1) != 1:
                raise WorkerError("unsupported protocol; this server speaks protocol 1")
            image_b64 = payload.get("image_png") or payload.get("image_png_b64")
            if not isinstance(image_b64, str) or not image_b64:
                raise WorkerError("missing `image_png`: base64-encoded screenshot PNG")
            prompt = payload.get("prompt")
            if not isinstance(prompt, str) or not prompt.strip():
                raise WorkerError("missing `prompt`: a text concept to segment (e.g. 'character')")
            try:
                threshold = float(payload.get("threshold", 0.5))
                mask_threshold = float(payload.get("mask_threshold", 0.5))
                max_masks = int(payload.get("max_masks", 16))
            except (TypeError, ValueError) as exc:
                raise WorkerError("threshold / mask_threshold / max_masks must be numbers") from exc
            if not (0.0 < threshold <= 1.0) or not (0.0 < mask_threshold <= 1.0):
                raise WorkerError("threshold and mask_threshold must be in (0, 1]")
            if not (1 <= max_masks <= 64):
                raise WorkerError("max_masks must be in 1..64")
            image_png = decode_base64(image_b64)
            try:
                result = sam_litetext_matte(
                    image_png, prompt, threshold=threshold, mask_threshold=mask_threshold, max_masks=max_masks
                )
            except SamLiteUnavailable as exc:
                raise WorkerError(str(exc)) from exc
            except ValueError as exc:
                raise WorkerError(str(exc)) from exc

            from PIL import Image

            masks = []
            for m in result["masks"]:
                buf = io.BytesIO()
                Image.fromarray(m["mask"]).save(buf, format="PNG", optimize=True)
                masks.append(
                    {
                        "score": m["score"],
                        "bbox": m["bbox"],
                        "area": m["area"],
                        "mask_png": base64.b64encode(buf.getvalue()).decode("ascii"),
                    }
                )
            self._send_json(
                200,
                {
                    "ok": True,
                    "backend": result["backend"],
                    "model": result["model"],
                    "prompt": result["prompt"],
                    "width": result["width"],
                    "height": result["height"],
                    "threshold": result["threshold"],
                    "mask_threshold": result["mask_threshold"],
                    "n_masks": len(masks),
                    "masks": masks,
                    "timings_ms": result["timings_ms"],
                    "vram_peak_gb": result["vram_peak_gb"],
                    "device": result.get("device"),
                    "version": __version__,
                },
            )
        except WorkerError as exc:
            self._send_json(422, {"ok": False, "error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            if not getattr(self.server, "quiet", False):
                traceback.print_exc()
            self._send_json(500, {"ok": False, "error": f"internal worker error in /sam3/matte: {exc}"})


def make_server(host: str, port: int, default_backend: str = "native", quiet: bool = False) -> WorkerHTTPServer:
    return WorkerHTTPServer((host, port), Handler, default_backend=default_backend, quiet=quiet)


def serve(host: str, port: int, default_backend: str = "native", quiet: bool = False) -> int:
    server = make_server(host, port, default_backend=default_backend, quiet=quiet)
    addr = server.server_address
    print(
        f"[hrc-worker] v{__version__} listening on http://{addr[0]}:{addr[1]} "
        f"(backend={default_backend}; Ctrl+C to stop)",
        flush=True,
    )
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
