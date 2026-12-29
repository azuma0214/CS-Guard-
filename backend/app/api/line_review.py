"""Local platform routes only. Never mount on the public webhook."""

import hmac
import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel, ConfigDict

from app.config import ROOT
from app.core.line_review import LineReview


class LineSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    defect: Literal["off", "D9", "D1"]


def line_routes(guard):
    router = APIRouter(prefix="/line", dependencies=[Depends(guard.authorize)])
    admin_key = os.getenv("LINE_ADMIN_KEY", "").strip()
    api_key = os.getenv("CSGUARD_API_KEY", "").strip()

    @lru_cache(maxsize=1)
    def store():
        folder = Path(os.getenv("LINE_STATE_DIR") or ROOT / "deploy" / "line")
        if not folder.is_dir():
            raise HTTPException(503, "LINE storage unavailable")
        return LineReview(folder / "line-review.sqlite")

    def is_admin(key: str | None = Header(None, alias="X-Line-Admin-Key")):
        return bool(
            admin_key
            and admin_key != api_key
            and key
            and hmac.compare_digest(key.encode(), admin_key.encode())
        )

    @router.get("/reviews")
    def line_reviews(response: Response, admin: bool = Depends(is_admin)) -> dict:
        response.headers["Cache-Control"] = "no-store"
        return store().report(admin)

    @router.post("/settings")
    def line_settings(
        selection: LineSelection, response: Response, admin: bool = Depends(is_admin)
    ) -> dict:
        if not admin:
            raise HTTPException(403, "LINE admin required")
        response.headers["Cache-Control"] = "no-store"
        store().switch(selection.defect)
        return store().report(True)

    return router
