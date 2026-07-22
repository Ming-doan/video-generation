"""Business logic: AI planning + image/video generation + cost reporting.

Flow
----
1. Planning: `PLANNING_MODEL` turns product info + config into a structured
   JSON plan (list of scenes) using a response schema.
2. Generation:
   * image -> `IMAGE_MODEL` (nano-banana) generates one image per scene,
     optionally conditioned on the uploaded product images.
   * video -> `VIDEO_MODEL` (Veo) generates a single clip from the enhanced
     master prompt, seeded with the first product image.
3. Storage: media bytes are written under `STATIC_DIR` and a public preview
   URL is returned.
4. Reporting: token usage + a price estimate are attached to every response.
"""
from __future__ import annotations

import asyncio
import mimetypes
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from configs import PRICING, Settings, get_settings
from logger import get_logger
from prompts import build_image_prompt, build_planning_prompt

log = get_logger("service")

# --------------------------------------------------------------------------- #
# Platform / resolution helpers
# --------------------------------------------------------------------------- #
PLATFORM_RATIOS: dict[str, str] = {
    "youtube": "16:9",
    "tiktok": "9:16",
    "facebook": "1:1",
}

# Pixel targets used when the caller does not override image resolution.
RATIO_RESOLUTIONS: dict[str, str] = {
    "16:9": "1920x1080",
    "9:16": "1080x1920",
    "1:1": "1080x1080",
}

# Veo currently supports landscape / portrait only.
VEO_SUPPORTED_RATIOS = {"16:9", "9:16"}


def platform_ratio(platform: str) -> str:
    return PLATFORM_RATIOS.get(platform.lower(), "16:9")


# --------------------------------------------------------------------------- #
# Schemas
# --------------------------------------------------------------------------- #
class Scene(BaseModel):
    scene_number: int = Field(..., description="1-based ordering of the scene")
    title: str = Field(..., description="Short scene label")
    description: str = Field(..., description="What happens in this scene")
    visual_prompt: str = Field(..., description="Detailed generation prompt for this scene")
    motion: str = Field("", description="Camera movement / action (video only)")
    duration_seconds: float = Field(0, description="Scene length in seconds (video only)")
    on_screen_text: str = Field("", description="Overlay / caption text, if any")


class ContentPlan(BaseModel):
    concept: str = Field(..., description="One-line creative concept")
    target_audience: str = Field(..., description="Who this is for")
    tone: str = Field(..., description="Mood / tone of the creative")
    master_prompt: str = Field(..., description="Single enhanced prompt covering the whole piece")
    scenes: list[Scene] = Field(..., description="Ordered list of scenes")


class ProductInfo(BaseModel):
    name: str
    description: str = ""
    key_features: str = ""
    brand: str = ""


class GenerationConfig(BaseModel):
    content_type: str = "video"          # "image" | "video"
    platform: str = "youtube"            # youtube | tiktok | facebook
    video_duration_seconds: int = 8
    image_resolution: str = ""           # "" -> derive from platform ratio


class UsageItem(BaseModel):
    step: str
    model: str
    prompt_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    images: int = 0
    video_seconds: float = 0
    cost_usd: float = 0.0


class CostReport(BaseModel):
    currency: str = "USD"
    items: list[UsageItem] = Field(default_factory=list)
    total_tokens: int = 0
    total_cost_usd: float = 0.0


class Asset(BaseModel):
    kind: str            # "image" | "video"
    filename: str
    preview_url: str
    scene_number: int | None = None


class GenerationResult(BaseModel):
    request_id: str
    content_type: str
    platform: str
    aspect_ratio: str
    plan: ContentPlan
    assets: list[Asset]
    preview_url: str                     # primary asset link
    cost_report: CostReport
    elapsed_seconds: float


# --------------------------------------------------------------------------- #
# Cost helpers
# --------------------------------------------------------------------------- #
def _usage_tokens(response) -> tuple[int, int, int]:
    """Return (prompt, output, total) tokens from a GenAI response."""
    meta = getattr(response, "usage_metadata", None)
    if not meta:
        return 0, 0, 0
    prompt = getattr(meta, "prompt_token_count", 0) or 0
    output = getattr(meta, "candidates_token_count", 0) or 0
    total = getattr(meta, "total_token_count", 0) or (prompt + output)
    return prompt, output, total


def _token_cost(model: str, prompt_tokens: int, output_tokens: int) -> float:
    p = PRICING.get(model, {})
    cost = prompt_tokens / 1_000_000 * p.get("input_per_1m_tokens", 0.0)
    cost += output_tokens / 1_000_000 * p.get("output_per_1m_tokens", 0.0)
    return round(cost, 6)


