"""Streamlit demo UI for the GenAI content service."""
from __future__ import annotations

import os
from pathlib import Path

import requests
import streamlit as st

API_BASE_URL = os.getenv("API_BASE_URL", "http://localhost:8000").rstrip("/")

# Demo mode serves pre-generated sample clips instead of calling the API — used
# when the AI Studio quota is exhausted. On by default; set DEMO_MODE=0 to hit
# the real /generate endpoint.
DEMO_MODE = os.getenv("DEMO_MODE", "1").lower() not in ("0", "false", "no")

# Bundled sample videos live in `api/static`. Facebook (1:1) reuses the 16:9
# clip, mirroring Veo's own 1:1 -> 16:9 fallback.
DEMO_STATIC_DIR = Path(__file__).resolve().parent.parent / "api" / "static"
DEMO_VIDEOS = {
    "youtube": "Youtube.mp4",
    "tiktok": "Tiktok.mp4",
    "facebook": "Youtube.mp4",
}

PLATFORMS = {
    "YouTube (16:9)": "youtube",
    "TikTok (9:16)": "tiktok",
    "Facebook (1:1)": "facebook",
}

st.set_page_config(page_title="GenAI Content Studio", page_icon="🎬", layout="wide")
st.title("🎬 GenAI Content Studio")
st.caption(f"API: {API_BASE_URL}" + ("  ·  🎭 demo mode" if DEMO_MODE else ""))


def render_demo(platform: str, product_name: str, platform_label: str) -> None:
    """Show a pre-generated sample clip for the selected platform."""
    st.info(
        "🎭 Demo mode — showing a pre-generated sample clip "
        "(live generation is disabled while the AI Studio quota is exhausted)."
    )
    fname = DEMO_VIDEOS.get(platform, "Youtube.mp4")
    path = DEMO_STATIC_DIR / fname
    st.success(f"Demo creative for **{product_name or 'your product'}** · {platform_label}")
    st.subheader("Preview")
    if path.exists():
        st.video(path.read_bytes())
        st.caption(fname)
    else:
        st.error(f"Demo video not found: {path}")

tab_generate, tab_history = st.tabs(["Generate", "History"])

# --------------------------------------------------------------------------- #
# Generate tab
# --------------------------------------------------------------------------- #
with tab_generate:
    with st.form("generate_form"):
        col1, col2 = st.columns(2)
        with col1:
            product_name = st.text_input("Product name", placeholder="Kotex Ultra Thin")
            brand = st.text_input("Brand", placeholder="Kotex")
            product_description = st.text_area(
                "Product description",
                placeholder="Ultra-thin sanitary pad with fast absorption...",
                height=120,
            )
            key_features = st.text_area(
                "Key features (comma separated)",
                placeholder="12h protection, breathable, ultra-thin",
                height=80,
            )
        with col2:
            content_type = st.radio("Content type", ["video", "image"], horizontal=True)
            platform_label = st.selectbox("Platform", list(PLATFORMS.keys()))
            video_duration = st.slider("Video duration (s)", 2, 60, 8)
            image_resolution = st.text_input(
                "Image resolution (blank = platform ratio)", value=""
            )
            uploaded = st.file_uploader(
                "Product images",
                type=["png", "jpg", "jpeg", "webp"],
                accept_multiple_files=True,
            )
        submitted = st.form_submit_button("Generate", type="primary", use_container_width=True)

    if submitted:
        if not product_name.strip():
            st.error("Product name is required.")
        elif DEMO_MODE:
            render_demo(PLATFORMS[platform_label], product_name, platform_label)
        else:
            data = {
                "product_name": product_name,
                "product_description": product_description,
                "key_features": key_features,
                "brand": brand,
                "content_type": content_type,
                "platform": PLATFORMS[platform_label],
                "video_duration_seconds": str(video_duration),
                "image_resolution": image_resolution,
            }
            files = [
                ("images", (f.name, f.getvalue(), f.type or "image/png"))
                for f in (uploaded or [])
            ]
            with st.spinner("Planning and generating — video can take a few minutes..."):
                try:
                    resp = requests.post(
                        f"{API_BASE_URL}/generate", data=data, files=files, timeout=900
                    )
                except requests.RequestException as exc:
                    st.error(f"Request failed: {exc}")
                    resp = None

            if resp is not None and resp.ok:
                result = resp.json()
                st.success(f"Done in {result['elapsed_seconds']}s · request {result['request_id']}")

                st.subheader("Preview")
                primary = result["preview_url"]
                if result["content_type"] == "video":
                    st.video(primary)
                else:
                    cols = st.columns(min(3, len(result["assets"])) or 1)
                    for i, asset in enumerate(result["assets"]):
                        cols[i % len(cols)].image(asset["preview_url"], caption=asset["filename"])

                st.subheader("Creative plan")
                plan = result["plan"]
                st.markdown(
                    f"**Concept:** {plan['concept']}  \n"
                    f"**Audience:** {plan['target_audience']}  \n"
                    f"**Tone:** {plan['tone']}"
                )
                for scene in plan["scenes"]:
                    with st.expander(f"Scene {scene['scene_number']}: {scene['title']}"):
                        st.write(scene["description"])
                        st.caption(f"Motion: {scene['motion'] or '—'}")
                        st.code(scene["visual_prompt"], language="text")

                st.subheader("Token & cost report")
                report = result["cost_report"]
                st.metric("Total cost (USD)", f"${report['total_cost_usd']:.4f}")
                st.metric("Total tokens", f"{report['total_tokens']:,}")
                st.dataframe(report["items"], use_container_width=True)
            elif resp is not None:
                st.error(f"{resp.status_code}: {resp.text}")

# --------------------------------------------------------------------------- #
# History tab
# --------------------------------------------------------------------------- #
with tab_history:
    if st.button("Refresh history"):
        st.rerun()
    try:
        h = requests.get(f"{API_BASE_URL}/history", timeout=30)
        h.raise_for_status()
        payload = h.json()
    except requests.RequestException as exc:
        st.error(f"Could not load history: {exc}")
        payload = {"count": 0, "assets": []}

    st.caption(f"{payload['count']} items in ./static")
    assets = payload["assets"]
    if not assets:
        st.info("No media generated yet.")
    else:
        cols = st.columns(3)
        for i, asset in enumerate(assets):
            with cols[i % 3]:
                if asset["kind"] == "video":
                    st.video(asset["preview_url"])
                else:
                    st.image(asset["preview_url"])
                st.caption(asset["filename"])
