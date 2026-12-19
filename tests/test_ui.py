"""验证通用 MaaFW 的编辑块、原生前端产物挂载和 wheel 分发。"""

import json
import os
from email.parser import BytesParser
from pathlib import Path
from shutil import copy2, copytree
from urllib.parse import urlsplit
from zipfile import ZipFile

import pytest
from app.api import plugin_router, scripts_router
from app.api._config_editors import config_editor_context
from app.config import ConfigCollection, config_manager
from app.core import Config, Plugin
from app.core.i18n import I18nManager
from app.models.config import PluginRecord, PluginRegistryCollection
from app.plugin.calls import CallGate
from app.plugin.frontend import MountedFrontend
from app.plugin.http import HttpRegistry
from app.plugin.types import PluginState
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from maafw_interface.host.services import (
    PROJECT_MANAGED_FIND,
    PROJECT_VIEW_ENSURE,
    Reply,
)
from maafw_interface.host.snapshot_privacy import (
    masked_global_inputs,
    public_queue_snapshot,
)
from maafw_interface.native.layout import view_dir

import maafw_adapter
from maafw_adapter import panel_api, shell_api
from maafw_adapter.config import MaaFWConfig
from maafw_adapter.plugin import Plugin as Adapter

NAME = "maafw_adapter"
SOURCE = Path(__file__).resolve().parents[1]
PACKAGE = Path(maafw_adapter.__file__).resolve().parent
LOCALES = ("zh-CN", "en-US", "ja-JP")


async def mount_frontend(monkeypatch, *, script_payload=None):
    scripts = ConfigCollection.build([MaaFWConfig], payload=script_payload)
    registry = PluginRegistryCollection.build()
    if script_payload is None:
        await scripts.activate()
    await registry.activate()
    record_id = registry.add(
        PluginRecord,
        payload={"info": {"plugin_name": NAME, "state": PluginState.ENABLED}},
    )
    await registry.commit()
    adapter = Adapter()
    record = registry[record_id]
    record._plugin_cls = Adapter
    record._plugin = adapter
    monkeypatch.setattr(Config, "ScriptConfig", scripts)
    monkeypatch.setitem(config_manager._collections, "ScriptConfig", scripts)
    monkeypatch.setattr(Config, "plugin_registry", registry)
    monkeypatch.setattr(Plugin, "script_types", {record.uid: Adapter.decl})
    await adapter.pre_enable()

    gate = CallGate()
    monkeypatch.setitem(Plugin._calls, record.uid, gate)
    frontend = MountedFrontend.load(PACKAGE, NAME, "MaaFW", None, gate)
    assert frontend is not None
    assert frontend.diagnostics == []
    assert frontend.block_pages == frozenset()
    assert [
        (item.surface, item.scriptType, item.page) for item in frontend.bindings
    ] == [("script", "MaaFW", "script"), ("user", "MaaFW", "user")]

    app = FastAPI()
    app.include_router(plugin_router)
    app.include_router(scripts_router)
    http = HttpRegistry()
    monkeypatch.setattr(Plugin, "http", http)
    http.bind_app(app)
    http.mount(NAME, [], router=Adapter.api_router, frontend=frontend, gate=gate)
    return app, frontend


@pytest.mark.asyncio
async def test_built_panels_served_for_native_mount(monkeypatch):
    app, frontend = await mount_frontend(monkeypatch)
    root = f"/api/plugin/{NAME}/ui/{frontend.revision}"
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        for page in ("script", "user"):
            page_info = frontend.pages[page]["web"]
            assert page_info.panelApi == 2
            assert page_info.entry == f"{page}.js"
            assert page_info.styles == [f"{page}.css"]

            js_resp = await client.get(f"{root}/{page}.js")
            assert js_resp.status_code == 200
            assert js_resp.headers["Content-Type"].startswith("text/javascript")
            assert js_resp.headers["X-Content-Type-Options"] == "nosniff"
            assert "__AUTO_MAS_PLUGIN_MODULE__" in js_resp.text
            assert "__AUTO_MAS_HOST__" in js_resp.text

            css_resp = await client.get(f"{root}/{page}.css")
            assert css_resp.status_code == 200
            assert css_resp.headers["Content-Type"].startswith("text/css")
            assert css_resp.headers["X-Content-Type-Options"] == "nosniff"

    manager = I18nManager(Config.resource_path / "i18n")
    manager.set_package_roots({NAME: PACKAGE})
    for locale in LOCALES:
        messages, _ = await manager.get_messages(locale)
        panel = messages["plugins"][NAME]["panel"]
        assert (
            panel["project"]
            and panel["queue"]
            and panel["sourceHint"]
            and panel["chooseTask"]
        )


