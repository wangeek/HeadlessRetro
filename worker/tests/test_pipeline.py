"""Unit + HTTP round-trip tests for hrc-worker (stdlib unittest only)."""

from __future__ import annotations

import base64
import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hrc_worker.matte import bleed_colours, extract_matte  # noqa: E402
from hrc_worker.pipeline import (  # noqa: E402
    CompileOptions,
    WorkerError,
    compile_array,
    compile_png,
    decode_png,
    encode_png,
    payload_to_options,
)
from hrc_worker.server import make_server  # noqa: E402
from hrc_worker.vectorize import alpha_coverage, smooth_alpha, upscale_native  # noqa: E402

SKY = (65, 166, 246)
ORANGE = (239, 125, 87)
RED = (177, 62, 83)


def sky_tile(sky=SKY, fg=ORANGE) -> np.ndarray:
    """16x16 opaque tile: flat background with an 6x8 rectangle in the middle."""
    arr = np.zeros((16, 16, 4), dtype=np.uint8)
    arr[:, :, :3] = sky
    arr[:, :, 3] = 255
    arr[4:12, 5:11, :3] = fg
    return arr


class MatteTests(unittest.TestCase):
    def test_border_flood_fill_makes_foreground_opaque(self):
        m = extract_matte(sky_tile())
        self.assertEqual(m.method, "border_floodfill")
        self.assertTrue(m.has_matte)
        self.assertEqual(float(m.alpha[0, 0]), 0.0)
        self.assertEqual(float(m.alpha[8, 8]), 1.0)
        self.assertAlmostEqual(m.background_fraction, (256 - 48) / 256, places=3)

    def test_colours_under_transparent_pixels_are_bled_from_foreground(self):
        m = extract_matte(sky_tile())
        # No background colour may survive anywhere in the colour map.
        colours = {tuple(int(v) for v in px) for px in m.rgb.reshape(-1, 3)}
        self.assertEqual(colours, {ORANGE})

    def test_fully_opaque_scene_tile_stays_opaque(self):
        arr = np.zeros((16, 16, 4), dtype=np.uint8)
        arr[:, :, 3] = 255
        yy, xx = np.mgrid[0:16, 0:16]
        # A noisy scene tile: every pixel has a different colour, so no single
        # background seed dominates the border.
        arr[:, :, 0] = (xx * 37 + yy * 17) % 256
        arr[:, :, 1] = (xx * 11 + yy * 53) % 256
        arr[:, :, 2] = (xx * 71 + yy * 29) % 256
        m = extract_matte(arr)
        self.assertEqual(m.method, "opaque_full_tile")
        self.assertFalse(m.has_matte)
        self.assertTrue((m.alpha == 1.0).all())

    def test_precut_alpha_is_used(self):
        arr = sky_tile()
        arr[:, :, 3] = 0
        arr[4:12, 5:11, 3] = 255
        m = extract_matte(arr)
        self.assertEqual(m.method, "precut_alpha")
        self.assertEqual(float(m.alpha[8, 8]), 1.0)
        self.assertEqual(float(m.alpha[0, 0]), 0.0)

    def test_bleed_fills_all_pixels(self):
        rgb = np.zeros((4, 4, 3), np.uint8)
        rgb[1, 1] = (1, 2, 3)
        mask = np.zeros((4, 4), bool)
        mask[1, 1] = True
        out = bleed_colours(rgb, mask)
        self.assertTrue((out == np.array([1, 2, 3], np.uint8)).all())

    def test_bleed_with_empty_mask_is_zero(self):
        out = bleed_colours(np.ones((3, 3, 3), np.uint8), np.zeros((3, 3), bool))
        self.assertFalse(out.any())


    def test_median_background_and_diff_alpha(self):
        from hrc_worker.matte import diff_alpha, feather_alpha, median_background

        frames = []
        for pos in (0, 3, 6):
            f = np.zeros((8, 8, 4), dtype=np.uint8)
            f[:, :, :3] = (10, 20, 30)
            f[:, :, 3] = 255
            f[3:5, pos:pos + 2, :3] = (255, 0, 0)   # a 2x2 sprite moving through the scene
            frames.append(f)
        bg = median_background(frames)
        self.assertEqual(tuple(bg[0, 0]), (10, 20, 30))
        alpha = diff_alpha(frames[1], bg, tolerance=8)
        self.assertEqual(alpha.shape, (8, 8))
        self.assertEqual(float(alpha[3, 3]), 1.0)
        self.assertEqual(float(alpha[3, 0]), 0.0)
        self.assertEqual(float(alpha[0, 0]), 0.0)
        # A moving sprite is captured; the background never reaches alpha > 0.
        self.assertLess(float(alpha.mean()), 0.2)
        soft = feather_alpha(alpha, sigma=0.8)
        self.assertEqual(soft.shape, alpha.shape)
        self.assertGreater(float(soft.max()), 0.0)
        self.assertLessEqual(float(soft.max()), 1.0)


