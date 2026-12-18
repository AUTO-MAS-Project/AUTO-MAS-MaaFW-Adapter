#   AUTO-MAS: A Multi-Script, Multi-Config Management and Automation Software
#   Copyright © 2025-2026 AUTO-MAS Team

#   This file is part of AUTO-MAS.

#   AUTO-MAS is free software: you can redistribute it and/or modify
#   it under the terms of the GNU Affero General Public License as
#   published by the Free Software Foundation, either version 3 of the
#   License, or (at your option) any later version.

#   AUTO-MAS is distributed in the hope that it will be useful,
#   but WITHOUT ANY WARRANTY; without even the implied warranty of
#   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU
#   Affero General Public License for more details.

#   You should have received a copy of the GNU Affero General Public License
#   along with AUTO-MAS. If not, see <https://www.gnu.org/licenses/>.

"""MaaFW 内置运行任务管理器。

MAS 在 MFW 运行插件起的 worker 子进程内加载项目的 MaaFramework 直接驱动，不启动项目
自带的 UI 外壳；每个账号的编排在 ``account_run``（账号流程在 check() 通过后才延迟导入）。

打开项目（拿预约、补视图）、运行前更新与运行环境确认、收尾项目、队列预下载都由 MFW 项目
插件的服务做（``open_*``、``update_*``、``confirm_*``、``finish_*``、``prefetch_*``、
``discover_*``）：这里只取配置、组装只含 JSON 值的请求、调服务、把它的事件转成日志与进度点，
再按结局写回项目记录、发通知、记「跳过」。不导入别的插件包（服务经 ``services.client`` 现取）。
"""

from __future__ import annotations

import asyncio
import inspect
import time
import uuid
from asyncio import ensure_future
from collections.abc import Mapping
from contextlib import AsyncExitStack, suppress
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, Literal, cast

from auto_mas_core.host.config import ConfigCollection, config_manager
from auto_mas_core.host.core import Config, Notify
from auto_mas_core.host.core_notify_lifecycle import NotificationTaskBase
from auto_mas_core.host.core_notify_task_content import (
    NOTIFY_SCREENSHOT_LIMIT as NOTIFY_SCREENSHOT_LIMIT,
)
from auto_mas_core.host.core_notify_task_content import (
    prepare_screenshot_images as prepare_screenshot_images,
)
from auto_mas_core.host.core_notify_task_content import (
    screenshot_entries as screenshot_entries,
)
from auto_mas_core.host.models_emulator import DeviceBase, DeviceProvider
from auto_mas_core.host.models_notification_report import (
    TaskResultData,
    TaskResultReport,
)
from auto_mas_core.host.models_task import ScriptItem, UserItem
from auto_mas_core.host.task_game import game_target_id
from auto_mas_core.host.task_run_flow import point
from auto_mas_core.host.utils import TASK_MODE_ZH, get_logger
from maafw_adapter_kit.backup_archive import (
    archive_mas_runtime_backup,
    archive_native_backup,
    read_overlay_values,
)
from maafw_adapter_kit.default_snapshot import (
    fill_default_task_snapshots,
)
from maafw_adapter_kit.owner_entry import record_payload, write_or_raise
from maafw_adapter_kit.project_texts import BENIGN_SKIPS, SKIP_OCCUPIED
from maafw_adapter_kit.proxy_quota import (
    proxy_times_used_up,
    proxy_today,
)
from maafw_adapter_kit.run_notices import (
    proxy_result_body,
    signal_summary_title,
    user_results_text,
)
from maafw_adapter_kit.services import (
    AGENT_ENV_RUNTIME_CHECK,
    AGENT_ENV_RUNTIME_ROUTE,
    PROJECT_CONFIRM,
    PROJECT_CONTEXT,
    PROJECT_FINISH,
    PROJECT_UPDATE_DISCOVER,
    PROJECT_UPDATE_PREFETCH,
    PROJECT_UPDATE_PREFETCH_DISCARD,
    PROJECT_UPDATE_UPDATE,
    ProjectOpener,
    ProjectOpenResult,
    Reply,
    confirm_request,
    event_dispatcher,
    finish_request,
    open_project,
    open_request,
    prefetch_discard_request,
    project_context_request,
    project_job_request,
    runtime_check_request,
    update_request,
)
from maafw_adapter_kit.signal_notice import (
    MaaFWSignalTracker,
    push_signal_notices,
)
from maafw_adapter_kit.telemetry_project import record_project_run
from maafw_interface.runner.models import SERVER_MAINTENANCE
from maafw_native.layout import view_dir

from .config import MaaFWConfig, MaaFWUserConfig
from .services import PLUGIN_ID
from .services import client as service_client

if TYPE_CHECKING:  # pragma: no cover - 仅供类型检查，运行期不导入 maa
    from auto_mas_core import UserExpander

    from .account_run import MaaFWPluginAutoProxyTask

logger = get_logger("MFW 内置运行")

#: 项目自动更新的时机（项目服务 ``project_context`` 回的 ``auto_update_mode``）。
AutoUpdateMode = Literal["Off", "BeforeRun", "AfterRun"]

# 整脚本良性跳过的几句话（项目被暂时占着，不是故障）：脚本记「跳过」、发 warning。
_BENIGN_SKIPS = BENIGN_SKIPS


async def _fill_default_snapshots(
    script_id: str, script_config: Any, *, holds_lock: bool
) -> None:
    """新账号的空任务队列写成默认队列（共用库 ``fill_default_task_snapshots``）。

    ``holds_lock``：宿主 L2 替这一轮持着托管的 X 锁（``_host_locked_config`` 不为 None）。共用库带
    这个参数时照常写；0.3.0 的共用库没有它，就不传（托管锁着时跳过，与原来相同）。按函数签名认，
    不看版本号。
    """

    if (
        holds_lock
        and "holds_lock" in inspect.signature(fill_default_task_snapshots).parameters
    ):
        await fill_default_task_snapshots(script_id, script_config, holds_lock=True)
    else:
        await fill_default_task_snapshots(script_id, script_config)


def describe_unsupported_host() -> str | None:
    """本机进程不是 x64 时的「MaaFW 目前只支持 x64」提示；是 x64 时 None。"""

    from maafw_native.architecture import (
        describe_unsupported_architecture,
    )

    return describe_unsupported_architecture()


