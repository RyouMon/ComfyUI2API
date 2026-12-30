# ComfyUI2API 渐进式重构与架构检查

生产入口为 `comfyui2api.main:app`，独立契约预览为 `comfyui2api.preview.main:app`。后端只有一个应用包。启动脚本和自定义容器命令需随版本一起切换，旧 Python 包名已移除。客户端继续使用原来的 HTTP 路径、请求体、MCP 工具和鉴权方式。网关仍是单进程 FastAPI 应用，沿用 SQLite 与原数据目录。

## 日常使用

从 Git 工作树根目录运行。建议使用 Python 3.12、uv 和 Node 24。完整媒体测试需要 PATH 中有 `ffmpeg`、`ffprobe`，CI 会安装两者。

```sh
uv sync --locked --python 3.12
npm ci --prefix frontend

# 快速检查，不启动应用、生成任务或网络服务
uv run --locked python scripts/verify.py --architecture-only

# 同样只检查架构，另列前后端函数数、分位数、最大值和超限数
uv run --locked python scripts/verify.py --metrics

# 如提示已有改善，收紧基线并查看差异
uv run --locked python scripts/verify.py --tighten
git diff -- .quality-baseline.json

# 完整检查，架构、Ruff、pytest、前端测试、TypeScript 和 Vite 构建依次执行
uv run --locked python scripts/verify.py
```

本地默认以 `HEAD` 保护基线。跨提交审查时可用 `--base origin/main` 或指定提交 SHA。PR 使用目标分支 SHA，推送到 main 时使用推送前 SHA。[工作流](../../.github/workflows/verify.yml) 会在任何一步失败时退出。要在托管平台强制合并前通过，需将 `architecture-and-tests` 配为必需检查。仓库内的脚本不修改远端分支保护或本机 Git hooks。

### 如何判断劣化

[扫描器](../../scripts/quality/graph.py) 读取 `src/**/*.py` 的 AST，包括函数内和条件分支里的导入。[前端扫描器](../../frontend/scripts/architecture.mjs) 通过 TypeScript 编译器和项目 tsconfig 解析 `frontend/src` 中的 JS、TS 及其 JSX、模块和声明文件。类型导入、重新导出、字面量动态导入与 require 也计入。前端本地导入路径必须可解析且落在该源码目录内。脚本、测试、CSS、JSON、外部依赖、运行时拼接路径和隐式包初始化不计入依赖图。MAGI-2 的固定上游代码仍参与导入分析，只有内容与清单匹配时才豁免函数指标。

| 已接入的规则 | 阻断条件 |
| --- | --- |
| 目录归属 | 新增未分配职责的后端平铺模块、前端平铺业务组件或未规划的源码位置 |
| 依赖方向 | 出现新的越层导入。按来源文件与目标文件逐条比较，旧模块也受检查 |
| 循环依赖 | 出现新的环内有向边。即使环的总数相同、或只在旧环里添加一条捷径也会失败 |
| 函数指标 | 按函数和指标分别检查。有效行数超过 100、认知复杂度超过 15、圈复杂度超过 15 或控制流嵌套超过 4 层。已有超限项只能持平或降低 |
| 测试结构与收集 | 被测模块、测试目录或文件不匹配，名称不合规、重复、空壳或声明的测试未被实际收集 |
| 兼容性和回归 | 生产 v1 操作集合、旧客户端行为、故障与并发场景及现有测试失败，或前端类型检查、生产构建失败 |

**文件行数仅提示审查。** 超过 500 个物理行显示 `large`，超过 1,000 行显示 `very large`，按行数降序输出一次。统计含注释和空行，LF 和 CRLF 一致。新增、增长或缩短文件都不会单独改变退出码、写入基线或触发 `--tighten`。收到提示时检查职责和变更是否集中，按职责决定是否拆分。文件内的函数和导入仍执行上表的检查。

### 函数如何计分

[Python 扫描器](../../scripts/quality/python_metrics.py) 使用 AST 和 tokenizer，[前端扫描器](../../frontend/scripts/function-metrics.mjs) 使用锁定版本的 TypeScript 语法树。下面是本仓库的计算规则，分数不能与其他工具直接换算。两端都检查有函数体的定义，包括方法、嵌套函数、lambda 和箭头回调。类型签名不单独计分。

