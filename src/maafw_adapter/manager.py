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
from collections.abc import Mapping
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, Literal, cast

from auto_mas_core.execution_session import is_worker
from auto_mas_core.host.core import Notify
from auto_mas_core.host.core_notify_task_content import (
    NOTIFY_SCREENSHOT_LIMIT as NOTIFY_SCREENSHOT_LIMIT,
)
from auto_mas_core.host.core_notify_task_content import (
    prepare_screenshot_images as prepare_screenshot_images,
)
from auto_mas_core.host.core_notify_task_content import (
    screenshot_entries as screenshot_entries,
)
from auto_mas_core.host.models_notification_report import (
    TaskResultData,
    TaskResultReport,
)
from auto_mas_core.host.models_task import UserItem
from auto_mas_core.host.task_run_flow import point
from auto_mas_core.host.utils import TASK_MODE_ZH, get_logger
from maafw_interface.host.backup_archive import (
    archive_mas_runtime_backup,
    archive_native_backup,
    read_overlay_values,
)
from maafw_interface.host.default_snapshot import (
    fill_default_task_snapshots,
)
from maafw_interface.host.lifecycle import ProjectExpander
from maafw_interface.host.owner_entry import record_payload, write_or_raise
from maafw_interface.host.project_texts import BENIGN_SKIPS
from maafw_interface.host.proxy_quota import (
    proxy_times_used_up,
    proxy_today,
)
from maafw_interface.host.run_notices import (
    proxy_result_body,
    signal_summary_title,
    user_results_text,
)
from maafw_interface.host.services import (
    AGENT_ENV_RUNTIME_CHECK,
    PROJECT_CONFIRM,
    PROJECT_CONTEXT,
    PROJECT_FINISH,
    PROJECT_UPDATE_DISCOVER,
    PROJECT_UPDATE_UPDATE,
    ProjectOpener,
    ProjectOpenResult,
    Reply,
    confirm_request,
    event_dispatcher,
    finish_request,
    open_project,
    open_request,
    project_context_request,
    project_job_request,
    runtime_check_request,
    update_request,
)
from maafw_interface.host.signal_notice import (
    MaaFWSignalTracker,
    push_signal_notices,
)
from maafw_interface.host.telemetry_project import record_project_run
from maafw_interface.native.layout import view_dir
from maafw_interface.runner.models import SERVER_MAINTENANCE

from .services import PLUGIN_ID
from .services import client as service_client

if TYPE_CHECKING:  # pragma: no cover - 仅供类型检查，运行期不导入 maa
    pass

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

    from maafw_interface.native.architecture import (
        describe_unsupported_architecture,
    )

    return describe_unsupported_architecture()


def _user_entries(users: Any) -> Mapping[uuid.UUID, Any]:
    """Return the original account mapping for a collection or a lease."""
    return users if isinstance(users, Mapping) else users.data


class MaaFWEmbeddedManager(ProjectExpander):
    """在已锁托管配置下打开项目，派发和设备生命周期由宿主负责。"""

    def __init__(self, script, config, *, device=None):
        super().__init__(script, config, device=device)
        self.check_result = "-"
        self._writes = []
        self.user_config = config.users
        self._account_admitted = False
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

    async def _check(self) -> str:
        if self.task_info.mode != "AutoProxy":
            return "MFW 内置运行当前仅支持自动代理模式"

        script_config = self.script_config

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
                    holds_lock=True,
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
                holds_lock=True,
            )
            return None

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
            on_event=self._on_project_event,
        )
        if problem is not None:
            return problem
        assert self._project_lease is not None
        return "Pass"

    def limit_reached(self, owner):
        return proxy_times_used_up(owner, self.script_config, proxy_today())

    async def before_run(self):
        project_root = Path(self._project_lease["view_path"])
        reply = await service_client("运行前检查").call(
            AGENT_ENV_RUNTIME_CHECK, runtime_check_request(project_root)
        )
        if reply.failed:
            # 拿不到服务（agent 环境插件已停用或重载）：原来这里的异常往上抛，文案换成那句固定话
            raise RuntimeError(reply.message)
        environment_problem = reply.get("problem")
        if environment_problem:
            raise RuntimeError(environment_problem)
        self._runtime = SimpleNamespace(
            root=Path(reply["root"]), pool_id=reply["pool_id"]
        )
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
        if self._auto_update_mode == "BeforeRun":
            await self._run_project_update("BeforeRun")
            await self._ensure_project_environment("BeforeRun")
        elif self._env_confirm_needed:
            await self._ensure_project_environment("BeforeRun")
        await self._record_project_run()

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

    def archive_user(self, config, user_id):
        try:
            archive_mas_runtime_backup(
                self.script_info.script_id,
                str(user_id),
                overlay=read_overlay_values(config),
            )
        except Exception:
            logger.opt(exception=True).warning("运行前配置归档失败，继续执行")

    def build_worker(self, user, config, *, device=None):
        from .account_run import MaaFWPluginAutoProxyTask

        self._account_admitted = True
        return MaaFWPluginAutoProxyTask(self, user, config, device=device)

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

    def _take_project_update_logs(self) -> list[str]:
        logs, self.project_update_logs = self.project_update_logs, []
        return logs

    def _append_update_log(self, message: str, *, at: float | None = None) -> None:
        """记一行更新日志：后端日志 + 脚本实时日志 + 待并入账号日志的缓冲。

        行格式由 ``run_messages.update_log_lines`` 给出，与账号日志的
        ``run_messages.format_user_log_line`` 一致，这样并入账号日志后看不出接缝。``at`` 是项目
        服务发出这一行的时刻（事件的 ``at``），时间戳按它排，轮询晚到的那一点不改时间戳。
        """

        from maafw_interface.host.run_messages import update_log_lines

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
        self.publish(self.script_info.set_log("".join(self.project_update_logs)))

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
        sync_group = (
            self._users_completed and not self.stopped_manually and not is_worker()
        )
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
        reply = await self._project_operation(
            PROJECT_UPDATE_UPDATE,
            update_request(
                script_id=str(self.script_info.script_id),
                owner=PLUGIN_ID,
                script_name=str(self.script_info.name or ""),
                record=self._record(),
                phase=phase,
                prefetch_paths=params.get("prefetch_paths", {}),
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

    def collect_account(self, worker):
        if not worker.cur_user_item.log_record and worker.project_update_logs:
            self.project_update_logs = (
                worker.project_update_logs + self.project_update_logs
            )
        with suppress(Exception):
            self._failure_screenshots.extend(worker.report_screenshots())
        with suppress(Exception):
            notice = worker.missing_task_notice()
            if notice:
                user_item = worker.cur_user_item
                self._missing_task_notices.append(f"{user_item.name}: {notice}")
                self._missing_task_user_ids.add(user_item.user_id)
        with suppress(Exception):
            line = worker.proxy_report_line()
            if line is not None:
                user_item = worker.cur_user_item
                self._user_report_lines[user_item.user_id] = line
        with suppress(Exception):
            incidents = worker.run_incident_notice()
            if incidents:
                user_item = worker.cur_user_item
                self._run_incident_notices.extend(
                    f"{user_item.name}: {line}" for line in incidents.splitlines()
                )

    async def _settle(self):
        if self._report_finalized or not self._prepared:
            return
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
        if not self._account_admitted or (maintenance_users and not completed_users):
            self._skipped = "跳过"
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
        mode_zh = TASK_MODE_ZH[self.task_info.mode]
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
