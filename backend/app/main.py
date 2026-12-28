"""SevaSetu AI FastAPI application.

Operational data lives in PostgreSQL (SQLAlchemy); documentary agent records live
in MongoDB. All customer data and prices are MOCK demo data.
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.app.api.sevasetu import router as sevasetu_router
from backend.app.core.config import FRONTEND_URL, RATE_LIMIT_PER_MINUTE
from backend.app.database.db import Base, SessionLocal, engine
from backend.app.models import models
from backend.app.services import scheduling_service as scheduling
from backend.app.services.rate_limiter import SlidingWindowRateLimiter

LOGGER = logging.getLogger("sevasetu.main")
api_rate_limiter = SlidingWindowRateLimiter(RATE_LIMIT_PER_MINUTE, window_seconds=60.0)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        counts = scheduling.seed_demo_data(db)
        LOGGER.info("Demo seed ready: %s", counts)
    yield


app = FastAPI(
    title="SevaSetu AI",
    version="1.0.0",
    description="Multilingual (Hindi/English) appliance repair calling and technician scheduling demo.",
    lifespan=lifespan,
)

PRODUCTION_FRONTEND_ORIGIN = "https://seva-setu-ai-plum.vercel.app"

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(dict.fromkeys([
        FRONTEND_URL.rstrip("/"),
        PRODUCTION_FRONTEND_ORIGIN,
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ])),
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Accept", "Accept-Language"],
    max_age=600,
)


@app.middleware("http")
async def security_and_rate_limit_middleware(request: Request, call_next):
    if request.method != "OPTIONS":
        client_host = request.client.host if request.client else "unknown"
        forwarded = request.headers.get("x-forwarded-for", "")
        client_ip = forwarded.split(",", 1)[0].strip() if forwarded else client_host
        allowed, retry_after = api_rate_limiter.allow(client_ip)
        if not allowed:
            return JSONResponse(
                status_code=429,
                content={"detail": "Too many requests. Please wait a moment and try again."},
                headers={"Retry-After": str(retry_after)},
            )
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("X-Frame-Options", "DENY")
    return response


app.include_router(sevasetu_router)
