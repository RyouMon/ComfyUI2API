# 火山方舟图片、视频与任务接口参考

核对日期：2026-11-11。此目录用于 ComfyUI2API 的 API 设计讨论，不改变正在运行的网关。

`openapi.json` 是依据火山方舟官方文档整理的 OpenAPI 3.0.3 **参考版**，不是官方提供的 OpenAPI 导出。覆盖图片生成、视频任务创建、查询、列表、取消或删除，以及创建接口的可选 webhook。具体模型能力和条件限制仍以官方文档为准。

## 查看

```powershell
python D:\Projects\ComfyUI2API\docs\api-reference\volcengine-ark\serve.py --port 19141
```

浏览 `http://127.0.0.1:19141/`。服务器只监听本机、仅提供列入白名单的静态文档，不代理任何模型请求。Swagger UI 为浏览模式；页面资源已保存在本地，不依赖 CDN。页面上可下载 OpenAPI JSON、查看 Toonflow 适配说明及跳转官方来源。

`python build_reference.py` 可重建 OpenAPI 文件。Swagger UI 固定为 5.34.1，npm tarball 的 SHA-512 已与注册表 integrity 核对；Apache-2.0 许可证和 NOTICE 位于 vendor/。

## 依据

- https://docs.volcengine.com/docs/ark/image-generation-api?lang=zh
- https://docs.volcengine.com/docs/ark/create-video-generation-task-api?lang=zh
- https://docs.volcengine.com/docs/ark/get-video-generation-task-api?lang=zh
- https://docs.volcengine.com/docs/ark/list-video-generation-tasks-api?lang=zh
- https://docs.volcengine.com/docs/ark/cancel-or-delete-video-generation-tasks-api?lang=zh
- 官方 SDK：volcengine/ark-runtime-python，提交 `8dc029e4a15db3f60a5b5edc28433430751c839e`。
- Toonflow：HBAI-Ltd/Toonflow-app，提交 `6086cdffceb704a632eca143dd16cd461a78cdac`。

文档与 SDK 存在版本差异时，以当前公开 API 文档为主要依据，并在描述中标明条件限制。没有把 SDK 中的 3D 或未在对应模型文档公开的预留字段推断为 Seedance / Seedream 支持。

官方原文和源码快照留在项目忽略目录 `artifacts/ark-api-reference/sources/`；不提交凭据或运行数据。

## Toonflow

可通过自定义 `.ts` 供应商适配图片与视频接口。Swagger 本身不能导入为供应商。详见 `toonflow-compatibility.html`。本轮核验为官方协议与源码核验，不包含实际导入、付费出图或生成成功的声明。
