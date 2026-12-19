import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from auto_mas_core.host.core import GameManager
from test_account_handoff import accounts, prepare


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["error", "cancel", "cancel_during_release"])
async def test_release_failure_never_leaks_lock(monkeypatch, failure):
    users = await accounts()
    run, acquire, observed = await prepare(monkeypatch, users)
    a, b, c = users.keys()
    acquire.side_effect = [(a, None), (b, None), (c, None)]
    released = []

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
    reported = []
    append = type(run.script_info).append_log

    async def log(item, text):
        reported.append(text)
        await append(item, text)

    monkeypatch.setattr(type(run.script_info), "append_log", log)
    task = asyncio.create_task(run.main_task())
    if failure == "error":
        await task
        await run.final_task()
        assert observed == ["A", "B", "C"] and released == [a, b, c]
        assert run.script_info.status == "异常"
        assert "退订失败" in "".join(reported)
    else:
        with pytest.raises(asyncio.CancelledError):
            await task
        assert observed == ["A"] and released == [a]
    assert not any(u.is_locked for u in users.values())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("controller", "stage", "closes"),
    [
        ("Adb", "running", 1),
        ("Win32", "preflight", 0),
        ("Win32", "window_missing", 0),
        ("Win32", "running", 1),
        ("Win32", "after_script", 1),
    ],
)
async def test_crash_only_closes_a_controlled_device_once(
    monkeypatch, controller, stage, closes
):
    users = await accounts()
    run, _, _ = await prepare(monkeypatch, users)
    await run.prepare()
    run.script_config.Game = SimpleNamespace(
        LaunchMode="DirectExe" if controller == "Adb" else "AttachOnly",
        CloseMode="OnFailure",
    )
    kind = "emulator" if controller == "Adb" else "client"
    game_id, device_id = uuid4(), uuid4()
    config = SimpleNamespace(
        game=SimpleNamespace(
            game_id=game_id, device_id=device_id, unavailable_reason=""
        ),
        commit=AsyncMock(),
    )
    device = SimpleNamespace(
        device_uid=device_id,
        control=SimpleNamespace(
            config=SimpleNamespace(uid=game_id, info=SimpleNamespace(type=kind))
        ),
        close=AsyncMock(),
    )
    worker = run.build_worker(run.script_info.user_list[0], config, device=device)
    worker.run_plan = SimpleNamespace(controllerType=controller)
    worker.check_account = AsyncMock(
        return_value="Pass",
        side_effect=RuntimeError(stage) if stage == "preflight" else None,
    )
    worker.prepare = AsyncMock()
    run.script_config.Run.failure_replay_enabled = False
    worker._shutdown_runner = AsyncMock()
    worker._save_user_history = AsyncMock()
    worker.send_notice = AsyncMock()
    worker._settle_user = AsyncMock()
    worker._release_project_path = AsyncMock()
    worker._run_after_task = AsyncMock(side_effect=RuntimeError("after_script"))

    async def connect(plan, _interface):
        if stage == "window_missing":
            raise RuntimeError(stage)
        worker.opened_emulator = plan.controllerType == "Adb"
        return {}

    async def execute():
        await worker._prepare_device()
        if stage == "after_script":
            worker._user_teardown_pending = True
            return
        raise RuntimeError(stage)

    worker._build_device_config = connect
    worker.run_account = execute
    await worker.run()
    assert str(worker.error) == stage
    assert device.close.await_count == closes
    worker._shutdown_runner.assert_awaited_once()
    worker._release_project_path.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["emulator", "client", "attached"])
@pytest.mark.parametrize("inherited", [False, True])
async def test_failed_close_only_retries_with_same_parent_handle(
    monkeypatch, kind, inherited
):
    users = await accounts()
    run, _, _ = await prepare(monkeypatch, users)
    await run.prepare()
    run.check_result = "Pass"
    run.script_config.Game = SimpleNamespace(CloseMode="Always")
    device = SimpleNamespace(
        close=AsyncMock(side_effect=[RuntimeError("关闭失败"), None])
    )
    run.device = device if inherited else SimpleNamespace(close=AsyncMock())
    worker = run.build_worker(
        run.script_info.user_list[0], SimpleNamespace(), device=device
    )
    worker.opened_emulator = kind == "emulator"
    worker._desktop_opened = kind == "client"
    worker._desktop_attached = kind == "attached"
    worker._append_log = lambda *_: None
    try:
        with pytest.raises(RuntimeError, match="关闭"):
            await worker._finish_device(failed=True)
        assert device.close.await_count == 1
        await run.finish()
        await run.retry_pending_close()
        assert device.close.await_count == (2 if inherited else 1)
        if not inherited:
            run.device.close.assert_not_awaited()
    finally:
        worker._history_temp.cleanup()
