from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import RedirectResponse

from app.routes import router
from app.db.database import SessionLocal
from app.services.ingestion import seed_sample_documents


@asynccontextmanager
async def lifespan(app: FastAPI):
    db = SessionLocal()
    try:
        seed_sample_documents(db)
    finally:
        db.close()
    yield


app = FastAPI(title="CT-200 QA Traceability API", version="0.1.0", lifespan=lifespan)
app.include_router(router)


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    return RedirectResponse(url="/docs")


# Ensure sample data exists even when the app is imported in tests without a lifespan context.
db = SessionLocal()
try:
    seed_sample_documents(db)
finally:
    db.close()
