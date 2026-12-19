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

"""按项目控制器判定通用 MFW 的游戏类型与执行会话能力。"""

from __future__ import annotations

from typing import Any

from auto_mas_core.adapters.script import (
    ExecutionSessionCheckContext,
    ExecutionSessionCheckReason,
    ExecutionSessionProbe,
)


def execution_session_check(
    script: Any, context: ExecutionSessionCheckContext
) -> ExecutionSessionProbe:
    """同步取得当前配置，宿主可将项目视图读取推迟到工作线程。"""
    from maafw_interface.host.device_state import prefers_adb
    from maafw_interface.interface.loader import load_interface_model_cached
    from maafw_interface.native.layout import view_dir
    from maafw_interface.runner.run_plan import (
        resolve_run_selection,
        select_controller,
    )

    del context
    script_id = str(script.uid)
    controller = str(script.Info.Controller)
    resource = str(script.Info.Resource)
    emulator_selected = prefers_adb(script)

    def probe() -> ExecutionSessionCheckReason | None:
        try:
            root = view_dir(script_id)
            if not root.is_dir():
                return "unsupported_config"
            interface = load_interface_model_cached(root)
            name, _ = resolve_run_selection(
                interface,
                configured_controller=controller,
                emulator_selected=emulator_selected,
                configured_resource=resource,
            )
            if select_controller(interface, name).type == "Win32":
                return None
        except (OSError, ValueError):
            # 未导入或无法解析的项目不能派到非主会话。
            return "unsupported_config"
        return "unsupported_config"

    return probe


__all__ = ["execution_session_check"]
