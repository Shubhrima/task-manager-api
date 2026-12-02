from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.database import Base, engine
from app.metrics import metrics_endpoint, metrics_middleware
from app.routers import auth, tasks

from app.tracing import setup_tracing

@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(title="Task Manager API", lifespan=lifespan)
app.middleware("http")(metrics_middleware)
app.include_router(auth.router)
app.include_router(tasks.router)


@app.get("/health")
def health():
    return {"status": "ok"}


app.add_api_route("/metrics", metrics_endpoint, include_in_schema=False)

setup_tracing(app, engine)