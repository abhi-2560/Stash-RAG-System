from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import admin, documents, health, insights, me, members, query
from app.api.limits import LimitBodySize
from app.config import get_clerk_settings, get_gemini_settings, get_settings
from app.documents.uploads import MAX_UPLOAD_BYTES


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    # Refuse to start with missing or malformed keys.
    get_clerk_settings()
    get_gemini_settings()
    yield


app = FastAPI(title="rag-lab", lifespan=lifespan)
app.add_middleware(LimitBodySize, max_bytes=MAX_UPLOAD_BYTES + 1024 * 1024)
# Added last, so it runs first and the frontend can also read the size limit's errors.
app.add_middleware(
    CORSMiddleware,
    allow_origins=sorted(get_settings().allowed_origins),
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
    max_age=3600,
)
app.include_router(health.router)
app.include_router(me.router)
app.include_router(documents.router)
app.include_router(query.router)
app.include_router(members.router)
app.include_router(insights.router)
app.include_router(admin.router)
