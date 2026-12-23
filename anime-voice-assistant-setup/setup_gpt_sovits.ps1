param(
  [string]$Device = "CU126"
)

if (-not (Test-Path "GPT-SoVITS")) {
  git clone https://github.com/RVC-Boss/GPT-SoVITS.git
}

Set-Location "GPT-SoVITS"
if (Get-Command conda -ErrorAction SilentlyContinue) {
  conda create -y -n GPTSoVits python=3.10
  conda activate GPTSoVits
}

./install.ps1 -Device $Device -Source HF
Write-Host "Done. Start server with: python api_v2.py -a 127.0.0.1 -p 9880 -c GPT_SoVITS/configs/tts_infer.yaml"