# --------------------------------------------------------------------------- #
# Service
# --------------------------------------------------------------------------- #
class ContentService:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.client = genai.Client(api_key=self.settings.google_api_key)
        self.static_dir = Path(self.settings.static_dir)
        self.static_dir.mkdir(parents=True, exist_ok=True)

    # -- utilities ---------------------------------------------------------- #
    def _public_url(self, filename: str) -> str:
        base = self.settings.public_base_url.rstrip("/")
        return f"{base}{self.settings.static_url_prefix}/{filename}"

    def _new_name(self, prefix: str, ext: str) -> str:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        return f"{prefix}_{stamp}_{uuid.uuid4().hex[:8]}.{ext}"

    def _reference_parts(self, images: list[tuple[bytes, str]]) -> list[types.Part]:
        return [
            types.Part.from_bytes(data=data, mime_type=mime or "image/png")
            for data, mime in images
        ]

    # -- step 1: planning --------------------------------------------------- #
    async def plan(
        self,
        product: ProductInfo,
        config: GenerationConfig,
        aspect_ratio: str,
    ) -> tuple[ContentPlan, UsageItem]:
        is_video = config.content_type == "video"
        prompt = build_planning_prompt(
            content_type=config.content_type,
            platform=config.platform,
            aspect_ratio=aspect_ratio,
            product_name=product.name,
            product_brand=product.brand,
            product_description=product.description,
            product_features=product.key_features,
            is_video=is_video,
            video_duration_seconds=config.video_duration_seconds,
        )

        response = await self.client.aio.models.generate_content(
            model=self.settings.planning_model,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=ContentPlan,
                temperature=0.9,
            ),
        )
        plan = _plan_from_response(response)
        p, o, t = _usage_tokens(response)
        usage = UsageItem(
            step="planning",
            model=self.settings.planning_model,
            prompt_tokens=p,
            output_tokens=o,
            total_tokens=t,
            cost_usd=_token_cost(self.settings.planning_model, p, o),
        )
        log.info("planning.done", scenes=len(plan.scenes), tokens=t)
        return plan, usage

    # -- step 2a: images ---------------------------------------------------- #
    async def generate_images(
        self,
        plan: ContentPlan,
        aspect_ratio: str,
        references: list[tuple[bytes, str]],
    ) -> tuple[list[Asset], list[UsageItem]]:
        ref_parts = self._reference_parts(references)

        async def one(scene: Scene) -> tuple[Asset | None, UsageItem]:
            prompt = build_image_prompt(visual_prompt=scene.visual_prompt, aspect_ratio=aspect_ratio)
            contents: list = [prompt, *ref_parts]
            cfg = _image_config(aspect_ratio)
            response = await self.client.aio.models.generate_content(
                model=self.settings.image_model,
                contents=contents,
                config=cfg,
            )
            data, mime = _first_inline_image(response)
            p, o, t = _usage_tokens(response)
            asset = None
            n_img = 0
            if data:
                ext = (mimetypes.guess_extension(mime) or ".png").lstrip(".")
                fname = self._new_name(f"image_s{scene.scene_number}", ext)
                (self.static_dir / fname).write_bytes(data)
                asset = Asset(
                    kind="image",
                    filename=fname,
                    preview_url=self._public_url(fname),
                    scene_number=scene.scene_number,
                )
                n_img = 1
            cost = _token_cost(self.settings.image_model, p, o)
            cost += n_img * PRICING.get(self.settings.image_model, {}).get("per_image", 0.0)
            usage = UsageItem(
                step=f"image_scene_{scene.scene_number}",
                model=self.settings.image_model,
                prompt_tokens=p,
                output_tokens=o,
                total_tokens=t,
                images=n_img,
                cost_usd=round(cost, 6),
            )
            return asset, usage

        results = await asyncio.gather(*(one(s) for s in plan.scenes))
        assets = [a for a, _ in results if a]
        usages = [u for _, u in results]
        log.info("images.done", generated=len(assets))
        return assets, usages

    # -- step 2b: video ----------------------------------------------------- #
    async def generate_video(
        self,
        plan: ContentPlan,
        config: GenerationConfig,
        aspect_ratio: str,
        references: list[tuple[bytes, str]],
    ) -> tuple[list[Asset], list[UsageItem]]:
        veo_ratio = aspect_ratio if aspect_ratio in VEO_SUPPORTED_RATIOS else "16:9"
        seed_image = None
        if references:
            data, mime = references[0]
            seed_image = types.Image(image_bytes=data, mime_type=mime or "image/png")

        cfg = types.GenerateVideosConfig(
            number_of_videos=1,
            duration_seconds=config.video_duration_seconds,
            aspect_ratio=veo_ratio,
        )
        kwargs = dict(model=self.settings.video_model, prompt=plan.master_prompt, config=cfg)
        if seed_image is not None:
            kwargs["image"] = seed_image

        operation = await self.client.aio.models.generate_videos(**kwargs)

        deadline = time.monotonic() + self.settings.video_poll_timeout_seconds
        while not operation.done:
            if time.monotonic() > deadline:
                raise TimeoutError("Veo generation timed out")
            await asyncio.sleep(self.settings.video_poll_interval_seconds)
            operation = await self.client.aio.operations.get(operation)

        response = getattr(operation, "response", None) or getattr(operation, "result", None)
        generated = getattr(response, "generated_videos", None) or []
        if not generated:
            raise RuntimeError("Veo returned no video")

        video = generated[0].video
        # `video` may already carry bytes, or need an explicit download.
        # The async `files.download` returns the bytes but (unlike the sync
        # version) does NOT populate `video.video_bytes`, so use the return value.
        video_bytes = getattr(video, "video_bytes", None)
        if not video_bytes:
            video_bytes = await self.client.aio.files.download(file=video)
        if not video_bytes:
            raise RuntimeError("Veo video download returned no bytes")

        fname = self._new_name("video", "mp4")
        (self.static_dir / fname).write_bytes(video_bytes)
        asset = Asset(kind="video", filename=fname, preview_url=self._public_url(fname))

        seconds = float(config.video_duration_seconds)
        cost = round(seconds * PRICING.get(self.settings.video_model, {}).get("per_second", 0.0), 6)
        usage = UsageItem(
            step="video",
            model=self.settings.video_model,
            video_seconds=seconds,
            cost_usd=cost,
        )
        log.info("video.done", filename=fname, seconds=seconds)
        return [asset], [usage]

    # -- orchestration ------------------------------------------------------ #
    async def generate(
        self,
        request_id: str,
        product: ProductInfo,
        config: GenerationConfig,
        references: list[tuple[bytes, str]],
    ) -> GenerationResult:
        started = time.monotonic()
        aspect_ratio = platform_ratio(config.platform)
        if not config.image_resolution:
            config.image_resolution = RATIO_RESOLUTIONS.get(aspect_ratio, "1920x1080")

        plan, plan_usage = await self.plan(product, config, aspect_ratio)

        if config.content_type == "image":
            assets, gen_usages = await self.generate_images(plan, aspect_ratio, references)
        else:
            assets, gen_usages = await self.generate_video(plan, config, aspect_ratio, references)

        usages = [plan_usage, *gen_usages]
        report = CostReport(
            items=usages,
            total_tokens=sum(u.total_tokens for u in usages),
            total_cost_usd=round(sum(u.cost_usd for u in usages), 6),
        )

        if not assets:
            raise RuntimeError("No assets were generated")

        return GenerationResult(
            request_id=request_id,
            content_type=config.content_type,
            platform=config.platform,
            aspect_ratio=aspect_ratio,
            plan=plan,
            assets=assets,
            preview_url=assets[0].preview_url,
            cost_report=report,
            elapsed_seconds=round(time.monotonic() - started, 2),
        )

    # -- history ------------------------------------------------------------ #
    def list_history(self) -> list[Asset]:
        items: list[Asset] = []
        for path in sorted(
            self.static_dir.glob("*"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        ):
            if path.name.startswith("."):
                continue
            ext = path.suffix.lower().lstrip(".")
            kind = "video" if ext in {"mp4", "mov", "webm"} else "image"
            items.append(
                Asset(kind=kind, filename=path.name, preview_url=self._public_url(path.name))
            )
        return items


# --------------------------------------------------------------------------- #
# Response parsing helpers (kept out of the class for testability)
# --------------------------------------------------------------------------- #
def _plan_from_response(response) -> ContentPlan:
    parsed = getattr(response, "parsed", None)
    if isinstance(parsed, ContentPlan):
        return parsed
    if isinstance(parsed, dict):
        return ContentPlan.model_validate(parsed)
    return ContentPlan.model_validate_json(response.text)


def _first_inline_image(response) -> tuple[bytes | None, str]:
    candidates = getattr(response, "candidates", None) or []
    for cand in candidates:
        content = getattr(cand, "content", None)
        for part in getattr(content, "parts", None) or []:
            inline = getattr(part, "inline_data", None)
            if inline and getattr(inline, "data", None):
                return inline.data, getattr(inline, "mime_type", "image/png")
    return None, "image/png"


def _image_config(aspect_ratio: str) -> types.GenerateContentConfig:
    """Build an image-generation config, tolerating SDK version differences."""
    try:
        return types.GenerateContentConfig(
            response_modalities=["IMAGE"],
            image_config=types.ImageConfig(aspect_ratio=aspect_ratio),
        )
    except Exception:  # pragma: no cover - older SDKs lack ImageConfig
        return types.GenerateContentConfig(response_modalities=["IMAGE"])
