from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional, Tuple

from PIL import Image

Roi = Tuple[int, int, int, int]


@dataclass(frozen=True)
class OcrTask:
    image_path: Path
    roi: Optional[Roi] = None
    lang: str = "en-US"


def _no_window_creation_flags() -> int:
    if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW"):
        return subprocess.CREATE_NO_WINDOW
    return 0


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


class WinOcrEngine:
    def __init__(
        self,
        ocr_exe: Optional[os.PathLike[str] | str] = None,
        cache_dir: os.PathLike[str] | str = ".winocr-cache",
        workers: Optional[int] = None,
        timeout: int = 30,
    ) -> None:
        self.ocr_exe = self._resolve_ocr_exe(ocr_exe)
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache_file = self.cache_dir / "ocr_cache.jsonl"
        self.workers = workers or min(8, max(1, (os.cpu_count() or 4) - 1))
        self.timeout = timeout
        self._cache: dict[str, str] = {}
        self._load_cache()

    @staticmethod
    def _resolve_ocr_exe(ocr_exe: Optional[os.PathLike[str] | str]) -> Path:
        if ocr_exe:
            path = Path(ocr_exe)
            if path.exists():
                return path
            raise FileNotFoundError(f"WinOcrCli executable not found: {path}")

        found = shutil.which("WinOcrCli.exe") or shutil.which("WinOcrCli")
        if found:
            return Path(found)

        raise FileNotFoundError(
            "WinOcrCli.exe was not found. Build dotnet/WinOcrCli and pass --ocr-exe, "
            "or place WinOcrCli.exe on PATH."
        )

    def _load_cache(self) -> None:
        if not self.cache_file.exists():
            return
        with self.cache_file.open("r", encoding="utf-8") as f:
            for line in f:
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                key = obj.get("key")
                text = obj.get("text")
                if isinstance(key, str) and isinstance(text, str):
                    self._cache[key] = text

    def _save_cache(self, key: str, text: str) -> None:
        self._cache[key] = text
        with self.cache_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"key": key, "text": text}, ensure_ascii=False) + "\n")

    def _cache_key(self, image_path: Path, roi: Optional[Roi], lang: str) -> str:
        image_hash = _sha256_file(image_path)
        roi_text = "full" if roi is None else ",".join(str(v) for v in roi)
        return f"{image_hash}:{roi_text}:{lang}"

    @staticmethod
    def _image_size(image_path: Path) -> tuple[int, int]:
        with Image.open(image_path) as image:
            return image.size

    @staticmethod
    def full_image_roi(image_path: os.PathLike[str] | str) -> Roi:
        width, height = WinOcrEngine._image_size(Path(image_path))
        return (0, 0, width, height)

    def _crop_roi(self, image_path: Path, roi: Roi) -> Path:
        x, y, width, height = roi
        with Image.open(image_path) as image:
            img_width, img_height = image.size
            x = max(0, min(x, img_width - 1))
            y = max(0, min(y, img_height - 1))
            width = max(1, min(width, img_width - x))
            height = max(1, min(height, img_height - y))
            cropped = image.crop((x, y, x + width, y + height))
            fd, temp_name = tempfile.mkstemp(prefix="winocr-", suffix=".png", dir=self.cache_dir)
            os.close(fd)
            temp_path = Path(temp_name)
            cropped.save(temp_path)
            return temp_path

    def _run_cli(self, image_path: Path, lang: str) -> str:
        kwargs = {}
        creation_flags = _no_window_creation_flags()
        if creation_flags:
            kwargs["creationflags"] = creation_flags

        result = subprocess.run(
            [str(self.ocr_exe), str(image_path), lang],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=self.timeout,
            **kwargs,
        )
        if result.returncode == 0:
            return result.stdout or ""
        error_text = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(f"WinOcrCli failed with exit code {result.returncode}: {error_text}")

    def ocr_image(self, image_path: os.PathLike[str] | str, lang: str = "en-US") -> str:
        return self.ocr_roi(image_path, None, lang)

    def ocr_roi(
        self,
        image_path: os.PathLike[str] | str,
        roi: Optional[Roi],
        lang: str = "en-US",
        use_cache: bool = True,
    ) -> str:
        path = Path(image_path)
        if not path.exists():
            raise FileNotFoundError(f"Image not found: {path}")

        key = self._cache_key(path, roi, lang)
        if use_cache and key in self._cache:
            return self._cache[key]

        ocr_path = path
        delete_after = False
        if roi is not None:
            ocr_path = self._crop_roi(path, roi)
            delete_after = True

        try:
            text = self._run_cli(ocr_path, lang)
        finally:
            if delete_after:
                try:
                    ocr_path.unlink()
                except OSError:
                    pass

        if use_cache:
            self._save_cache(key, text)
        return text

    def ocr_batch(self, tasks: Iterable[OcrTask], use_cache: bool = True) -> list[dict[str, str]]:
        task_list = list(tasks)

        def run(task: OcrTask) -> dict[str, str]:
            text = self.ocr_roi(task.image_path, task.roi, task.lang, use_cache=use_cache)
            return {
                "image_path": str(task.image_path),
                "roi": "" if task.roi is None else ",".join(str(v) for v in task.roi),
                "lang": task.lang,
                "text": text,
            }

        with ThreadPoolExecutor(max_workers=max(1, min(self.workers, len(task_list) or 1))) as pool:
            return list(pool.map(run, task_list))