class VectorizeTests(unittest.TestCase):
    def test_upscale_produces_smooth_partial_alpha(self):
        m = extract_matte(sky_tile())
        res = upscale_native(m.rgb, m.alpha, 4)
        self.assertEqual(res.rgba.shape, (64, 64, 4))
        self.assertEqual(res.rgba.dtype, np.uint8)
        a = res.rgba[:, :, 3]
        self.assertTrue((a == 0).any())
        self.assertTrue((a == 255).any())
        partial = ((a > 0) & (a < 255)).sum()
        self.assertGreater(int(partial), 20, "expected a smooth anti-aliased boundary")
        # every visible pixel carries the foreground colour (never sky)
        visible = res.rgba[a > 0][:, :3]
        self.assertEqual({tuple(int(v) for v in p) for p in visible}, {ORANGE})
        # fully transparent pixels are zeroed
        self.assertFalse(res.rgba[a == 0].any())
        self.assertGreater(res.alpha_coverage, 0.05)
        self.assertLess(res.alpha_coverage, 0.5)

    def test_smooth_alpha_is_monotonic_and_clipped(self):
        a = np.array([[0, 1], [1, 0]], dtype=np.float32)
        out = smooth_alpha(a, 4)
        self.assertEqual(out.shape, (8, 8))
        self.assertGreaterEqual(float(out.min()), 0.0)
        self.assertLessEqual(float(out.max()), 1.0)

    def test_scale_one_keeps_shape(self):
        m = extract_matte(sky_tile())
        res = upscale_native(m.rgb, m.alpha, 1)
        self.assertEqual(res.rgba.shape, (16, 16, 4))
        self.assertTrue((res.rgba[:, :, 3] == (m.alpha * 255).astype(np.uint8)).all())

    def test_soft_style_and_errors(self):
        m = extract_matte(sky_tile())
        res = upscale_native(m.rgb, m.alpha, 2, style="soft")
        self.assertEqual(res.rgba.shape, (32, 32, 4))
        with self.assertRaises(ValueError):
            upscale_native(m.rgb, m.alpha, 2, style="nope")
        with self.assertRaises(ValueError):
            upscale_native(m.rgb, m.alpha, 0)


