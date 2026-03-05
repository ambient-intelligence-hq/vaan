from vaan.api_service.stream import stream_router
from fastapi import FastAPI
from vaan.config import settings
import logging

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s - %(message)s",
)

app = FastAPI(title="vaan-api", root_path=settings.vaan_api_root_path)


app.include_router(stream_router)


@app.get("/health")
async def health():
    return {"status": "ok"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
