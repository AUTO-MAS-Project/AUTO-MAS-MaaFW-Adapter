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
    manager.script_info = SimpleNamespace(
        user_list=[user],
        current=SimpleNamespace(log=""),
        info=SimpleNamespace(name="script"),
    )
    save = AsyncMock()
    manager.history = SimpleNamespace(save_user_history=save)
    monkeypatch.setattr(
        devices,
        "acquire_configured_device",
        AsyncMock(side_effect=RuntimeError("resource unavailable")),
    )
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
async def test_group_lease_reaches_real_inner_constructor(tmp_path, monkeypatch):
    from contextlib import asynccontextmanager

    from auto_mas_core import TaskMode
    from auto_mas_core.host.core import Config

    from maafw_adapter.account_run import MaaFWPluginAutoProxyTask
    from maafw_adapter.expander import MaaFWExpander

    monkeypatch.setattr(Config, "data_path", tmp_path)
    uid = uuid4()
    owner = SimpleNamespace(Info=SimpleNamespace(Status=True, RemainedDay=-1))
    run_user = SimpleNamespace(user_id=str(uid))
    task_info = SimpleNamespace(mode=TaskMode.SCRIPT_VIEW)
    script = SimpleNamespace(
        task_info=task_info,
        script_id=str(uuid4()),
        user_list=[run_user],
        current_index=0,
        info=SimpleNamespace(status="运行"),
        set_state=AsyncMock(),
    )
    config = SimpleNamespace(users={})
    route = SimpleNamespace(root=tmp_path / "pool", pool_id="test-pool")
    events = []

    @asynccontextmanager
    async def group_scope(users):
        assert users == (run_user,)
        events.append("enter")
        try:
            yield {str(uid): owner}
        finally:
            events.append("exit")

    async def execute(manager):
        assert events == ["enter"]
        manager.script_config = manager._host_locked_config
        manager.user_config = manager._leased_entries
        assert manager.user_config[uid] is owner
        inner = manager._build_inner_task(route)
        try:
            assert isinstance(inner, MaaFWPluginAutoProxyTask)
            assert inner.script_info is script
            assert inner.script_config is config
            assert inner.user_config is manager._leased_entries
            assert inner.cur_user_config is owner
            assert inner.cur_user_item is run_user
            assert inner.device is expander.device
            assert inner.history is expander.history
            assert inner.callbacks is manager.callbacks
            assert inner.maafw_runtime_pool_root is route.root
            assert inner.maafw_runtime_pool_id == route.pool_id
        finally:
            inner._history_temp.cleanup()

    monkeypatch.setattr(MaaFWEmbeddedManager, "_execute_task", execute)
    expander = object.__new__(MaaFWExpander)
    expander.script_info = script
    expander.script_config = config
    expander.task_info = task_info
    expander.history = object()
    expander.context = SimpleNamespace()
    expander.device = SimpleNamespace(control=object())
    expander.account_group_scope = group_scope
    expander.check = AsyncMock(return_value=None)
    await expander.main_task()
    assert events == ["enter", "exit"]
