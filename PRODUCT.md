# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

- 任何希望进行图片或视频生成的人。
- 需要通过统一接口调用本地 ComfyUI 生成能力的其他系统和 Agent。
- 人类用户通过管理台和生成对话界面描述生成需求。
- 系统和 Agent 在生成任务中通过 HTTP API 调用网关。

## Product Purpose

ComfyUI2API 将 ComfyUI 的工作流能力封装成面向人类和 Agent 的统一生成入口。用户可以用自然语言描述图片或视频需求，由系统接收提示词与素材、整理模型所需的结构化输入、执行已配置的 ComfyUI 工作流，并返回可追踪的生成任务与结果。

产品的成功标准是，用户能够在不理解 ComfyUI 底层画布、节点图、复杂 API 调用和提示词编写方式的情况下完成图片或视频生成，其他系统和 Agent 也能够通过稳定的 API 调用本地生成能力。

## Positioning

ComfyUI2API 是隔离 ComfyUI 复杂性的抽象层。它把底层画布、工作流 API 组装和模型提示词编写隐藏在网关与模型配置之后，对外提供自然语言生成界面和统一任务 API。

每个模型可以预置官方 Skill，将自然语言转换为对应模型所需的结构化提示词。人类可以直接使用对话界面描述需求，Agent 可以绕过原生 ComfyUI prompts 接口，通过网关调用本地 ComfyUI 生成。

## Operating Context

- 产品由管理界面和生成对话界面组成。
- 管理界面用于配置 ComfyUI 实例、生成模型、工作流、模型指南、LLM 与请求日志等运行要素。
- 生成对话界面是用户进行图片或视频生成的主要入口。
- 生成任务由网关接收、持久化、执行、追踪并回收结果。
- 服务使用 Docker Compose 部署。
- 客户端和其他系统通过统一 HTTP API 使用生成能力。

## Capabilities and Constraints

- 支持图片生成和视频生成。
- 支持通过自然语言描述生成需求，模型指南与预置官方 Skill 负责将自然语言转换为模型所需的结构化提示词。
- 支持接收图片、视频等生成参考素材，并将其整理为工作流需要的输入结构。
- 支持将 ComfyUI 导出的 API JSON 工作流注册为可配置模型能力。
- 支持本地或远程 ComfyUI 实例配置，以及工作流输入绑定、输出节点和任务结果回收。
- 对外提供统一的图片、视频和任务接口，供其他系统与 Agent 调用。
- 支持任务状态追踪、取消、结果下载、删除和请求审计。
- 支持 OpenAPI 与 Swagger 文档入口。
- 支持将适配器导出给 Toonflow 等客户端，现有 Provider ID `mediaGateway` 需要保持兼容。
- 支持可选认证。认证方式与部署环境由管理配置和部署设置决定。
- 底层 ComfyUI 画布、节点图、复杂 API 组装和模型提示词细节属于网关内部实现，使用者不应被要求理解这些细节才能完成生成。
- 当前前端使用 React 19、Vite 和 TypeScript，后端为 Python 服务。后续界面工作应保持现有技术栈与 Web 平台。
- 部署方式保持 Docker Compose。
- 当前未确认多租户、计费、公开云服务、特定无障碍标准或特定视觉品牌规范。未来工作不应自行添加这些产品承诺。

## Brand Commitments

- 产品名称为 ComfyUI2API。
- 对外需要继续使用 Toonflow 兼容的 Provider ID `mediaGateway`。
- 产品需要同时服务人类用户和 Agent，界面与 API 的设计都应围绕降低 ComfyUI 使用复杂度展开。

## Evidence on Hand

- 项目根目录 `README.md` 记录了产品定位、主要能力、模型与指南、部署方式和 API 使用信息。
- `frontend/` 包含 React 19、Vite、TypeScript 管理台与生成对话界面。
- `src/media_gateway/` 包含任务、媒体、工作流、模型、LLM、实例、认证、审计和 API 等后端模块。
- `tests/` 与 `frontend/tests/` 包含 API、任务、媒体、模型、技能包和前端交互测试。
- 仓库没有已确认的产品案例、客户证明、公开基准、定价或品牌视觉规范。未来界面工作不应虚构这些内容。

## Product Principles

1. 让使用者通过自然语言完成生成，不要求理解 ComfyUI 的底层结构。
2. 用稳定的模型配置和统一任务 API 隔离工作流差异，减少客户端与底层实现的耦合。
3. 让人类界面和 Agent API 共享同一套生成能力、任务状态和结果追踪机制。
4. 保留本地部署能力与 Docker Compose 运维方式，并支持可选认证。
5. 通过模型指南和官方 Skill 提供可复用的提示词结构化能力，避免把模型细节重复暴露给每个使用者。
