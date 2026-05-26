from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

# Load .env from backend directory
load_dotenv(Path(__file__).resolve().parent / ".env")

from .database import AsyncSessionLocal, close_db, init_db  # noqa: E402
from .routers import agents, chat, sessions, uploads  # noqa: E402
from .services.settings import load_runtime_cli_commands  # noqa: E402


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    async with AsyncSessionLocal() as db_session:
        await load_runtime_cli_commands(db_session)
    yield
    await close_db()


app = FastAPI(title="AgentHub", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=True,
)

app.include_router(sessions.router, prefix="/api")
app.include_router(agents.router, prefix="/api")
app.include_router(uploads.router, prefix="/api")
app.include_router(chat.router)
