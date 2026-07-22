# GenAI Content Service

Generate social-ready **AI images or videos** from product info + reference images.
An LLM plans the creative (structured scene list), Google models render it, results
are stored under `./static`, and you get a **preview link + token/price report**.

- **Planning:** `gemini-3.6-flash`
- **Image:** `gemini-3.1-flash-image` (nano-banana)
- **Video:** `veo-3.1-generate-preview`
- **Platforms:** YouTube 16:9 · TikTok 9:16 · Facebook 1:1
- **Defaults:** video · YouTube · 8s · image resolution follows the platform ratio

## Quick start (uv)

```bash
# 1. configure
cp .env.example .env
# edit .env and set GOOGLE_API_KEY (https://aistudio.google.com/app/apikey)

# 2. install
uv sync --extra ui

# 3. run the API
uv run uvicorn main:app --reload --app-dir api
# docs at http://localhost:8000/docs

# 4. run the UI (new terminal)
uv run streamlit run ui/main.py
# open http://localhost:8501
```

## Run with Docker

```bash
cp .env.example .env   # set GOOGLE_API_KEY
docker compose up --build
# API  -> http://localhost:8000/docs
# UI   -> http://localhost:8501
```

## API

### `POST /generate` (multipart/form-data)
| field | default | notes |
|------|---------|-------|
| `product_name` | — | required |
| `product_description`, `key_features`, `brand` | "" | optional |
| `content_type` | `video` | `image` \| `video` |
| `platform` | `youtube` | `youtube` \| `tiktok` \| `facebook` |
| `video_duration_seconds` | `8` | video only |
| `image_resolution` | "" | blank → platform ratio |
| `images` | — | 0..n product image files |

```bash
curl -X POST http://localhost:8000/generate \
  -F "product_name=Kotex Ultra Thin" \
  -F "brand=Kotex" \
  -F "product_description=Ultra-thin pad, 12h protection" \
  -F "content_type=video" \
  -F "platform=youtube" \
  -F "video_duration_seconds=8" \
  -F "images=@product1.png"
```

Response (trimmed):
```json
{
  "request_id": "…",
  "content_type": "video",
  "aspect_ratio": "16:9",
  "plan": { "concept": "…", "scenes": [ … ] },
  "assets": [ { "kind": "video", "preview_url": "http://localhost:8000/static/video_…mp4" } ],
  "preview_url": "http://localhost:8000/static/video_…mp4",
  "cost_report": { "total_tokens": 1234, "total_cost_usd": 3.21, "items": [ … ] },
  "elapsed_seconds": 92.4
}
```

### `GET /history`
Lists everything in `./static` (used by the UI's History tab).

### `GET /health`
Liveness probe; echoes the request id.

## Notes
- The whole request path is **async**; Veo's long-running job is polled without blocking.
- Prices are estimates from `api/configs.py::PRICING` — update to match current AI Studio rates.
- `x-request-id` is generated per request (or honored if supplied) and returned on the response.
