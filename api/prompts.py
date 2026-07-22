"""Prompt templates for the planning and generation steps.

Kept separate from `service.py` so prompt wording can be iterated on without
touching orchestration logic.
"""
from __future__ import annotations

VIDEO_SCENE_HINT = (
    "Break the {duration}s video into coherent scenes whose durations sum to "
    "about {duration}s. Include camera motion for each scene."
)
IMAGE_SCENE_HINT = "Produce 1-4 still-image concepts, one scene each. Leave motion empty."

PLANNING_PROMPT_TEMPLATE = """You are a senior creative director for social-media ad content.
Design a {content_type} creative for the platform "{platform}"
(aspect ratio {aspect_ratio}).

PRODUCT
- Name: {product_name}
- Brand: {product_brand}
- Description: {product_description}
- Key features: {product_features}

REQUIREMENTS
- {scene_hint}
- Optimise pacing and framing for {platform}.
- Every scene's `visual_prompt` must be vivid, specific and production-ready
  (subject, setting, lighting, style, color, composition).
- `master_prompt` must be a single enhanced prompt describing the whole piece.
Return ONLY the structured JSON that matches the provided schema."""

IMAGE_GENERATION_PROMPT_TEMPLATE = (
    "{visual_prompt}\n\n"
    "Aspect ratio: {aspect_ratio}. High-detail advertising photography. "
    "Use the reference product images to keep the product accurate."
)


def build_planning_prompt(
    *,
    content_type: str,
    platform: str,
    aspect_ratio: str,
    product_name: str,
    product_brand: str,
    product_description: str,
    product_features: str,
    is_video: bool,
    video_duration_seconds: int,
) -> str:
    scene_hint = (
        VIDEO_SCENE_HINT.format(duration=video_duration_seconds)
        if is_video
        else IMAGE_SCENE_HINT
    )
    return PLANNING_PROMPT_TEMPLATE.format(
        content_type=content_type,
        platform=platform,
        aspect_ratio=aspect_ratio,
        product_name=product_name,
        product_brand=product_brand or "n/a",
        product_description=product_description or "n/a",
        product_features=product_features or "n/a",
        scene_hint=scene_hint,
    )


def build_image_prompt(*, visual_prompt: str, aspect_ratio: str) -> str:
    return IMAGE_GENERATION_PROMPT_TEMPLATE.format(
        visual_prompt=visual_prompt, aspect_ratio=aspect_ratio
    )
