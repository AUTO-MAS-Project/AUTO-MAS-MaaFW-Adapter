"""Remote account leases supply owners even when the script collection is empty."""

import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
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


def _device_selection(*, remote=False, game_id="independent", account_game_scope=None):
    uid = uuid4()
    user = SimpleNamespace(info=SimpleNamespace(user_id=str(uid), name="account"))
    owner = SimpleNamespace(
        game=SimpleNamespace(game_id=game_id, device_id="account-device"),
        try_lock_x=AsyncMock(return_value=object()),
        unlock=AsyncMock(),
        commit=AsyncMock(),
    )
    manager = object.__new__(MaaFWEmbeddedManager)
    manager.user_config = {uid: owner}
    manager.script_config = object()
    if remote:
        manager._leased_entries = {uid: owner}
    manager._account_ticket = None
    manager._account_owner = None
    manager._account_game_ticket = None
    manager._parent_device = object()
    manager._expander = SimpleNamespace(
        report_account_admission=lambda admitted: None,
        account_game_scope=account_game_scope,
    )
    manager._current_owner = lambda _uid: owner
    manager._fail_account_game = AsyncMock()
    manager._resolve_emulator_manager = AsyncMock()
    manager.task_info = SimpleNamespace(uid=uuid4())
    manager.script_info = SimpleNamespace(
        user_list=[user],
        current=SimpleNamespace(log=""),
        info=SimpleNamespace(name="script"),
    )
    manager.history = SimpleNamespace(save_user_history=AsyncMock())
    return manager, uid, user, owner


@pytest.mark.asyncio
async def test_resource_failure_uses_history_session_inside_lease(monkeypatch):
    from auto_mas_core.devices import task as devices

    manager, uid, user, _ = _device_selection(remote=True)
    save = manager.history.save_user_history
    monkeypatch.setattr(
        devices,
        "acquire_configured_device",
        AsyncMock(side_effect=RuntimeError("resource unavailable")),
    )
    assert await manager._select_account_game(0, uid, AsyncExitStack()) is False
    save.assert_awaited_once()
    args, kwargs = save.call_args
    assert args[0][0].status == "error"
    assert "resource unavailable" in args[0][0].message
    assert kwargs["script"] is manager.script_info
    assert kwargs["user"] is user
    assert kwargs["collect_attachments"] is False


@pytest.mark.parametrize("remote", [False, True])
@pytest.mark.asyncio
async def test_account_uses_its_own_bound_device_for_entire_run(monkeypatch, remote):
    from auto_mas_core.devices import task as devices
    from auto_mas_core.host.core import GameManager

    events = []
    host_binding = SimpleNamespace(game_id="independent", device_id="account-device")
    manager, uid, user, owner = _device_selection(remote=remote)
    if remote:
        # Simulate a reference that could not resolve before the SDK mounted the leased game.
        owner.game.game_id = "-"
        owner.game.device_id = "-"

        @asynccontextmanager
        async def game_scope(current):
            assert current is user
            events.append("mount")
            owner.game.game_id = host_binding.game_id
            owner.game.device_id = host_binding.device_id
            try:
                yield
            finally:
                events.append("release")
                owner.game.game_id = "-"
                owner.game.device_id = "-"

        manager._expander.account_game_scope = game_scope

    ticket = object()
    handle = SimpleNamespace(device_uid="account-device")

    async def acquire(config, *, subscriber_id, usage):
        assert config is owner
        assert (config.game.game_id, config.game.device_id) == (
            "independent",
            "account-device",
        )
        assert subscriber_id == manager.task_info.uid
        assert usage == user.info.name
        events.append("subscribe")
        return ticket, handle

    async def unsubscribe(actual):
        assert actual is ticket
        events.append("unsubscribe")

    monkeypatch.setattr(devices, "acquire_configured_device", acquire)
    monkeypatch.setattr(GameManager, "unsubscribe", unsubscribe)
    scope = AsyncExitStack()
    try:
        assert await manager._select_account_game(0, uid, scope)
        assert manager.device is handle
        events.append("account cleanup")
    finally:
        await manager._release_account_game(scope)

    assert events == (
        ["mount", "subscribe", "account cleanup", "unsubscribe", "release"]
        if remote
        else ["subscribe", "account cleanup", "unsubscribe"]
    )
    assert manager.device is manager._parent_device
    assert (host_binding.game_id, host_binding.device_id) == (
        "independent",
        "account-device",
    )
    owner.commit.assert_not_called()


@pytest.mark.parametrize("remote", [False, True])
@pytest.mark.asyncio
async def test_inherited_binding_does_not_request_another_device(monkeypatch, remote):
    from auto_mas_core.devices import task as devices

    lease = AsyncMock()
    acquire = AsyncMock()
    manager, uid, _, owner = _device_selection(
        remote=remote, game_id="@parent", account_game_scope=lease if remote else None
    )
    monkeypatch.setattr(devices, "acquire_configured_device", acquire)
    scope = AsyncExitStack()
    try:
        assert await manager._select_account_game(0, uid, scope)
        assert manager.device is manager._parent_device
    finally:
        await manager._release_account_game(scope)
    lease.assert_not_called()
    acquire.assert_not_called()
    owner.commit.assert_not_called()