| 指标 | 计算方式 |
| --- | --- |
| 有效行数 | 在函数定义范围内，含代码 token 的物理行每行只记一次。保留签名、结构符号、文档字符串、模板和 JSX 内容，排除空白、纯注释、纯 JSX 注释和 Python 装饰器。行尾注释不额外计数。内部函数的代码行也占外层篇幅 |
| 认知复杂度 | 从 0 开始。条件、循环、异常处理分支、条件表达式、整个 `match` 或 `switch` 各加 1 和所在的嵌套层数。`elif`、`else if`、`else` 各只加 1。连续相同的短路运算符每组加 1 |
| 圈复杂度 | 从 1 开始。每个条件判断、循环、异常处理分支、条件表达式、非默认 case 和短路运算符各加 1。普通 `else` 和默认 case 不加分 |
| 嵌套深度 | 从 0 开始，取控制结构内分支体的最大层数。条件测试本身按外层计算。连续 `else if` 或 `elif` 与原判断同层，`try`、`finally`、`with` 和普通代码块本身不加层 |

复杂度与深度按函数独立计算，内部函数从头计分。Python 内层函数的默认参数在外层定义时求值，归入外层。推导式按等价的嵌套 `for` 和 `if` 展开，短路运算包括 `and`、`or`。前端将默认参数初始化中的判断归入被调用的函数，计入 `&&`、`||`、`??` 及其赋值形式，忽略可选链。举例来说，`a && b && c` 的认知复杂度增加 1，圈复杂度增加 2。

### 阈值校准与基线

第一阶段首次接入时扫描了 48 个 Python 文件、55 个前端文件，共 1,643 个函数。以下为校准时的快照，后续以 `--metrics` 的实时输出为准。分位数取升序第 ⌈函数数 × 分位比例⌉ 项。

| 指标 | P90 | P95 | P99 | 允许上限 | Python 超限 / 545 | 前端超限 / 1,098 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 有效行数 | 26 | 45 | 157 | 100 | 15 | 13 |
| 认知复杂度 | 12 | 21 | 57 | 15 | 89 | 32 |
| 圈复杂度 | 10 | 17 | 42 | 15 | 62 | 28 |
| 嵌套深度 | 2 | 3 | 4 | 4 | 14 | 2 |

共 131 个函数至少一项超限，同一函数可以出现在多行。选取阈值时对照了候选值和具体代码。

- 有效行数上限从 100 降到 80 会多标出 13 个函数，含 `sidebar.tsx` 中两个低分支的组件。保留 100，给声明式 UI 和路由组装留出空间。
- 认知复杂度 15 位于整体 P90 与 P95 之间，能独立发现 34 个其余指标达标的函数。圈复杂度也取 15。由于短路运算按个计数，按 12 检查 `b6d6920` 会额外拦下 15 个其余指标都达标的函数，包括 `safe_path` 和 `readRoute`。
- 嵌套 4 层对应整体 P99。降到 3 层会多标出 29 个函数，其中 28 个已有其他指标超限。保留独立上限以防新代码引入过深分支。
- 旧的 350 行文件门槛会标出 20 个文件。改为软预警后共有 12 个文件超过 500 行，其中 2 个超过 1,000 行。只有这两级提示使用文件行数。

本轮收尾扫描了 858 个 Python 函数和 1,268 个前端函数。四项最大值分别为 99、15、15、4。[基线](../../.quality-baseline.json) 的函数超限、旧目录、越层导入和循环边均为空。以 `--metrics` 的当前输出为准。函数按文件路径和限定名识别，同一作用域内的重名或匿名回调按出现顺序追加序号。

检查先将工作树基线与 Git 基准比较，再与当前源码比较。首次引入基线的提交没有历史文件可对照，仍须与源码一致。后续新增例外、提高旧上限、同数替换越层依赖均会失败。函数缩短不能抵消新增分支。仅有改善时默认检查也会要求更新，`--tighten` 只接受收紧，任何退步均拒绝写入。达标或消失的项会删除。

完整检查还使用锁定版本的 Ruff 扫描 `src/`、`scripts/` 和 `tests/`，覆盖导入位置与顺序、语法、未定义名称和未使用的导入等问题。固定的第三方文件单独校验。快速查看指标时可使用 `--metrics`，不会执行 Ruff 和测试。

