<h1 align="center">Vaan</h1>
<p align="center">
<a href="https://discord.gg/fdeCaGy5T4" target="_blank" rel="noopener noreferrer">
    <img src="https://img.shields.io/badge/Discord-Join%20Chat-5865F2?logo=discord&logoColor=white" alt="Discord">
  </a>
  <img src="https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python 3.11+">
  <a href="https://logeshumapathi.com/blog/2026/03/06/introducing-vaan.html" target="_blank" rel="noopener noreferrer">
    <img src="https://img.shields.io/badge/Blog-Introducing%20Vaan-yellow?style=flat&logo=ghost&logoColor=white" alt="Introducing Vaan blog post">
  </a>
  <img src="https://img.shields.io/badge/license-AGPL--3.0-blue.svg" alt="AGPL-3.0 License">
  
</p>


Vaan is a live video intelligence system. You describe what you care about in plain English, and Vaan continuously monitors long, always-on video streams to detect those events and send an alert the moment they happen (with the relevant clip).


The goal is simple: bring the power of multimodal LLMs to the real world—continuous, real-time video—and make it near real-time, cost-effective, and accessible to everyone.


The events can be complex too, like:
- Alert me when a person is falling down and does not get up for a while
- Alert me when santa places the gift in the christmas tree (yes — Santa can’t sneak past this one 😅)
- Alert me when a wildlife is eating my cat's food
- Alert me when a customer does checkout and leaves without collecting the items
- when an attempt to score a goal is blocked by the goalkeeper
- When my brand's logo is displayed on the screen
- Alert me when the TV is on but nobody’s in the room. (speaking of real-world problems 😄)

Learn more about the system , approach and the limitations in the [Introducing Vaan blog post](https://logeshumapathi.com/blog/2026/03/06/introducing-vaan.html).


Here is a demo of the system in action. This is a simulated live stream from a video of an entrance camera capturing an unfortunate event of an elderly couple falling down.The system alerts the fall with the relevant clip to a discord webhook.

<p align="center">
  <img src="./assets/elderly_falling_edited_v1.gif" width="800" alt="vaan analysis demo">
</p>

Direct link: [elderly_falling_edited_v1.mp4](https://pub-3d45716910b34ddaac4aced54197b940.r2.dev/videos/elderly_falling_edited_v1.mp4)

### Other demos

- [Baby falling down from the bed](https://pub-3d45716910b34ddaac4aced54197b940.r2.dev/videos/baby_falling_demo_edited.mp4)
- [Wildlife eating the cat's food](https://pub-3d45716910b34ddaac4aced54197b940.r2.dev/videos/fox_cat_demo_v3.mp4)
- [Alert when santa places the gift in the christmas tree](https://pub-3d45716910b34ddaac4aced54197b940.r2.dev/videos/santa_places_gift_edited_v1.mp4)
- [Alert on a car accident in Seattle](https://pub-3d45716910b34ddaac4aced54197b940.r2.dev/videos/seattle_car_accident_demo.mp4)


## Getting started:

1. The screener/reranker service uses a reranking model (`Qwen/Qwen3-VL-Reranker-2B`) to screen streaming chunks. The service is designed to be deployed on a serverless GPUs on modal.com. For first time setup of modal.com service, Follow the [instructions](vaan/reranker/README.md) to setup the service.

```bash
make deploy-reranker
```

2. Create local environment config.

```bash
cp .env.example .env
```

Set at least these values in `.env`:
- `SCREENER_BASE_URL` (Modal endpoint)
- `SCREENER_API_KEY`
- `LLM_API_KEY`
- `LLM_BASE_URL` (for example `https://openrouter.ai/api`)
- `S3_BUCKET`

3. Start services.

Option A: full local stack (Redis + MinIO + API + workers):

```bash
make up
```

Option B: external Redis/Object Storage (API + workers only):

```bash
make up-external
```

If using option B, ensure these `.env` values point to reachable external services:
- `REDIS_URL`
- `S3_ENDPOINT`
- `S3_BUCKET`
- `AWS_ACCESS_KEY_ID`
- `AWS_SECRET_ACCESS_KEY`

4. Make a test request.

```bash
curl -X POST http://localhost:8000/streams/submit \
  -H "Content-Type: application/json" \
  -d '{
    "name": "demo-stream",
    "rtsp_url": "rtsp://example.local/live",
    "trigger_queries": [
      {"query": "person falling", "threshold": 0.55},
      {"query": "fire", "threshold": 0.70}
    ],
    "webhook_urls": ["https://example.com/webhook"],
    "chunk_seconds": 10,
    "fps": 1
  }'
```

5. Check service logs.

```bash
make logs-api
make logs-stream
make logs-llm
```

6. (optional) start the Demo UI:

```bash
python -m vaan.demo_service.app
```

Open:
- `http://localhost:8010`

If the API is not on `http://localhost:8000`, set:

```bash
VAAN_API_BASE="http://<api-host>:<api-port>" python -m vaan.demo_service.app
```

Note: All the importat steps are available as make commands. Take a look at the [makefile](makefile) to get an idea of the original commands 


## Current architecture

The system processes live RTSP streams and emits webhook alerts when configured actions are detected.

![System architecture](assets/system_architecture.png)

## Processing flow

1. `POST /streams/submit` enqueues a `StreamJobMessage`.
2. `StreamProcessWorker` consumes stream jobs, segments the RTSP feed, and runs screening.
3. Matching chunks are uploaded to S3-compatible storage and enqueued as `LLMJobMessage`.
4. `LLMAnalysisWorker` performs LLM analysis on candidate chunks.
5. If action is detected, webhook callbacks are sent with retry support.


## Important instructions:

- This repository is not production ready yet. Even though we believe the system is scalable. We are working to improve the robustness of the overall system and to add the bells and whistles to make it production ready.

- We found that a threshold of 0.55 for the `Qwen/Qwen3-VL-Reranker-2B` model provides a good balance between precision and recall. However, the optimal threshold depends on your use case, so you may want to adjust it based on your requirements. We recommend starting with 0.55 and calibrating it using your own data.

- For the samples we tested, we found that the `Qwen/Qwen3-VL-Reranker-2B` has poor separability between positive and negative cases around `0.5` and `0.55`. We are working to improve this in our next iteration and have more robust screening capabilities. If you are not much worried about the latency and cost, you can try the `Qwen/Qwen3-VL-Reranker-8B` model for better screening capabilities.

- Our tests and demo are carried out with `gemini-3.1-pro-preview` and `gemini-3-flash-preview` models.


## Future directions

Some of the most exciting future directions are:

- Improve the screener model to achieve better separation between positive and negative examples, while making it more robust to variations in query phrasing, camera angle, and real-world noise.
- Move the screener closer to the source. Today, the screener is designed to run on serverless infrastructure on Modal, but over time we want it to run nearer to the camera — and eventually on-device where possible.
- Build systems that are more robust to the messiness of the real world. Real-world environments are noisy, ambiguous, and highly variable, and we want both the screening pipeline and the LLM layer to handle these variations more reliably.
- Create / curate a benchmark relevant to this problem to reliably evaluate the performance of the systems and future LLMs.
- System that can anticipate / predict events before they happen.

## Contributing

We understand that this is a highly sensitive problem, which is exactly why we believe in building it in public. If any of these directions are interesting to you, please feel free to contribute to the project or share your thoughts and feedback in github issues or join the discord channel [here](https://discord.gg/fdeCaGy5T4).

Discord channel: [https://discord.gg/fdeCaGy5T4](https://discord.gg/fdeCaGy5T4)
