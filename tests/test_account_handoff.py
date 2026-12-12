"""只有轮到时仍为同一可运行账号，才可占用设备和执行任务。"""

import asyncio
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import UUID, uuid4

import pytest
from app.config import ConfigCollection, DeletedNodeError
from auto_mas_core.devices import task as devices
from auto_mas_core.host.models_task import TaskItem, TaskScriptItem, TaskUserItem
from auto_mas_core.utils import UTC4
from maafw_adapter_kit.project_texts import SKIP_OCCUPIED

from maafw_adapter import manager
from maafw_adapter.config import MaaFWUserConfig
from maafw_adapter.expander import MaaFWExpander


def _account(name):
    return SimpleNamespace(
        Info=SimpleNamespace(Name=name, Status=True, RemainedDay=1),
        game=SimpleNamespace(game_id="-"),
        try_lock_x=AsyncMock(return_value=object()),
        unlock=AsyncMock(),
    )


async def _prepare_manager(monkeypatch, users):
    task = TaskItem.build()
    await task.activate()
    uid = task.scripts.add(
        TaskScriptItem, payload={"info": {"script_id": str(uuid4())}}
    )
    await task.scripts.commit()
    script = task.scripts[uid]
    # 按 L1 受理顺序发布固定的用户运行节点。之后不能重建名单来模拟准入。
    await script.set_users(
        [
            TaskUserItem(
                user_id=str(key),
                name=users[key].Info.Name,
                info={"params": {"profile": str(key)}},
            )
            for key in users.keys()
        ]
    )
    config = SimpleNamespace(
        Run=SimpleNamespace(ProxyTimesLimit=0),
        UserData=SimpleNamespace(get=lambda key: users.get(UUID(key))),
    )
    expander = MaaFWExpander(script, config)
    run = manager.MaaFWEmbeddedManager(script, expander=expander)
    run.script_config = config
    run.user_config = users
    run._snapshot_runnable_users()
    run.check = AsyncMock(return_value="Pass")
    run._resolve_auto_update_mode = AsyncMock(return_value="Off")
    run._record_project_run = AsyncMock()
    run._runtime_pool_route = AsyncMock()
    run._finalize_inner_task = AsyncMock()
    run.final_task = AsyncMock()
    acquire = AsyncMock(return_value=(None, None))
    archive = Mock()
    monkeypatch.setattr(devices, "acquire_configured_device", acquire)
    monkeypatch.setattr(manager, "archive_native_backup", Mock())
    monkeypatch.setattr(manager, "archive_mas_runtime_backup", archive)
    monkeypatch.setattr(manager, "read_overlay_values", lambda _: {})
    return run, acquire, archive


@pytest.mark.asyncio
async def test_busy_project_keeps_unstarted_accounts_skipped(monkeypatch):
    users = {uuid4(): _account("A")}
    run, acquire, _ = await _prepare_manager(monkeypatch, users)
    del run.final_task
    run.check = AsyncMock(return_value=SKIP_OCCUPIED)
    run.send_notice = AsyncMock()
    try:
        await run.main_task()
        await run.final_task()
    finally:
        await run.callbacks.close()
    assert run.script_info.log == SKIP_OCCUPIED
    assert run.script_info.status == "跳过"
    assert [item.status for item in run.script_info.user_list] == ["跳过"]
    assert run.script_info._plugin_has_admitted_user is None
    run.send_notice.assert_awaited_once_with(level="warning", message=SKIP_OCCUPIED)
    acquire.assert_not_awaited()


@pytest.mark.asyncio
async def test_failed_preparation_leaves_admission_to_host(monkeypatch):
    run, acquire, _ = await _prepare_manager(monkeypatch, {uuid4(): _account("A")})
    run._record_project_run = AsyncMock(side_effect=RuntimeError("准备失败"))
    try:
        with pytest.raises(RuntimeError, match="准备失败"):
            await run.main_task()
    finally:
        await run.callbacks.close()
    assert run.script_info._plugin_has_admitted_user is None
    acquire.assert_not_awaited()


