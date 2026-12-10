from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from docintel.db.models import ProcessingEvent


async def add_event(
    session: AsyncSession,
    *,
    document_id: UUID,
    stage: str,
    status: str,
    duration_ms: int | None = None,
    error: str | None = None,
    attempt: int = 1,
) -> ProcessingEvent:
    event = ProcessingEvent(
        document_id=document_id,
        stage=stage,
        status=status,
        duration_ms=duration_ms,
        error=error,
        attempt=attempt,
    )
    session.add(event)
    await session.flush()
    return event
