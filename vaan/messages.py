from pydantic import BaseModel
from typing import List, Optional


class LLMJobMessage(BaseModel):
    stream_id: str
    chunk_paths: List[str]
    chunk_presigned_urls: List[str]
    trigger_queries: List[str]
    thresholds: List[float]
    webhook_urls: Optional[List[str]] = None


class StreamJobMessage(BaseModel):
    stream_id: str
    tenant_id: Optional[str] = None
    rtsp_url: str
    name: str
    chunk_seconds: int
    trigger_queries: List[str]
    thresholds: List[float]
    webhook_urls: Optional[List[str]] = None
    fps: int
    video_target_width: Optional[int] = None
    video_target_height: Optional[int] = None
    status: str
