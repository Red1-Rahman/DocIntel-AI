import asyncio
import io
import threading
from pathlib import Path
from typing import BinaryIO

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from docintel.core.config import Settings
from docintel.ingestion import service, storage


def test_accept_file_cleans_saved_file_when_cancelled_during_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    worker_started = threading.Event()
    release_worker = threading.Event()
    original_save = storage.save_stream

    def blocked_save(stream: BinaryIO, *, dest_dir: Path, max_bytes: int) -> storage.StoredFile:
        stored = original_save(stream, dest_dir=dest_dir, max_bytes=max_bytes)
        worker_started.set()
        if not release_worker.wait(timeout=10):
            stored.path.unlink(missing_ok=True)
            raise TimeoutError("test worker was not released")
        return stored

    monkeypatch.setattr(service, "save_stream", blocked_save)

    async def exercise() -> None:
        session = AsyncSession()
        upload = asyncio.create_task(
            service.accept_file(
                session,
                io.BytesIO(b"payload"),
                filename="scan.png",
                settings=Settings(storage_dir=str(tmp_path)),
            )
        )
        try:
            await asyncio.to_thread(worker_started.wait, 5)
            assert worker_started.is_set()
            files_before_cancel = await asyncio.to_thread(lambda: list(tmp_path.iterdir()))
            assert len(files_before_cancel) == 1
            upload.cancel()
            await asyncio.sleep(0)
            release_worker.set()
            with pytest.raises(asyncio.CancelledError):
                await upload
            files_after_cancel = await asyncio.to_thread(lambda: list(tmp_path.iterdir()))
            assert files_after_cancel == []
        finally:
            release_worker.set()
            await session.close()

    asyncio.run(exercise())
