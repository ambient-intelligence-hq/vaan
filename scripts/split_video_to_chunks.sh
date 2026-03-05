set -e

video_paths=("data/falling.mp4" "data/videoplayback.mp4" "data/OcZeMOnLpTQ.mp4")
chunk_sizes=(4 10 4)
output_dir="${PWD}/data/chunks"
mkdir -p $output_dir

for i in "${!video_paths[@]}"; do
    video_path=${video_paths[$i]}
    chunk_size=${chunk_sizes[$i]}
    filename=$(basename $video_path .mp4)
    chunk_dir="${output_dir}/${filename}"
    mkdir -p $chunk_dir
    output_pattern="${chunk_dir}/chunk_%03d.mp4"
    ffmpeg -i $video_path -f segment -segment_time ${chunk_size} -c copy -reset_timestamps 1 -y $output_pattern
done