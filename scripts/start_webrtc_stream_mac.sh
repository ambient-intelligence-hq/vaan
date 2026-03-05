#!/usr/bin/env bash
set -euo pipefail

# Usage:
#   VIDEO_PATH=/path/to/video.mp4 ./start_webrtc_stream_mac.sh
#   START_TIME=HH:MM:SS VIDEO_PATH=/path/to/video.mp4 ./start_webrtc_stream_mac.sh
# Optional:
#   WHIP_URL=http://localhost:8889/test/whip ./start_webrtc_stream_mac.sh
#   MEDIAMTX_VERSION=v1.15.6 ./start_webrtc_stream_mac.sh
#   INCLUDE_AUDIO=1 ./start_webrtc_stream_mac.sh

VIDEO_PATH="${VIDEO_PATH:-/Users/logesh/Downloads/videoplayback.mp4}"
MEDIAMTX_VERSION="${MEDIAMTX_VERSION:-v1.15.6}"
WHIP_URL="${WHIP_URL:-http://localhost:8889/test/whip}"
START_TIME="${START_TIME:-00:00:00}"
INCLUDE_AUDIO="${INCLUDE_AUDIO:-0}"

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

# mac-compatible check for a listening process on 8889 (WHIP/WebRTC)
if ! lsof -iTCP:8889 -sTCP:LISTEN >/dev/null 2>&1; then
  echo "mediamtx is not running on port 8889, starting it"
  start_mediamtx
  sleep 1
fi

stream_path="$(echo "$WHIP_URL" | sed -E 's#^https?://[^/]+/##' | sed -E 's#/(whip|whep)$##')"
rtsp_url="rtsp://localhost:8554/${stream_path}"

echo "Publishing WebRTC (WHIP) stream to $WHIP_URL from $VIDEO_PATH"
echo "Submit this RTSP URL to your stream worker/API: $rtsp_url"

if [ "$INCLUDE_AUDIO" = "1" ]; then
  # WebRTC requires Opus for audio.
  ffmpeg -re -stream_loop -1 -ss "$START_TIME" -i "$VIDEO_PATH" \
    -c:v libx264 -preset veryfast -tune zerolatency -pix_fmt yuv420p \
    -profile:v baseline -level 3.1 -bf 0 \
    -g 60 -keyint_min 60 -sc_threshold 0 \
    -c:a libopus -ar 48000 -ac 2 -b:a 128k \
    -f whip "$WHIP_URL"
else
  # Default to video-only for maximum compatibility.
  ffmpeg -re -stream_loop -1 -ss "$START_TIME" -i "$VIDEO_PATH" \
    -c:v libx264 -preset veryfast -tune zerolatency -pix_fmt yuv420p \
    -profile:v baseline -level 3.1 -bf 0 \
    -g 60 -keyint_min 60 -sc_threshold 0 \
    -an \
    -f whip "$WHIP_URL"
fi
