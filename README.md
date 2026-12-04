<!-- auto-mas:i18n
{"display_name_i18n":{"zh_CN":"MFW 专项","en":"MFW Adapter","ja":"MFW アダプター"},"description_i18n":{"zh_CN":"运行任何带 interface.json 的 MaaFramework 项目","en":"Run any MaaFramework project that ships an interface.json","ja":"interface.json を備えた MaaFramework プロジェクトを実行します"},"tags_i18n":{"zh_CN":["脚本适配"],"en":["Script adapter"],"ja":["スクリプト"]}}
-->

# AUTO-MAS MaaFW Adapter

通用 MFW 专项插件：托管 `MaaFWConfig`，用宿主迁来的脚本级管理器跑通一轮，并提供外壳配置导入的 3 个端点（`/api/scripts/maafw/shell-instances`、`/import`、`/apply`）。

## 依赖

- `auto-mas-core`：插件 SDK。要带托管生命周期钩子、`ScriptTypeDecl.game_kind` / `desktop_session` 和 `teardown_blockers` 的宿主；SDK 的发行号带不带这些出口都一样，所以在导入时检查，没有就拒绝加载。
- `auto-mas-maafw-interface`、`auto-mas-maafw-native`：两块库。
- `auto-mas-maafw-adapter-kit`：专项共用库（属主入口、密码字段加解密、默认任务队列、保存前整理、备份归档；账号日志与通知文案、运行设置解析、代理次数、信号聚合、项目遥测、良性跳过的几句话）。
- `auto-mas-maafw-agent-env`、`auto-mas-maafw-runner`、`auto-mas-maafw-project-update`：三块服务插件。插件声明 `requires` 这三块的服务、只经服务调它们，不再 import 它们的模块；依赖范围：解析库写 `>=0.3.1,<0.4`，原生库写 `>=0.3.0,<0.4`，专项共用库写 `>=0.3.1,<0.4`，三块服务插件只写下限 `>=0.3.0`。

宿主必须是不再内置 MFW / M9A / MSS 的让位分支；仍内置时加载会报 `ImportError`。

## 做法

- 执行：`expander.MaaFWExpander` 只是外壳，整轮交给 `manager.MaaFWEmbeddedManager`。L2 已经持有托管 X 锁，管理器以「宿主已持锁」模式运行，`_check` 里不再自己拿锁。管理器记的「跳过」交给 L3 收尾保留，托管级检查没过时 L3 记「异常」。
- 托管生命周期钩子（`plugin.Plugin`，实现在 `lifecycle` 和共用库里）：
  - `prepare_user_update`：保存账号前全局选项双写到各任务，再加密任务快照里按 interface 认出的密码字段；
  - `prepare_user_read`、`on_user_added`：任务队列为空的账号按项目默认写成实打实的队列（项目还没导入时留到以后）；
  - `on_script_cloned`：关掉开发者模式，从来源的载荷物化新托管的项目副本，副本记本插件为属主；
  - `on_script_removed`：删掉这个托管的项目副本（副本记着别的属主时不删），再起一次运行池对账。
- 声明函数：`game_kind` 按所选控制器收窄游戏类型（Adb 是模拟器，其余是客户端，判断不了返回 `None`）；`desktop_session` 在这次运行会选出的控制器是 Win32 时为真。
- 停用前：有托管还没收尾时 `teardown_blockers` 给出原因，宿主拒绝停用、重载、卸载。
- 跨插件调用：经服务调的经 `services.SLOT`（插件启用时绑宿主给的解析器、停用时解，管理器和外壳从槽里现取服务）。`requires` 按 MFW 服务化方案写全 74 个操作名（共用库的常量拼成）。属主登记走项目服务的 `maafw.project.v1.owner_register` / `owner_unregister`（启用、停用时只试一次），本插件提供属主服务 `maafw.owner.maafw_adapter.v1.<操作>` 的 8 个操作（共用库的 `ConfigOwner` + `OwnerServiceMixin`）。管理器的运行环境自检与运行池路由走 agent 环境服务的 `runtime_check`、`runtime_route`；打开项目、运行前 / 后更新、环境确认、收尾项目、预下载与发现更新走项目服务（打开项目经共用库 `open_project`）；账号运行开运行服务的账号句柄，桌面游戏、设备配置、运行前设置、跑计划走运行服务，资源包修复走项目服务，交回项目预约经共用库 `release_run_reservation`；复制 / 删除托管、外壳配置导入认托管与补视图也走项目服务。源码里不 import 三块服务插件的任何模块（含函数体内）。建计划、打码值、视图目录、判定、尝试记账、上面那些文案与运行设置不经服务插件，直接从两块库和共用库取。
- 停止通知与选定游戏：外壳接宿主的 `on_stop_requested`（转给管理器的 `_on_finalize_cancel_requested`），声明 `defer_game_session`，确认有可运行账号之后才选定游戏会话（宿主没有这两个钩子时照旧）。
- 宿主能力经 `auto_mas_core.host` 的出口取；还没有出口的只剩通知任务基类 `app.core.notify.lifecycle.NotificationTaskBase` 和通知格式 `app.core.notify.formats.maafw`，只在宿主进程里跑。