class PipelineTests(unittest.TestCase):
    def test_end_to_end_png(self):
        raw_png = encode_png(sky_tile())
        result = compile_png(raw_png, CompileOptions(scale=4))
        self.assertEqual(result.backend, "native")
        self.assertEqual(result.matte, "border_floodfill")
        self.assertEqual((result.width, result.height), (64, 64))
        self.assertEqual(result.timings_ms.keys(), {"matte", "upscale", "total"})
        hd_back = decode_png(encode_png(result.rgba))
        self.assertTrue(np.array_equal(hd_back, result.rgba))
        self.assertGreater(result.alpha_coverage, 0.05)

    def test_oversized_and_invalid_scale_rejected(self):
        with self.assertRaises(WorkerError):
            compile_array(sky_tile(), CompileOptions(scale=0))
        with self.assertRaises(WorkerError):
            compile_array(sky_tile(), CompileOptions(scale=99))
        with self.assertRaises(WorkerError):
            compile_array(sky_tile(), CompileOptions(backend="nope"))
        with self.assertRaises(WorkerError):
            compile_array(sky_tile(), CompileOptions(style="nope"))

    def test_sam_without_prompt_is_a_clear_error(self):
        with self.assertRaises(WorkerError) as ctx:
            compile_array(sky_tile(), CompileOptions(backend="sam"))
        self.assertIn("prompt", str(ctx.exception))

    def test_payload_validation(self):
        opts = payload_to_options({"scale": 4, "backend": "native"})
        self.assertEqual(opts.scale, 4)
        with self.assertRaises(WorkerError):
            payload_to_options({"scale": "4"})
        with self.assertRaises(WorkerError):
            payload_to_options({"scale": True})
        with self.assertRaises(WorkerError):
            payload_to_options({"protocol": 99})
        with self.assertRaises(WorkerError):
            payload_to_options({"tolerance": 9999})
        self.assertEqual(payload_to_options({}).backend, "native")


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = make_server("127.0.0.1", 0, default_backend="native", quiet=True)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(
            target=cls.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def _url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.port}{path}"

    def test_health(self):
        with urllib.request.urlopen(self._url("/health"), timeout=5) as r:
            data = json.loads(r.read().decode())
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["service"], "hrc-worker")
        self.assertEqual(data["protocol"], 1)
        self.assertTrue(data["backends"]["native"]["available"])
        self.assertIn("sam3_litetext", data["backends"])
        self.assertIn("available", data["backends"]["sam3_litetext"])
        self.assertIn("xbrz", data["backends"])
        self.assertIn("scalefx", data["backends"])
        self.assertIn("available", data["backends"]["xbrz"])
        self.assertIn("available", data["backends"]["scalefx"])

    def test_sam3_matte_unavailable_is_a_clean_json_error(self):
        # On a plain numpy+Pillow machine (or without the model) the endpoint must
        # answer 422 with an explanation, never crash the server.
        raw_png = encode_png(sky_tile())
        body = json.dumps(
            {
                "protocol": 1,
                "image_png": base64.b64encode(raw_png).decode(),
                "prompt": "box",
            }
        ).encode()
        req = urllib.request.Request(
            self._url("/sam3/matte"), data=body, headers={"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                data = json.loads(r.read().decode())
        except urllib.error.HTTPError as exc:
            self.assertEqual(exc.code, 422)
            data = json.loads(exc.read().decode())
        self.assertFalse(data.get("ok", False))
        self.assertTrue(len(data.get("error", "")) > 5)

    def test_sam3_matte_rejects_bad_prompt(self):
        raw_png = encode_png(sky_tile())
        body = json.dumps({"image_png": base64.b64encode(raw_png).decode()}).encode()
        req = urllib.request.Request(
            self._url("/sam3/matte"), data=body, headers={"Content-Type": "application/json"}
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=10)
        self.assertEqual(ctx.exception.code, 422)
        self.assertIn("prompt", json.loads(ctx.exception.read().decode())["error"])

    def test_compile_roundtrip(self):
        raw_png = encode_png(sky_tile())
        body = json.dumps({"raw_png": base64.b64encode(raw_png).decode(), "scale": 4}).encode()
        req = urllib.request.Request(
            self._url("/compile"), data=body, headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            self.assertEqual(r.status, 200)
            data = json.loads(r.read().decode())
        self.assertTrue(data["ok"])
        self.assertEqual(data["width"], 64)
        self.assertEqual(data["height"], 64)
        self.assertEqual(data["backend"], "native")
        self.assertIn("timings_ms", data)
        rgba = decode_png(base64.b64decode(data["hd_png"]))
        self.assertEqual(rgba.shape, (64, 64, 4))
        self.assertTrue((rgba[:, :, 3] == 0).any())

    def test_bad_requests_are_json_errors(self):
        body = json.dumps({"scale": 4}).encode()
        req = urllib.request.Request(
            self._url("/compile"), data=body, headers={"Content-Type": "application/json"}
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(ctx.exception.code, 422)
        payload = json.loads(ctx.exception.read().decode())
        self.assertFalse(payload["ok"])
        self.assertIn("raw_png", payload["error"])

        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(self._url("/nope"), timeout=5)
        self.assertEqual(ctx.exception.code, 404)


if __name__ == "__main__":
    unittest.main(verbosity=2)
