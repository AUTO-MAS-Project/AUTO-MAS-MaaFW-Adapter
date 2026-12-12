#   AUTO-MAS: A Multi-Script, Multi-Config Management and Automation Software
#   Copyright © 2024-2025 DLmaster361
#   Copyright © 2025 MoeSnowyFox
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
"""外壳配置导入的 3 个端点与端点专用模型（从宿主 ``app/task/MaaFW/api.py`` 原样搬来），
外加通用脚本「转为 MFW」提示用的项目检查端点。

路由统一挂在插件命名空间，显式保留原来的操作 ID，以便 MCP 客户端继续调用。
端点实现 ``shell_api`` 只在端点函数体内导入。
"""

from typing import (
    Any,
    Dict,
    List,
    Optional,
)

from auto_mas_core.host.models_schema import (
    MaaFWShellInstanceImportItem,
    MaaFWShellInstanceItem,
    OutBase,
)
from fastapi import APIRouter, Body
from pydantic import (
    BaseModel,
    Field,
)


class MaaFWShellInstancesIn(BaseModel):
    scriptId: str = Field(..., min_length=1, description="MFW 托管 ID")
    path: Optional[str] = Field(
        default=None,
        description="只扫这个目录（键位弹窗「选择其他目录」用，不写回脚本配置）；不传时先扫来源目录再扫内嵌副本",
    )


class MaaFWShellInstancesOut(OutBase):
    data: List[MaaFWShellInstanceItem] = Field(
        default_factory=list, description="项目目录里找到的外壳配置实例"
    )


class MaaFWShellInstanceImportIn(BaseModel):
    scriptId: str = Field(..., min_length=1, description="MFW 托管 ID")
    instanceIds: List[str] = Field(
        ..., min_length=1, description="要导入的实例 ID，每个建一个账号"
    )


class MaaFWShellInstanceApplyIn(BaseModel):
    scriptId: str = Field(..., min_length=1, description="MFW 托管 ID")
    userId: str = Field(..., min_length=1, description="要覆盖任务队列的账号 ID")
    instanceId: str = Field(..., min_length=1, description="从哪份外壳实例导入")
    path: Optional[str] = Field(
        default=None,
        description="实例从哪个目录列出来的就传哪个（弹窗「选择其他目录」选的）；不传时先来源目录再内嵌副本，与列表同一口径",
    )


class MaaFWShellInstanceImportOut(OutBase):
    data: List[MaaFWShellInstanceImportItem] = Field(
        default_factory=list, description="逐个实例的导入结果，顺序同请求"
    )


class MaaFWShellInstanceApplyData(BaseModel):
    """覆盖到已有账号的结果：除了逐项成败与跳过项，还带实际写进账号配置的任务快照。

    界面按快照刷新队列，保留其它未保存的改动。口令与密文以空串替代，面板根据
    ``maskedGlobalInputs`` 保留当前账号原有的全局密码。
    """

    result: Optional[MaaFWShellInstanceImportItem] = Field(
        default=None,
        description="这次覆盖的结果；失败原因在 result.error 里，连结果是空的（找不到账号 / 实例）时为 null",
    )
    snapshot: Optional[Dict[str, Any]] = Field(
        default=None,
        description="账号提交后的任务快照，已清空密码与密文；失败时为空",
    )
    maskedGlobalInputs: Dict[str, List[str]] = Field(
        default_factory=dict,
        description="全局选项名及其中被隐藏的非空字段名",
    )
    info: Dict[str, Any] = Field(
        default_factory=dict,
        description="保留旧响应字段，默认留空，不回传账号信息",
    )


class MaaFWShellInstanceApplyOut(OutBase):
    data: MaaFWShellInstanceApplyData = Field(
        default_factory=MaaFWShellInstanceApplyData,
        description="覆盖结果与任务快照",
    )


class MaaFWProjectDetectIn(BaseModel):
    path: str = Field(..., min_length=1, description="要检查的目录（只看这一层）")


class MaaFWProjectDetectData(BaseModel):
    loadable: bool = Field(
        default=False,
        description="目录能不能作为 MFW 项目导入：先过来源目录字段的校验（禁用目录等），再用导入时同一个解析器读 interface",
    )
    name: Optional[str] = Field(
        default=None, description="interface.json 的 label，没有或是翻译键时取 name"
    )
    version: Optional[str] = Field(
        default=None, description="interface.json 的 version"
    )
    error: Optional[str] = Field(default=None, description="不能导入时的原因")


class MaaFWProjectDetectOut(OutBase):
    data: MaaFWProjectDetectData = Field(
        default_factory=MaaFWProjectDetectData, description="检查结果"
    )


router = APIRouter(tags=["脚本管理"])


