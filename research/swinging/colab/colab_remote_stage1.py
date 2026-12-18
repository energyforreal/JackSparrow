"""Run on Colab VM after uploading jacksparrow_src.zip and jacksparrow_colab_data.zip."""

from __future__ import annotations

import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

CONTENT = Path("/content")
SRC_ZIP = CONTENT / "jacksparrow_src.zip"
DATA_ZIP = CONTENT / "jacksparrow_colab_data.zip"
ROOT = CONTENT / "JackSparrow"


def _unzip(path: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "r") as archive:
        archive.extractall(dest)


def main() -> None:
    if not SRC_ZIP.is_file():
        raise SystemExit(f"Missing {SRC_ZIP}")
    if not DATA_ZIP.is_file():
        raise SystemExit(f"Missing {DATA_ZIP}")
    if ROOT.is_dir():
        shutil.rmtree(ROOT)
    ROOT.mkdir(parents=True)
    _unzip(SRC_ZIP, ROOT)
    data_root = ROOT / "data" / "swinging"
    data_root.mkdir(parents=True, exist_ok=True)
    _unzip(DATA_ZIP, data_root)
    req = ROOT / "research" / "swinging" / "colab" / "requirements-colab-tcp.txt"
    if not req.is_file():
        req = ROOT / "agent" / "requirements.txt"
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "-q", "-U", "pip"],
        check=False,
    )
    pip = subprocess.run(
        [sys.executable, "-m", "pip", "install", "-r", str(req)],
        capture_output=True,
        text=True,
    )
    if pip.returncode != 0:
        print(pip.stderr[-8000:])
        fallback = [
            "numpy",
            "pandas",
            "scipy",
            "pyarrow",
            "pydantic",
            "pydantic-settings",
            "python-dotenv",
            "structlog",
            "python-dateutil",
            "pytz",
            "optuna",
        ]
        subprocess.run(
            [sys.executable, "-m", "pip", "install", *fallback],
            check=True,
        )
    env = dict(**__import__("os").environ)
    env["TCP_PERSISTENCE_ENABLED"] = "false"
    env["PYTHONPATH"] = str(ROOT)
    env.setdefault("DATABASE_URL", "postgresql://jacksparrow:local@127.0.0.1:5432/trading_agent")
    env.setdefault("DELTA_EXCHANGE_API_KEY", "colab-research-placeholder")
    env.setdefault("DELTA_EXCHANGE_API_SECRET", "colab-research-placeholder")
    cmd = [
        sys.executable,
        "-m",
        "research.swinging.tcp_optimize",
        "--stage",
        "breakout",
        "--trials",
        "80",
        "--top-k",
        "8",
        "--split-manifest",
        "data/swinging/reports/v2_sim_corrected/tcp_split_manifest.json",
        "--out-dir",
        "data/swinging/optimization/v2_stage_breakout",
        "--data-root",
        "data/swinging",
        "--min-trades-train",
        "8",
        "--min-trades-val",
        "2",
        "--dd-penalty",
        "0.25",
    ]
    subprocess.run(cmd, cwd=ROOT, env=env, check=True)
    out_zip = CONTENT / "v2_stage_breakout.zip"
    out_dir = ROOT / "data" / "swinging" / "optimization" / "v2_stage_breakout"
    shutil.make_archive(str(out_zip.with_suffix("")), "zip", out_dir)
    print(f"Wrote {out_zip}")


if __name__ == "__main__":
    main()