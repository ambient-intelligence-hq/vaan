import os
import time
import asyncio
from typing import List
from typing import Optional
from vaan.config import settings
from vaan.utils.redis_queue import AsyncRedisStreamQueue, StreamQueueMessage
from vaan.utils.s3 import s3_client
from vaan.stream_worker.stream import start_rtsp_segmenter, wait_until_video_ready
from vaan.stream_worker.screener import screen_chunk
from vaan.messages import LLMJobMessage, StreamJobMessage
from functools import partial

import traceback
import logging
import uuid

logger = logging.getLogger(__name__)

NUM_ACTIVE_STREAMS = settings.num_active_streams_per_worker
INGESTION_TIMEOUT = settings.ingestion_timeout
SEGMENTER_STARTUP_GRACE_SECONDS = 2.0


class StreamProcessWorker:
    """Consumes stream jobs from Redis Streams and starts ffmpeg segmenters."""

    def __init__(self) -> None:
        redis_url = settings.redis_url
        stream_name = settings.stream_job_stream
        llm_stream_name = settings.llm_job_stream
        group_name = settings.stream_job_group
        llm_group_name = settings.llm_job_group
        consumer_name = f"{group_name}-{uuid.uuid4().hex[:8]}"
        self.in_progress_tasks = set()

        self.stream_tmp_dir = settings.stream_tmp_dir
        self.queue = AsyncRedisStreamQueue(
            redis_url=redis_url,
            stream_name=stream_name,
            group_name=group_name,
            consumer_name=consumer_name,
            create_consumer_group=True,
            group_start_id="0-0",
        )
        self.llm_queue = AsyncRedisStreamQueue(
            redis_url=redis_url,
            stream_name=llm_stream_name,
            group_name=llm_group_name,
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
            print(f"Dequeued {len(messages)} messages from stream queue")
            if not messages:
                continue
            logger.info(f"Dequeued {len(messages)} messages from stream queue")
            for message in messages:
                try:
                    self.in_progress_tasks.add(message.message_id)
                    asyncio.create_task(self._handle_message(message))
                except Exception:
                    logger.error("Error handling message:\n" + traceback.format_exc())
                    pass
                finally:
                    await self.queue.ack(message.message_id)

            await asyncio.sleep(0.1)

    def _delete_if_exists(self, path: str) -> None:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass

    # TODO: upload neighboring chunks to s3
    async def handle_selected_chunks(
        self,
        message_id: str,
        stream_id: str,
        chunk_path: str,
        context_chunks: List[str],
        selected_queries: List[str],
        selected_thresholds: List[float],
        webhook_urls: Optional[List[str]] = None,
    ) -> None:

        try:
            print(f"Handling selected chunks for message {message_id}")
            upload_result = await asyncio.to_thread(
                s3_client.upload_chunks_to_s3,
                context_chunks + [chunk_path],
                stream_id,
                generate_presigned_url=True,
            )
            # enqueue the message for llm analysis
            message = LLMJobMessage(
                stream_id=stream_id,
                chunk_paths=[chunk["url"] for chunk in upload_result],
                chunk_presigned_urls=[
                    chunk["presigned_url"] for chunk in upload_result
                ],
                trigger_queries=selected_queries,
                thresholds=selected_thresholds,
                webhook_urls=webhook_urls,
            )
            message_dict = message.model_dump()

            await self.llm_queue.enqueue(message_dict)
            print(f"Enqueued message for llm analysis: {message_dict}")
            # print(f"Deleting {len([chunk_path, *context_chunks])} chunks: {[chunk_path, *context_chunks]}")
            # await asyncio.gather(
            #     *(asyncio.to_thread(self._delete_if_exists, p) for p in [chunk_path, *context_chunks])
            # )

        except Exception:
            logger.error("Error handling selected chunks:\n" + traceback.format_exc())

    # TODO: update status in db to failed for the stream
    def _on_done_screening_loop_cb(self, task: asyncio.Task, message_id: str):
        try:
            exc = (
                task.exception()
            )  # reads exception if any (prevents "never retrieved")
        except Exception as e:
            logger.error(
                f"[StreamProcessWorker] task {task.get_name()}: error retrieving exception: {e}"
            )

        if exc:
            logger.exception(
                f"[StreamProcessWorker] task {task.get_name()} crashed", exc_info=exc
            )
            self.in_progress_tasks.discard(message_id)

        else:
            # if you care about return value:
            try:
                result = task.result()
                logger.info(
                    f"[StreamProcessWorker] task {task.get_name()} finished: {result}"
                )
            except Exception:
                logger.exception(
                    f"[StreamProcessWorker] task {task.get_name()}: error retrieving result"
                )
            finally:
                self.in_progress_tasks.discard(message_id)

    async def _action_screening_loop(
        self,
        message_id: str,
        stream_id: str,
        out_dir: str,
        trigger_queries: List[str],
        thresholds: List[float],
        webhook_urls: Optional[List[str]] = None,
    ) -> None:

        last_heartbeat = time.time()
        previous_chunks_lookback = settings.llm_context_chunk_lookback or 0
        seen_chunks: List[str] = []
        selected_chunks: List[str] = []

        while True:
            now = time.time()
            if now - last_heartbeat > INGESTION_TIMEOUT:
                logger.info(
                    f"[StreamProcessWorker._action_screening_loop] Ingestion stopped for stream {stream_id} due to inactivity"
                )
                self.in_progress_tasks.discard(message_id)
                break

            files = sorted(os.listdir(out_dir))

            if not files:
                await asyncio.sleep(0.1)
                continue

            for name in files:
                if not name.endswith(".mp4"):
                    await asyncio.sleep(0.1)
                    continue

                path = os.path.join(out_dir, name)
                if path in seen_chunks:
                    continue

                try:
                    # ensure ffmpeg is done writing the file (avoid partial MP4 reads)
                    try:
                        wait_until_video_ready(path)
                    except TimeoutError:
                        # try again on the next poll cycle
                        continue

                    last_heartbeat = now
                    print(f"Screening chunk {path} with trigger queries")
                    results = await screen_chunk(path, trigger_queries)
                    seen_chunks.append(path)

                    selected_queries = []
                    selected_thresholds = []
                    context_chunks = []
                    for i, result in enumerate(results.get("data", [])):
                        print(f"Result {i}: {result.get('score')} > {thresholds[i]}")
                        if result.get("score") > thresholds[i]:
                            selected_queries.append(trigger_queries[i])
                            selected_thresholds.append(thresholds[i])
                            if previous_chunks_lookback > 0:
                                context_chunks.extend(
                                    seen_chunks[-(previous_chunks_lookback + 1) : -1]
                                )
                            print(f"LLM Context chunks: {[path] + context_chunks}")
                            selected_chunks.extend([path] + context_chunks)

                    if selected_queries:
                        print(
                            f"Selected chunks for llm analysis: {[path] + context_chunks}"
                        )
                        asyncio.create_task(
                            self.handle_selected_chunks(
                                message_id,
                                stream_id,
                                path,
                                context_chunks,
                                selected_queries,
                                selected_thresholds,
                                webhook_urls,
                            )
                        )
                        logger.info(
                            f"Chunk {path} is relevant to queries {selected_queries}, score: {selected_thresholds}. Enqueued message with ID: {message_id}"
                        )

                    beyond_context_chunks = seen_chunks[
                        : -(previous_chunks_lookback + 1)
                    ]  # remaining chunks before the current chunk + context chunks
                    beyond_context_unselected_chunks = set(
                        beyond_context_chunks
                    ).difference(
                        selected_chunks
                    )  # chunks that are not selected thus far and not in the context
                    await asyncio.gather(
                        *(
                            asyncio.to_thread(self._delete_if_exists, p)
                            for p in beyond_context_unselected_chunks
                        )
                    )
                    for chunk in beyond_context_unselected_chunks:
                        seen_chunks.remove(chunk)

                except Exception:
                    logger.error("Ingest loop error:\n" + traceback.format_exc())

    async def _handle_message(self, message: StreamQueueMessage) -> None:

        message_id = message.message_id

        payload = StreamJobMessage.model_validate(message.payload)
        stream_id = payload.stream_id
        out_dir = os.path.join(self.stream_tmp_dir, stream_id)
        os.makedirs(out_dir, exist_ok=True)
        trigger_queries = payload.trigger_queries
        thresholds = payload.thresholds
        webhook_urls = payload.webhook_urls
        video_target_width = payload.video_target_width
        video_target_height = payload.video_target_height
        num_retries = 0
        MAX_RETRIES = settings.stream_segmenter_max_retries
        proc = None

        try:
            while num_retries < MAX_RETRIES:
                try:
                    proc = start_rtsp_segmenter(
                        rtsp_url=payload.rtsp_url,
                        out_dir=out_dir,
                        chunk_seconds=int(payload.chunk_seconds),
                        fps=15,
                        target_width=video_target_width
                        or settings.stream_chunk_target_width,
                        target_height=video_target_height
                        or settings.stream_chunk_target_height,
                    )
                    logger.info(
                        f"[StreamProcessWorker] Started segmenter for stream {stream_id} on process {proc.pid}"
                    )

                    # ffmpeg can return a process immediately and then exit right away
                    # (e.g., RTSP DESCRIBE 404). Treat quick exits as startup failures.
                    await asyncio.sleep(SEGMENTER_STARTUP_GRACE_SECONDS)
                    return_code = proc.poll()
                    if return_code is not None:
                        num_retries += 1
                        logger.warning(
                            f"[StreamProcessWorker] Segmenter exited during startup for stream {stream_id} "
                            f"(attempt {num_retries}/{MAX_RETRIES}, rc={return_code})"
                        )
                        proc = None
                        await asyncio.sleep(1)
                        continue
                    break
                except Exception as e:
                    num_retries += 1
                    await asyncio.sleep(1)
                    logger.debug(
                        f"[StreamProcessWorker] Error starting segmenter for stream {stream_id} after {num_retries} retries: {e}"
                    )
                    continue
            if num_retries >= MAX_RETRIES:
                # TODO: update status in db to failed for the stream
                logger.error(
                    f"[StreamProcessWorker] Error starting segmenter for stream {stream_id} after {MAX_RETRIES} retries"
                )
                self.in_progress_tasks.discard(message_id)
                if proc:
                    proc.terminate()
                    proc.wait()
                    proc = None
                return None

            if proc:
                screening_task = asyncio.create_task(
                    self._action_screening_loop(
                        message_id,
                        stream_id,
                        out_dir,
                        trigger_queries,
                        thresholds,
                        webhook_urls,
                    )
                )
                screening_task.add_done_callback(
                    partial(self._on_done_screening_loop_cb, message_id=message_id)
                )
        except Exception as e:
            logger.error(
                f"[StreamProcessWorker] Error handling message {message_id}: {e}"
            )
            self.in_progress_tasks.discard(message_id)
            if proc:
                proc.terminate()
                proc.wait()
            return None
        finally:
            logger.debug(f"[StreamProcessWorker] Acknowledging message {message_id}")
        return proc


if __name__ == "__main__":
    asyncio.run(StreamProcessWorker().run_forever())