## 模块职责与允许的依赖

[目录检查](../../scripts/quality/layout.py) 限定 `src/` 下唯一应用包为 [comfyui2api](../../src/comfyui2api/)。允许解释器缓存和安装生成的元数据。包初始化文件只允许空内容或文档字符串，`__main__.py` 仅启动 Uvicorn。入口在 [main.py](../../src/comfyui2api/main.py) 创建服务并管理生命周期。[依赖规则](../../scripts/quality/boundaries.py) 定义各层的直接导入白名单，同层也不得产生循环。

| 目录 | 职责 |
| --- | --- |
| `api/main.py`、`api/deps.py`、`api/routes/` | 组装 HTTP 路由、依赖与认证。管理、v1 和兼容路由分开放置 |
| `schemas/`、`preview/` | 契约定义与离线预览。预览仅依赖契约和 HTTP 框架，导入时不连接数据库 |
| `mcp/`、`mcp/tools/` | 会话、协议、工具和预览。MCP 与 HTTP 路由不互引，不直接访问持久层 |
| `services/`、`integrations/` | 服务层复用受理、幂等、查询和配置逻辑。Toonflow 通过集成层导出 |
| `generation/` | 任务调度、准备、上游提交、产物、重试与取消，不依赖传输协议层 |
| `workflows/`、`core/` | 工作流仅依赖基础模块与契约。基础模块不依赖其他业务层 |
| `media/`、`prompting/`、`clients/` | 媒体处理、IR 和外部连接。HTTP 客户端仅在允许的适配层调用 |
| `persistence/` | SQLite、迁移和事务。仅依赖基础模块，可由服务层与执行层调用 |

前端由 `App.tsx`、`main.tsx` 和 `app/` 组合页面。`features/<业务>/` 之间禁止互相导入。业务可使用 `components/layout/`、`components/ui/` 与 `lib/`。布局可依赖通用控件，通用控件和业务库只能依赖共享基础工具。跨页面协作用显式回调或共用业务库。

## 测试镜像与命名

| 被测模块 | 唯一测试文件 |
| --- | --- |
| `src/comfyui2api/generation/manager.py` | `tests/generation/test_manager.py` |
| `src/comfyui2api/api/routes/v1/videos.py` | `tests/api/routes/v1/test_videos.py` |
| `scripts/quality/graph.py` | `tests/scripts/quality/test_graph.py` |
| `frontend/src/features/models/ModelForm.tsx` | `frontend/tests/features/models/test_ModelForm.ts` |
| `frontend/scripts/architecture.mjs` | `frontend/tests/scripts/test_architecture.ts` |
| `toonflow/mediaGateway.ts` | `tests/toonflow/test_media_gateway.py` |

每个业务模块都有一个测试文件，每个测试文件都有确定归属。跨模块场景按它验证的入口归档。测试名写成 `test_task_should_reuse_id_when_replayed` 或 `test_should_reuse_id_when_replayed`。主语可省略，行为和条件必须非空，使用小写字母、数字和单下划线。`should` 和 `when` 各出现一次且顺序固定。前端用顶层 `test('…', callback)`，名称必须为字面量。

- [Python 静态检查](../../scripts/quality/mirrors.py) 与 [pytest 收集核对](../../scripts/quality/pytest_rules.py) 分开运行。全量检查带 `--verify-collection`，参数化用例按定义核对。单独调试某个测试时省略该参数。
- [前端检查](../../frontend/scripts/test-rules.mjs) 同时核对 TypeScript 语法树和 Node 实际运行的文件名、用例名及结果。跳过和待办用例不能通过。React 视图测试使用 Vite 在进程中加载组件，不需要开发服务器。
- 通用夹具放在 `tests/support/`、`frontend/tests/support/` 或 pytest 的 `conftest.py`。禁止测试文件互相导入。固定 JSON 样本放在 `tests/fixtures/`。空初始化文件、受限的启动器和 [MAGI-2 固定文件](../../scripts/quality/vendor.json) 不要求配对。清单校验统一换行后计算 SHA-256，新增、移除或修改固定文件均触发检查。
- 静态检查约束路径、名称和已知空壳，不能判断断言是否充分。功能变更仍需复现业务失败，补充对应的行为断言。

## 第一阶段行为约定

