import httpx
from fastapi import FastAPI, HTTPException
import json
from pathlib import Path
import os

app = FastAPI()

COMFYUI_URL = os.getenv(
    "COMFYUI_URL",
    "http://127.0.0.1:8188",
).rstrip("/")

@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/checks/comfyui")
async def check_comfyui():
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(
                f"{COMFYUI_URL}/system_stats"
            )
            response.raise_for_status()
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=503,
            detail="ComfyUI 연결 실패",
        ) from exc

    return {"status": "ok", "comfyui": "reachable"}



@app.post("/tests/generate", status_code=202)
async def test_generate():
    workflow_path = Path(__file__).with_name(
        "sd15_background_v1.json"
    )

    try:
        workflow = json.loads(
            workflow_path.read_text(encoding="utf-8-sig")
        )
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=500,
            detail="워크플로 파일의 위치와 JSON 내용을 확인하세요.",
        ) from exc

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                f"{COMFYUI_URL}/prompt",
                json={"prompt": workflow},
            )
            response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=502,
            detail=exc.response.text,
        ) from exc
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=503,
            detail="ComfyUI에 연결하지 못했습니다.",
        ) from exc

    result = response.json()
    return {
        "status": "accepted",
        "prompt_id": result["prompt_id"],
    }