@pytest.mark.asyncio
async def test_shell_apply_returns_committed_queue_without_secrets(
    monkeypatch, tmp_path
):
    """账号保存时双写全局选项，响应跟随实际快照，但不带账号密码及残留密文。"""
    monkeypatch.chdir(tmp_path)
    app, _ = await mount_frontend(monkeypatch)
    script_uid, _ = await Config.add_script("MaaFW")
    script_id = str(script_uid)
    root = view_dir(script_id)
    instances = root / "config" / "instances"
    instances.mkdir(parents=True)
    (root / "interface.json").write_text(
        json.dumps(
            {
                "interface_version": 2,
                "name": "TestProject",
                "task": [{"name": "Daily", "entry": "Daily"}],
                "global_option": ["Login"],
                "option": {
                    "Login": {
                        "type": "input",
                        "inputs": [
                            {"name": "server"},
                            {"name": "password", "password": True},
                            {"name": "legacy"},
                        ],
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    (instances / "daily.json").write_text(
        json.dumps(
            {
                "InstanceName": "Morning",
                "TaskItems": [{"name": "Daily", "default_check": True}],
            }
        ),
        encoding="utf-8",
    )
    login = {
        "server": "A",
        "password": "mas-dpapi:test-secret",
        "legacy": "mas-dpapi:old-secret",
    }
    original = json.dumps({"globalOptions": {"Login": login}})
    user_uid, user = await Config.add_user(
        script_id, payload={"Task": {"TaskSnapshot": original}}
    )

    class ProjectService:
        async def call(self, operation, request):
            assert operation == PROJECT_MANAGED_FIND
            return Reply(ok=True)

        async def run(self, operation, request):
            assert operation == PROJECT_VIEW_ENSURE
            return Reply(ok=True, data={"root": str(root)})

    monkeypatch.setattr(shell_api, "client", lambda _: ProjectService())
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            f"/api/plugin/{NAME}/maafw/shell-instances/apply",
            json={
                "scriptId": script_id,
                "userId": str(user_uid),
                "instanceId": "mfaa:daily",
                "path": str(root),
            },
        )
    assert response.status_code == response.json()["code"] == 200, response.text
    data = response.json()["data"]
    assert data["result"]["success"]
    stored = json.loads(user.Task.TaskSnapshot)
    assert data["result"]["importedTaskCount"] == len(stored["taskOrder"]) == 1
    assert (
        stored["globalOptions"]["Login"]
        == stored["taskOptions"]["Daily"]["Login"]
        == login
    )
    public = {"server": "A", "password": "", "legacy": ""}
    assert data["snapshot"]["taskOptions"]["Daily"]["Login"] == public
    assert data["snapshot"]["globalOptions"]["Login"] == public
    assert "mas-dpapi:" not in response.text
    assert sorted(data["maskedGlobalInputs"]["Login"]) == ["legacy", "password"]
    assert data["info"] == {}


def test_queue_snapshot_hides_legacy_plaintext_and_omits_empty_passwords():
    fields = {"Login": frozenset({"password", "empty"})}
    login = {"password": "old-plaintext", "empty": "", "server": "A"}
    snapshot = {
        "taskOptions": {"Daily": {"Login": login}},
        "globalOptions": {"Login": login},
    }
    visible = public_queue_snapshot(snapshot, fields, include_globals=True)
    assert "old-plaintext" not in json.dumps(visible)
    assert masked_global_inputs(snapshot, visible) == {"Login": ["password"]}
    shared = public_queue_snapshot(snapshot, fields)
    assert "globalOptions" not in shared
    assert shared["taskOptions"] == visible["taskOptions"]
    assert login["password"] == "old-plaintext"


@pytest.mark.asyncio
async def test_editor_blocks_and_scoped_routes(monkeypatch):
    app, frontend = await mount_frontend(monkeypatch)
    script_uid, script = await Config.add_script("MaaFW")
    script_id = str(script_uid)
    user_uid, user = await Config.add_user(script_id)
    user_id = str(user_uid)

    script_ui = config_editor_context(script)
    assert script_ui.blocks is None
    assert script_ui.frontendSurfaces["script"] == frontend.surface_mount(
        name=NAME, page="script"
    )
    user_ui = config_editor_context(user)
    assert user_ui.blocks is None
    assert user_ui.frontendSurfaces["user"] == frontend.surface_mount(
        name=NAME, page="user"
    )
    assert [(pool.key, pool.kind) for pool in user_ui.backupTargets] == [
        ("mas", "user"),
        ("native", "script"),
    ]

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        editor = f"/api/plugin/{NAME}/editor"
        headers = {
            "X-Plugin-Ui-Provider": NAME,
            "X-Plugin-Ui-Activation": frontend.activation_id,
            "X-Plugin-Ui-Page": "script",
        }
        script_url = f"{editor}/script/{script_id}"
        user_url = f"{editor}/user/{script_id}/{user_id}"
        assert (await client.get(script_url, headers=headers)).json() == {
            "path": None,
            "preferAdb": False,
            "preview": None,
        }
        assert (await client.get(user_url, headers=headers)).status_code == 403
        headers["X-Plugin-Ui-Page"] = "user"
        response = await client.get(user_url, headers=headers)
        assert response.status_code == 200, response.text
        templates = response.json()["templates"]
        response = await client.put(
            f"{user_url}/templates",
            headers=headers,
            json={"before": templates, "templates": []},
        )
        assert response.status_code == 200, response.text
        assert response.json()["templates"] == script.Task.Templates
        response = await client.post(
            "/api/scripts/user/update",
            headers=headers,
            json={
                "scriptId": script_id,
                "userId": user_id,
                "data": {"Device": {"AdbAddress": "127.0.0.1:5555"}},
            },
        )
        assert response.status_code == response.json()["code"] == 200, response.text
        assert user.Device.AdbAddress == "127.0.0.1:5555"
        headers["X-Plugin-Ui-Activation"] = "stale"
        assert (await client.get(user_url, headers=headers)).status_code == 409
        assert (
            await client.post(f"/api/plugin/{NAME}/maafw/shell-instances", json={})
        ).status_code == 422


def test_shell_tools_keep_their_public_mcp_ids():
    app = FastAPI()
    app.include_router(Adapter.api_router)
    paths = app.openapi()["paths"]
    prefix = f"/api/plugin/{NAME}/maafw"
    assert set(paths) == {
        f"{prefix}/project/detect",
        f"{prefix}/shell-instances",
        f"{prefix}/shell-instances/import",
        f"{prefix}/shell-instances/apply",
    }
    assert {
        path: methods["post"]["operationId"]
        for path, methods in paths.items()
        if methods["post"].get("x-auto-mas-mcp")
    } == {
        f"{prefix}/shell-instances": "list_maafw_shell_instances_api_scripts_maafw_shell_instances_post",
        f"{prefix}/shell-instances/import": "import_maafw_shell_instances_api_scripts_maafw_shell_instances_import_post",
    }


@pytest.mark.asyncio
async def test_user_panel_project_images_are_scoped(monkeypatch, tmp_path):
    app, frontend = await mount_frontend(monkeypatch)
    script_uid, _ = await Config.add_script("MaaFW")
    user_uid, _ = await Config.add_user(str(script_uid))
    project = tmp_path / "project"
    project.mkdir()
    (project / "icon.png").write_bytes(b"MaaFW")
    (tmp_path / "outside.png").write_bytes(b"outside")

    class ProjectService:
        async def call(self, method, request):
            assert method == panel_api.PROJECT_CONTEXT
            return panel_api.Reply(ok=True, data={"view_dir": str(project)})

    monkeypatch.setattr(panel_api, "client", lambda _: ProjectService())
    url = f"/api/plugin/{NAME}/editor/user/{script_uid}/{user_uid}/asset"
    headers = {
        "X-Plugin-Ui-Provider": NAME,
        "X-Plugin-Ui-Activation": frontend.activation_id,
        "X-Plugin-Ui-Page": "user",
    }
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        assert (await client.post(url, json={"path": "icon.png"})).status_code == 403
        image = await client.post(
            url, headers=headers, json={"path": "{PROJECT_DIR}/icon.png"}
        )
        assert image.json() == {"url": "data:image/png;base64,TWFhRlc="}
        outside = await client.post(
            url, headers=headers, json={"path": "../outside.png"}
        )
        assert outside.json() == {"url": None}


def _check_market_metadata(archive):
    [path] = [p for p in archive.namelist() if p.endswith(".dist-info/METADATA")]
    info = BytesParser().parsebytes(archive.read(path))
    for item in info.get_all("Project-URL", []):
        _, url = item.split(",", 1)
        parsed = urlsplit(url.strip())
        assert parsed.scheme in {"https", "http"} and parsed.netloc


def test_wheel_contains_ui_and_locales(monkeypatch, tmp_path):
    if os.environ.get("GITHUB_ACTIONS") == "true":
        [wheel] = (SOURCE / "dist").glob("*.whl")
        assert not PACKAGE.is_relative_to(SOURCE / "src")
    else:
        from setuptools.build_meta import build_wheel

        root = tmp_path
        sources = root / "sources"
        sources.mkdir()
        for filename in (
            "pyproject.toml",
            "README.md",
            "LICENSE",
            "MANIFEST.in",
            "CHANGELOG.md",
        ):
            copy2(SOURCE / filename, sources)
        copytree(SOURCE / "src" / NAME, sources / "src" / NAME)
        with monkeypatch.context() as patch:
            patch.chdir(sources)
            wheel = root / build_wheel(str(root))
    with ZipFile(wheel) as archive:
        _check_market_metadata(archive)
        required = {
            *(
                f"{NAME}/ui/{entry}"
                for entry in (
                    "manifest.json",
                    "script.js",
                    "script.css",
                    "user.js",
                    "user.css",
                )
            ),
            *(f"{NAME}/i18n/{locale}.json" for locale in LOCALES),
        }
        assets = {
            path.relative_to(PACKAGE.parent).as_posix()
            for folder in ("ui", "i18n")
            for path in (PACKAGE / folder).rglob("*")
            if path.is_file()
        }
        assert required <= assets <= set(archive.namelist())
        for path in assets:
            assert archive.read(path) == (PACKAGE.parent / path).read_bytes()
