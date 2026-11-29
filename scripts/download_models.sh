#!/usr/bin/env bash
# Downloads the offline models SARAS needs (about 200 MB total):
#   - Vosk small English (Indian) + Hindi models (wake word + offline speech)
#   - Piper voices: English + Hindi
#   - Face detection + recognition (for the webcam)
set -euo pipefail
cd "$(dirname "$0")/../models"

PIPER_BASE=https://huggingface.co/rhasspy/piper-voices/resolve/main

get_vosk () {  # $1 = model name
  if [ ! -d "$1" ]; then
    echo ">> Downloading Vosk model $1..."
    curl -L --fail -o "$1.zip" "https://alphacephei.com/vosk/models/$1.zip"
    unzip -q "$1.zip" && rm "$1.zip"
  fi
}
get_vosk vosk-model-small-en-in-0.4   # English (Indian accent)
get_vosk vosk-model-small-hi-0.22     # Hindi

get_voice () {  # $1 = path inside piper-voices repo, $2 = file name
  if [ ! -f "$2.onnx" ]; then
    echo ">> Downloading voice $2..."
    curl -L --fail -o "$2.onnx" "$PIPER_BASE/$1/$2.onnx"
    curl -L --fail -o "$2.onnx.json" "$PIPER_BASE/$1/$2.onnx.json"
  fi
}
get_voice en/en_US/ryan/medium en_US-ryan-medium
get_voice hi/hi_IN/pratham/medium hi_IN-pratham-medium

# Face recognition (OpenCV YuNet + SFace)
get_file () {  # $1 = url, $2 = file name
  [ -f "$2" ] || { echo ">> Downloading $2..."; curl -L --fail -o "$2" "$1"; }
}
get_file https://huggingface.co/opencv/face_detection_yunet/resolve/main/face_detection_yunet_2023mar.onnx face_detection_yunet_2023mar.onnx
get_file https://huggingface.co/opencv/face_recognition_sface/resolve/main/face_recognition_sface_2021dec.onnx face_recognition_sface_2021dec.onnx

echo ">> Models ready:"
ls -lh
