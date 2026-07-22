"""HTTP routes for the GenAI content service."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from configs import Settings, get_settings
from logger import get_logger, get_request_id
from service import (
    Asset,
    ContentService,
    GenerationConfig,
    GenerationResult,
    ProductInfo,
)

log = get_logger("routes")
router = APIRouter()

_ALLOWED_TYPES = {"image", "video"}
_ALLOWED_PLATFORMS = {"youtube", "tiktok", "facebook"}


def get_service(settings: Settings = Depends(get_settings)) -> ContentService:
    return ContentService(settings)


class HistoryResponse(BaseModel):
    count: int
    assets: list[Asset]


@router.get("/health", tags=["meta"])
async def health() -> dict:
    return {"status": "ok", "request_id": get_request_id()}


@router.post("/generate", response_model=GenerationResult, tags=["generation"])
async def generate(
    product_name: str = Form(...),
    product_description: str = Form(""),
    key_features: str = Form(""),
    brand: str = Form(""),
    content_type: str = Form("video"),
    platform: str = Form("youtube"),
    video_duration_seconds: int = Form(8),
    image_resolution: str = Form(""),
    images: list[UploadFile] = File(default_factory=list),
    service: ContentService = Depends(get_service),
) -> GenerationResult:
    """Plan + generate an image or video from product info and reference images."""
    content_type = content_type.lower().strip()
    platform = platform.lower().strip()
    if content_type not in _ALLOWED_TYPES:
        raise HTTPException(400, f"content_type must be one of {_ALLOWED_TYPES}")
    if platform not in _ALLOWED_PLATFORMS:
        raise HTTPException(400, f"platform must be one of {_ALLOWED_PLATFORMS}")
    if not service.settings.google_api_key:
        raise HTTPException(500, "GOOGLE_API_KEY is not configured")

    references: list[tuple[bytes, str]] = []
    for f in images or []:
        data = await f.read()
        if data:
            references.append((data, f.content_type or "image/png"))

    product = ProductInfo(
        name=product_name,
        description=product_description,
        key_features=key_features,
        brand=brand,
    )
    config = GenerationConfig(
        content_type=content_type,
        platform=platform,
        video_duration_seconds=video_duration_seconds,
        image_resolution=image_resolution,
    )

    request_id = get_request_id()
    log.info("generate.start", content_type=content_type, platform=platform, refs=len(references))
    try:
        result = await service.generate(request_id, product, config, references)
    except TimeoutError as exc:
        log.error("generate.timeout", error=str(exc))
        raise HTTPException(504, str(exc)) from exc
    except Exception as exc:  # surface upstream/API errors cleanly
        log.error("generate.failed", error=str(exc))
        raise HTTPException(502, f"generation failed: {exc}") from exc

    log.info("generate.done", assets=len(result.assets), cost=result.cost_report.total_cost_usd)
    return result


@router.get("/history", response_model=HistoryResponse, tags=["generation"])
async def history(service: ContentService = Depends(get_service)) -> HistoryResponse:
    """List previously generated media by scanning the static folder."""
    assets = service.list_history()
    return HistoryResponse(count=len(assets), assets=assets)
