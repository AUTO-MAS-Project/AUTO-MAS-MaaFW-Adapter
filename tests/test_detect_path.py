import json

import pytest
from app.plugin.calls import CallGate
from app.plugin.services import ServiceRegistry
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from maafw_interface.host.owner_entry import owner_provides

from maafw_adapter.plugin import OWNER_NAME, Plugin

SERVICE = "maafw.project.v1.detect_path"


@pytest.fixture
def detect_path():
    registry = ServiceRegistry()
    assert registry.get(SERVICE) is None
    assert Plugin.provides_services == {
        **owner_provides(OWNER_NAME),
        SERVICE: "detect_path",
    }
    adapter = Plugin()
    gate = CallGate()
    for name, method in adapter.provides_services.items():
        registry.register(name, gate.wrap(getattr(adapter, method)), owner=OWNER_NAME)
    yield registry.require(SERVICE)
    registry.unregister_owner(OWNER_NAME)
    assert registry.get(SERVICE) is None


@pytest.mark.parametrize(
    ("filename", "label", "name"),
    [
        ("interface.json", "显示名称", "显示名称"),
        ("interface.jsonc", "$project_name", "TestProject"),
    ],
)
async def test_detect_path_matches_plugin_http(
    tmp_path, detect_path, filename, label, name
):
    (tmp_path / filename).write_text(
        json.dumps(
            {
                "interface_version": 2,
                "name": "TestProject",
                "label": label,
                "version": "1.2.3",
            }
        ),
        encoding="utf-8",
    )
    request = {"path": str(tmp_path)}
    app = FastAPI()
    app.include_router(Plugin.api_router)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as http:
        response = await http.post(
            "/api/plugin/maafw_adapter/maafw/project/detect", json=request
        )

    assert response.status_code == 200
    data = {"loadable": True, "name": name, "version": "1.2.3", "error": None}
    assert response.json()["data"] == data
    assert await detect_path(request) == {"ok": True, **data}

    # 传子目录时不读取上层的 interface。
    child = tmp_path / "child"
    child.mkdir()
    assert not (await detect_path({"path": str(child)}))["loadable"]


async def test_detect_path_cannot_import(tmp_path, detect_path):
    child = tmp_path / "nested"
    child.mkdir()
    (child / "interface.json").write_text(
        '{"interface_version": 2, "name": "Nested"}', encoding="utf-8"
    )
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "interface.json").write_text("{", encoding="utf-8")

    # 上一层不会向下找，缺失、文件和无法解析的目录也都不能导入。
    for path in (tmp_path, tmp_path / "missing", child / "interface.json", broken):
        result = await detect_path({"path": str(path)})
        assert result["error"]
        assert result == {
            "ok": True,
            "loadable": False,
            "name": None,
            "version": None,
            "error": result["error"],
        }


@pytest.mark.parametrize(
    ("request_payload", "error_type"),
    [
        ({}, "missing"),
        ({"script_id": "only-a-script"}, "missing"),
        ({"path": ""}, "string_too_short"),
        ({"path": 123}, "string_type"),
    ],
)
async def test_detect_path_validates_path(detect_path, request_payload, error_type):
    result = await detect_path(request_payload)
    assert result["ok"] is False
    assert result["code"] == "invalid_request"
    assert result["detail"] == {"errors": [{"loc": ["path"], "type": error_type}]}
