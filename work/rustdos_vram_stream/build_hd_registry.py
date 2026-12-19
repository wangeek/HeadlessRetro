"""Describe HD block renders independently from variant identity.

A variant is (shape, width, height, mask, palette-index payload) only. HD is a
derived artifact described by (variant_id, palette_id, backend_id, params).
The legacy `hd` map inside variants.jsonl is only a convenience alias for the
currently generated ScaleFX outputs. New algorithms or quality experiments
can add rows/files without changing any variant_id, occurrence or render plan.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
ASSETS = HERE / "sword" / "memory_assets"
SCALEFX = HERE.parent / "upscale_methods" / "scalefx-rs" / "target" / "release" / "scalefx-rs.exe"


def load_jsonl(p):
    return [json.loads(l) for l in p.open(encoding="utf-8") if l.strip()]


def main():
    variants = load_jsonl(ASSETS / "variants.jsonl")
    renders = []
    for v in variants:
        src_artifact = (
            f"native_index/{v['variant_id']}.bin" if v["native_index"] else None
        )
        for pid, rel in v["hd"].items():
            with Image.open(ASSETS / rel) as im:
                w, h = im.size
            renders.append(
                {
                    "render_id": f"sfx9__{v['variant_id']}__{pid}",
                    "variant_id": v["variant_id"],
                    "palette_id": pid,
                    "backend_id": "scalefx_rs_9x",
                    "backend_family": "scalefx",
                    "scale": 9,
                    "params": {},
                    "path": rel,
                    "width": w,
                    "height": h,
                    "bytes": (ASSETS / rel).stat().st_size,
                    "source_native_index": src_artifact,
                    "source_payload_sha256": v["payload_sha256"],
                    "quality_metrics": {},
                    "timing": {},
                }
            )
    # On-demand palette renders produced by the composer are kept in a separate
    # append-only file; fold them into the canonical registry here. This keeps
    # all HD rendering independent from variant identity and plan resolution.
    extra_path = ASSETS / "hd_renders_extra.jsonl"
    if extra_path.exists():
        seen = {r["render_id"] for r in renders}
        for line in extra_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            if r["render_id"] not in seen:
                renders.append(r)
                seen.add(r["render_id"])
    renders.sort(key=lambda r: r["render_id"])

    (ASSETS / "hd_renders.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in renders),
        encoding="utf-8",
    )
    exe_sha = hashlib.sha256(SCALEFX.read_bytes()).hexdigest() if SCALEFX.exists() else None
    registry = {
        "schema": "hrc.hd-registry.v1",
        "default_backend_id": "scalefx_rs_9x",
        "backends": {
            "scalefx_rs_9x": {
                "family": "scalefx",
                "transform": "scale9x",
                "scale": 9,
                "implementation": "scalefx-rs CLI",
                "binary": str(SCALEFX),
                "binary_sha256": exe_sha,
                "params": {},
                "notes": "Currently generated default; backend is not part of variant identity.",
            }
        },
        "registery_notes": [
            "Join variants.jsonl and hd_renders.jsonl on variant_id; a variant can have many renders across palettes/backends.",
            "variants.jsonl 'hd' is a legacy/default convenience map only. Do not use it as identity.",
            "New algorithm = new backend_id/params and new rows in hd_renders.jsonl; no catalog rewrite.",
        ],
    }
    # Keep a correctly spelled key in the machine-readable file.
    registry["registry_notes"] = registry.pop("registery_notes")
    (ASSETS / "hd_backends.json").write_text(
        json.dumps(registry, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    summary_path = ASSETS / "summary.json"
    if summary_path.exists():
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        summary["hd_registry_total"] = len(renders)
        summary["hd_registry_base"] = sum(len(v["hd"]) for v in variants)
        summary["hd_registry_on_demand"] = len(renders) - summary["hd_registry_base"]
        summary_path.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    print(
        json.dumps(
            {
                "variants": len(variants),
                "hd_renders": len(renders),
                "backends": list(registry["backends"]),
                "hd_files": len(list((ASSETS / "hd9").glob("*.png"))),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
