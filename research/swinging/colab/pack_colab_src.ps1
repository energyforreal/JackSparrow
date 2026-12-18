# Minimal source tree for Colab (POSIX zip paths for Linux unzip).
$ErrorActionPreference = "Stop"
$Py = Join-Path $PSScriptRoot "pack_colab_src.py"
python $Py