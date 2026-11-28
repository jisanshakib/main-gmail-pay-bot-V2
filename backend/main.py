"""
FastAPI application entrypoint.
Mounts all routers, configures CORS, lifespan, and error handlers.
"""

import os
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .database import init_databases
from .routes import admin, bot, owner

load_dotenv()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize databases on startup."""
    init_databases()
    yield


app = FastAPI(
    title="Gmail Bot System API",
    description="Backend API for the Gmail Bot System — bot endpoints, admin panel, and owner operations.",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS — allow desktop app and local dev
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "*").split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount routers
app.include_router(bot.router)
app.include_router(admin.router)
app.include_router(owner.router)


@app.get("/health")
async def health_check():
    """Health check endpoint for Render/Railway."""
    return {"status": "ok"}


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Catch-all error handler."""
    return JSONResponse(
        status_code=500,
        content={"detail": f"Internal server error: {str(exc)}"},
    )