1. 新任务及失败重试在 SQLite 提交后立即交给无界内存队列，再尝试更新日志。首次审计记录创建失败时不会受理任务。后续日志故障会回滚审计事务并记录标识及异常类型，任务状态继续由 TaskStore 决定。恢复后的后续更新可以补回关联。持续故障期间审计详情可能缺失，进程中断仍使用启动扫库恢复。
2. 兼容的视频查询、下载和取消接口继续隐藏在 OpenAPI 之外。仅处理可见的视频。删除后查询与下载返回 404，同一幂等键重放返回 410，不清理其他会话可能引用的文件。
3. 聊天 PATCH 在 SQLite 写事务内读取当前消息，基于现有任务 ID、版本与终态合并，过期写回返回已保存的消息。保留停止意图，允许失败任务在更高版本重试。客户端忽略已被新快照取代的读取结果。普通消息编辑仍沿用原覆盖语义。启动时为旧库的聊天消息补充 `retry_floor`，旧版本的取消意图不能覆盖已开始的重试。

## 第二阶段任务执行

[TaskManager](../../src/comfyui2api/generation/manager.py) 仍负责队列、worker、客户端选择、取消监视和任务生命周期。对外保留原有任务入口和任务表示。每次执行创建独立的 `TaskRun`，任务状态和断点仍以 SQLite 为准。下表各模块位于 [generation/](../../src/comfyui2api/generation/)。

| 模块 | 职责与需要保留的行为 |
| --- | --- |
| `run.py` | 封装单次执行的请求、目录和条件变量。用 `update_if_active` 防止覆盖终态。等待取消结论时释放任务锁 |
| `preparation.py` | 下载和准备素材，解析自动比例，执行图片或视频 IR。每个阶段成功后持久化断点，已有上游 ID 时跳过准备 |
| `workflows.py` | 按需上传素材，构造、排序并记录工作流。同一次多图执行复用上传，视频分片使用独立的上传目录 |
| `submission.py` | 核验可恢复的上游 ID，先持久化请求 ID 再提交，保存服务端实际 ID。超时或断连后先查历史与队列，禁止在同次执行中盲目重投 |
| `execution.py` | 普通任务按已有产物数续跑，分片按实际存在的文件跳过已完成部分。分片处理预留最后 5% 进度用于合并和发布 |
| `outputs.py` | 校验图片数量和尺寸，读取视频属性，原子替换产物文件。产物清单和下一次续跑位置在一次 SQLite 更新中提交 |
| `retry.py` | 根据失败类别与刷新选项决定能否复用上游 ID、原始提示词、自动比例和已有进度 |
| `cancellation.py` | 区分上游确认取消、提前完成、仍待核实和取消出错。只有确认取消或尚未提交时才写入取消终态 |

取消请求和上游提交共用每个任务的锁。若上游返回产物时取消仍待确认，原 worker 会保留结果并等待监视器的结论。确认已停止时丢弃结果，上游已完成时继续发布。等待期间会释放任务锁，仍占用一个 worker 名额。调用取消接口的协程被中断后，网关仍会核实已提交的停止请求。监视器与 worker 均由同一进程管理。

## 第二阶段工作流画布转换

调用方继续使用 [ui_workflow.py](../../src/comfyui2api/workflows/ui.py) 中的 `api_graph_to_ui_workflow(graph, object_info=None, *, workflow_id=None)`。该入口组装 LiteGraph v0.4 结果。ComfyUI 提交时仍通过 `extra_data.extra_pnginfo.workflow` 传递画布。调用方显式传入工作流字典时直接转发，包括空字典。

| [workflows/litegraph/](../../src/comfyui2api/workflows/litegraph/) 模块 | 职责 |
| --- | --- |
| `graph.py` | 筛选 API 节点，分配正整数 ID，识别真实连线和普通列表值 |
| `specs.py` | 解析 `object_info` 的输入顺序、字段类型、默认值及动态选项定义 |
| `inputs.py` | 展开动态选项，生成输入插槽、顺序控件值和具名控件值，处理缺失节点定义的离线情况 |
| `links.py` | 预分配输出槽，按目标输入顺序编号，同时写入源插槽、目标插槽和全局连线表 |
| `layout.py` | 计算节点列、顺序、尺寸与坐标。多入口环路按输入首次引用顺序遍历，避免哈希种子改变布局 |

