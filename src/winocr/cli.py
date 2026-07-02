from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Iterable, Optional

from .engine import OcrTask, Roi, WinOcrEngine

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp"}


def _parse_roi(value: Optional[str]) -> Optional[Roi]:
    if not value:
        return None
    parts = [p.strip() for p in value.split(",")]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("ROI must be x,y,width,height")
    try:
        x, y, width, height = [int(p) for p in parts]
    except ValueError as exc:
        raise argparse.ArgumentTypeError("ROI values must be integers") from exc
    if width <= 0 or height <= 0:
        raise argparse.ArgumentTypeError("ROI width and height must be positive")
    return (x, y, width, height)


def _iter_images(path: Path, pattern: str) -> Iterable[Path]:
    if path.is_file():
        yield path
        return
    for candidate in sorted(path.glob(pattern)):
        if candidate.is_file() and candidate.suffix.lower() in IMAGE_SUFFIXES:
            yield candidate


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="OCR images with Windows.Media.Ocr.")
    parser.add_argument("path", help="Image file or folder of images.")
    parser.add_argument("--ocr-exe", help="Path to WinOcrCli.exe. Defaults to PATH lookup.")
    parser.add_argument("--lang", default="en-US", help="Windows language tag, e.g. en-US or zh-CN.")
    parser.add_argument("--roi", type=_parse_roi, help="Region x,y,width,height in pixels.")
    parser.add_argument("--glob", default="*", help="Folder glob for batch mode. Default: *")
    parser.add_argument("--jsonl", help="Write batch OCR records to this JSONL file.")
    parser.add_argument("--no-cache", action="store_true", help="Disable OCR result cache.")
    parser.add_argument("--workers", type=int, help="Batch worker count.")
    parser.add_argument("--timeout", type=int, default=30, help="Per-image OCR timeout in seconds.")
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    input_path = Path(args.path)
    if not input_path.exists():
        print(f"Path not found: {input_path}", file=sys.stderr)
        return 2

    try:
        engine = WinOcrEngine(args.ocr_exe, workers=args.workers, timeout=args.timeout)
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return 2

    images = list(_iter_images(input_path, args.glob))
    if not images:
        print(f"No images found: {input_path}", file=sys.stderr)
        return 2

    tasks = [OcrTask(image_path=p, roi=args.roi, lang=args.lang) for p in images]
    try:
        records = engine.ocr_batch(tasks, use_cache=not args.no_cache)
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return 1

    if args.jsonl:
        output = Path(args.jsonl)
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("w", encoding="utf-8") as f:
            for record in records:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
    else:
        for idx, record in enumerate(records):
            if len(records) > 1:
                if idx:
                    print()
                print(f"== {record['image_path']} ==")
            print(record["text"])

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
