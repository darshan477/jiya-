#!/usr/bin/env bash
set -euo pipefail

DEVICE="${1:-CU126}"
if [ ! -d "GPT-SoVITS" ]; then
  git clone https://github.com/RVC-Boss/GPT-SoVITS.git
fi

cd GPT-SoVITS
if command -v conda >/dev/null 2>&1; then
  eval "$(conda shell.bash hook)"
  conda create -y -n GPTSoVits python=3.10 || true
  conda activate GPTSoVits
fi

bash install.sh --device "${DEVICE}" --source HF
echo "Done. Start server with: python api_v2.py -a 127.0.0.1 -p 9880 -c GPT_SoVITS/configs/tts_infer.yaml"
