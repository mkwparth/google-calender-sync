from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel


app = FastAPI(title="Google Calendar Sync")


class HealthResponse(BaseModel):
    status: Literal["ok"]


@app.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    """Report that the API process can serve a request."""
    return HealthResponse(status="ok")
