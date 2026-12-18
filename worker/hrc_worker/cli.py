"""Command line for hrc-worker: `serve`, `compile`, `info`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .backends import backend_availability
from .pipeline import CompileOptions, compile_png, encode_png


def _cmd_serve(args: argparse.Namespace) -> int:
    from .server import serve

    return serve(args.host, args.port, default_backend=args.backend, quiet=args.quiet)


def _cmd_compile(args: argparse.Namespace) -> int:
    raw = Path(args.raw).read_bytes()
    options = CompileOptions(
        scale=args.scale,
        backend=args.backend,
        style=args.style,
        prompt=args.prompt,
        tolerance=args.tolerance,
        sharpness=args.sharpness,
    )
    if args.out:
        out = Path(args.out)
    else:
        out = Path(args.raw).with_suffix(f".hd{Path(args.raw).suffix or '.png'}")
    result = compile_png(raw, options)
    png = encode_png(result.rgba)
    out.write_bytes(png)
    summary = {
        "raw": args.raw,
        "out": str(out),
        "width": result.width,
        "height": result.height,
        "scale": options.scale,
        "backend": result.backend,
        "matte": result.matte,
        "alpha_coverage": round(result.alpha_coverage, 6),
        "timings_ms": result.timings_ms,
        "notes": result.notes,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def _cmd_info(_args: argparse.Namespace) -> int:
    print(json.dumps({"service": "hrc-worker", "version": __version__, "backends": backend_availability()}, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hrc-worker", description="HeadlessRetro offline HD asset worker")
    parser.add_argument("--version", action="version", version=f"hrc-worker {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_serve = sub.add_parser("serve", help="run the HTTP compile service")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8787)
    p_serve.add_argument("--backend", choices=["native", "vtracer", "sam"], default="native",
                         help="default backend when a request does not name one")
    p_serve.add_argument("--quiet", action="store_true", help="suppress request logging")
    p_serve.set_defaults(func=_cmd_serve)

    p_compile = sub.add_parser("compile", help="compile one raw PNG to an HD transparent PNG")
    p_compile.add_argument("--raw", required=True, help="input raw low-res PNG")
    p_compile.add_argument("--out", help="output HD PNG (default: <raw>.hd.png)")
    p_compile.add_argument("--scale", type=int, default=4)
    p_compile.add_argument("--backend", choices=["native", "vtracer", "sam"], default="native")
    p_compile.add_argument("--style", choices=["flat", "soft"], default="flat")
    p_compile.add_argument("--prompt", help="text prompt for the SAM matte backend")
    p_compile.add_argument("--tolerance", type=int, default=8)
    p_compile.add_argument("--sharpness", type=float, default=1.6)
    p_compile.set_defaults(func=_cmd_compile)

    p_info = sub.add_parser("info", help="print optional backend availability as JSON")
    p_info.set_defaults(func=_cmd_info)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except Exception as exc:  # noqa: BLE001
        print(f"hrc-worker: error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
