"""托管复制与删除经共享集合信号管理 MaaFW 项目视图。"""

import asyncio
import json
from shutil import copy2
from threading import Event
from types import SimpleNamespace
from uuid import uuid4

import auto_mas_core.plugin as sdk_plugin
import pytest
import pytest_asyncio
from app.config import config_manager
from app.core import Config
from app.core import Plugin as HostPlugin
from app.plugin.calls import CallGate
from app.plugin.services import ServiceRegistry
from app.plugin.types import LifecycleContext, PluginState
from maafw_interface.host import default_snapshot
from maafw_interface.host.config_signals import bind_config_signals
from maafw_interface.host.default_snapshot import is_empty_task_snapshot
from maafw_interface.host.services import (
    PROJECT_SCRIPT_CLONED,
    PROJECT_SCRIPT_REMOVED,
)
from maafw_interface.native.layout import view_dir
from maafw_project_update.api import embedded
from maafw_project_update.host import owners
from maafw_project_update.plugin import NO_CLEANUP_ENV
from maafw_project_update.plugin import Plugin as ProjectPlugin
from test_ui import mount_frontend

from maafw_adapter.config import MaaFWConfig, MaaFWUserConfig
from maafw_adapter.plugin import OWNER_NAME, OWNER_SERVICE, Plugin
from maafw_adapter.services import SLOT


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kind", "saved", "expected"),
    [("Win32", "child_session", None), ("Adb", "main", "unsupported_config")],
)
async def test_execution_session_follows_project_controller(
    monkeypatch, tmp_path, kind, saved, expected
):
    from auto_mas_core.adapters.script import ExecutionSessionCheckContext
    from auto_mas_core.execution_session import ExecutionSessionSpec
    from maafw_interface.native.layout import view_dir

    monkeypatch.chdir(tmp_path)
    await mount_frontend(monkeypatch)
    payload = {"execution_session": {"target": saved}} if saved != "main" else {}
    uid, script = await Config.add_script("MaaFW", payload=payload)
    assert script.execution_session.target == saved
    child_unprivileged = ExecutionSessionCheckContext(
        ExecutionSessionSpec(kind="child_session")
    )
    child_elevated = ExecutionSessionCheckContext(
        ExecutionSessionSpec(kind="child_session")
    )
    assert (
        await Plugin.decl.execution_session_reason(script, child_unprivileged)
        == "unsupported_config"
    )
    probe = Plugin.decl.execution_session_check(script, child_unprivileged)
    assert callable(probe)
    root = view_dir(str(uid))
    root.mkdir(parents=True)
    (root / "interface.json").write_text(
        json.dumps(
            {
                "interface_version": 2,
                "name": "SessionTest",
                "controller": [{"name": "Test", "type": kind}],
                "task": [{"name": "Daily", "entry": "Daily"}],
            }
        ),
        encoding="utf-8",
    )
    assert await asyncio.to_thread(probe) == expected
    assert (
        await Plugin.decl.execution_session_reason(script, child_elevated) == expected
    )


def _publish(registry, plugin, owner):
    """按宿主顺序，在 on_enable 返回后才发布带调用门的服务。"""
    gate = CallGate()
    for service, method in plugin.provides_services.items():
        registry.register(service, gate.wrap(getattr(plugin, method)), owner=owner)


