import asyncio
from typing import List

from pydantic import ValidationError
from vaan.config import settings
from vaan.utils.redis_queue import AsyncRedisStreamQueue, StreamQueueMessage
from vaan.llm_worker.llm import llm_analysis
from vaan.messages import LLMJobMessage
from vaan.llm_worker.prompts import (
    LLM_VIDEO_ANALYSIS_PROMPT as prompt,
    VideoAnalysisResultList,
)
from vaan.llm_worker.webhook import send_webhook_with_retry
import traceback
import logging
import uuid
from collections import defaultdict

logger = logging.getLogger(__name__)

NUM_ACTIVE_STREAMS = settings.num_active_llm_streams_per_worker
INGESTION_TIMEOUT = settings.ingestion_timeout


class LLMAnalysisWorker:
    """Consumes stream jobs from Redis Streams and starts ffmpeg segmenters."""

    def __init__(self) -> None:
        redis_url = settings.redis_url
        llm_stream_name = settings.llm_job_stream
        llm_group_name = settings.llm_job_group
        consumer_name = f"{llm_group_name}-{uuid.uuid4().hex[:8]}"
        self.in_progress_tasks = set()
        self.stream_detection_history = defaultdict(list)

        self.queue = AsyncRedisStreamQueue(
            redis_url=redis_url,
            stream_name=llm_stream_name,
            group_name=llm_group_name,
            consumer_name=consumer_name,
            create_consumer_group=True,
            group_start_id="0-0",
        )

    async def run_forever(self) -> None:
        while True:
            print(f"In progress tasks: {self.in_progress_tasks}")
            if len(self.in_progress_tasks) >= NUM_ACTIVE_STREAMS:
                await asyncio.sleep(0.1)
                continue

            num_to_dequeue = min(NUM_ACTIVE_STREAMS - len(self.in_progress_tasks), 10)
            logger.info(f"Dequeuing {num_to_dequeue} messages from stream queue")
            messages = await self.queue.dequeue(count=num_to_dequeue, block_ms=5000)
            print(f"Dequeued messages: {messages}")
            if not messages:
                continue
            logger.info(f"Dequeued {len(messages)} messages from stream queue")
            for message in messages:
                self.in_progress_tasks.add(message.message_id)
                asyncio.create_task(self._handle_message(message))
                await self.queue.ack(message.message_id)

    def parse_llm_analysis_result(self, result: dict) -> VideoAnalysisResultList:
        try:
            response_content = (
                result.get("choices", [{}])[0].get("message", {}).get("content", "")
            )
            result = VideoAnalysisResultList.model_validate_json(response_content)
            return result
        except ValidationError as e:
            # TODO: manualy parse the response content into a VideoAnalysisResultList
            print(f"Error validating response: {e}")
            logger.error(f"Error validating response: {e}")
            raise ValueError(f"Error validating response: {e}")
        return None

    async def send_webhook(
        self, webhook_urls: List[str], message: str, chunk_presigned_urls: List[str]
    ) -> None:
        tasks = [
            send_webhook_with_retry(url, message, chunk_presigned_urls)
            for url in webhook_urls
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        failures = 0
        for url, result in zip(webhook_urls, results):
            if isinstance(result, Exception):
                failures += 1
                logger.error("Webhook failed for %s: %s", url, result, exc_info=result)

        if failures:
            logger.error(
                "Webhook delivery failed for %d/%d URLs", failures, len(webhook_urls)
            )

    async def _handle_message(self, message: StreamQueueMessage) -> None:
        payload = LLMJobMessage.model_validate(message.payload)
        chunk_presigned_urls = payload.chunk_presigned_urls
        trigger_queries = payload.trigger_queries
        webhook_urls = payload.webhook_urls
        stream_id = payload.stream_id
        try:
            for query in trigger_queries:
                result = await llm_analysis(
                    prompt,
                    query,
                    VideoAnalysisResultList,
                    chunk_presigned_urls,
                    self.stream_detection_history.get(stream_id, []),
                )
                parsed_result = self.parse_llm_analysis_result(result)
                self.stream_detection_history[stream_id].append(parsed_result)

                if parsed_result.is_action_detected and webhook_urls:
                    asyncio.create_task(
                        self.send_webhook(
                            webhook_urls, parsed_result, chunk_presigned_urls
                        )
                    )
        except Exception:
            logger.error("LLM analysis error:\n" + traceback.format_exc())
        finally:
            logger.info(f"Setting task done for message {message.message_id}")
            self.in_progress_tasks.discard(message.message_id)


if __name__ == "__main__":
    asyncio.run(LLMAnalysisWorker().run_forever())
