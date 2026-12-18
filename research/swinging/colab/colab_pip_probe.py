"""One-off: print pip install failure on Colab VM."""
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path("/content/JackSparrow")
req = ROOT / "research" / "swinging" / "colab" / "requirements-colab-tcp.txt"
print("req exists", req.is_file(), req)
if not ROOT.is_dir() and Path("/content/jacksparrow_src.zip").is_file():
    ROOT.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile("/content/jacksparrow_src.zip") as z:
        z.extractall(ROOT)
pip = subprocess.run(
    [sys.executable, "-m", "pip", "install", "-r", str(req)],
    capture_output=True,
    text=True,
)
print("code", pip.returncode)
print("--- stderr ---")
print(pip.stderr[-12000:])
print("--- stdout ---")
print(pip.stdout[-4000:])