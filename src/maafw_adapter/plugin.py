#   AUTO-MAS: A Multi-Script, Multi-Config Management and Automation Software
#   Copyright © 2025-2026 AUTO-MAS Team

#   This file is part of AUTO-MAS.

#   AUTO-MAS is free software: you can redistribute it and/or modify
#   it under the terms of the GNU Affero General Public License as
#   published by the Free Software Foundation, either version 3 of
#   the License, or (at your option) any later version.

#   AUTO-MAS is distributed in the hope that it will be useful,
#   but WITHOUT ANY WARRANTY; without even the implied warranty
#   of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See
#   the GNU Affero General Public License for more details.

#   You should have received a copy of the GNU Affero General Public License
#   along with AUTO-MAS. If not, see <https://www.gnu.org/licenses/>.

#   Contact: DLmaster_361@163.com

"""注册通用 MFW 的托管、账号、执行外壳、属主服务和外壳配置导入端点。

项目视图和默认任务快照通过配置集合及字段信号维护；游戏字段约束目标类型，
``execution_session_check`` 按托管当前配置判定执行会话能力。

规则 L：本包任何位置（含函数体内）都不导入别的插件包（三块服务插件、M9A、MSS）；要它们做的
事一律经服务调（``services.client``）。专项共用库 ``maafw_interface.host`` 与两块库不是插件。
"""

from asyncio import to_thread
from collections.abc import Mapping
from typing import Any

from auto_mas_core import Config, ScriptAdapterPlugin, ScriptTypeDecl, TaskMode
from fastapi import APIRouter
from maafw_interface.host.config_signals import (
    bind_config_signals,
    require_config_signals,
)
from maafw_interface.host.owner_entry import (
    ConfigOwner,
    OwnerServiceMixin,
    owner_provides,
    owner_service_prefix,
)
from pydantic import ValidationError

from . import expander as _expander
from . import lifecycle
from .api import MaaFWProjectDetectIn, _detect_project
from .api import router as project_router
from .config import MaaFWConfig, MaaFWUserConfig
from .expander import MaaFWExpander, prefetch_check
from .panel_api import router as panel_router
from .restore import RESTORE_POOLS
from .services import PLUGIN_ID, SLOT, client

# 同一个开发版 SDK 号码同时出现在让位前后的宿主。仍内置 MFW 的宿主上不加载。
_builtin = (
    getattr(getattr(Config, "ScriptConfig", None), "entry_types", None) or {}
).get("MaaFWConfig")
if _builtin is not None and _builtin.__module__.startswith("app."):
    raise ImportError("当前 AUTO-MAS 仍内置 MFW / M9A / MSS，请换到让位分支")

# 防止旧宿主上跳过配置迁移和项目复制所需的信号。
require_config_signals()


OWNER_NAME = PLUGIN_ID
#: 属主服务名前缀（``maafw.owner.maafw_adapter.v1``）
OWNER_SERVICE = owner_service_prefix(OWNER_NAME)

#: 本插件名下托管的属主：项目服务经属主服务现取，按确切类型认领 ``MaaFWConfig``
OWNER = ConfigOwner(OWNER_NAME, lambda: MaaFWConfig)

router = APIRouter(prefix=f"/api/plugin/{PLUGIN_ID}")
router.include_router(project_router)
router.include_router(panel_router, include_in_schema=False)


class Plugin(OwnerServiceMixin, ScriptAdapterPlugin):
    script_type_key = "MaaFW"
    wants = ("obs.save_replay",)
    requires = (
        "maafw.project.v2.find",
        "maafw.project.v2.context",
        "maafw.project.v2.open",
        "maafw.project.v2.reserve",
        "maafw.project.v2.release",
        "maafw.project.v2.ensure_view",
        "maafw.project.v2.cloned",
        "maafw.project.v2.removed",
        "maafw.project.v2.confirm",
        "maafw.project.v2.repair",
        "maafw.project.v2.finish",
        "maafw.update.v2.discover",
        "maafw.update.v2.apply",
        "maafw.runtime.v2.check",
        "maafw.run.v2.pretask",
        "maafw.run.v2.plan",
        "maafw.run.v2.finish",
        "maafw.job.v2.poll",
        "maafw.job.v2.stop",
        "maafw.job.v2.close",
    )
    provides_services = {
        **owner_provides(OWNER_NAME),
        "maafw.project.v1.detect_path": "detect_path",
    }
    owner_entry = OWNER
    api_router = router
    decl = ScriptTypeDecl(
        script_type=MaaFWConfig,
        user_type=MaaFWUserConfig,
        expander_class=MaaFWExpander,
        plan_type=None,
        supported_modes=(TaskMode.AUTO_PROXY,),
        prefetch_check=prefetch_check,
        supports_mod_avd=True,
        activity_game=None,
        execution_session_check=lifecycle.execution_session_check,
        first_account_mode="wizard",
        restore_pools=RESTORE_POOLS,
    )

    async def detect_path(
        self, request: Mapping[str, Any] | None = None
    ) -> dict[str, Any]:
        """按目录探测项目，探测结果字段与旧 HTTP 端点的 data 一致。"""
        try:
            payload = MaaFWProjectDetectIn.model_validate(
                {} if request is None else request
            )
        except ValidationError as exc:
            return {
                "ok": False,
                "code": "invalid_request",
                "message": "项目探测请求需要非空字符串 path",
                "detail": {
                    "errors": [
                        {"loc": list(error["loc"]), "type": error["type"]}
                        for error in exc.errors(include_input=False, include_url=False)
                    ]
                },
            }
        data = await to_thread(_detect_project, payload.path)
        return {"ok": True, **data.model_dump(mode="json")}

    async def pre_enable(self):
        refs = {
            "PlanConfig": Config.PlanConfig,
            "games": Config.GameConfig,
            "ScriptConfig": Config.ScriptConfig,
        }
        MaaFWConfig.related_config = refs
        MaaFWUserConfig.related_config = refs

    async def on_enable(self):
        # 只有启用成功后宿主才会发布 provides_services，失败时不会留下属主登记。
        SLOT.bind(self.services)
        try:
            self._disconnect_config_signals = bind_config_signals(
                Config.ScriptConfig,
                MaaFWConfig,
                MaaFWUserConfig,
                owner=OWNER_NAME,
                client=client,
            )
        except BaseException:
            await self._release_bindings()
            raise

    async def on_disable(self):
        await self._release_bindings()

    async def on_fail_cleanup(self, during, lifecycle_context, exc):
        # on_enable 成功后，宿主仍可能在登记类型或挂载路由时失败。
        await self._release_bindings()

    async def on_teardown(self):
        # 退出时宿主不再调用 on_disable，仍须解绑本实例的信号和服务槽。
        await self._release_bindings()

    async def _release_bindings(self):
        if not SLOT.bound or SLOT.resolver() is not self.services:
            return
        try:
            if disconnect := getattr(self, "_disconnect_config_signals", None):
                disconnect()
                self._disconnect_config_signals = None
        finally:
            SLOT.unbind()

    async def teardown_blockers(self) -> list[str]:
        """有托管还在跑（管理器还没收尾）时拒绝停用、重载、卸载。"""
        running = _expander.active_run_count()
        return [f"有 {running} 个 MFW 托管正在运行"] if running else []
