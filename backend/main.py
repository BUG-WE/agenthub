from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from routers import chat, sessions
from database import init_db

app = FastAPI(title="AgentHub")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(sessions.router, prefix="/api")
app.include_router(chat.router)


@app.on_event("startup")
async def startup():
    await init_db()
