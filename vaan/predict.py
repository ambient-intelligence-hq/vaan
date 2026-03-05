import os
import time
import torch
from typing import Any
import traceback
from vaan.config import settings
from processor.qwen3_vl_reranker import Qwen3VLReranker
from processor.qwen3_vl_embedding import Qwen3VLEmbedder
from stream import start_rtsp_segmenter, wait_until_video_ready
from llm import llm_analysis
from prompts import LLM_VIDEO_ANALYSIS_PROMPT, RERANKER_INSTRUCTION
import threading

# Poll for new completed chunks and embed them as they arrive (in a background thread,
# so you can keep running other notebook cells).
# Rolling in-memory index
rtsp_chunk_paths: list[str] = []
rtsp_chunk_embs: list[torch.Tensor] = []  # each is (D,) on CPU
stop_ingest = False

# LLM calls are heavy (base64 encode videos + network). If you trigger multiple chunks,
# spawning unbounded threads can starve the ingest loop. Limit concurrency here.
LLM_MAX_IN_FLIGHT = settings.llm_max_in_flight
_llm_slots = threading.BoundedSemaphore(value=max(1, LLM_MAX_IN_FLIGHT))


def _run_llm_analysis(
    prompt: str, query: str, chunk_paths: list[str], callback_function
):
    try:
        llm_analysis(prompt, query, chunk_paths, callback_function)
    except Exception:
        print("LLM analysis failed:\n" + traceback.format_exc(), flush=True)
    finally:
        try:
            _llm_slots.release()
        except ValueError:
            # should not happen, but don't crash if release count gets out of sync
            pass


def retriever_score(
    model: Qwen3VLEmbedder,
    query: str,
    chunk_path: str,
    instruction: str | None = None,
    fps: float = 1.0,
) -> dict[str, Any]:
    embeddings = model.process(
        [{"text": query}, {"instruction": instruction, "video": chunk_path, "fps": fps}]
    )  # (D,)
    score = float(embeddings[0] @ embeddings[1])
    return {"query": query, "chunk_path": chunk_path, "score": score}


def rerank_chunk_to_query(
    model: Qwen3VLReranker,
    query: str,
    chunk_path: str,
    instruction: str | None = None,
    fps: float = 1.0,
) -> dict[str, Any]:
    inputs = {
        "query": {"text": query},
        "documents": [{"video": chunk_path}],
        "fps": fps,
    }

    if instruction:
        inputs["instruction"] = instruction

    scores = model.process(inputs)
    return {"query": query, "chunk_path": chunk_path, "score": scores[0]}


def ingest_loop(
    model: Qwen3VLEmbedder | Qwen3VLReranker,
    query: str,
    instruction: str,
    num_previous_chunks_in_llm_analysis: int = 2,
):

    def callback_function(results):
        print(f"LLM analysis results: {results}", flush=True)

    # Track membership + stable order for "previous chunks"
    seen_set: set[str] = set()
    seen_list: list[str] = []
    last_heartbeat = 0.0
    while not stop_ingest:
        now = time.time()
        if now - last_heartbeat > 5.0:
            print(
                f"[ingest] alive. seen={len(seen_list)} llm_in_flight={LLM_MAX_IN_FLIGHT - _llm_slots._value}/{LLM_MAX_IN_FLIGHT}",
                flush=True,
            )
            last_heartbeat = now

        for name in sorted(os.listdir(OUT_DIR)):
            if not name.endswith(".mp4"):
                continue
            path = os.path.join(OUT_DIR, name)
            if path in seen_set:
                continue

            try:
                # ensure ffmpeg is done writing the file (avoid partial MP4 reads)
                try:
                    wait_until_video_ready(path)
                except TimeoutError:
                    # try again on the next poll cycle
                    continue

                seen_set.add(path)
                seen_list.append(path)

                # You can either embed+index chunks, or directly rerank each chunk vs a query.
                # results = rerank_chunk_to_query(query=query, chunk_path=path)
                if isinstance(model, Qwen3VLEmbedder):
                    results = retriever_score(
                        model, query=query, instruction=instruction, chunk_path=path
                    )
                else:
                    results = rerank_chunk_to_query(
                        model, query=query, instruction=instruction, chunk_path=path
                    )

                print(f"Reranker/Retriever score: {results}", flush=True)
                if results["score"] > 0.2:
                    print(
                        f"Chunk {path} is relevant to query {query}, score: {results['score']}. Scheduling LLM analysis...",
                        flush=True,
                    )
                    # Include the last N chunks *before* the current chunk
                    if num_previous_chunks_in_llm_analysis > 0:
                        prev = seen_list[
                            -(num_previous_chunks_in_llm_analysis + 1) : -1
                        ]
                    else:
                        prev = []
                    chunk_paths = prev + [path]

                    # Don't let LLM work starve ingest; skip if an LLM call is already running.
                    if _llm_slots.acquire(blocking=False):
                        threading.Thread(
                            target=_run_llm_analysis,
                            args=(
                                LLM_VIDEO_ANALYSIS_PROMPT,
                                query,
                                chunk_paths,
                                callback_function,
                            ),
                            daemon=True,
                        ).start()
                    else:
                        print("[ingest] LLM busy; skipping this trigger.", flush=True)
            except Exception:
                print("Ingest loop error:\n" + traceback.format_exc(), flush=True)

        time.sleep(0.5)


def start_ingest_loop(
    model: Qwen3VLEmbedder | Qwen3VLReranker,
    query: str,
    instruction: str,
    num_previous_chunks_in_llm_analysis: int = 2,
    restart: bool = True,
):
    global stop_ingest

    if restart:
        # stop any previous ingest loop using the shared flag
        stop_ingest = True
        time.sleep(0.75)
        stop_ingest = False

    ingest_thread = threading.Thread(
        target=ingest_loop,
        args=(model, query, instruction, num_previous_chunks_in_llm_analysis),
        daemon=False,
    )
    ingest_thread.start()
    print("Ingest thread started.", flush=True)
    return ingest_thread


if __name__ == "__main__":
    RTSP_URL = "rtsp://localhost:8554/test"
    EMBEDDER_MODEL_NAME_OR_PATH = "Qwen/Qwen3-VL-Embedding-8B"
    RERANKER_MODEL_NAME_OR_PATH = "Qwen/Qwen3-VL-Reranker-8B"
    OUT_DIR = "/workspace/vaan/notebooks/rtsp_chunks"
    CHUNK_SECONDS = 10

    # Initialize the Qwen3VLReranker model
    rerank_model = Qwen3VLReranker(model_name_or_path=RERANKER_MODEL_NAME_OR_PATH)

    # Start ffmpeg in the background (stop it via `proc.terminate()` / `proc.kill()`)
    proc = start_rtsp_segmenter(
        RTSP_URL,
        out_dir=OUT_DIR,
        chunk_seconds=CHUNK_SECONDS,
        reencode=True,  # set False if your stream has good keyframes and you want lower CPU
        fps=15,
    )
    print("ffmpeg pid:", proc.pid, flush=True)

    ingest_thread = start_ingest_loop(
        rerank_model,
        query="a batsman hitting a boundary",
        instruction=RERANKER_INSTRUCTION,
        num_previous_chunks_in_llm_analysis=2,
        restart=True,
    )

    # Keep the process alive so you can see thread output.
    # Stop cleanly with Ctrl-C.
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        print("Stopping ingest + ffmpeg...", flush=True)
        stop_ingest = True
        try:
            proc.terminate()
        except Exception:
            pass
        ingest_thread.join(timeout=5.0)
