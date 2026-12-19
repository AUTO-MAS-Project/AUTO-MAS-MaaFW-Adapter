from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from test_account_handoff import accounts, prepare


@pytest.mark.parametrize("mounted", [False, True])
def test_child_import_without_global_script_registry(tmp_path, mounted):
    import os
    import subprocess
    import sys

    code = "from types import SimpleNamespace; from auto_mas_core.host.core import Config; "
    code += (
        "Config.ScriptConfig = SimpleNamespace(); "
        if mounted
        else "del Config.ScriptConfig; "
    )
    code += "import maafw_adapter.plugin"
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=tmp_path,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.asyncio
@pytest.mark.parametrize("fail", [False, True])
async def test_account_lease_reaches_worker_and_history(monkeypatch, fail):
    users = await accounts()
    run, acquire, observed = await prepare(monkeypatch, users)
    run.script_config.users = run.script_config.UserData = {}
    active = []

    @asynccontextmanager
    async def lease(item):
        assert not active
        active.append(item)
        try:
            yield users.get(item.user_id)
        finally:
            assert not users.get(item.user_id).is_locked
            active.clear()

    run.account_scope = lease

    async def saved(records, **kwargs):
        assert active == [kwargs["user"]]
        assert kwargs["script"] is run.script_info
        assert (
            records[0].status == "error"
            and "resource unavailable" in records[0].message
        )

    run.history = SimpleNamespace(save_user_history=AsyncMock(side_effect=saved))
    if fail:
        acquire.side_effect = RuntimeError("resource unavailable")
    await run.main_task()
    assert observed == ([] if fail else ["A", "B", "C"])
    assert not active and run._account_snapshot is None
    assert run.history.save_user_history.await_count == (3 if fail else 0)
    assert [u.status for u in run.script_info.user_list] == (
        ["异常"] * 3 if fail else ["完成"] * 3
    )
