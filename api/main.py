"""Application entrypoint."""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from configs import get_settings
from logger import RequestIDMiddleware, configure_logging, get_logger
from routes import router

settings = get_settings()
configure_logging(level=settings.log_level, json_logs=settings.log_json)
log = get_logger("main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.static_path.mkdir(parents=True, exist_ok=True)
    log.info("startup", static_dir=str(settings.static_path), planning_model=settings.planning_model)
    yield
    log.info("shutdown")


app = FastAPI(
    title="GenAI Content Service",
    version="0.1.0",
    description="Plan and generate AI marketing images/videos with Gemini, Nano-Banana and Veo.",
    lifespan=lifespan,
)

app.add_middleware(RequestIDMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

settings.static_path.mkdir(parents=True, exist_ok=True)
app.mount(settings.static_url_prefix, StaticFiles(directory=settings.static_path), name="static")
app.include_router(router)


@app.get("/", tags=["meta"])
async def root() -> dict:
    return {"service": "genai-content-service", "docs": "/docs"}
