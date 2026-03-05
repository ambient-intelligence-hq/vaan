set -e

OPENROUTER_API_KEY=$OPENROUTER_API_KEY
BASE_URL=${BASE_URL:-"https://openrouter.ai/api"}
MODEL=${MODEL:-"google/gemini-3-pro-preview"}

export OPENROUTER_API_KEY=$OPENROUTER_API_KEY
export BASE_URL=$BASE_URL
export MODEL=$MODEL
export LLM_MAX_IN_FLIGHT=2

PYTHONUNBUFFERED=1 PYTHONPATH=/workspace/llm-video-analysis python -u src/predict.py