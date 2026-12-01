from datetime import datetime
from typing import Literal
from pydantic import Field
from .schemas import StrictModel, TokenResponse


class WorkbenchLaunchRequest(StrictModel):
    pass


class WorkbenchExchangeRequest(StrictModel):
    ticket: str = Field(min_length=40, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")


class WorkbenchTokenResponse(TokenResponse):
    session_id: int


class WorkbenchLaunchOut(StrictModel):
    id: str
    session_id: int
    status: Literal['STARTING', 'CONNECTED', 'FAILED', 'EXPIRED', 'CLOSED']
    message: str
    expires_at: datetime
