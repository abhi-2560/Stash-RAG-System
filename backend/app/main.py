from fastapi import FastAPI

from app.api import health

app = FastAPI(title="rag-lab")
app.include_router(health.router)
