from pathlib import Path
import os

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import httpx
from fastapi import Request
from fastapi.responses import JSONResponse

STATIC_DIR = Path(__file__).parent / "static"
VAAN_API_BASE = os.getenv("VAAN_API_BASE", "http://localhost:8000").rstrip("/")

app = FastAPI(title="vaan-demo")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
async def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/api/streams/submit")
async def submit_proxy(request: Request):
    payload = await request.json()
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.post(f"{VAAN_API_BASE}/streams/submit", json=payload)
    return JSONResponse(status_code=response.status_code, content=response.json())


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("vaan.demo_service.app:app", host="0.0.0.0", port=8010, reload=True)
