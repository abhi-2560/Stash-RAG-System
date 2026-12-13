from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import admin, documents, health, me, query
from app.api.limits import LimitBodySize
from app.config import get_clerk_settings, get_gemini_settings
from app.documents.uploads import MAX_UPLOAD_BYTES


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    # Refuse to start with missing or malformed keys.
    get_clerk_settings()
    get_gemini_settings()
    yield


app = FastAPI(title="rag-lab", lifespan=lifespan)
app.add_middleware(LimitBodySize, max_bytes=MAX_UPLOAD_BYTES + 1024 * 1024)
app.include_router(health.router)
app.include_router(me.router)
app.include_router(documents.router)
app.include_router(query.router)
app.include_router(admin.router)
