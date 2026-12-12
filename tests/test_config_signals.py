"""托管复制与删除经共享集合信号管理 MaaFW 项目视图。"""

import asyncio
import json
from shutil import copy2
from threading import Event
from types import SimpleNamespace
from uuid import uuid4

import pytest
from app.config import config_manager
from app.core import Config
from app.plugin.services import ServiceRegistry
from app.plugin.types import LifecycleContext, PluginState
from maafw_adapter_kit import default_snapshot
from maafw_adapter_kit.config_signals import bind_config_signals
from maafw_adapter_kit.default_snapshot import is_empty_task_snapshot
from maafw_adapter_kit.services import (
    PROJECT_OWNER_REGISTER,
    PROJECT_OWNER_UNREGISTER,
    PROJECT_SCRIPT_CLONED,
    PROJECT_SCRIPT_REMOVED,
)
from maafw_native.layout import view_dir
from maafw_project_update.api import embedded
from maafw_project_update.host import owners
from maafw_project_update.host.owner_services import ServiceOwnerEntry
from maafw_project_update.plugin import Plugin as ProjectPlugin
from test_ui import mount_frontend

from maafw_adapter.config import MaaFWConfig, MaaFWUserConfig
from maafw_adapter.plugin import OWNER_NAME, OWNER_SERVICE, Plugin
from maafw_adapter.services import SLOT


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kind", "saved", "expected"),
    [("Win32", "desktop", None), ("Adb", "main", "unsupported_config")],
)
async def test_desktop_session_follows_project_controller(
    monkeypatch, tmp_path, kind, saved, expected
):
    from maafw_native.layout import view_dir

    monkeypatch.chdir(tmp_path)
    await mount_frontend(monkeypatch)
    payload = {"Run": {"ExecutionSession": saved}} if saved == "desktop" else {}
    uid, script = await Config.add_script("MaaFW", payload=payload)
    assert script.Run.ExecutionSession == saved
    assert Plugin.decl.desktop_session_reason(script, False) == "unsupported_config"
    probe = Plugin.decl.desktop_session_reason(script, False, defer_io=True)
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
    assert Plugin.decl.desktop_session_reason(script, True) == expected


@pytest.mark.asyncio
async def test_failed_activation_releases_owner_and_config_signals(monkeypatch):
    """宿主挂载失败后须能重新启用，不遗留上一实例的属主和复制回调。"""
    await mount_frontend(monkeypatch)
    monkeypatch.setattr(owners, "_OWNERS", {})
    registry = ServiceRegistry()
    project = ProjectPlugin()
    project.bind_services(registry)
    for service in (PROJECT_OWNER_REGISTER, PROJECT_OWNER_UNREGISTER):
        handler = getattr(project, project.provides_services[service])
        registry.register(service, handler, owner="maafw_project_update")
    adapter = Plugin()
    adapter.bind_services(registry)
    await adapter.pre_enable()
    await adapter.on_enable()
    try:
        assert owners.registered_owners() == (OWNER_NAME,)
        assert SLOT.bound
        await adapter.on_fail_cleanup(
            PluginState.ENABLING, LifecycleContext.NORMAL, RuntimeError("路由冲突")
        )
        assert owners.registered_owners() == ()
        assert not SLOT.bound
        source, _ = await Config.add_script(
            "MaaFW", payload={"Embedded": {"FollowSource": True}}
        )
        # 未订阅时复制只走宿主，专项不会在目标上关闭跟随来源。
        _, copied = await Config.add_script("MaaFW", str(source))
        assert copied.Embedded.FollowSource
        await adapter.on_enable()
        assert owners.registered_owners() == (OWNER_NAME,)
    finally:
        await adapter.on_disable()
    assert owners.registered_owners() == ()
    assert not SLOT.bound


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
        owner="maafw_adapter",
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
    monkeypatch, tmp_path, operation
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
    await mount_frontend(monkeypatch)
    record = Config.plugin_registry.by_name(OWNER_NAME)
    assert record is not None and record._plugin is not None
    adapter = record._plugin
    services = {
        name: getattr(adapter, method)
        for name, method in adapter.provides_services.items()
    }
    owner = ServiceOwnerEntry(OWNER_NAME, OWNER_SERVICE, services)
    monkeypatch.setitem(owners._OWNERS, OWNER_NAME, lambda: owner)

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
