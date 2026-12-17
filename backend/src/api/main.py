import os
import threading
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger

from src.api.routers import query
from src.api.routers import drafting
from src.api.routers import quick_chat
from src.api.routers import extract


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting up Legal RAG API...")
    if os.getenv("PREWARM_ON_STARTUP", "1").strip().lower() not in ("0", "false", "no", "off"):
        logger.info("Pre-warming RAG pipeline in background thread...")
        threading.Thread(target=query.prewarm_rag_pipeline, name="rag-prewarm", daemon=True).start()
    yield
    logger.info("Shutting down Legal RAG API...")


app = FastAPI(
    title="Legal RAG API",
    description="Backend API for Vietnamese Legal Hybrid RAG System",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS middleware for NextJS & Vite frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "*"
    ],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
async def health_check():
    return {"status": "ok", "message": "Legal RAG API is running"}


app.include_router(query.router, prefix="/api", tags=["rag"])
app.include_router(drafting.router, prefix="/api", tags=["drafting"])
app.include_router(quick_chat.router, prefix="/api", tags=["quick-chat"])
app.include_router(extract.router, prefix="/api", tags=["extract"])
