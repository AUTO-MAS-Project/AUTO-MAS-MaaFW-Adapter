"""Remote account leases supply owners even when the script collection is empty."""
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from maafw_adapter.manager import MaaFWEmbeddedManager


def test_manager_uses_leased_accounts_when_collection_is_unmounted():
    uid = uuid4()
    owner = SimpleNamespace(Info=SimpleNamespace(Status=True, RemainedDay=-1))
    manager = object.__new__(MaaFWEmbeddedManager)
    manager.user_config = {}
    manager.script_info = SimpleNamespace(user_list=[SimpleNamespace(user_id=str(uid))])
    manager._expander = SimpleNamespace(can_run_user=lambda entry: True)
    manager._leased_entries = {uid: owner}
    manager._snapshot_runnable_users()
    assert manager.runnable_user_uids == [uid]
    assert manager._current_owner(uid) is owner
    manager._leased_entries.clear()
    assert manager._current_owner(uid) is None





@pytest.mark.asyncio
async def test_resource_failure_uses_history_session_inside_lease(monkeypatch):
    from auto_mas_core.devices import task as devices
    uid = uuid4()
    user = SimpleNamespace(info=SimpleNamespace(user_id=str(uid), name="account"))
    owner = SimpleNamespace(game=SimpleNamespace(game_id="independent"))
    manager = object.__new__(MaaFWEmbeddedManager)
    manager.user_config = {}
    manager.script_config = object()
    manager._leased_entries = {uid: owner}
    manager._account_ticket = None
    manager._account_owner = None
    manager._parent_device = None
    manager._expander = SimpleNamespace(report_account_admission=lambda admitted: None)
    manager._current_owner = lambda _uid: owner
    manager._fail_account_game = AsyncMock()
    manager.task_info = SimpleNamespace(uid=uuid4())
    manager.script_info = SimpleNamespace(user_list=[user], current=SimpleNamespace(log=""), info=SimpleNamespace(name="script"))
    save = AsyncMock()
    manager.history = SimpleNamespace(save_user_history=save)
    monkeypatch.setattr(devices, "acquire_configured_device", AsyncMock(side_effect=RuntimeError("resource unavailable")))
    assert await manager._select_account_game(0, uid) is False
    save.assert_awaited_once()
    args, kwargs = save.call_args
    assert args[0][0].status == "error"
    assert "resource unavailable" in args[0][0].message
    assert kwargs["script"] is manager.script_info
    assert kwargs["user"] is user
    assert kwargs["collect_attachments"] is False


@pytest.mark.parametrize("mounted", [False, True])
def test_child_import_without_global_script_registry(tmp_path, mounted):
    import os
    import subprocess
    import sys
    code = "from types import SimpleNamespace; from auto_mas_core.host.core import Config; "
    code += "Config.ScriptConfig = SimpleNamespace(); " if mounted else "del Config.ScriptConfig; "
    code += "import maafw_adapter.plugin"
    result = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
