"""Build jacksparrow_src.zip with POSIX paths (Colab/Linux-safe)."""

from __future__ import annotations

import os
import zipfile
from pathlib import Path

SKIP_DIRS = {
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    "node_modules",
    ".git",
    ".venv",
    "venv",
    "models",
    "checkpoints",
}
SKIP_SUFFIX = {".pyc", ".pyo", ".parquet", ".pt", ".pkl"}
TOP_LEVEL = ("agent", "research", "feature_store", "shared")


def _should_skip_dir(name: str) -> bool:
    return name in SKIP_DIRS


def main() -> None:
    root = Path(__file__).resolve().parents[3]
    out_zip = root / "jacksparrow_src.zip"
    if out_zip.is_file():
        out_zip.unlink()

    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        env_example = root / ".env.example"
        if env_example.is_file():
            archive.write(env_example, ".env.example")
        for top in TOP_LEVEL:
            base = root / top
            if not base.is_dir():
                continue
            for dirpath, dirnames, filenames in os.walk(base):
                dirnames[:] = [d for d in dirnames if not _should_skip_dir(d)]
                for fname in filenames:
                    if Path(fname).suffix.lower() in SKIP_SUFFIX:
                        continue
                    full = Path(dirpath) / fname
                    rel = full.relative_to(root).as_posix()
                    archive.write(full, rel)

    with zipfile.ZipFile(out_zip, "r") as archive:
        bad = [n for n in archive.namelist() if "\\" in n]
        if bad:
            raise SystemExit(f"zip has backslash paths: {bad[:3]}")
        archive.testzip()
    print(f"Created {out_zip}")
    print("zip OK")


if __name__ == "__main__":
    main()