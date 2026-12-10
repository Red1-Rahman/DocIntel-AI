from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from docintel.db.models import Document


async def create_document(
    session: AsyncSession,
    *,
    filename: str,
    mime: str,
    sha256: str,
    size: int,
    storage_key: str | None = None,
    batch_id: UUID | None = None,
) -> Document:
    document = Document(
        filename=filename,
        storage_key=storage_key,
        mime=mime,
        sha256=sha256,
        size=size,
        batch_id=batch_id,
    )
    session.add(document)
    await session.flush()
    return document


async def get_document_by_sha256(session: AsyncSession, sha256: str) -> Document | None:
    result = await session.execute(select(Document).where(Document.sha256 == sha256))
    return result.scalar_one_or_none()
