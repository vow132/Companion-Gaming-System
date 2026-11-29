from unittest.mock import AsyncMock, Mock

import pytest

from scripts import restore_drill_worker as worker
from scripts import verify_backup_restore as restore


@pytest.mark.asyncio
async def test_missing_backup_fails_without_recording_success(monkeypatch):
    marker = Mock()
    monkeypatch.setattr(worker, "LAST_SUCCESS", marker)
    monkeypatch.setattr(restore, "_download_latest", AsyncMock(side_effect=RuntimeError("备份对象不存在")))
    with pytest.raises(RuntimeError, match="备份对象不存在"):
        await worker._verify_latest()
    marker.set_to_current_time.assert_not_called()