@pytest.mark.parametrize("denied", [False, True], ids=["mount-fails", "host-denies"])
@pytest.mark.asyncio
async def test_device_scope_failure_records_history_once_and_releases_leases(
    monkeypatch, denied
):
    from app.execution_session import games
    from app.execution_session.errors import SessionUnsupported
    from app.execution_session.remote_runner import RemoteL3Runner
    from app.execution_session.rpc_bridge import Accounts, HistorySession
    from auto_mas_core.devices import task as devices
    from auto_mas_core.host.core import History

    manager, uid, user, worker_owner = _device_selection(remote=True)
    user.uid = uuid4()
    user.user_id = str(uid)
    user.name = user.info.name
    user.set_state = AsyncMock()
    script = manager.script_info
    script.uid = uuid4()
    script.root = manager.task_info
    script.users = {str(user.uid): user}
    script.name = script.info.name
    script.status = "运行"
    script.set_log = AsyncMock()
    del manager._fail_account_game
    manager._user_report_lines = {}
    manager.send_notice = AsyncMock()

    ticket = SimpleNamespace(token=uuid4())
    host_owner = SimpleNamespace(_lock_x=ticket.token, unlock=AsyncMock())
    runner = RemoteL3Runner(
        script, SimpleNamespace(_lock_x=uuid4(), users={str(uid): host_owner})
    )
    runner._held[str(user.uid)] = host_owner, ticket

    async def reserve(key, owner, **_kwargs):
        assert key == str(user.uid) and owner is host_owner
        if denied:
            raise SessionUnsupported("device reservation refused")
        runner.games.tickets[key] = ticket
        return {"uid": "independent", "device_id": "account-device"}

    async def call(method, **payload):
        return await runner.dispatch(method, payload)

    bridge = SimpleNamespace(call=call)
    accounts = Accounts(bridge, type(worker_owner))
    accounts._mounted_users[str(user.uid)] = worker_owner
    manager._expander.account_game_scope = accounts.game
    manager.history = HistorySession(bridge)
    reserve = AsyncMock(side_effect=reserve)
    mount = AsyncMock(side_effect=RuntimeError("approved device could not mount"))
    release = AsyncMock()
    record = AsyncMock()
    acquire = AsyncMock()
    monkeypatch.setattr(runner.games, "reserve", reserve)
    monkeypatch.setattr(games, "mount_client", mount)
    monkeypatch.setattr("auto_mas_core.host.core.GameManager.unsubscribe", release)
    monkeypatch.setattr(History, "record", record)
    monkeypatch.setattr(devices, "acquire_configured_device", acquire)

    scope = AsyncExitStack()
    try:
        assert not await manager._select_account_game(0, uid, scope)
        assert manager.device is None
        user.set_state.assert_awaited_once_with(status="异常")
        record.assert_awaited_once()
        row = record.await_args.args[0]
        assert row.status == "error"
        assert row.username == user.info.name
        reason = (
            "device reservation refused"
            if denied
            else "approved device could not mount"
        )
        assert reason in row.message
        assert reason in manager._user_report_lines[user.user_id]

        if denied:
            mount.assert_not_awaited()
            release.assert_not_awaited()
            host_owner.unlock.assert_awaited_once_with(ticket)
        else:
            mount.assert_awaited_once()
            # Mount failed after grant: the SDK returns the device before reporting,
            # but the original account lease remains valid until batch cleanup.
            release.assert_awaited_once_with(ticket)
            host_owner.unlock.assert_not_awaited()
    finally:
        await manager._release_account_game(scope)
        await runner.dispatch("release_user", {"uid": str(user.uid)})

    host_owner.unlock.assert_awaited_once_with(ticket)
    assert not runner.games.tickets
    acquire.assert_not_called()
    worker_owner.commit.assert_not_called()


@pytest.mark.asyncio
async def test_cancelled_acquisition_releases_the_account_game_scope(monkeypatch):
    from auto_mas_core.devices import task as devices

    events = []

    @asynccontextmanager
    async def game_scope(_user):
        events.append("mount")
        try:
            yield
        finally:
            events.append("release")

    acquire = AsyncMock(side_effect=asyncio.CancelledError)
    manager, uid, _, _ = _device_selection(remote=True, account_game_scope=game_scope)
    monkeypatch.setattr(devices, "acquire_configured_device", acquire)
    scope = AsyncExitStack()
    with pytest.raises(asyncio.CancelledError):
        try:
            await manager._select_account_game(0, uid, scope)
        finally:
            await manager._release_account_game(scope)
    assert events == ["mount", "release"]
    manager._fail_account_game.assert_not_awaited()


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
