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
``desktop_session_check`` 按托管当前配置判定桌面分身能力。

规则 L：本包任何位置（含函数体内）都不导入别的插件包（三块服务插件、M9A、MSS）；要它们做的
事一律经服务调（``services.client``）。专项共用库 ``maafw_adapter_kit`` 与两块库不是插件。
"""

from asyncio import to_thread
from collections.abc import Mapping
from typing import Any

from auto_mas_core import Config, ScriptAdapterPlugin, ScriptTypeDecl, TaskMode
from auto_mas_core.host.utils import get_logger
from fastapi import APIRouter
from maafw_adapter_kit.config_signals import bind_config_signals, require_config_signals
from maafw_adapter_kit.owner_entry import (
    ConfigOwner,
    OwnerServiceMixin,
    owner_provides,
    owner_service_prefix,
)
from maafw_adapter_kit.services import (
    PROJECT_OWNER_REGISTER,
    PROJECT_OWNER_UNREGISTER,
    owner_register_request,
    owner_unregister_request,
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
from .services import PLUGIN_ID, REQUIRES, SLOT, client

# 同一个开发版 SDK 号码同时出现在让位前后的宿主。仍内置 MFW 的宿主上不加载。
_builtin = Config.ScriptConfig.entry_types.get("MaaFWConfig")
if _builtin is not None and _builtin.__module__.startswith("app."):
    raise ImportError("当前 AUTO-MAS 仍内置 MFW / M9A / MSS，请换到让位分支")

# 防止旧宿主上跳过配置迁移和项目复制所需的信号。
require_config_signals()


logger = get_logger("MFW 专项插件")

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
    requires = REQUIRES
    provides_services = {
        **owner_provides(OWNER_NAME),
        "maafw.project.v1.detect_path": "detect_path",
    }
    owner_entry = OWNER
    api_router = router
    _owner_registered = False
    decl = ScriptTypeDecl(
        script_type=MaaFWConfig,
        user_type=MaaFWUserConfig,
        expander_class=MaaFWExpander,
        plan_type=None,
        supported_modes=(TaskMode.AUTO_PROXY,),
        prefetch_check=prefetch_check,
        supports_mod_avd=True,
        activity_game=None,
        desktop_session_check=lifecycle.desktop_session_check,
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
        # 先绑槽：管理器、外壳从这里现取服务
        SLOT.bind(self.services)
        try:
            # 生命周期钩子里只试一次；登记不上（属主名冲突等）启用失败，同原来直接登记时
            reply = await client("on_enable").call_once(
                PROJECT_OWNER_REGISTER,
                owner_register_request(OWNER_NAME, OWNER_SERVICE),
            )
            reply.expect_ok()
            self._owner_registered = True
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
        # 退出时宿主不再调用 on_disable，已密封的项目服务自行清理属主。
        await self._release_bindings()

    async def _release_bindings(self):
        if not SLOT.bound or SLOT.resolver() is not self.services:
            return
        try:
            if disconnect := getattr(self, "_disconnect_config_signals", None):
                disconnect()
                self._disconnect_config_signals = None
            # 项目服务已经不在就不用注销（同原来 services.get 拿不到时跳过）
            if (
                self._owner_registered
                and self.services.get(PROJECT_OWNER_UNREGISTER) is not None
            ):
                try:
                    reply = await client("on_disable").call_once(
                        PROJECT_OWNER_UNREGISTER, owner_unregister_request(OWNER_NAME)
                    )
                    if reply.failed:
                        logger.warning(f"MFW 专项注销属主失败：{reply.message}")
                except Exception as exc:  # noqa: BLE001 - 停用不因注销失败中断
                    logger.warning(f"MFW 专项注销属主失败：{exc}")
        finally:
            self._owner_registered = False
            SLOT.unbind()

    async def teardown_blockers(self) -> list[str]:
        """有托管还在跑（管理器还没收尾）时拒绝停用、重载、卸载。"""
        running = _expander.active_run_count()
        return [f"有 {running} 个 MFW 托管正在运行"] if running else []