def _user_entries(users: Any) -> Mapping[uuid.UUID, Any]:
    """Return the original account mapping for a collection or a lease."""
    return users if isinstance(users, Mapping) else users.data


class MaaFWEmbeddedManager(NotificationTaskBase):
    """MaaFW 内置运行（第二层）管理器。

    只负责把脚本配置、账号配置和模拟器实例装配好，运行编排全部交给
    ``MaaFWPluginAutoProxyTask``。
    """

    def __init__(
        self,
        script_info: ScriptItem,
        *,
        device_provider: DeviceProvider | None = None,
        expander: UserExpander | None = None,
        host_locked_config: MaaFWConfig | None = None,
    ):
        super().__init__()

        if script_info.task_info is None:
            raise RuntimeError("ScriptItem 未绑定到 TaskItem")

        self.task_info = script_info.task_info
        self.script_info = script_info
        self.check_result: str = "-"
        self.begin_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        self.script_config: MaaFWConfig | None = None
        self.user_config: ConfigCollection[MaaFWUserConfig] | None = None
        self.runnable_user_uids: list[uuid.UUID] = []
        self._runnable_owners: dict[uuid.UUID, MaaFWUserConfig] = {}
        self._runnable_names: dict[uuid.UUID, str] = {}
        self._account_admitted = False
        self.emulator_manager: DeviceBase | None = None
        self._device_provider = device_provider
        self._expander = expander
        self._parent_device = None
        self._account_game_ticket = None
        self._account_owner = None
        self._account_ticket = None
        # check() 获取 X 锁，运行及用户收尾直接修改原配置，最后释放。
        self._script_locked = False
        # 插件路径：L2 建 L3 之前已经拿了托管 X 锁（不可重入），这里只记下宿主锁着的
        # 那份配置；不为 None 时 _check 不再自己拿锁，也不往 config_locks 里放票。
        self._host_locked_config = host_locked_config
        # 当前正在跑的那一位用户的 AutoProxy 任务；每个账号各建一个。
        self.inner_task: "MaaFWPluginAutoProxyTask | None" = None
        self._inner_finalized = True
        self._report_finalized = False
        # 各账号跑完攒下的失败截图（带账号名称的标签, 路径），最后随「代理结果」发出。
        self._failure_screenshots: list[tuple[str, bytes]] = []
        # 各账号队列里的失效任务（interface 已没有，多半是项目更新改了 name），随「代理结果」发出
        self._missing_task_notices: list[str] = []
        self._missing_task_user_ids: set[str] = set()
        # 各账号被原地打转检测 / 单任务时限停下过的任务（只在该账号最后没成功时列），随「代理结果」发出
        self._run_incident_notices: list[str] = []
        # 各账号在「代理结果」里的那一行（账号 id → 结果），没有的沿用通用的账号结果
        self._user_report_lines: dict[str, str] = {}
        # 本轮项目信号（停服维护 / 需要更新客户端）的账，各账号的 AutoProxy 共用一份：
        # 同一资源已确认维护时后续账号直接跳过；收尾时按「信号 + 资源」各发一条通知。
        self.signal_tracker = MaaFWSignalTracker()
        # 项目更新的日志行（已带时间戳）；运行前更新的会并入第一位用户的日志。
        self.project_update_logs: list[str] = []
        self._auto_update_mode: AutoUpdateMode = "Off"
        # 项目服务（打开 / 更新 / 环境确认 / 收尾 / 预下载）：过程输出经 _on_project_event 回来。
        # 队列预下载留下的候选（项目更新服务的 prefetch_token），运行前更新时交回核对后用。
        self._prefetch_token: str | None = None
        # 打开项目成功时的租约（``view_path`` / ``interface_path`` / ``version``），运行前自检用。
        self._project_lease: Mapping[str, Any] | None = None
        # 只有 main_task 正常跑完全部用户才置位；取消/崩溃路径不跑运行后更新。
        self._users_completed = False
        # 运行前检查时视图标记显示还欠一次运行环境确认（``envConfirmedFor`` ≠ 当前载荷：
        # 刚被组同步切过、或之前哪条路径切完没确认上）：main_task 据此在账号任务之前确认。
        # 真相在盘上的标记里，这里只是本轮读到的结果——本轮提前返回也不会丢。
        self._env_confirm_needed = False
        # 本轮开始时刻：收尾时只清在它之前轮转出来的原生日志备份。
        self._round_started_at = time.time()
        self._view_maintained = False
        # 收尾组同步切了版本、还欠一次运行环境确认：放到代理结果推送之后再做。
        self._post_run_env_confirm = False

    async def check(self) -> str:
        """校验 embedded 运行的前置条件，返回 ``"Pass"`` 或用户可读的原因。

        没通过的原因除了随任务状态发给前端，也记一行后端日志：否则日志里只有
        「任务开始」紧接「任务结束」，事后没法排查。
        """

        # 预取会提前构造管理器；报告与本轮日志清理从真正开始运行前检查时计时。
        self.begin_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self._round_started_at = time.time()
        result = await self._check()
        if result != "Pass":
            logger.info(
                f"MFW 内置运行前检查未通过（{self.script_info.name}）：{result}"
            )
        return result

    async def _check(self) -> str:
        if self.execution_mode != "AutoProxy":
            return "MFW 内置运行当前仅支持自动代理模式"

        try:
            script_uid = uuid.UUID(self.script_info.script_id)
        except (ValueError, AttributeError, TypeError):
            return "MFW 托管 ID 无效，请刷新后重试"

        try:
            script_config = (
                self._host_locked_config
                if self._host_locked_config is not None
                else Config.ScriptConfig[script_uid]
            )
        except (KeyError, ValueError):
            return "MFW 托管配置不存在，请刷新后重试"

        # 按确切类型认（不靠继承）：本插件的管理器只运行本插件的 MaaFWConfig。
        if type(script_config) is not MaaFWConfig:
            return "托管配置类型错误，不是 MFW 托管类型"
        self.script_config = script_config

        # 只支持 x64：不是就在导入、更新、准备运行环境之前说一次，本轮整个脚本不跑，
        # 也就没有重试（运行期其它层再撞上同一句也按 ARCHITECTURE_MISMATCH_MARKERS 不重试）。
        unsupported = await asyncio.to_thread(describe_unsupported_host)
        if unsupported:
            return unsupported

        script_id = str(self.script_info.script_id)

        async def prepare_before_lock(
            opener: ProjectOpener, opened: ProjectOpenResult
        ) -> str | None:
            if opened.record_update is not None:
                # 视图已变，取消时也先把导入报告写完，再交回项目预约。写回经本插件自己的属主。
                # 插件路径上 L2 已持托管 X 锁（票在本上下文里）：带 holds_lock 直接写节点，
                # 宿主 update_script 对锁着的托管一律拒绝。
                from .plugin import OWNER

                await write_or_raise(
                    OWNER,
                    script_id,
                    opened.record_update,
                    holds_lock=self._host_locked_config is not None,
                )
            if opener.stopping:
                return None
            self._env_confirm_needed = opened.env_confirm_needed
            if opened.kind != "opened":
                return opened.reason
            self._project_lease = opened.lease
            # 新账号的默认队列也会在线程里读取视图，继续持预约直到取到 X。宿主已持锁时告诉
            # 共用库锁是替本轮持的，否则它见托管锁着就不写。
            await _fill_default_snapshots(
                script_id,
                script_config,
                holds_lock=self._host_locked_config is not None,
            )
            return None

        async def lock_before_release() -> str | None:
            if self._host_locked_config is None:
                # X 票留在管理器任务上下文；取得后才释放项目预约，两者连续交接。
                ticket = await script_config.try_lock_x()
                if ticket is None:
                    return SKIP_OCCUPIED
                self.config_locks[script_config.uid] = ticket
            # 宿主已持锁时票在 L2 手里，收尾 _commit_user_data 照旧保存、找不到票就不解锁。
            self._script_locked = True
            return None

        # 打开项目（项目服务 open_*，经共用库 open_project）：副本还没建（升级前的老脚本、复制
        # 托管、手删、磁盘迁移）或来源换了目录时先导入一次；副本和来源都没了才报错。导入期间持有
        # 项目预约（更新 / 准备正拿着就先不动副本），拿不到就整脚本良性跳过。用户停止时等这一整段
        # 做完（有限宽限）再交回预约。
        problem = await open_project(
            service_client("打开项目"),
            open_request(
                script_id=script_id,
                owner=PLUGIN_ID,
                record=record_payload(script_id, script_config),
                script_name=str(self.script_info.name or ""),
                round_started_at=self._round_started_at,
            ),
            inside=prepare_before_lock,
            after=lock_before_release,
            on_event=self._on_project_event,
        )
        if problem is not None:
            return problem
        assert self._project_lease is not None
        project_root = Path(str(self._project_lease["view_path"]))
        user_config = getattr(self, "_leased_entries", None)
        if user_config is None:
            user_config = script_config.users
        self.user_config = user_config

        if self._expander is None:
            # 直接调用旧管理器时未传入 L1 的账号快照。
            self.runnable_user_uids = [
                uid
                for uid, cfg in _user_entries(user_config).items()
                if cfg.Info.Status
                and cfg.Info.RemainedDay != 0
                and self.task_info.is_target_user(str(uid))
            ]
        self._snapshot_runnable_users()
        if not self.runnable_user_uids:
            if self._expander is not None:
                self._expander.report_account_admission(False)
            return "MFW 没有可运行的账号，请在账号管理页添加并启用至少一个账号"

        # 与旧专项 lock_script_config 同一约定：拿到托管锁后由 L2 选定游戏会话（游戏 /
        # 模拟器）、复查预下载；不调的话整轮读不到绑定的游戏与模拟器。放在项目预约交回
        # 之后（选定可能要等串行游戏），也放在确认有可运行账号之后（没有账号就不先占
        # 游戏、不排队），失败时还锁、照实说原因。
        callback = getattr(self, "after_config_lock", None)
        if callback is not None:
            try:
                await callback(script_config)
            except BaseException as exc:
                from auto_mas_core.host.utils_common_fluxdown_cli import (
                    FluxdownCancelUnconfirmed,
                )

                ticket = self.config_locks.pop(script_config.uid, None)
                self._script_locked = False
                if ticket is not None:
                    await script_config.unlock(ticket)
                if not isinstance(exc, Exception) or isinstance(
                    exc, FluxdownCancelUnconfirmed
                ):
                    raise
                logger.opt(exception=True).warning(
                    f"MFW 取得托管锁后准备运行失败（{script_id}）：{exc}"
                )
                return str(exc) or type(exc).__name__

        self.emulator_manager = await self._resolve_emulator_manager(script_config)

        # 自检看的是有效根：内嵌脚本的运行池版本钉在副本的投影标记上，不在来源目录。
        # agent 环境服务在工作线程里查（同原来 asyncio.to_thread）。
        reply = await service_client("运行前检查").call(
            AGENT_ENV_RUNTIME_CHECK, runtime_check_request(project_root)
        )
        if reply.failed:
            # 拿不到服务（agent 环境插件已停用或重载）：原来这里的异常往上抛，文案换成那句固定话
            raise RuntimeError(reply.message)
        environment_problem = reply.get("problem")
        if environment_problem:
            return environment_problem

        return "Pass"

    async def _resolve_emulator_manager(self, script_config) -> DeviceBase | None:
        if self._device_provider is not None:
            return await self._device_provider(str(game_target_id(script_config)))
        if self.device is None:
            return None
        from auto_mas_core.host.core import GameManager

        return await GameManager.get_emulator_instance(
            self.device.control.config.uid, device=self.device
        )

    @staticmethod
    async def _runtime_pool_route() -> SimpleNamespace:
        """经 agent 环境服务解析 Runtime Pool 路由，交回 ``root``（``Path``）与 ``pool_id``。

        服务在工作线程里取（可能等运行池的进程锁）；路由失败时原来往上抛的异常换成同一句话的
        ``RuntimeError``（实施方案 §2.2）。
        """

        reply = await service_client("运行池路由").call(AGENT_ENV_RUNTIME_ROUTE)
        if reply.failed:
            raise RuntimeError(reply.message)
        return SimpleNamespace(root=Path(reply["root"]), pool_id=reply["pool_id"])

    async def _resolve_auto_update_mode(self) -> AutoUpdateMode:
        """这个托管的项目自动更新时机（项目服务 ``project_context``，与项目更新自己同一口径）。"""

        assert self.script_config is not None
        reply = await service_client("项目口径").call(
            PROJECT_CONTEXT,
            project_context_request(
                record_payload(str(self.script_info.script_id), self.script_config)
            ),
        )
        if reply.failed:
            raise RuntimeError(reply.message)
        return cast(AutoUpdateMode, reply["auto_update_mode"])

    def _build_inner_task(self, route: Any) -> "MaaFWPluginAutoProxyTask":
        """``route`` 是 :meth:`_runtime_pool_route` 的结果（``root``、``pool_id``）。"""

        # 延迟导入：账号流程只在运行前检查通过后才用到。
        from .account_run import (
            MaaFWPluginAutoProxyTask,
        )

        assert self.script_config is not None
        assert self.user_config is not None
        task = MaaFWPluginAutoProxyTask(
            self.script_info,
            self.script_config,
            _user_entries(self.user_config),
            self.emulator_manager,
            # 运行前更新的日志只并入第一位用户；取走后列表清空，后续账号不重复。
            project_update_logs=self._take_project_update_logs(),
            signal_tracker=self.signal_tracker,
        )
        task.device = self.device
        task.history = self.history
        task.callbacks = self.callbacks
        task.maafw_runtime_pool_root = route.root
        task.maafw_runtime_pool_id = route.pool_id
        return task

    # ------------------------------------------------------------------
    # 项目自动更新
    # ------------------------------------------------------------------

    @staticmethod
    async def check_prefetch(config) -> list:
        """按项目更新模式和凭据发现可用更新，跳过跟随源码的项目并返回发行文件下载需求。

        项目更新服务的 ``discover_*`` 做（会联网）；它回的下载需求字典还原成宿主的
        ``DownloadRequest``。服务回失败时按 §2.2 抛同一句话的 ``RuntimeError``。
        """

        from auto_mas_core.host.models_schema import DownloadRequest

        script_id = str(config.uid)
        reply = await service_client("队列预下载").run(
            PROJECT_UPDATE_DISCOVER,
            project_job_request(
                script_id=script_id,
                owner=PLUGIN_ID,
                record=record_payload(script_id, config),
            ),
        )
        if reply.failed:
            raise RuntimeError(reply.message)
        return [
            DownloadRequest.model_validate(item)
            for item in reply.get("downloads") or []
        ]

    async def prefetch_script_update(self) -> None:
        """队列预下载：项目更新服务发现完整包更新就下进共享缓存，候选（``prefetch_token``）留到
        运行前更新核对后用。"""

        config = (
            self._host_locked_config
            if self._host_locked_config is not None
            else Config.ScriptConfig[uuid.UUID(self.script_info.script_id)]
        )
        script_id = str(self.script_info.script_id)
        await self.discard_prefetched_update()
        reply = await service_client("队列预下载").run(
            PROJECT_UPDATE_PREFETCH,
            project_job_request(
                script_id=script_id,
                owner=PLUGIN_ID,
                record=record_payload(script_id, config),
            ),
            on_event=self._on_project_event,
        )
        if reply.failed:
            raise RuntimeError(reply.message)
        token = reply.get("token")
        if not reply.skipped and isinstance(token, str) and token:
            self._prefetch_token = token

    async def discard_prefetched_update(self) -> None:
        """丢弃本次预下载候选，完整包仍由核心共享缓存维护。"""

        token, self._prefetch_token = self._prefetch_token, None
        if token is not None:
            reply = await service_client("队列预下载").call(
                PROJECT_UPDATE_PREFETCH_DISCARD, prefetch_discard_request(token)
            )
            if reply.failed:
                logger.warning(f"丢弃 MFW 预下载候选没成功：{reply.message}")

    def _take_project_update_logs(self) -> list[str]:
        logs, self.project_update_logs = self.project_update_logs, []
        return logs

    def _append_update_log(self, message: str, *, at: float | None = None) -> None:
        """记一行更新日志：后端日志 + 脚本实时日志 + 待并入账号日志的缓冲。

        行格式由 ``run_messages.update_log_lines`` 给出，与账号日志的
        ``run_messages.format_user_log_line`` 一致，这样并入账号日志后看不出接缝。``at`` 是项目
        服务发出这一行的时刻（事件的 ``at``），时间戳按它排，轮询晚到的那一点不改时间戳。
        """

        from maafw_adapter_kit.run_messages import update_log_lines

        logger.info(f"MFW 项目更新：{message}")
        when = (
            datetime.now().astimezone()
            if at is None
            else datetime.fromtimestamp(at).astimezone()
        )
        lines = update_log_lines(message, when)
        if lines is None:
            # 详情行（如健康检查的完整 traceback）只进后端日志，不上界面与账号日志。
            return
        self.project_update_logs.extend(lines)
        self.callbacks.submit(
            self.script_info.set_log("".join(self.project_update_logs))
        )

    def _on_project_event(self, event: Mapping[str, Any]) -> None:
        """项目服务作业的事件出口：日志行进项目更新日志，进度点以管理器为 owner 上报，预下载的
        字节进度转给下载观察者。在事件循环线程里同步调用。"""

        def log(
            message: str, *, warning: bool = False, at: float | None = None
        ) -> None:
            self._append_update_log(message, at=at)

        def progress_point(stage: Any, *, state: str, key: str) -> None:
            point(self, stage, state=state, key=key)

        def download(received: Any, total: Any) -> None:
            from auto_mas_core.host.core_downloads import download_observer

            observer = download_observer.get()
            if observer is not None:
                observer(Path("项目更新包"), received, total, 0.0)

        event_dispatcher(log=log, point=progress_point, download=download)(event)

    async def _project_operation(
        self, family: str, request: Mapping[str, Any]
    ) -> Reply:
        """项目操作自行响应取消，等服务确认停止并关闭作业后再传播取消。"""
        return await service_client("项目更新").run(
            family, request, on_event=self._on_project_event
        )

    def _record(self) -> dict[str, Any]:
        """本托管此刻的托管记录（共用库 ``record_payload``，每次现读配置）。"""

        assert self.script_config is not None
        return record_payload(str(self.script_info.script_id), self.script_config)

    async def _post_run_view_maintenance(self) -> None:
        """收尾项目：组同步（跑完回落，§3.1 第 9 步）、写穿巡检、原生日志备份清理。

        放在 ``_commit_user_data`` 之后：账号配置已保存并解锁。任何一步
        失败只记日志。

        组同步只在账号全部正常跑完时做：被停止 / 崩溃时收尾是受保护的，切了版本就得接着
        确认运行环境（可能几分钟），「停止」会被拖住；不切的话切换留给下一次运行前检查，
        那里持预约切、由 ``envConfirmedFor`` 驱动 main_task 在账号任务前确认。
        """

        assert self.script_config is not None
        sync_group = self._users_completed and not self.stopped_manually
        # 收尾项目（项目服务 finish_*）：组同步、写穿巡检、清本轮开始前轮转出来的原生日志备份
        reply = await service_client("收尾项目").run(
            PROJECT_FINISH,
            finish_request(
                script_id=str(self.script_info.script_id),
                owner=PLUGIN_ID,
                script_name=str(self.script_info.name or ""),
                record=self._record(),
                sync_group=sync_group,
                round_started_at=self._round_started_at,
            ),
        )
        if reply.failed:
            # 原来收尾出错时异常往上抛，final_task 记「MFW 收尾维护失败」
            raise RuntimeError(reply.message)
        if sync_group:
            # 切了版本要确认一次运行环境（isolated_venv 可能整个重建，分钟级），放到代理
            # 结果推送后回到可取消的主流程确认。没做成的，标记里
            # envConfirmedFor 仍欠着，下次运行前检查会补。
            self._post_run_env_confirm = bool(reply.get("env_confirm_needed"))

    async def _run_project_update(self, phase: AutoUpdateMode) -> None:
        """按时机更新项目目录（项目更新服务 ``update_*``）。整个脚本只跑一次，且在账号任务之外。

        **任何失败都只记日志 + 通知，不抛出、不改脚本/账号状态**：更新失败
        不该让本来能跑的代理任务跑不了。耗时也天然不计入 ``Run.RunTimeLimit``。
        """

        assert self.script_config is not None
        params = self.script_info.info.params or {}
        token, self._prefetch_token = self._prefetch_token, None
        reply = await self._project_operation(
            PROJECT_UPDATE_UPDATE,
            update_request(
                script_id=str(self.script_info.script_id),
                owner=PLUGIN_ID,
                script_name=str(self.script_info.name or ""),
                record=self._record(),
                phase=phase,
                prefetch_paths=params.get("prefetch_paths", {}),
                prefetch_token=token,
                round_started_at=self._round_started_at,
            ),
        )
        await self._send_project_notice(reply)

    async def _ensure_project_environment(self, phase: AutoUpdateMode) -> None:
        """更新之后确认一次运行环境（项目服务 ``confirm_*``），别把建环境的成本留到账号任务里。

        **任何失败都只记日志 + 通知，不抛出、不改脚本/账号状态**：runner 本来
        就会按需准备，这里失败最多把成本推回运行时，不该让能跑的任务跑不了。
        """

        assert self.script_config is not None
        reply = await self._project_operation(
            PROJECT_CONFIRM,
            confirm_request(
                script_id=str(self.script_info.script_id),
                owner=PLUGIN_ID,
                record=self._record(),
                phase=phase,
            ),
        )
        await self._send_project_notice(reply)

    async def _send_project_notice(self, reply: Reply) -> None:
        """更新 / 环境确认的终态里带的通知（``notice``）照原样发；拿不到服务时只记后端日志。"""

        if reply.failed:
            logger.warning(f"MFW 项目更新服务没有完成：{reply.message}")
            return
        notice = reply.get("notice")
        if isinstance(notice, Mapping):
            await self.send_notice(
                level=notice["level"], message=str(notice["message"])
            )

    def _snapshot_runnable_users(self) -> None:
        leased = getattr(self, "_leased_entries", None)
        if leased is not None:
            self._runnable_owners = {
                uuid.UUID(item.user_id): leased[uuid.UUID(item.user_id)]
                for item in self.script_info.user_list
                if uuid.UUID(item.user_id) in leased
                and self._expander.can_run_user(leased[uuid.UUID(item.user_id)])
            }
            self.runnable_user_uids = list(self._runnable_owners)
            return
        assert self.user_config is not None
        if self._expander is not None:
            # L1 选定账号并固定顺序、运行参数和身份。不能按现在的配置重建名单。
            self.runnable_user_uids = [
                uuid.UUID(item.user_id)
                for item in self.script_info.user_list
                if (owner := self._expander.resolve_user(item)) is not None
                and self._expander.can_run_user(owner)
            ]
        self._runnable_owners = {
            uid: owner
            for uid in self.runnable_user_uids
            if (owner := self.user_config.get(uid)) is not None
        }
        self.runnable_user_uids = list(self._runnable_owners)
        if self._expander is not None:
            return
        self._runnable_names = {
            uid: str(owner.Info.Name) for uid, owner in self._runnable_owners.items()
        }

    def _current_owner(self, uid: uuid.UUID) -> MaaFWUserConfig | None:
        assert self.user_config is not None
        owner = getattr(self, "_leased_entries", self.user_config).get(uid)
        if owner is None or owner is not self._runnable_owners.get(uid):
            return None
        return owner if owner.Info.Status and owner.Info.RemainedDay != 0 else None

    async def main_task(self) -> None:
        self.check_result = await self.check()
        if self.check_result != "Pass":
            benign = self.check_result in _BENIGN_SKIPS
            await self.script_info.set_log(self.check_result)
            if benign:
                # 当前轮保留 L1 账号节点，避免收尾将未运行的账号误记为异常。
                for item in self.script_info.user_list:
                    if item.status == "等待":
                        await item.set_state(status="跳过")
            await self.script_info.set_state(status="跳过" if benign else "异常")
            await self.send_notice(
                level="warning" if benign else "error", message=self.check_result
            )
            return

        assert self.user_config is not None
        assert self.script_config is not None
        if not self._runnable_owners:
            self._snapshot_runnable_users()
        if self._expander is None and not self.script_info.user_list:
            await self.script_info.set_users(
                [
                    UserItem(
                        user_id=str(uid),
                        name=self._runnable_names[uid],
                        status="等待",
                    )
                    for uid in self.runnable_user_uids
                ]
            )
        await self.script_info.set_state(status="运行")
        logger.info(
            f"MFW 内置运行账号列表加载完成，已筛选账号数: "
            f"{len(self.runnable_user_uids)}"
        )

        # 运行前归档 MaaFW 项目配置（config/，interface.json 随项目版本走、不归档），
        # 归档必须在任何写入前（指纹去重，失败不阻断任务）。归档的是有效根：内嵌
        # 时物化写在副本里，来源目录一个字节不动，备下来源没有意义。
        try:
            archive_native_backup(
                self.script_info.script_id,
                view_dir(str(self.script_info.script_id)),
            )
        except Exception:
            logger.opt(exception=True).warning(
                "MaaFW 运行前项目配置归档失败，已跳过（不阻断任务）"
            )

        # 运行前更新：整个脚本一次，在第一位用户的 inner task 建起来之前。
        # 更新完接着确认运行环境——更新失败也要确认，项目还是原样，环境该备
        # 还是得备。两步都在账号任务之外，不计入 ``Run.RunTimeLimit``。
        # 账号全都今日代理次数已满时这一轮谁也不会跑：两步都不做、不联网，账号照常
        # 逐个走运行前检查记「跳过」（判据与 runner_task.check 同一个函数）。
        self._auto_update_mode = await self._resolve_auto_update_mode()
        today = proxy_today()
        if all(
            proxy_times_used_up(owner, self.script_config, today)
            for uid in self.runnable_user_uids
            if (owner := self._current_owner(uid)) is not None
        ):
            logger.info(
                f"MFW 本轮账号今日代理次数都已达上限（{self.script_info.name}），"
                "跳过运行前更新与运行环境确认"
            )
        elif self._auto_update_mode == "BeforeRun":
            await self._run_project_update("BeforeRun")
            await self._ensure_project_environment("BeforeRun")
        elif self._env_confirm_needed:
            # 视图挂的版本还没确认过运行环境（运行前检查刚被动切了版本，或此前的切换没
            # 确认上）：与 AutoUpdateMode 无关，在账号任务之前把环境备好——否则
            # isolated_venv 的重建会落进 worker、游戏已经起来。确认成功会写回标记。
            await self._ensure_project_environment("BeforeRun")

        await self._record_project_run()

        # 准备阶段提前退出时由宿主复核指定名单。开始派发后，按锁内复核结果结算。
        if self._expander is not None:
            self._expander.report_account_admission(False)

        # AutoProxy 的 main_task / final_task 都是**按账号**的（final_task 会
        # 结算该账号的代理次数、剩余天数并释放项目锁），因此每个账号各建一个。
        for index, item in enumerate(self.script_info.user_list):
            await self.script_info.set_current_index(index)
            user_id = uuid.UUID(item.user_id)
            game_scope = AsyncExitStack()
            # 按账号选定游戏会话，包住该账号的全部尝试与收尾（关游戏、关模拟器都在
            # _finalize_inner_task 里），账号另绑的目标跑完当场交回。
            try:
                try:
                    selected = await self._select_account_game(
                        index, user_id, game_scope
                    )
                except asyncio.CancelledError:
                    self.stopped_manually = True
                    raise
                if not selected:
                    continue
                # 物化前归档本账号 MAS 字段侧车（下发前存底；指纹去重，
                # 失败只记日志不阻断任务——与 native 归档同一语义）
                try:
                    archive_mas_runtime_backup(
                        self.script_info.script_id,
                        str(user_id),
                        overlay=read_overlay_values(self._runnable_owners[user_id]),
                    )
                except Exception:
                    logger.opt(exception=True).warning(
                        "MaaFW 运行前字段侧车归档失败，已跳过（不阻断任务）"
                    )
                route = await self._runtime_pool_route()
                self.inner_task = self._build_inner_task(route)
                self._inner_finalized = False
                try:
                    await self.inner_task.main_task()
                except asyncio.CancelledError:
                    self.stopped_manually = True
                    raise
                # 只截 Exception：CancelledError 属 BaseException，必须继续外抛，
                # 否则基类的取消路径与下面的收尾保证一起失效。
                except Exception as exc:  # noqa: BLE001
                    await self.inner_task.on_crash(exc)
                finally:
                    await self._finalize_inner_task()
                    self._reclaim_unused_update_logs()
            finally:
                from auto_mas_core.services import wait_until_settled

                try:
                    await wait_until_settled(
                        ensure_future(self._release_account_game(game_scope))
                    )
                except Exception as exc:
                    # 账号级清理失败不能覆盖取消，也不能阻断其他账号。
                    logger.opt(exception=True).warning(f"账号资源收尾失败：{exc}")
                    item = self.script_info.user_list[index]
                    self._user_report_lines[item.user_id] = "账号资源收尾失败"
                    await item.set_state(status="异常")
                    await self.script_info.set_log(f"账号 {item.name} 资源收尾失败")
        self._users_completed = True
        # 基类完成同一份保存、清理和汇报后，在可取消的主流程确认运行环境。
        await self._run_final_task()
        if (
            self.execution.error is None
            and self._post_run_env_confirm
            and not self.stopped_manually
        ):
            await self._ensure_project_environment("AfterRun")

    async def _select_account_game(
        self, index: int, user_id: uuid.UUID, game_scope: AsyncExitStack
    ) -> bool:
        from auto_mas_core.devices.task import acquire_configured_device
        from auto_mas_core.host.models_schema import HistoryWrite

        assert self.user_config is not None
        self.device = None
        self.emulator_manager = None
        try:
            while True:
                # 加锁会让出执行权，拿到锁的那一轮也要复核，再申请设备和归档。
                owner = self._current_owner(user_id)
                if owner is None:
                    item = self.script_info.user_list[index]
                    reason = "账号已删除、替换、停用或剩余天数已用尽"
                    await item.set_state(status="跳过")
                    self._user_report_lines[item.user_id] = reason
                    await self.script_info.set_log(f"跳过账号 {item.name}：{reason}")
                    return False
                if getattr(self, "_leased_entries", None) is not None:
                    self._account_admitted = True
                    self._expander.report_account_admission(True)
                    break
                if self._account_ticket is not None:
                    self._account_admitted = True
                    if self._expander is not None:
                        self._expander.report_account_admission(True)
                    break
                self._account_owner = owner
                self._account_ticket = await owner.try_lock_x(cascade=True)
                if self._account_ticket is None:
                    await self.script_info.set_log("等待账号配置锁")
                    await asyncio.sleep(1)
            if owner.game.game_id == "@parent":
                self.device = self._parent_device
            else:
                # 跟宿主 L3 一致：账号快照挂载完才进入设备租约，再用同一配置取得 handle。
                scope = (
                    self._expander.account_game_scope
                    if self._expander is not None
                    else None
                )
                if scope is not None:
                    try:
                        await game_scope.enter_async_context(
                            scope(self.script_info.user_list[index])
                        )
                    except Exception as error:
                        # 设备租约可能已被宿主撤销；保留账号的失败结果，不重复提交历史。
                        await self._fail_account_game(index, user_id, str(error))
                        return False
                (
                    self._account_game_ticket,
                    self.device,
                ) = await acquire_configured_device(
                    owner,
                    subscriber_id=self.task_info.uid,
                    usage=self.script_info.user_list[index].info.name,
                )
            self.emulator_manager = await self._resolve_emulator_manager(
                self.script_config
            )
            return True
        except Exception as error:
            await self._fail_account_game(index, user_id, str(error))
            user = self.script_info.user_list[index]
            try:
                await self.history.save_user_history(
                    [
                        HistoryWrite(
                            time=datetime.now().astimezone(),
                            username=user.info.name,
                            script_name=self.script_info.info.name,
                            status="error",
                            message=f"账号游戏资源准备失败，未进入 MFW 执行：{error}",
                            logs=self.script_info.current.log + str(error),
                        )
                    ],
                    script=self.script_info,
                    user=user,
                    log_warning=logger.warning,
                    collect_attachments=False,
                )
            except Exception as failure:
                logger.warning(f"资源准备失败历史保存失败：{failure}")
            return False

    async def _release_account_game(self, game_scope: AsyncExitStack) -> None:
        from auto_mas_core.host.core import GameManager

        try:
            try:
                if self._account_game_ticket is not None:
                    await GameManager.unsubscribe(self._account_game_ticket)
            finally:
                await game_scope.aclose()
        finally:
            self._account_game_ticket = None
            self.device = self._parent_device
            self.emulator_manager = None
            owner, ticket = self._account_owner, self._account_ticket
            self._account_ticket = None
            self._account_owner = None
            if ticket is not None:
                await owner.unlock(ticket)

    async def _fail_account_game(
        self, index: int, user_id: uuid.UUID, reason: str
    ) -> None:
        """账号游戏目标不可用：只把这个账号记异常、写明原因，其余账号照常运行。"""

        user_item = self.script_info.user_list[index]
        logger.warning(
            f"MFW 账号游戏目标不可用（{self.script_info.name} / {user_item.name}）："
            f"{reason}"
        )
        message = f"账号 {user_item.name} 未运行，游戏目标不可用：{reason}"
        await user_item.set_state(status="异常")
        self._user_report_lines[user_item.user_id] = f"游戏目标不可用：{reason}"
        # 选定中途失败会停在「等待」：其余账号照常运行
        if self.script_info.status == "等待":
            await self.script_info.set_state(status="运行")
        await self.script_info.set_log(message)
        await self.send_notice(level="error", message=message)

    def _reclaim_unused_update_logs(self) -> None:
        """运行前更新的日志交给第一位用户、在它开始运行时并入它的日志落盘；这位用户没进入
        运行（检查没过、次数用完被跳过……）时那份日志没人写，拿回来交给下一位用户。"""

        inner = self.inner_task
        if inner is None:
            return
        logs = list(getattr(inner, "project_update_logs", None) or [])
        user_item = getattr(inner, "cur_user_item", None)
        if not logs or user_item is None or getattr(user_item, "log_record", None):
            return
        self.project_update_logs = logs + self.project_update_logs

    async def _record_project_run(self) -> None:
        """记一次项目运行（``telemetry_project.record_project_run``）；遥测失败不影响任务。"""

        assert self.script_config is not None
        project_path: Path | None
        try:
            project_path = view_dir(str(self.script_info.script_id)).resolve()
        except Exception:  # noqa: BLE001 - 遥测失败不影响任务，项目记 other
            project_path = None
        await record_project_run(
            project_path,
            script_type=type(self.script_config).__name__.removesuffix("Config"),
        )

    async def _finalize_inner_task(self) -> None:
        """收尾当前账号的 AutoProxy 任务；对同一个任务只做一次。"""

        if self.inner_task is None or self._inner_finalized:
            return
        self._inner_finalized = True
        self.inner_task.stopped_manually = self.stopped_manually
        try:
            await self.inner_task._run_final_task()
        except Exception as exc:  # noqa: BLE001
            logger.opt(exception=True).warning(f"MFW 内置运行收尾异常：{exc}")
        finally:
            # 基座会在收尾完成后重新抛出取消；已冻结的用户报告仍须归入脚本报告。
            with suppress(Exception):
                self._failure_screenshots.extend(self.inner_task.report_screenshots())
            with suppress(Exception):
                notice = self.inner_task.missing_task_notice()
                if notice:
                    user_item = self.inner_task.cur_user_item
                    self._missing_task_notices.append(f"{user_item.name}: {notice}")
                    self._missing_task_user_ids.add(user_item.user_id)
            with suppress(Exception):
                line = self.inner_task.proxy_report_line()
                if line is not None:
                    user_item = self.inner_task.cur_user_item
                    self._user_report_lines[user_item.user_id] = line
            with suppress(Exception):
                incidents = self.inner_task.run_incident_notice()
                if incidents:
                    user_item = self.inner_task.cur_user_item
                    self._run_incident_notices.extend(
                        f"{user_item.name}: {line}" for line in incidents.splitlines()
                    )

    async def _commit_user_data(self) -> None:
        """保存已提交的运行状态，并在异常或取消时也释放 X 锁。"""
        if not self._script_locked:
            return
        assert self.script_config is not None
        try:
            await config_manager.flush()
        except Exception as exc:  # noqa: BLE001
            logger.opt(exception=True).warning(f"MFW 账号配置保存失败：{exc}")
        finally:
            ticket = self.config_locks.pop(self.script_config.uid, None)
            if ticket is not None:
                await self.script_config.unlock(ticket)
            self._script_locked = False

    async def final_task(self) -> None:
        # 正常路径下每个账号跑完就已收尾；这里只兜取消与异常路径的最后一位用户。
        try:
            await self._finalize_inner_task()
        finally:
            # 最后一位用户收尾后保存状态；取消与崩溃路径也从这里释放锁。
            await self._commit_user_data()
        # 手动停止时还没轮到的用户保留「等待」（与其他专项一致），汇总里算未完成；
        # 只有正在跑的那位按中断记「异常」。崩溃路径照旧全记「异常」。
        for user in self.script_info.user_list:
            if user.status == "运行" or (
                user.status == "等待" and not self.stopped_manually
            ):
                await user.set_state(status="异常")
        waiting_users = [
            user for user in self.script_info.user_list if user.status == "等待"
        ]

        # 脚本终态必须在这里落定：main_task 里只置过「运行」，不置终态的话
        # 任务结束后脚本行会一直停在「运行」（与第一层 manager.py 同一套口径）。
        error_users = [
            user for user in self.script_info.user_list if user.status == "异常"
        ]
        completed_users = [
            user for user in self.script_info.user_list if user.status == "完成"
        ]
        # 因停服维护跳过的账号（命中的与被连带跳过的）：不算完成，也不算异常
        maintenance_ids = self.signal_tracker.user_ids(SERVER_MAINTENANCE)
        maintenance_users = [
            user
            for user in self.script_info.user_list
            if user.status == "跳过" and user.user_id in maintenance_ids
        ]
        if self.check_result in _BENIGN_SKIPS:
            # 项目被暂时占着、整脚本跳过：不是故障（main_task 已按「跳过」发过提示）。
            await self.script_info.set_state(status="跳过")
        elif self.check_result == "Pass" and not error_users and not waiting_users:
            # 全员因维护跳过时不能显示成「完成」
            await self.script_info.set_state(
                status="跳过"
                if not self._account_admitted
                or (maintenance_users and not completed_users)
                else "完成"
            )
        else:
            await self.script_info.set_state(status="异常")

        if self.check_result != "Pass":
            return
        # 账号状态已保存、脚本已解锁：跑完回落到组版本（兄弟在本轮期间更新了的话）、
        # 巡检写穿、清原生日志备份。只做一次（final_task 可能被取消路径再调）。
        if not self._view_maintained:
            self._view_maintained = True
            try:
                await self._post_run_view_maintenance()
            except Exception as exc:  # noqa: BLE001
                logger.opt(exception=True).warning(f"MFW 收尾维护失败：{exc}")
        if self._report_finalized:
            return
        self._report_finalized = True

        await self._push_signal_notices()

        # 全员都因停服维护跳过（含运行前检查连带跳过的）：信号通知已经说清楚了，
        # 不再发「代理结果」汇总；有任何用户完成、失败、需更新或因别的原因跳过时照发。
        if maintenance_users and len(maintenance_users) == len(
            self.script_info.user_list
        ):
            logger.info(
                f"MFW 本轮账号全部因停服维护跳过（{self.script_info.name}），"
                "只发信号通知，不发代理结果汇总"
            )
        else:
            await self._push_proxy_report(
                error_users=error_users,
                completed_users=completed_users,
                maintenance_users=maintenance_users,
                waiting_users=waiting_users,
            )

    async def _push_proxy_report(
        self,
        *,
        error_users: list[UserItem],
        completed_users: list[UserItem],
        maintenance_users: list[UserItem],
        waiting_users: list[UserItem] | None = None,
    ) -> None:
        """推送本轮的「代理结果」汇总。``waiting_users``：手动停止时还没轮到的用户。"""

        # 跑完了但队列里有失效任务的账号：状态照常是完成，汇总里算未完成，
        # 这样「仅失败时」推送也会发出来，用户能看到要去处理
        attention_users = [
            user
            for user in completed_users
            if user.user_id in self._missing_task_user_ids
        ]
        completed_users = [
            user for user in completed_users if user not in attention_users
        ]
        mode_zh = TASK_MODE_ZH[self.execution_mode]
        script_name = self.script_info.name or "空白"
        title = f"{datetime.now().strftime('%m-%d')} | {script_name}的{mode_zh}任务报告"
        end_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        results_text = user_results_text(
            [
                (user.user_id, user.name, user.result)
                for user in self.script_info.user_list
            ],
            self._user_report_lines,
            self.script_info.result,
        )
        result = cast(
            TaskResultData,
            proxy_result_body(
                mode_zh=mode_zh,
                script_name=script_name,
                begin_time=self.begin_time,
                end_time=end_time,
                completed=len(completed_users),
                uncompleted=(
                    len(error_users)
                    + len(maintenance_users)
                    + len(attention_users)
                    + len(waiting_users or [])
                ),
                results_text=results_text,
                incident_lines=self._run_incident_notices,
                missing_lines=self._missing_task_notices,
                summary_title=signal_summary_title(
                    title,
                    {record.signal for record in self.signal_tracker.records()},
                    has_error=bool(error_users),
                    has_completed=bool(completed_users),
                ),
            ),
        )
        try:
            images = await prepare_screenshot_images(
                self._failure_screenshots[-NOTIFY_SCREENSHOT_LIMIT:],
                image_id_prefix="maafw",
            )
            result["screenshots"] = screenshot_entries(images)
            await Notify.push_proxy_result(
                title=title,
                report=TaskResultReport.from_message(result),
                task_info=self.task_info,
                images=[image for _, image in images],
                include_system=not self.signal_tracker.records(),
            )
        except Exception as exc:  # noqa: BLE001
            logger.opt(exception=True).warning(f"推送 MFW 代理结果时出现异常: {exc}")
            await self.send_notice(
                level="error", message=f"推送 MFW 代理结果时出现异常: {exc}"
            )

    async def _push_signal_notices(self) -> None:
        """本轮撞上的停服维护 / 需要更新客户端，每个「信号 + 资源」发一条通知。"""

        if not self.signal_tracker.records():
            return
        user_config = self.user_config

        def user_config_for(user_id: str) -> Any | None:
            if user_config is None:
                return None
            try:
                return user_config[uuid.UUID(user_id)]
            except (KeyError, ValueError):
                return None

        try:
            await push_signal_notices(
                self.signal_tracker,
                script_name=self.script_info.name or "空白",
                user_config_for=user_config_for,
            )
        except Exception as exc:  # noqa: BLE001
            logger.opt(exception=True).warning(f"推送 MFW 信号通知时出现异常: {exc}")

    async def on_crash(self, e: Exception) -> None:
        logger.exception(f"MFW 内置运行异常：{e}")
        if self.inner_task is not None and not self._inner_finalized:
            await self.inner_task.on_crash(e)
            return
        await self.script_info.set_state(status="异常")


__all__ = ["MaaFWEmbeddedManager"]