@pytest_asyncio.fixture
async def project_services(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(NO_CLEANUP_ENV, "1")
    registry = ServiceRegistry()
    monkeypatch.setattr(HostPlugin, "services", registry)
    assert sdk_plugin.services is registry
    project = ProjectPlugin()
    project.bind_services(registry)
    await project.on_enable()
    try:
        _publish(registry, project, "maafw_project_update")
        yield registry
    finally:
        if registry.accepting:
            await project.on_disable()
        else:
            await project.on_teardown()
        registry.unregister_owner("maafw_project_update")


@pytest_asyncio.fixture
async def published_adapter(monkeypatch, project_services):
    await mount_frontend(monkeypatch)
    record = Config.plugin_registry.by_name(OWNER_NAME)
    assert record is not None and record._plugin is not None
    adapter = record._plugin
    adapter.bind_services(project_services)
    await adapter.on_enable()
    try:
        _publish(project_services, adapter, OWNER_NAME)
        yield project_services
    finally:
        await adapter.on_disable()
        project_services.unregister_owner(OWNER_NAME)


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["bind", "mount", "disable", "teardown"])
async def test_cleanup_releases_owner_and_config_signals(
    monkeypatch, project_services, stage
):
    """绑定失败、挂载回滚、停用和退出不能遗留可查询的属主或复制回调。"""
    await mount_frontend(monkeypatch)
    registry = project_services
    adapter = Plugin()
    adapter.bind_services(registry)
    await adapter.pre_enable()

    if stage == "bind":

        def reject_signals(*args, **kwargs):
            assert owners.registered_owners() == ()
            raise RuntimeError("信号绑定失败")

        with monkeypatch.context() as patch:
            patch.setattr("maafw_adapter.plugin.bind_config_signals", reject_signals)
            with pytest.raises(RuntimeError, match="信号绑定失败"):
                await adapter.on_enable()
    else:
        await adapter.on_enable()
        assert SLOT.bound
        assert owners.registered_owners() == ()
        _publish(registry, adapter, OWNER_NAME)
        assert owners.registered_owners() == (OWNER_NAME,)

    if stage in ("bind", "mount"):
        # 宿主先撤销服务，随后调用失败收尾。
        registry.unregister_owner(OWNER_NAME)
        await adapter.on_fail_cleanup(
            PluginState.ENABLING, LifecycleContext.NORMAL, RuntimeError("启用失败")
        )
    elif stage == "teardown":
        # 退出仅密封目录，元数据仍在，服务已不可调用。
        registry.seal()
        await adapter.on_teardown()
        assert registry.list_services()[f"{OWNER_SERVICE}.list"] == OWNER_NAME
    else:
        await adapter.on_disable()
        registry.unregister_owner(OWNER_NAME)

    assert owners.registered_owners() == ()
    assert not SLOT.bound
    source, _ = await Config.add_script(
        "MaaFW", payload={"Embedded": {"FollowSource": True}}
    )
    _, copied = await Config.add_script("MaaFW", str(source))
    assert copied.Embedded.FollowSource
    if stage == "teardown":
        return

    replacement = Plugin()
    replacement.bind_services(registry)
    await replacement.pre_enable()
    await replacement.on_enable()
    try:
        _publish(registry, replacement, OWNER_NAME)
        assert owners.registered_owners() == (OWNER_NAME,)
        name, record = owners.find_managed(str(source))
        assert (name, record.uid) == (OWNER_NAME, str(source))
    finally:
        await replacement.on_disable()
        registry.unregister_owner(OWNER_NAME)
    assert owners.registered_owners() == ()
    assert not SLOT.bound


@pytest.mark.asyncio
async def test_mixed_owner_services_cannot_claim_project(published_adapter):
    registry = published_adapter
    uid, _ = await Config.add_script("MaaFW")
    assert owners.find_managed(str(uid))[0] == OWNER_NAME
    read = f"{OWNER_SERVICE}.read"
    method = registry.require(read)
    registry.unregister(read, owner=OWNER_NAME)
    with pytest.raises(TypeError, match=owners.NO_OWNER_MESSAGE):
        owners.find_managed(str(uid))
    # 同一实际方法也须有正确的服务注册者，不能借另一个插件补齐缺口。
    registry.register(read, method, owner="other")
    with pytest.raises(TypeError, match=owners.NO_OWNER_MESSAGE):
        owners.find_managed(str(uid))
    registry.unregister_owner("other")
    registry.register(read, method, owner=OWNER_NAME)
    assert owners.find_managed(str(uid))[0] == OWNER_NAME


