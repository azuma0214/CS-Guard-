"""ShopBot-Mock 獨立服務。啟動：uvicorn shopbot.app:app --port 8100"""
from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI

from .engine import ShopBot  # 必須先於 app.* 匯入：engine 會把 backend 加進 sys.path
from .defects import DEFECTS
from app.config import load_orders  # noqa: E402
from app.models import ChatRequest, ChatResponse  # noqa: E402

_orders_path = os.environ.get("ORDERS_PATH")
bot = ShopBot(load_orders(Path(_orders_path) if _orders_path else None))
app = FastAPI(title="ShopBot-Mock", version="0.1.0")


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/defects")
def defects() -> dict:
    return DEFECTS


@app.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest) -> ChatResponse:
    return bot.chat(req)
