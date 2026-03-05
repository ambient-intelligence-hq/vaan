import base64
from typing import List
import os
from vaan.config import settings
import aiohttp
import asyncio
from pydantic import BaseModel
import tenacity
from vaan.llm_worker.prompts import VideoAnalysisResultList
from datetime import datetime
from pathlib import Path
import logging

logger = logging.getLogger(__name__)

RETRYABLE_STATUS_CODES = {408, 409, 425, 429, 500, 502, 503, 504}


def is_retryable_exception(exc: BaseException) -> bool:
    if isinstance(exc, (aiohttp.ClientConnectionError, asyncio.TimeoutError)):
        return True
    if isinstance(exc, aiohttp.ClientResponseError):
        return exc.status in RETRYABLE_STATUS_CODES
    return False


def video_to_data_url(path: str, mime="video/mp4") -> str:
    with open(path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode("utf-8")
    return f"data:{mime};base64,{b64}"


def construct_payload(chunk_paths):
    payload = []
    for chunk_path in chunk_paths:
        # check if local file or s3 url
        if not os.path.exists(chunk_path) or chunk_path.startswith("http"):
            url = chunk_path
        else:
            url = video_to_data_url(chunk_path)

        payload.extend(
            [
                {
                    "type": "text",
                    "text": "Chunk ID: " + os.path.basename(chunk_path).split(".")[0],
                },
                {
                    "type": "video_url",
                    "video_url": {"url": url},
                },
            ]
        )

    return payload


def parse_chunk_timestamp(filepath: str) -> datetime:
    """Parse the timestamp embedded in a chunk filename.

    Expects filenames like: chunk_20260224_153045.mp4
    """
    try:
        prefix, time_pattern = settings.chunk_output_pattern.split("%", 1)
        time_pattern = "%" + time_pattern.strip()
        # remove extension from pattern
        time_pattern = time_pattern.split(".")[0]
        stem = Path(filepath).stem  # e.g. "chunk_20260224_153045"
        ts_part = stem.removeprefix(prefix)  # e.g. "20260224_153045"
        return datetime.strptime(ts_part, time_pattern)
    except ValueError as e:
        logger.error(f"Error parsing chunk timestamp: {e}")
        stem = Path(filepath).stem
        ts_part = stem.removeprefix(prefix)
        return ts_part


def construct_history_context(
    history: List[VideoAnalysisResultList], char_budget: int = 100000
) -> List[dict]:

    context = ""
    for result in history:
        is_action_detected = result.is_action_detected
        video_results = result.results
        if is_action_detected:
            for video_result in video_results:
                video_path = video_result.video_path
                timestamp = parse_chunk_timestamp(video_path)
                analysis = video_result.analysis
                _is_action_detected = video_result.is_action_detected
                context += "--------------------------------\n"
                context += f"Timestamp: {timestamp}\nAnalysis: {analysis}\nIs Action Detected: {_is_action_detected}\n"

    # keep last budget characters
    context = context[-char_budget:]
    return context


def get_provider_params(model: str, base_url: str) -> dict:
    if "gemini" in model.lower() and "openrouter" in base_url.lower():
        return {
            "provider": {
                "only": ["google-ai-studio"],
            },
        }
    return {}


@tenacity.retry(
    stop=tenacity.stop_after_attempt(3),
    wait=tenacity.wait_exponential(multiplier=1, min=4, max=10),
    retry=tenacity.retry_if_exception(is_retryable_exception),
)
async def llm_analysis(
    prompt: str,
    query: str,
    analysis_model: BaseModel,
    chunk_paths: List[str],
    history: List[VideoAnalysisResultList] = None,
) -> BaseModel:
    payload = construct_payload(chunk_paths)
    analysis_schema = analysis_model.model_json_schema()
    history_context = ""
    provider_params = get_provider_params(settings.llm_model, settings.llm_base_url)
    # print(payload)
    if history:
        history_context = construct_history_context(history)
    async with aiohttp.ClientSession(
        timeout=aiohttp.ClientTimeout(total=settings.llm_timeout)
    ) as session:
        async with session.post(
            f"{settings.llm_base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {settings.llm_api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": settings.llm_model,
                "messages": [
                    {"role": "system", "content": prompt},
                    {
                        "role": "user",
                        "content": f"History Context:\n\n{history_context}",
                    },
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": f"query: {query}"},
                            *payload,
                        ],
                    },
                ],
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {
                        "name": "video_analysis_result",
                        "strict": True,
                        "schema": analysis_schema,
                    },
                },
                "reasoning": {"enabled": True},
                **provider_params,
            },
        ) as response:
            response.raise_for_status()
            response_json = await response.json()
            return response_json


if __name__ == "__main__":
    import asyncio
    from vaan.llm_worker.prompts import (
        LLM_VIDEO_ANALYSIS_PROMPT,
        VideoAnalysisResultList,
    )
    from vaan.utils.s3 import get_s3_client
    from pydantic import ValidationError
    import time

    s3_client = get_s3_client()
    upload_result = s3_client.upload_chunks_to_s3(
        [
            "/Users/logesh/Downloads/s_fc882e325a15_chunks_chunk_20260215_010047.mp4",
            "/Users/logesh/Downloads/s_6fdcae344b57_chunks_chunk_20260220_125555.mp4",
            "/Users/logesh/Downloads/s_a3e83a66f96a_chunks_chunk_20260220_144931.mp4",
        ],
        "s_d30e03a329d0",
        generate_presigned_url=True,
    )
    print(f"Upload result: {upload_result}")
    presigned_urls = [chunk["presigned_url"] for chunk in upload_result]
    start_time = time.time()
    response_json = asyncio.run(
        llm_analysis(
            LLM_VIDEO_ANALYSIS_PROMPT,
            "Verify if the batsman has hit a boundary",
            VideoAnalysisResultList,
            presigned_urls,
        )
    )
    end_time = time.time()
    print(f"LLM analysis time: {end_time - start_time} seconds")
    response_content = (
        response_json.get("choices", [{}])[0].get("message", {}).get("content", "")
    )
    try:
        result = VideoAnalysisResultList.model_validate_json(response_content)
    except ValidationError as e:
        raise ValueError(f"Error validating response: {e}")

    print(f"LLM analysis result: {result}")
