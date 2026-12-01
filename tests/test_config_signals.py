"""托管复制与删除经共享集合信号管理 MaaFW 项目视图。"""

from types import SimpleNamespace

import pytest
from app.config import config_manager
from app.core import Config
from maafw_adapter_kit.config_signals import bind_config_signals
from maafw_adapter_kit.services import PROJECT_SCRIPT_CLONED, PROJECT_SCRIPT_REMOVED
from test_ui import mount_frontend

from maafw_adapter.config import MaaFWConfig, MaaFWUserConfig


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
