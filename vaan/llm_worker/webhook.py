import logging
import tenacity
import json
import aiohttp
from typing import Any, Dict
from vaan.config import settings
from vaan.llm_worker.llm import is_retryable_exception
from vaan.llm_worker.prompts import VideoAnalysisResultList
from typing import List

logger = logging.getLogger(__name__)


@tenacity.retry(
    stop=tenacity.stop_after_attempt(settings.webhook_max_retries),
    wait=tenacity.wait_exponential(multiplier=1, min=4, max=10),
    retry=tenacity.retry_if_exception(is_retryable_exception),
)
async def send_webhook_with_retry(
    webhook_url: str, message: VideoAnalysisResultList, chunk_presigned_urls: List[str]
) -> None:
    async with aiohttp.ClientSession(
        timeout=aiohttp.ClientTimeout(total=settings.webhook_timeout)
    ) as session:
        formatted_message = format_message(message, webhook_url, chunk_presigned_urls)
        async with session.post(webhook_url, json=formatted_message) as response:
            response.raise_for_status()
            logger.info(f"Sent webhook to {webhook_url} with status {response.status}")


def format_message(
    message: VideoAnalysisResultList, webhook_url: str, chunk_presigned_urls: List[str]
) -> Dict[str, Any]:
    if "discord" in webhook_url:
        return discord_format_message(message, chunk_presigned_urls)
    else:
        return json_format_message(message)


def discord_format_message(
    message: VideoAnalysisResultList, chunk_presigned_urls: List[str]
) -> Dict[str, Any]:
    content = ""
    embeds = []
    for i, result in enumerate(message.results):
        if result.is_action_detected:
            content += f"**{result.title}**\n{result.analysis[:2000]}..."
            embeds.append(
                {
                    "title": result.title,
                    "description": f"Is this a continuation of the previous detection?: {result.is_continuation}...",
                    "url": chunk_presigned_urls[i],
                }
            )

    return {
        "content": content,
        "embeds": embeds,
    }


def json_format_message(message: VideoAnalysisResultList) -> Dict[str, Any]:
    return {
        "raw_content": message.model_dump_json(),
        "content": json.dumps(message.model_dump())[:1000],
    }
