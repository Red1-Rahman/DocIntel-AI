from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from docintel.db.models import Document


async def create_document(
    session: AsyncSession,
    *,
    filename: str,
    mime: str,
    sha256: str,
    size: int,
    batch_id: UUID | None = None,
) -> Document:
    document = Document(
        filename=filename,
        mime=mime,
        sha256=sha256,
        size=size,
        batch_id=batch_id,
    )
    session.add(document)
    await session.flush()
    return document
