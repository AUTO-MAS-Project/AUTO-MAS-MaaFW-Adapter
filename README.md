<!-- auto-mas:i18n
{"display_name_i18n":{"de_DE":"MFW-Adapter","sv_SE":"MFW-adapter","zh_TW":"MFW 專項","zh_CN":"MFW 专项","en":"MFW Adapter","ja":"MFW アダプター"},"description_i18n":{"de_DE":"Führt beliebige MaaFramework-Projekte mit einer interface.json aus.","sv_SE":"Kör valfria MaaFramework-projekt som har en interface.json.","zh_TW":"執行任何帶 interface.json 的 MaaFramework 專案","zh_CN":"运行任何带 interface.json 的 MaaFramework 项目","en":"Run any MaaFramework project that ships an interface.json","ja":"interface.json を備えた MaaFramework プロジェクトを実行します"},"tags_i18n":{"de_DE":["Skriptadapter"],"sv_SE":["Skriptadapter"],"zh_TW":["腳本轉接"],"zh_CN":["脚本适配"],"en":["Script adapter"],"ja":["スクリプト"]}}
-->

# AUTO-MAS MaaFW Adapter

通用 MFW 专项插件负责运行 `MaaFWConfig` 托管。项目接口统一使用 `/api/plugin/maafw_adapter/maafw` 前缀，提供项目检查 `/project/detect`、列出外壳实例 `/shell-instances`、导入账号 `/shell-instances/import` 和覆盖队列 `/shell-instances/apply`。列出实例和导入账号保留原有的 MCP 工具名。

覆盖队列成功后，`data.snapshot` 返回账号提交后的队列，口令和密文显示为空串。`data.maskedGlobalInputs` 按选项名列出已隐藏的非空全局字段名。面板再次保存时从当前账号保留这些值，其他空串按用户清空处理。

## 依赖

本版本精确依赖 `auto-mas-core==5.10.0b2.dev2`。仍依赖旧前缀 `/api/scripts/maafw/` 或专属 WebSocket 进度事件的客户端须先完成迁移。项目更新作业可以按托管查询状态，见[配套版本与验收范围](https://github.com/AUTO-MAS-Project/AUTO-MAS-MaaFW/blob/main/docs/sdk-compatibility.md)。

- 开发版按 [pyproject.toml](pyproject.toml) 中的 `auto-mas-core` 精确版本与宿主配套。插件使用集合信号获得复制来源，账号保存复用配置的 `model_validate()` 与 `update()`。
- `auto-mas-maafw-interface`、`auto-mas-maafw-native` 和 `auto-mas-maafw-adapter-kit` 分别提供项目解析、原生库识别和专项共用逻辑。
- Agent 环境、运行器和项目更新由三个独立插件提供。运行器和解析库需支持显式传入账号设备句柄，项目服务需支持导入后通知属主补齐账号的默认任务。

宿主必须是不再内置 MFW / M9A / MSS 的让位分支；仍内置时加载会报 `ImportError`。

## 做法

- 执行：`expander.MaaFWExpander` 只是外壳，整轮交给 `manager.MaaFWEmbeddedManager`。L2 已经持有托管 X 锁，管理器以「宿主已持锁」模式运行，`_check` 里不再自己拿锁。管理器记的「跳过」交给 L3 收尾保留，托管级检查没过时 L3 记「异常」。
- `MaaFWUserConfig.update()` 在保存任务快照前同步全局选项，并按 interface 的声明加密密码字段。
- 新增账号、加载旧托管或导入项目后，空队列按项目默认任务补齐。读取账号只返回已保存的队列。
- 复制托管时关闭目标的开发者模式。配置提交后，项目服务按来源载荷建立副本。删除提交后，项目服务清理属于该托管的视图并核对运行池。
- 游戏字段按所选控制器约束目标类型（Adb 是模拟器，其余是客户端，无法判断时不收窄）；只有本轮选择 Win32 控制器时才能使用桌面分身。单托管使用宿主的分身清单，旧字段 Run.ExecutionSession 保留供迁移。
- 停用前：有托管还没收尾时 `teardown_blockers` 给出原因，宿主拒绝停用、重载、卸载。
- 管理器与外壳经 `services.SLOT` 现取服务，依赖清单见 [services.py](src/maafw_adapter/services.py)。插件启用成功后由宿主发布属主服务，提供 `maafw.owner.maafw_adapter.v1.<操作>` 下的配置读写、锁定和项目就绪回调。挂载失败和停用都会撤销订阅及登记。宿主退出时若已停止服务，项目插件负责清理登记。
- 运行环境自检和运行池选择走 Agent 环境服务。项目服务处理打开、更新、环境确认、预下载、修复和视图维护。运行服务按账号处理桌面游戏、设备配置、运行前设置与执行计划。服务实现由宿主按需解析，适配器只直接导入共用库。
- 设备与停止：L2 把托管 handle 显式交给 L3；管理器逐账号解析未选择、`@parent` 或独立绑定，等待账号完整收尾后只释放本层申请的订阅。运行后更新等可选工作放在可取消的主流程，必要停止、保存与恢复归收尾。
- 任务提示统一调用宿主任务基类的 `send_notice()`。通知任务基类和统计通知格式经 `auto_mas_core.host.core_notify_lifecycle`、`core_notify_formats_maafw` 取得。

## 开发与测试

本地联调时把本仓库以目录联接放到联调宿主的 `plugins/maafw_adapter`。准备好配套宿主、SDK 和插件依赖后，运行 `python -m pytest tests` 验证配置集合信号、整页面板和 wheel 内容。

### MaaFW 家族队列组件基准（P2-MAAFW-01）

以下 13 件组件以 MaaFW-Adapter 提交 `fd2c4bc9ebd2dd6c3b6a6d2f532cb0223cd4f060` 中的实现为准。文件都在 `frontend/src/features/queue/`。[固定版本的组件源码](https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-maafw/tree/fd2c4bc9ebd2dd6c3b6a6d2f532cb0223cd4f060/frontend/src/features/queue) · [宿主架构 §16.3](https://github.com/AUTO-MAS-Project/AUTO-MAS/blob/b4f21ec31ad08c65e2b1e240fdceb9fd5ad1cd81/docs/plugin/frontend-architecture.md#L781)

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