@router.post(
    "/maafw/shell-instances",
    operation_id="list_maafw_shell_instances_api_scripts_maafw_shell_instances_post",
    tags=["MaaFW"],
    summary="列出项目目录里外壳（MFAAvalonia / MXU / MFW-PyQt6）保存的配置实例",
    response_model=MaaFWShellInstancesOut,
    status_code=200,
    openapi_extra={"x-auto-mas-mcp": True},
)
async def list_maafw_shell_instances(
    payload: MaaFWShellInstancesIn = Body(...),
) -> MaaFWShellInstancesOut:
    """新建托管引导最后一步用：外壳里配好的每份实例都可以导入成一个账号。只读外壳文件。"""

    from . import shell_api as maafw_shell_instances_api

    reply = await maafw_shell_instances_api.list_shell_instances(
        payload.scriptId, payload.path
    )
    return MaaFWShellInstancesOut(**reply.out_fields())


@router.post(
    "/maafw/shell-instances/import",
    operation_id="import_maafw_shell_instances_api_scripts_maafw_shell_instances_import_post",
    tags=["MaaFW"],
    summary="把选中的外壳配置实例导入成用户",
    response_model=MaaFWShellInstanceImportOut,
    status_code=200,
    openapi_extra={"x-auto-mas-mcp": True},
)
async def import_maafw_shell_instances(
    payload: MaaFWShellInstanceImportIn = Body(...),
) -> MaaFWShellInstanceImportOut:
    """每个实例建一个账号：账号名称取实例名，任务队列与任务选项一起导入。

    逐个实例独立处理，失败原因与当前项目里对不上而跳过的任务 / 选项写在各项结果里。
    """

    from . import shell_api as maafw_shell_instances_api

    reply = await maafw_shell_instances_api.import_shell_instances(
        payload.scriptId, payload.instanceIds
    )
    return MaaFWShellInstanceImportOut(**reply.out_fields())


@router.post(
    "/maafw/shell-instances/apply",
    operation_id="apply_maafw_shell_instance_api_scripts_maafw_shell_instances_apply_post",
    tags=["MaaFW"],
    summary="把一份外壳配置的任务队列覆盖到已有账号",
    response_model=MaaFWShellInstanceApplyOut,
    status_code=200,
)
async def apply_maafw_shell_instance(
    payload: MaaFWShellInstanceApplyIn = Body(...),
) -> MaaFWShellInstanceApplyOut:
    """脚本已经建好之后又在外壳里调过队列时，把那份队列与选项再同步到某个账号。

    与「导入成用户」共用同一套换算，所以当前项目里对不上的任务 / 选项同样会被跳过并列在结果里。
    覆盖的是任务队列与任务选项，账号名称不动。
    """

    from . import shell_api as maafw_shell_instances_api

    reply = await maafw_shell_instances_api.apply_shell_instance_to_user(
        payload.scriptId, payload.userId, payload.instanceId, payload.path
    )
    return MaaFWShellInstanceApplyOut(**reply.out_fields())


def _detect_project(path: str) -> MaaFWProjectDetectData:
    from pathlib import Path

    from maafw_interface.interface.loader import (
        MaaFWInterfaceLoadError,
        load_interface_model_cached,
    )
    from pydantic import ValidationError

    from .config import MaaFWConfig

    # 先过来源目录字段自己的校验（禁用目录等），与导入时同一口径：这里不收的，导入也会拒
    try:
        root = MaaFWConfig.InfoFields.model_validate({"Path": path}).Path
    except ValidationError as exc:
        return MaaFWProjectDetectData(error=exc.errors()[0]["msg"])
    if root is None:
        # 字段对禁用目录（系统目录、AUTO-MAS 自己的目录等）是置空而不是报错
        if Path(path).is_dir():
            return MaaFWProjectDetectData(error="这个目录不能作为 MFW 项目来源")
        return MaaFWProjectDetectData(error="目录不存在")
    if not Path(root).is_dir():
        return MaaFWProjectDetectData(error="目录不存在")
    try:
        model = load_interface_model_cached(root)
    except MaaFWInterfaceLoadError as exc:
        return MaaFWProjectDetectData(error=str(exc))
    except (OSError, ValueError) as exc:
        return MaaFWProjectDetectData(error=f"interface.json 读取失败：{exc}")
    label = model.label if model.label and not model.label.startswith("$") else None
    return MaaFWProjectDetectData(
        loadable=True, name=label or model.name, version=model.version
    )


@router.post(
    "/maafw/project/detect",
    operation_id="detect_maafw_project_api_scripts_maafw_project_detect_post",
    tags=["MaaFW"],
    summary="检查一个目录能不能作为 MFW 项目导入",
    response_model=MaaFWProjectDetectOut,
    status_code=200,
)
async def detect_maafw_project(
    payload: MaaFWProjectDetectIn = Body(...),
) -> MaaFWProjectDetectOut:
    """只读。和导入项目用同一个解析器、同一口径：只看所给目录本身的 interface.json /
    interface.jsonc，不往上下层找。通用脚本编辑页用它提示「转为 MFW」。"""

    import asyncio

    data = await asyncio.to_thread(_detect_project, payload.path)
    return MaaFWProjectDetectOut(data=data)


__all__ = ["router"]