### 固定样本与维护方式

运行 `uv run --locked python -m pytest -q tests/workflows/test_ui.py tests/workflows/litegraph`。重构前用原实现记录了[五组完整输出](../../tests/fixtures/ui_workflow/)。测试只读取样本，按 JSON 序列化顺序比较，区分 `false`、`0` 和 `0.0`。固定样本显式传入工作流 ID，另测默认 UUID 和实际提交请求体。

- `offline.json` 覆盖数字 ID 冲突、子图、无定义节点、种子控件和无效连线。
- `sockets.json` 覆盖部分节点定义、共享输出、多种插槽、上传占位和连线类型回退。
- `dynamic_combo.json` 覆盖嵌套选项、已连线的选择器、子控件默认值及未选分支的额外输入。
- `layout.json` 覆盖分支合流、环路、自引用、长文本阈值和同列排布。
- `h3.expected.json` 的输入直接取自 [H3 冻结模板](../../workflow/API模板.json)，记录 21 个节点和 27 条连线。

修改规则时先检查输入和输出差异。输入字典顺序会影响 ID 分配、插槽与控件位置，不能按键名重排。只有明确改变预期行为时才更新相应样本，并在审查中说明差异。工作流 ID 省略或为空字符串时仍生成新的 UUID。

## 第二阶段管理配置写入

[AdminStore.upsert(table, payload, item_id=None)](../../src/comfyui2api/persistence/admin.py) 保留原调用方式。入口在同一把锁下读取旧行、分派校验并写入。SQLite 连接上下文统一提交或回滚，提交后仍通过 `get` 返回脱敏结果。自动创建旧版工作流引用的实例、修改提供商 ID 和同步模型引用都随各自主记录一起提交。实体处理函数不能自行提交。

| [persistence/](../../src/comfyui2api/persistence/) 模块 | 职责 |
| --- | --- |
| `configurations.py`、`json_fields.py` | 限定六张表和可写列，处理新增、部分更新、时间戳和 JSON 列编解码。请求控制字段不进入 SQL |
| `instances.py` | 校验实例地址和认证，保留或清除令牌。将旧连接归入实例表，保存模型默认实例和工作流覆盖项，受理任务时还原连接 |
| `llm_providers.py`、`provider_references.py` | 规范化模型列表、额度和代理配置。提供商改名或删除时同步 IR 列表、首选项、视觉和语音引用 |
| `video_models.py` | 校验指南、提供商、生成配置和扩展参数，绑定实例并生成首个启用工作流的摘要 |
| `workflows.py`、`bindings.py` | 读写工作流和输入绑定，保留旧版标量 PATCH 修改第一个工作流的行为。绑定传空数组表示清空，传 `null` 恢复自动推断 |
| `content.py` | 规范化模型指南的技能包。普通提示技能和系统提示词直接按可写列保存，省略字段沿用原值或 SQLite 默认值 |

地址规范化、提供商 ID 解析和时间戳放在 [core/](../../src/comfyui2api/core/)。实例健康检查由 `services/instances.py` 提供。生成配置校验和技能包规范化由 `AdminStore` 传入，新增持久层模块不反向导入业务层或 `AdminStore`。

### SQLite 回归与兼容约定

运行 `uv run --locked python -m pytest -q tests/persistence tests/api/routes/admin`。这组[回归测试](../../tests/persistence/)使用临时 SQLite 文件和生产建表逻辑。事务测试通过触发器在实例已写入、第二个模型引用即将更新时分别中断写入，并用独立连接对比原始行，随后重试。测试同时检查公开读回、内部凭据和重新打开数据库后的状态。

- ComfyUI 实例省略令牌或传空字符串都会保留旧值，只有 `clear_token=true` 显式清除。
- LLM 提供商省略密钥会保留旧值。HTTP PATCH 传空密钥时路由回填旧值，直接调用 `upsert` 传空字符串则清除密钥。
- 公开 OpenAPI 不包含管理配置路由。检查 HTTP 兼容性时还要跑 `tests/api/routes/admin/test_providers.py` 和 `tests/api/routes/admin/test_instances.py`，完整检查已包含这些测试。

## 第二阶段配置一致性

### 配置校验与兼容

