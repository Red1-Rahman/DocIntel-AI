from pydantic import BaseModel, ConfigDict

from docintel.core.errors import ErrorCode


class ErrorResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: ErrorCode
    message: str


class HealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str
