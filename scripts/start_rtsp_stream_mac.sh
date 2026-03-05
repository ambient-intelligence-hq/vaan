#!/usr/bin/env bash
set -euo pipefail

# Usage:
#   VIDEO_PATH=/path/to/video.mp4 ./start_rtsp_stream_mac.sh
#   START_TIME=HH:MM:SS VIDEO_PATH=/path/to/video.mp4 ./start_rtsp_stream_mac.sh
# Optional:
#   MEDIAMTX_VERSION=v1.15.6 ./start_rtsp_stream_mac.sh

VIDEO_PATH="${VIDEO_PATH:-/Users/logesh/Downloads/videoplayback.mp4}"
MEDIAMTX_VERSION="${MEDIAMTX_VERSION:-v1.15.6}"
RTSP_URL="${RTSP_URL:-rtsp://localhost:8554/test}"
START_TIME="${START_TIME:-00:00:00}"

if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "ffmpeg not found. Install with: brew install ffmpeg"
  exit 1
fi

if [ ! -f "$VIDEO_PATH" ]; then
  echo "VIDEO_PATH not found: $VIDEO_PATH"
  exit 1
fi

start_mediamtx() {
  if command -v mediamtx >/dev/null 2>&1; then
    echo "Starting mediamtx from PATH"
    mediamtx >/dev/null 2>&1 &
    return
  fi

  local arch
  arch="$(uname -m)"
  local tar_name
  if [ "$arch" = "arm64" ]; then
    tar_name="mediamtx_${MEDIAMTX_VERSION}_darwin_arm64.tar.gz"
  else
    tar_name="mediamtx_${MEDIAMTX_VERSION}_darwin_amd64.tar.gz"
  fi

  echo "Downloading $tar_name"
  curl -fL -o "$tar_name" \
    "https://github.com/bluenviron/mediamtx/releases/download/${MEDIAMTX_VERSION}/${tar_name}"
  tar -xzf "$tar_name"
  ./mediamtx >/dev/null 2>&1 &
}

# mac-compatible check for a listening process on 8554
if ! lsof -iTCP:8554 -sTCP:LISTEN >/dev/null 2>&1; then
  echo "mediamtx is not running on port 8554, starting it"
  start_mediamtx
  sleep 1
fi

echo "Publishing RTSP stream to $RTSP_URL from $VIDEO_PATH"
ffmpeg -re -stream_loop -1 -ss "$START_TIME" -i "$VIDEO_PATH" \
  -c:v libx264 -preset veryfast -tune zerolatency -pix_fmt yuv420p \
  -g 60 -keyint_min 60 -sc_threshold 0 \
  -c:a aac -ar 48000 -b:a 128k \
  -f rtsp "$RTSP_URL"

# To stream without re-encoding:
# ffmpeg -re -stream_loop -1 -i "$VIDEO_PATH" \
#   -c:v copy -c:a copy \
#   -f rtsp "$RTSP_URL"