管理配置写入只接受 JSON 对象形式的请求体。以下校验失败时返回 HTTP 422，错误码位于 `detail.code`，保存接口使用 `CONFIG_INVALID`。写入失败保留原始记录、关联引用与密钥。原有实体沿用既有配置表结构，本次升级不会批量重写配置。

| 配置 | 写入和运行规则 | 回归用例 |
| --- | --- | --- |
| LLM 高级配置 | `config_json` 可传对象或编码对象的 JSON 字符串。省略时沿用原值。显式传入格式错误的 JSON、空字符串、非对象或非法模型目录时拒绝写入。连接测试在发出请求前使用同一套高级配置校验，配置错误返回 `LLM_CONFIG_INVALID` | [提供商读写与试连](../../tests/api/routes/admin/test_providers.py) |
| Context IR | 模型的 `context_ir_enabled` 决定是否允许 IR。关闭时保留供应商选择，目录不公开执行方式和供应商，新任务始终直通。启用时单次请求仍可传 `context_ir: false` 跳过。不改变已受理任务的快照或幂等重放结果 | [REST 视频、图片与 MCP](../../tests/api/routes/v1/test_videos.py) |
| ComfyUI TLS | 显式提交的 `tls_verify` 只接受 JSON 布尔值。新建默认开启，部分更新时省略该字段会保留 SQLite 里的 0 或 1 | [实例配置](../../tests/persistence/test_instances.py) |
| 扩展参数 Schema | 无扩展参数时可省略 `parameters_schema`。显式声明时必须符合 JSON Schema 2020-12，根类型为 `object` 且 `additionalProperties` 为 `false`。允许空的 `properties`。校验错误不会回显整份 Schema | [Schema 与绑定校验](../../tests/persistence/test_workflows.py) |
| 工作流输入绑定 | 声明 Schema 后，每个启用工作流都要独立覆盖全部属性。停用项可缺少绑定，重新启用时必须补齐。任何工作流都不能添加未声明的扩展参数。仅有离线路径时检查绑定结构与键唯一性，存在 API 图时还检查节点和输入字段 | [多工作流与离线文件](../../tests/persistence/test_workflows.py) |

提供商的 `config_json` 仍按整个高级配置对象替换。更新其中一个选项时，调用方应一并提交需要保留的其他高级字段。模型目录单独处理，未提交新目录且未更换主模型时保留全部模型、顺序及额度。历史损坏的 JSON 仍可读取主模型，编辑时需显式提交修复后的配置，避免在修改名称等无关字段时丢失原始内容。

管理端模型编辑器保存时沿用服务端的 IR 状态和供应商顺序，恢复本地草稿也遵循该规则。新建模型仍默认启用 IR 并使用全部供应商。对话的 `default_context_ir` 只是请求默认值。运行 `npm test --prefix frontend` 可覆盖[编辑器保存测试](../../frontend/tests/lib/test_model-editor-config.ts)，后端回归仍使用 `uv run --locked python -m pytest -q tests/persistence tests/api/routes/admin`。

## 第三阶段的运行约束

- 显式指定的最后一家 LLM 提供商仍被引用时，删除返回 HTTP 409。禁用的工作流、实例和无法解析的历史模型不能让其他有效模型从公共目录消失。REST、MCP 与 Toonflow 使用相同的模型目录。
- 已开启 IR 的模型在省略 IR 开关和供应商字段时，可保留后来停用的供应商。全部引用必须仍存在，且所选供应商至少有一家可用。运行时只使用启用项，重新启用后恢复原顺序。显式选择或重新开启 IR 仍按完整规则校验。
- 模型部分更新仅写入可修改字段。提供 `if_updated_at` 时在同一事务内检查版本，过期修改返回 HTTP 409。旧客户端仍可省略该字段。
- 任务与任务事件原子写入。写入失败按事务回滚，临时数据库故障后 worker 可继续处理任务。重试在队列和历史记录之间再次核对上游任务，避免重复提交。
- 取消状态跨重启沿用首次请求时间。上游已不可见时，等待确认窗口为 60 秒。聊天端在收到受理响应前也能记住另一客户端的停止意图。
- [独立安装测试](../../tests/scripts/test_build_assets.py) 在源码目录以外验证 wheel、模板哈希、离线预览、官方技能、Toonflow 导出、生产启动和健康探针。部署前另检查容器的启动命令、数据卷、迁移、队列状态与 API 契约。
