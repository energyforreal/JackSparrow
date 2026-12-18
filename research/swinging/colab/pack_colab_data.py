"""Build jacksparrow_colab_data.zip with POSIX paths."""

from __future__ import annotations

import zipfile
from pathlib import Path


def main() -> None:
    root = Path(__file__).resolve().parents[3]
    data = root / "data" / "swinging"
    out_zip = root / "jacksparrow_colab_data.zip"
    if out_zip.is_file():
        out_zip.unlink()

    paths: list[Path] = []
    for res in ("5m", "15m", "1h", "4h"):
        p = data / "BTCUSD" / res / "ohlcv.parquet"
        if not p.is_file():
            raise SystemExit(f"Missing {p}")
        paths.append(p)

    fund = data / "BTCUSD" / "funding" / "funding.parquet"
    if fund.is_file():
        paths.append(fund)

    manifest = data / "reports" / "v2_sim_corrected" / "tcp_split_manifest.json"
    if not manifest.is_file():
        raise SystemExit(f"Missing {manifest}")
    paths.append(manifest)

    swing = data
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for p in paths:
            rel = p.relative_to(swing).as_posix()
            archive.write(p, rel)

    with zipfile.ZipFile(out_zip, "r") as archive:
        bad = [n for n in archive.namelist() if "\\" in n]
        if bad:
            raise SystemExit(f"zip has backslash paths: {bad}")
        archive.testzip()
    print(f"Created {out_zip}")


if __name__ == "__main__":
    main()