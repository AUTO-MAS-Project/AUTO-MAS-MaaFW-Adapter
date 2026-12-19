"""账号收尾时释放资源，并保留失败与取消状态。"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from app.config import ConfigCollection
from auto_mas_core.host.core import GameManager, History, Notify
from test_account_handoff import _prepare_manager

from maafw_adapter import account_run
from maafw_adapter.config import MaaFWUserConfig


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["error", "cancel", "cancel_during_release"])
async def test_game_unsubscribe_failure_is_local_to_account(monkeypatch, failure):
    users = ConfigCollection.build(MaaFWUserConfig)
    await users.activate()
    for name in "AB":
        users.add(
            MaaFWUserConfig,
            payload={
                "Info": {"Name": name, "Status": True, "RemainedDay": 1},
                "game": {"game_id": "-"},
            },
        )
    await users.commit()
    a, b = users.keys()
    run, acquire, _ = await _prepare_manager(monkeypatch, users)
    # 共用夹具默认跳过脚本收尾，这里保留真实汇总，只替换外部服务。
    del run._finalize_inner_task, run.final_task
    run._post_run_view_maintenance = AsyncMock()
    run.send_notice = AsyncMock()
    push = AsyncMock()
    monkeypatch.setattr(Notify, "push_proxy_result", push)
    monkeypatch.setattr(History, "record", AsyncMock())
    acquire.side_effect = [(a, None), (b, None)]
    script = run.script_info
    executed = []
    released = []

    async def execute():
        item = script.user_list[script.current_index]
        executed.append(item.name)
        await item.set_state(status="完成")

    async def unsubscribe(ticket):
        released.append(ticket)
        if ticket == a:
            if failure == "cancel":
                raise asyncio.CancelledError
            if failure == "cancel_during_release":
                task.cancel()
                await asyncio.sleep(0)
                return
            raise RuntimeError("退订失败")

    monkeypatch.setattr(GameManager, "unsubscribe", unsubscribe)
    run._build_inner_task = lambda route: SimpleNamespace(
        main_task=execute,
        _run_final_task=AsyncMock(),
        cur_user_item=script.user_list[script.current_index],
        proxy_report_line=lambda: "全部完成",
    )
    task = asyncio.create_task(run.main_task())
    try:
        if failure == "error":
            await task
        else:
            with pytest.raises(asyncio.CancelledError):
                await task
    finally:
        await run.callbacks.close()

    assert not users[a].is_locked and not users[b].is_locked
    if failure != "error":
        assert executed == ["A"] and released == [a]
        return

    assert executed == ["A", "B"] and released == [a, b]
    assert [item.status for item in script.user_list] == ["异常", "完成"]
    assert script.status == "异常"
    push.assert_awaited_once()
    report = push.await_args.kwargs["report"]
    assert (report.completed_count, report.uncompleted_count) == (1, 1)
    first, second = report.result.splitlines()[:2]
    assert "收尾失败" in first and "全部完成" not in first
    assert "全部完成" in second


@pytest.mark.asyncio
async def test_cancelling_after_script_releases_display_hold(monkeypatch):
    started = asyncio.Event()
    hold = Mock()
    run = object.__new__(account_run.MaaFWPluginAutoProxyTask)
    run._display_hold = hold
    run._user_teardown_pending = True
    run.cur_user_config = SimpleNamespace(
        Info=SimpleNamespace(IfScriptAfterTask=True, ScriptAfterTask="after")
    )

    async def after_script(*_args):
        started.set()
        await asyncio.Future()

    monkeypatch.setattr(account_run, "execute_script_task", after_script)
    task = asyncio.create_task(run._finalize_user())
    await asyncio.wait_for(started.wait(), timeout=2)
    hold.release.assert_not_called()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    hold.release.assert_called_once_with()
    assert run._display_hold is None
