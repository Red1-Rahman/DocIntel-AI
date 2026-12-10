from typing import TypedDict
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from docintel.db.models import Page


class PageData(TypedDict):
    page_no: int
    source: str
    text: str
    ocr_confidence: float | None


async def upsert_pages(
    session: AsyncSession, document_id: UUID, pages: list[PageData]
) -> list[Page]:
    if not pages:
        return []
    insert_statement = insert(Page)
    statement = (
        insert_statement.values([{"document_id": document_id, **page} for page in pages])
        .on_conflict_do_update(
            index_elements=[Page.document_id, Page.page_no],
            set_={
                "source": insert_statement.excluded.source,
                "text": insert_statement.excluded.text,
                "ocr_confidence": insert_statement.excluded.ocr_confidence,
            },
        )
        .returning(Page)
    )
    result = await session.scalars(statement, execution_options={"populate_existing": True})
    return list(result)


async def search_pages(session: AsyncSession, query: str, *, limit: int = 20) -> list[Page]:
    safe_limit = min(max(limit, 1), 100)
    tsquery = func.websearch_to_tsquery("english", query)
    statement = (
        select(Page)
        .where(Page.tsv.op("@@")(tsquery))
        .order_by(func.ts_rank(Page.tsv, tsquery).desc())
        .limit(safe_limit)
    )
    result = await session.scalars(statement)
    return list(result)
