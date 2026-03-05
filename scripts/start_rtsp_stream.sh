"""
To start mediamtx, run:
docker run -d --name mediamtx -p 8554:8554 ghcr.io/bluenviron/mediamtx:latest

or

wget https://github.com/bluenviron/mediamtx/releases/download/v1.15.6/mediamtx_v1.15.6_linux_amd64.tar.gz
tar -xzf mediamtx_v1.15.6_linux_amd64.tar.gz
./mediamtx
"""



VIDEO_PATH="/Users/logesh/Downloads/videoplayback.mp4"



# check mediamtx running on port 8554
if ! netstat -tuln | grep -q ':8554\s'; then
    echo "mediamtx is not running on port 8554, starting it"
  # download mediamtx if , SETUP_MEDIAMTX=1 , run mediamtx in background
    echo "Setting up mediamtx"
    wget https://github.com/bluenviron/mediamtx/releases/download/v1.15.6/mediamtx_v1.15.6_linux_amd64.tar.gz &
    tar -xzf mediamtx_v1.15.6_linux_amd64.tar.gz
    ./mediamtx > /dev/null 2>&1 &
    echo "mediamtx started"
fi

ffmpeg -re -stream_loop -1 -i $VIDEO_PATH \
  -c:v libx264 -preset veryfast -tune zerolatency -pix_fmt yuv420p \
  -g 60 -keyint_min 60 -sc_threshold 0 \
  -c:a aac -ar 48000 -b:a 128k \
  -f rtsp rtsp://localhost:8554/test


# to stream without re-encoding, run:
# ffmpeg -re -stream_loop -1 -i $VIDEO_PATH \
#   -c:v copy -c:a copy \
#   -f rtsp rtsp://localhost:8554/test
