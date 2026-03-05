# Reranker Service (Modal Deployment Guide)

This directory contains a Modal-deployed vLLM service used by the stream worker for video screening.

Implementation files:
- `vaan/reranker/service.py`
- `vaan/reranker/config.yaml`
- `vaan/reranker/qwen3_reranker.jinja`

The app is deployed as a Modal web service and serves scoring requests at:
- `POST /v1/score`

## 1) Prerequisites

1. A Modal account: https://modal.com
2. Python 3.11+ locally
3. This repository checked out locally
4. Optional but recommended: a Hugging Face token (`HF_TOKEN`) for model pulls

## 2) Install Modal CLI and authenticate

From repo root:

```bash
python -m pip install -U modal
modal setup
```

`modal setup` opens a browser for authentication and stores credentials locally.

Verify:

```bash
modal profile current
```

## 3) Create required Modal secrets

`service.py` expects Modal secrets listed in `config.yaml`:
- `vllm-api-key`
- `huggingface-secret`

Create them once:

```bash
modal secret create vllm-api-key VLLM_API_KEY="replace-with-a-strong-token"
modal secret create huggingface-secret HF_TOKEN="hf_xxx"
```

Notes:
- `VLLM_API_KEY` is required by the service and must match what clients send as `Authorization: Bearer ...`.
- If your model access does not require HF auth, you can still keep `HF_TOKEN` configured to avoid pull issues.

## 4) Review deployment config (optional)

Inspect and tune `vaan/reranker/config.yaml` before deploy:
- `service.gpu`: GPU type (default `A10`)
- `service.max_concurrent_requests`
- `service.scaledown_window`
- `service.min_containers`, `service.max_containers`
- `model.name`, `model.revision`

For first deploy, defaults are fine.

## 5) Deploy the service

From repo root:

```bash
make deploy-reranker
```

Equivalent direct command:

```bash
modal deploy vaan/reranker/service.py
```

After deploy, Modal prints an app URL (for the `serve` function). Save it; you will use it as `SCREENER_BASE_URL`.

## 6) Smoke test the deployed endpoint

Use any small `.mp4` file from your machine.

```python
import base64
import json
import os
import urllib.request

BASE_URL = os.environ["SCREENER_BASE_URL"]  # e.g. https://<workspace>--reranker-service-serve.modal.run
API_KEY = os.environ["SCREENER_API_KEY"]    # should equal VLLM_API_KEY secret value
VIDEO_PATH = os.environ.get("VIDEO_PATH", "./cricket_video.mp4")

with open(VIDEO_PATH, "rb") as f:
    b64 = base64.b64encode(f.read()).decode("utf-8")

data_url = f"data:video/mp4;base64,{b64}"

payload = {
    "model": "Qwen/Qwen3-VL-Reranker-2B",
    "queries": ["person falling", "fire"],
    "documents": {
        "content": [
            {"type": "video_url", "video_url": {"url": data_url}},
            {"type": "video_url", "video_url": {"url": data_url}},
        ]
    },
    "mm_processor_kwargs": {},
}

req = urllib.request.Request(
    f"{BASE_URL}/v1/score",
    data=json.dumps(payload).encode("utf-8"),
    headers={
        "Content-Type": "application/json",
        "Authorization": f"Bearer {API_KEY}",
    },
    method="POST",
)
with urllib.request.urlopen(req, timeout=120) as resp:
    body = resp.read().decode("utf-8")
    print(resp.status)
    print(body[:1000])
```

Expected:
- HTTP `200`
- Response JSON containing `data` with scores.

## 7) Wire the service into this repository

Set these values in your root `.env`:

```bash
SCREENER_BASE_URL="https://<your-modal-url>"
SCREENER_API_KEY="<same-value-as-VLLM_API_KEY>"
SCREENER_MODEL="Qwen/Qwen3-VL-Reranker-2B"
```

Then run your app stack (`make up` or `make up-external`).

## 8) Observe, debug, and operate

Logs:

```bash
make deploy-reranker-logs
```

Open shell in running container:

```bash
make deploy-reranker-shell
```

Stop app:

```bash
make deploy-reranker-stop
```

Redeploy after changes:

```bash
make deploy-reranker
```

## Common issues

1. `401 Unauthorized`
- `SCREENER_API_KEY` does not match `VLLM_API_KEY` secret value.

2. Startup timeout / cold start issues
- Increase `service.startup_timeout` and `service.timeout` in `config.yaml`.
- Set `service.min_containers: 1` to keep a warm container.

3. Model pull failures
- Verify `HF_TOKEN` secret.
- Confirm model name/revision in `config.yaml` is accessible.

4. GPU capacity issues
- Switch `service.gpu` to a more available GPU type.
- Reduce concurrency or scale expectations.
