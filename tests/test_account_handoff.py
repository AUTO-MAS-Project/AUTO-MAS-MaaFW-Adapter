"""只有轮到时仍为同一可运行账号，才可占用设备和执行任务。"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from auto_mas_core.devices import task as devices
from auto_mas_core.host.models_task import TaskItem, TaskScriptItem

from maafw_adapter import manager


def _account(name):
    return SimpleNamespace(
        Info=SimpleNamespace(Name=name, Status=True, RemainedDay=1),
        game=SimpleNamespace(game_id="-"),
        try_lock_x=AsyncMock(return_value=object()),
        unlock=AsyncMock(),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["delete", "replace", "disable", "expire"])
@pytest.mark.parametrize("when", ["after_check", "during_a", "waiting", "locked"])
async def test_changed_account_skipped_without_affecting_next(
    monkeypatch, change, when
):
    task = TaskItem.build()
    await task.activate()
    uid = task.scripts.add(
        TaskScriptItem, payload={"info": {"script_id": str(uuid4())}}
    )
    await task.scripts.commit()
    script = task.scripts[uid]
    run = manager.MaaFWEmbeddedManager(script)
    users = {uuid4(): _account(name) for name in "ABC"}
    a, b, c = users
    original = users[b]
    run.script_config = SimpleNamespace(Run=SimpleNamespace(ProxyTimesLimit=0))
    run.user_config = users
    run.runnable_user_uids = list(users)
    run._runnable_owners = users.copy()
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
    ran = []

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
