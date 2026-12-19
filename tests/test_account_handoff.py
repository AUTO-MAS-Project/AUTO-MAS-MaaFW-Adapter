"""沿用真实 L3 锁、资源派发与 L4 构造，只替换外部执行。"""

import asyncio
import weakref
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from app.config import ConfigCollection
from app.task import user_expander
from auto_mas_core.host.models_task import TaskItem, TaskScriptItem, TaskUserItem
from maafw_interface.host.project_texts import SKIP_OCCUPIED

from maafw_adapter.config import MaaFWUserConfig
from maafw_adapter.expander import MaaFWExpander


async def accounts():
    users = ConfigCollection.build(MaaFWUserConfig)
    await users.activate()
    for name in "ABC":
        users.add(
            MaaFWUserConfig,
            payload={"Info": {"Name": name, "Status": True, "RemainedDay": 1}},
        )
    await users.commit()
    return users


async def prepare(monkeypatch, users):
    task = TaskItem.build()
    await task.activate()
    uid = task.scripts.add(
        TaskScriptItem, payload={"info": {"script_id": str(uuid4())}}
    )
    await task.scripts.commit()
    script = task.scripts[uid]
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
    for item, entry in zip(script.user_list, users.values(), strict=True):
        item._config_ref = weakref.ref(entry)
    config = SimpleNamespace(
        users=users,
        UserData=users,
        Run=SimpleNamespace(ProxyTimesLimit=0),
        commit=AsyncMock(),
    )
    run = MaaFWExpander(script, config)

    run._check = AsyncMock(return_value="Pass")
    run.before_run = AsyncMock()
    run._runtime = SimpleNamespace(root=None, pool_id="test")
    run._settle = AsyncMock()
    run.limit_reached = Mock(return_value=False)
    run.archive_user = Mock()
    acquire = AsyncMock(return_value=(None, None))
    monkeypatch.setattr(user_expander, "acquire_configured_device", acquire)
    observed = []

    async def spawn(worker):
        assert worker.user_config.is_locked
        assert worker.cur_user_item is worker.user_info
        assert worker.cur_user_config is worker.user_config
        observed.append(worker.user_info.name)
        worker.check_account = AsyncMock(return_value="Pass")
        await worker.check()
        worker._history_temp.cleanup()
        await worker.user_info.set_state(status="完成")

    run.spawn = spawn
    return run, acquire, observed


@pytest.mark.asyncio
async def test_busy_project_keeps_unstarted_accounts_skipped(monkeypatch):
    from auto_mas_core.host.core import Publisher

    send = AsyncMock()
    monkeypatch.setattr(Publisher, "send", send)
    run, acquire, _ = await prepare(monkeypatch, await accounts())
    run._check.return_value = SKIP_OCCUPIED
    await run.main_task()
    await run.final_task()
    assert run.script_info.status == "跳过"
    assert all(item.status == "跳过" for item in run.script_info.user_list)
    assert any(
        call.kwargs.get("data")
        and getattr(call.kwargs["data"], "message", None) == SKIP_OCCUPIED
        for call in send.await_args_list
    )
    assert run.script_info._plugin_has_admitted_user is None
    acquire.assert_not_awaited()


@pytest.mark.asyncio
async def test_failed_preparation_leaves_admission_to_host(monkeypatch):
    run, acquire, _ = await prepare(monkeypatch, await accounts())
    run.before_run.side_effect = RuntimeError("准备失败")
    with pytest.raises(RuntimeError, match="准备失败"):
        await run.main_task()
    assert run.script_info._plugin_has_admitted_user is None
    acquire.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["delete", "replace", "disable", "expire"])
@pytest.mark.parametrize(
    "when", ["initial", "after_check", "during_a", "waiting", "locked"]
)
async def test_recheck_while_dispatching(monkeypatch, change, when):
    users = await accounts()
    a, b, c = users.keys()
    original = users[b]
    run, acquire, observed = await prepare(monkeypatch, users)
    snapshot = tuple(run.script_info.user_list)
    lookup = users.get
    replacement = (await accounts()).values()
    changed = False

    async def mutate(*_):
        nonlocal changed
        changed = True
        if change == "disable":
            original.Info.Status = False
        if change == "expire":
            original.Info.RemainedDay = 0
        await original.commit()

    def find(key):
        if changed and str(key) == str(b):
            if change == "delete":
                return None
            if change == "replace":
                return next(iter(replacement))
        return lookup(key)

    run.user_collection = lambda script: SimpleNamespace(get=find)
    if when == "initial":
        await mutate()
    if when == "after_check":
        run.before_run.side_effect = mutate
    if when == "during_a":
        spawn = run.spawn

        async def change_after_account(worker):
            await spawn(worker)
            if worker.user_info.name == "A":
                await mutate()

        run.spawn = change_after_account
    lock = type(original).try_lock_x

    async def attempt(owner, **kwargs):
        first = owner is original and not changed and when in ("waiting", "locked")
        if first and when == "waiting":
            await mutate()
            return None
        ticket = await lock(owner, **kwargs)
        if first:
            await mutate()
        return ticket

    monkeypatch.setattr(type(original), "try_lock_x", attempt)
    if when == "waiting":
        from app.core.task_manager import TaskManager

        monkeypatch.setattr(
            TaskManager, "describe_lock_holders", lambda *a, **kw: "test"
        )
        monkeypatch.setattr(
            user_expander,
            "asyncio",
            SimpleNamespace(
                sleep=AsyncMock(),
                create_task=asyncio.create_task,
                CancelledError=asyncio.CancelledError,
            ),
        )
    await run.main_task()
    assert observed == ["A", "C"]
    assert all(x is y for x, y in zip(run.script_info.user_list, snapshot, strict=True))
    assert [c.args[0].uid for c in acquire.await_args_list] == [a, c]
    assert [c.args[0].uid for c in run.archive_user.call_args_list] == [a, c]
    assert run.script_info._plugin_has_admitted_user is True
    assert not any(u.is_locked for u in users.values())
    expected = "异常" if change in ("delete", "replace") else "跳过"
    assert [u.status for u in snapshot] == ["完成", expected, "完成"]


@pytest.mark.asyncio
@pytest.mark.parametrize("when", ["after_check", "after_listing"])
async def test_soft_deleted_user_not_read(monkeypatch, when):
    users = await accounts()
    a, b, c = users.keys()
    deleted = users[b]
    run, acquire, observed = await prepare(monkeypatch, users)

    async def remove(*_):
        if b in users:
            users.remove(b)
            await users.commit()

    if when == "after_check":
        run._check.side_effect = lambda: "Pass"
        await remove()
    else:
        run.before_run.side_effect = remove
    await run.main_task()
    assert deleted.deleted
    assert observed == ["A", "C"]
    assert [x.args[0].uid for x in acquire.await_args_list] == [a, c]
    assert all(call.args[0] is not deleted for call in run.limit_reached.call_args_list)
    assert all(call.args[0] is not deleted for call in run.archive_user.call_args_list)


@pytest.mark.asyncio
async def test_no_admission(monkeypatch):
    users = await accounts()
    run, acquire, observed = await prepare(monkeypatch, users)
    for owner in users.values():
        owner.Info.Status = False
        await owner.commit()
    await run.main_task()
    assert not observed and run.script_info._plugin_has_admitted_user is False
    run.before_run.assert_not_awaited()
    acquire.assert_not_awaited()
