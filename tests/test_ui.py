"""验证通用 MaaFW 的编辑块、原生前端产物挂载和 wheel 分发。"""

from pathlib import Path
from shutil import copy2, copytree
from tempfile import TemporaryDirectory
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

import maafw_adapter
from maafw_adapter import panel_api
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
            await client.post("/api/scripts/maafw/shell-instances", json={})
        ).status_code == 422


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


def test_wheel_contains_ui_and_locales(monkeypatch):
    from setuptools.build_meta import build_wheel

    with TemporaryDirectory() as directory:
        root = Path(directory)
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
                path.relative_to(sources / "src").as_posix()
                for folder in ("ui", "i18n")
                for path in (sources / "src" / NAME / folder).rglob("*")
                if path.is_file()
            }
            assert required <= assets <= set(archive.namelist())
            for path in assets:
                assert archive.read(path) == (sources / "src" / path).read_bytes()