## 开发与测试

本地联调时把本仓库以目录联接放到联调宿主的 `plugins/maafw_adapter`。单元测试不随仓库提交。

### MaaFW 家族队列组件基准（P2-MAAFW-01）

以下 13 件组件以 MaaFW-Adapter 提交 `fd2c4bc9ebd2dd6c3b6a6d2f532cb0223cd4f060` 中的实现为准。文件都在 `frontend/src/features/queue/`。[固定版本的组件源码](https://github.com/AUTO-MAS-Project/AUTO-MAS-MaaFW-Adapter/tree/fd2c4bc9ebd2dd6c3b6a6d2f532cb0223cd4f060/frontend/src/features/queue) · [宿主架构 §16.3](https://github.com/AUTO-MAS-Project/AUTO-MAS/blob/b4f21ec31ad08c65e2b1e240fdceb9fd5ad1cd81/docs/plugin/frontend-architecture.md#L781)

队列页通过 `queuePanelKey` 注入宿主的 `PluginPanelContext`。子组件用 `panelTranslator` 读插件词表，通过 `useMaaFWAssets` 解析项目资源。应用模板和修改队列由页面处理，子组件交回事件或调用页面传入的 `save`。

#### 近档直接搬用

| 组件 | 接入时核对 |
| --- | --- |
| `MaaFWQueueChips` | 接收只读 `chips`，每项含 `id`、`label` 和可选 `invalid`。失效项继续显示。 |
| `MaaFWQueueGlobalOptionsRow` | 接收 `selected`，发出 `select`。沿用 `queuePanelKey` 和共用的 `maafwQueueRow.css`。 |
| `MaaFWOptionCaseLabel` | 接收 `caseItem: MaaFWOptionCaseInfo`，用 `useMaaFWAssets` 解析图标并处理加载失败。 |
| `MaaFWGlobalOptionsPanel` | 把 `preview.globalOption`、选项值、控制器、资源和异步 `save` 传给 `TaskOptions`。禁用状态由 `TaskOptions` 读取所在页的操作反馈。 |
| `MaaFWQueueCard` | 区分 `preset` 和 `template`，组合说明和任务标签。调用方通过 `actions` 插槽提供按钮及禁用条件。 |

#### 中档适配调用签名

| 组件 | MaaFW 基准接口与接入点 |
| --- | --- |
| `MaaFWTaskWeekdaysField` | 接收 `weekdays: number[]` 和可选 `disabled`，发出 `update(weekdays)`。将 M9A 传入的 `panel` 与 MSS 传入的 `t` 改接队列上下文。周一为 1，空数组交给父组件设为跳过。 |
| `MaaFWQueueEmptyTemplates` | 接收 `queueTemplates: MaaFWQueueTemplateView[]` 和 `presetTemplates: PresetTemplate[]`，按名称发出 `applyQueueTemplate` 或 `applyPresetTemplate`。将各仓的模板视图适配给组件。词表和资源由队列上下文提供，禁用状态由 `useOperationFeedback` 提供。 |
| `MaaFWOptionNotes` | 接收 `option: MaaFWOptionInfo` 与 `value: MaaFWTaskOptionValue \| undefined`，只读显示选中项、选项说明和多选数量约束。将两仓传入的 `panel` 接入队列上下文，说明图片通过同一上下文解析。 |
| `MaaFWQueueTaskRow` | 用 `entry: MaaFWQueueEntry` 提供名称、序号及缺失状态，取代调用方拆传的字段。保留选择、跳过、禁用、移动能力、选项异常、`weekdays: number[] \| null` 和可选 `iconUrl`。事件为 `select`、`openMenu`、`toggleChecked`、`move(-1 \| 1)`、`delete`，由父组件关联任务 ID。 |

#### 远档按件对照

| 后续编号 | 组件 | 对照基准 |
| --- | --- | --- |
| P2-MAAFW-04 | `MaaFWDescriptionView` | 说明的 Markdown、项目图片、预览和链接交互。 |
| P2-MAAFW-05 | `MaaFWQueueContextBar` | 控制器、资源、隐藏任务提示及同名项计数。 |
| P2-MAAFW-06 | `MaaFWQueueTemplateModal` | 我的模板和项目预设、应用和模板管理事件、调用页的队列替换。 |
| P2-MAAFW-07 | `MaaFWTaskConfigPanel` | 当前任务、已缺失任务、运行日和选项保存。 |

远档逐件对照三仓和 v5.9.0 的可见行为。按对应任务确认搬家带来的偏差，以及各专项原有的行为差异。