@pytest.mark.asyncio
async def test_project_copy_and_cleanup_follow_config_commit(monkeypatch):
    await mount_frontend(monkeypatch)
    scripts = Config.ScriptConfig
    projects: set[str] = set()
    clone_sources: list[str] = []

    async def run(family, request):
        if family == PROJECT_SCRIPT_CLONED:
            clone_sources.append(request["source_id"])
            projects.add(request["target_id"])
        elif family == PROJECT_SCRIPT_REMOVED:
            projects.remove(request["script_id"])
        else:
            raise AssertionError(family)
        return SimpleNamespace(reason=None, failed=False, get=lambda key: None)

    disconnect = bind_config_signals(
        scripts,
        MaaFWConfig,
        MaaFWUserConfig,
        owner=OWNER_NAME,
        client=lambda label: SimpleNamespace(run=run),
    )
    try:
        source, _ = await Config.add_script(
            "MaaFW", payload={"Embedded": {"FollowSource": True}}
        )
        assert not projects and not clone_sources
        with pytest.raises(RuntimeError, match="外层取消"):
            async with config_manager.transaction():
                await Config.add_script("MaaFW", str(source))
                raise RuntimeError("外层取消")
        assert list(scripts.keys()) == [source]
        assert not projects and not clone_sources

        copied, entry = await Config.add_script("MaaFW", str(source))
        assert not entry.Embedded.FollowSource
        assert clone_sources == [str(source)]
        assert projects == {str(copied)}

        with pytest.raises(RuntimeError, match="外层取消"):
            async with config_manager.transaction():
                scripts.remove(copied)
                await scripts.commit()
                raise RuntimeError("外层取消")
        assert projects == {str(copied)}

        scripts.remove(copied)
        await scripts.commit()
        assert projects == set()
    finally:
        disconnect()


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["reimport", "reuse", "sync"])
async def test_same_source_project_fills_empty_account_queue(
    monkeypatch, tmp_path, operation, published_adapter
):
    """来源路径未变时，经属主服务在导入返回前保存项目默认任务。"""
    host = tmp_path / "host"
    host.mkdir()
    monkeypatch.chdir(host)
    source = tmp_path / "source"
    source.mkdir()
    interface = source / "interface.json"
    interface.write_text(
        json.dumps(
            {
                "interface_version": 2,
                "name": "TestProject",
                "task": [{"name": "Daily", "entry": "Daily", "default_check": True}],
            }
        ),
        encoding="utf-8",
    )
    assert owners.registered_owners() == (OWNER_NAME,)

    def materialize(script_id):
        view = view_dir(script_id)
        view.mkdir(parents=True)
        copy2(interface, view / interface.name)

    def import_project(script_id, source_path, **_kwargs):
        assert source_path == str(source)
        materialize(script_id)
        return {
            "report": {},
            "followSource": {},
            "sourceVersion": "1.0.0",
            "importedAt": "2026-01-01T00:00:00+00:00",
        }

    def clone_project(_source_id, target_id, **_kwargs):
        materialize(target_id)
        return True

    monkeypatch.setattr(embedded, "import_embedded_project", import_project)
    monkeypatch.setattr(embedded, "clone_embedded_copy", clone_project)
    script_uid, script = await Config.add_script(
        "MaaFW",
        payload={
            "Info": {"Path": str(source)},
            "Embedded": {"FollowSource": operation == "sync"},
        },
    )
    script_id = str(script_uid)
    user_uid, user = await Config.add_user(script_id)
    assert is_empty_task_snapshot(user.Task.TaskSnapshot)

    if operation == "reimport":
        reply = await embedded.reimport_embedded(script_id, str(source))
    elif operation == "sync":
        reply = await embedded.sync_embedded(script_id)
    else:
        source_uid, _ = await Config.add_script(
            "MaaFW", payload={"Info": {"Path": str(source)}}
        )
        reply = await embedded.clone_embedded(script_id, str(source_uid))

    assert reply.code == 200, reply.message
    assert str(script.Info.Path) == str(source)
    _, accounts = await Config.get_user(script_id, str(user_uid))
    snapshot = json.loads(accounts[str(user_uid)]["Task"]["TaskSnapshot"])
    assert snapshot["taskOrder"] == ["Daily"]
    assert snapshot["taskChecked"] == {"Daily": True}


