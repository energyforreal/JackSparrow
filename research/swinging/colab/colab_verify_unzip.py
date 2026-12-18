from pathlib import Path
import zipfile

CONTENT = Path("/content")
ROOT = CONTENT / "JackSparrow"
SRC = CONTENT / "jacksparrow_src.zip"
DATA = CONTENT / "jacksparrow_colab_data.zip"

print("zips", SRC.is_file(), DATA.is_file(), SRC.stat().st_size if SRC.is_file() else 0)
if SRC.is_file():
    with zipfile.ZipFile(SRC) as z:
        names = z.namelist()
        print("src entries", len(names))
        print("has req", any("requirements-colab-tcp" in n for n in names))
        print("sample", names[:8])

if ROOT.is_dir():
    req = ROOT / "research/swinging/colab/requirements-colab-tcp.txt"
    man = ROOT / "data/swinging/reports/v2_sim_corrected/tcp_split_manifest.json"
    print("on disk req", req.is_file(), "man", man.is_file())
    print("children", sorted(p.name for p in ROOT.iterdir())[:20])