@pytest.mark.asyncio
async def test_dispatch_preserves_host_snapshot_and_skips_initially_disabled(
    monkeypatch,
):
    users = {uuid4(): _account(name) for name in "ABC"}
    a, b, c = users
    users[b].Info.Status = False
    run, acquire, _ = await _prepare_manager(monkeypatch, users)
    script = run.script_info
    snapshot = tuple(script.user_list)
    # 受理后新增、重排或重新启用账号，不能改变已派发的本轮名单。
    users[b].Info.Status = True
    users[a] = users.pop(a)
    users[uuid4()] = _account("D")
    observed = []

    async def execute():
        item = script.user_list[script.current_index]
        observed.append(item.info.params["profile"])
        await item.set_state(status="完成")

    run._build_inner_task = lambda route: SimpleNamespace(main_task=execute)
    try:
        await run.main_task()
    finally:
        await run.callbacks.close()
    assert observed == [str(a), str(c)]
    assert [item.status for item in script.user_list] == ["完成", "跳过", "完成"]
    assert all(
        before is after
        for before, after in zip(snapshot, script.user_list, strict=True)
    )
    assert [call.args[0] for call in acquire.await_args_list] == [users[a], users[c]]


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["delete", "replace", "disable", "expire"])
@pytest.mark.parametrize("when", ["after_check", "during_a", "waiting", "locked"])
async def test_changed_account_skipped_without_affecting_next(
    monkeypatch, change, when
):
    users = {uuid4(): _account(name) for name in "ABC"}
    a, b, c = users
    original = users[b]
    run, acquire, archive = await _prepare_manager(monkeypatch, users)
    script = run.script_info
    ran = []
    admissions = []

    async def acquire_device(*args, **kwargs):
        admissions.append(script._plugin_has_admitted_user)
        return None, None

    acquire.side_effect = acquire_device

    def invalidate():
        if change == "delete":
            del users[b]
        elif change == "replace":
            users[b] = _account("B")
        elif change == "disable":
            original.Info.Status = False
        else:
            original.Info.RemainedDay = 0

    async def execute():
        item = script.user_list[script.current_index]
        ran.append(item.name)
        if item.name == "A" and when == "during_a":
            invalidate()
        await item.set_state(status="完成")

    run._build_inner_task = lambda route: SimpleNamespace(main_task=execute)
    if when == "after_check":
        invalidate()
    elif when == "waiting":
        # 首次取锁未成功，在一次重试间隔内发生变更。
        original.try_lock_x.side_effect = [None, object()]
        monkeypatch.setattr(
            manager,
            "asyncio",
            SimpleNamespace(
                sleep=AsyncMock(side_effect=lambda _: invalidate()),
                CancelledError=asyncio.CancelledError,
            ),
        )
    elif when == "locked":
        # 已发出的锁票仍属旧对象，变更恰好发生在取锁返回之前。
        def grant(**kwargs):
            invalidate()
            return original.try_lock_x.return_value

        original.try_lock_x.side_effect = grant

    try:
        await run.main_task()
    finally:
        await run.callbacks.close()
    assert ran == ["A", "C"]
    assert admissions == [True, True]
    assert script._plugin_has_admitted_user is True
    assert [item.status for item in script.user_list] == ["完成", "跳过", "完成"]
    assert [call.args[0] for call in acquire.await_args_list] == [users[a], users[c]]
    assert [call.args[1] for call in archive.call_args_list] == [str(a), str(c)]
    assert original.try_lock_x.await_count == int(when in {"waiting", "locked"})
    if when == "locked":
        original.unlock.assert_awaited_once_with(original.try_lock_x.return_value)
    else:
        original.unlock.assert_not_awaited()
    for owner in (users[a], users[c]):
        owner.unlock.assert_awaited_once_with(owner.try_lock_x.return_value)


@pytest.mark.asyncio
@pytest.mark.parametrize("when", ["after_check", "after_listing"])
async def test_soft_deleted_user_is_not_read_for_display_or_quota(monkeypatch, when):
    # A 已用完额度，让 all() 必须继续检查后续账号，不能因第一项为假而漏测。
    users = ConfigCollection.build(MaaFWUserConfig)
    await users.activate()
    date = datetime(2026, 1, 2, tzinfo=UTC4)
    monkeypatch.setattr(manager, "proxy_today", lambda: date.strftime("%Y-%m-%d"))
    for name in "ABC":
        users.add(
            MaaFWUserConfig,
            payload={
                "Info": {"Name": name, "Status": True, "RemainedDay": 1},
                "Data": {"LastProxyDate": date, "ProxyTimes": int(name == "A")},
                "game": {"game_id": "-"},
            },
        )
    await users.commit()
    a, b, c = users.keys()
    removed = users[b]
    run, acquire, archive = await _prepare_manager(monkeypatch, users)
    run.script_config.Run.ProxyTimesLimit = 1

    async def delete_b():
        users.remove(b)
        await users.commit()
        assert removed.deleted
        with pytest.raises(DeletedNodeError):
            _ = removed.Info.Name
        return "Off"

    async def execute():
        item = run.script_info.user_list[run.script_info.current_index]
        await item.set_state(status="完成")

    run._build_inner_task = lambda route: SimpleNamespace(main_task=execute)
    try:
        if when == "after_check":
            await delete_b()
        else:
            run._resolve_auto_update_mode = delete_b
        await run.main_task()
    finally:
        await run.callbacks.close()
    assert run.script_info._plugin_has_admitted_user is True
    assert [(item.name, item.status) for item in run.script_info.user_list] == [
        ("A", "完成"),
        ("B", "跳过"),
        ("C", "完成"),
    ]
    assert [call.args[0].uid for call in acquire.await_args_list] == [a, c]
    assert [call.args[1] for call in archive.call_args_list] == [str(a), str(c)]
    assert not users[a].is_locked and not users[c].is_locked


@pytest.mark.asyncio
async def test_displayed_users_do_not_count_as_admitted_when_all_invalid(monkeypatch):
    users = {uuid4(): _account(name) for name in "ABC"}
    a, b, c = users
    run, acquire, archive = await _prepare_manager(monkeypatch, users)
    script = run.script_info

    async def invalidate_after_listing():
        assert [item.name for item in script.user_list] == ["A", "B", "C"]
        assert script._plugin_has_admitted_user is None
        del users[a]
        users[b].Info.Status = False
        return "Off"

    def expire_while_locking(**kwargs):
        users[c].Info.RemainedDay = 0
        return users[c].try_lock_x.return_value

    run._resolve_auto_update_mode = invalidate_after_listing
    users[c].try_lock_x.side_effect = expire_while_locking
    try:
        await run.main_task()
    finally:
        await run.callbacks.close()
    assert [item.status for item in script.user_list] == ["跳过"] * 3
    assert script._plugin_has_admitted_user is False
    users[c].unlock.assert_awaited_once_with(users[c].try_lock_x.return_value)
    acquire.assert_not_awaited()
    archive.assert_not_called()
