from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from docintel.db.models import Extraction


async def save_extraction(
    session: AsyncSession,
    *,
    document_id: UUID,
    version: int,
    model: str,
    prompt_version: str,
    raw_json: dict[str, object],
    confidence: float | None = None,
) -> Extraction:
    extraction = Extraction(
        document_id=document_id,
        version=version,
        model=model,
        prompt_version=prompt_version,
        raw_json=raw_json,
        confidence=confidence,
    )
    session.add(extraction)
    await session.flush()
    return extraction