@pytest.mark.asyncio
async def test_opening_old_account_first_exposes_backfilled_defaults(
    monkeypatch, tmp_path
):
    monkeypatch.chdir(tmp_path)
    script_id, empty_id, edited_id = map(str, (uuid4(), uuid4(), uuid4()))
    view = view_dir(script_id)
    view.mkdir(parents=True)
    (view / "interface.json").write_text(
        json.dumps(
            {
                "interface_version": 2,
                "name": "TestProject",
                "task": [
                    {"name": "Daily", "entry": "Daily", "default_check": True},
                    {"name": "Custom", "entry": "Custom"},
                ],
            }
        ),
        encoding="utf-8",
    )
    edited_queue = {"taskOrder": ["Custom"], "taskChecked": {"Custom": True}}
    users = {
        "order": [
            {"uid": uid, "type": "MaaFWUserConfig"} for uid in (empty_id, edited_id)
        ],
        "data": {
            empty_id: {"Task": {"TaskSnapshot": "{}"}},
            edited_id: {"Task": {"TaskSnapshot": json.dumps(edited_queue)}},
        },
    }
    await mount_frontend(
        monkeypatch,
        script_payload={
            "order": [{"uid": script_id, "type": "MaaFWConfig"}],
            "data": {script_id: {"users": users}},
        },
    )
    scripts = Config.ScriptConfig
    disconnect = bind_config_signals(
        scripts, MaaFWConfig, MaaFWUserConfig, owner=OWNER_NAME, client=pytest.fail
    )
    try:
        await scripts.activate(fast_init=True)
        _, accounts = await Config.get_user(script_id, None)
        default = json.loads(accounts[empty_id]["Task"]["TaskSnapshot"])
        retained = json.loads(accounts[edited_id]["Task"]["TaskSnapshot"])
        assert default["taskOrder"] == ["Daily"]
        assert default["taskChecked"] == {"Daily": True}
        assert retained == edited_queue
    finally:
        disconnect()


@pytest.mark.asyncio
async def test_switching_project_during_default_queue_build_discards_old_result(
    monkeypatch, tmp_path
):
    host = tmp_path / "host"
    host.mkdir()
    monkeypatch.chdir(host)
    project_a, project_b = tmp_path / "source-a", tmp_path / "source-b"
    project_a.mkdir()
    project_b.mkdir()
    await mount_frontend(monkeypatch)
    script_uid, script = await Config.add_script(
        "MaaFW", payload={"Info": {"Path": str(project_a)}}
    )
    script_id = str(script_uid)
    user_uid, user = await Config.add_user(script_id)
    build_started = {task: Event() for task in ("A", "B")}
    allow_result = {task: Event() for task in ("A", "B")}
    pending = iter(("A", "B"))

    def build(_script_id, _targets):
        task = next(pending)
        build_started[task].set()
        assert allow_result[task].wait(5)
        return {
            str(user_uid): (
                json.dumps({"taskOrder": [task], "taskChecked": {task: True}}),
                task,
            )
        }

    monkeypatch.setattr(default_snapshot, "_build_default_snapshots", build)
    first = asyncio.create_task(
        default_snapshot.fill_default_task_snapshots(script_id, script)
    )
    second = None
    try:
        assert await asyncio.to_thread(build_started["A"].wait, 5)
        await Config.update_script(script_id, {"Info": {"Path": str(project_b)}})
        second = asyncio.create_task(
            default_snapshot.fill_default_task_snapshots(script_id, script)
        )
        assert await asyncio.to_thread(build_started["B"].wait, 5)
        allow_result["A"].set()
        await first
        assert is_empty_task_snapshot(user.Task.TaskSnapshot)
        allow_result["B"].set()
        await second
        assert json.loads(user.Task.TaskSnapshot)["taskOrder"] == ["B"]
    finally:
        for event in allow_result.values():
            event.set()
        await first
        if second is not None:
            await second
