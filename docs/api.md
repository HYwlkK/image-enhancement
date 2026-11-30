# API 使用说明

默认地址 `http://127.0.0.1:8000`。浏览器同源访问；先 POST `/api/session` 获得 HttpOnly Cookie，后续请求携带 Cookie。值和资源内部路径不会出现在 JSON。交互文档在 `/docs`。

| 接口 | 行为 |
| --- | --- |
| POST /api/session | 200，创建或继续当前会话 |
| GET /api/health | status、processor_ready、version、limits、resource_policy、capabilities.restoration |
| GET /api/styles | items：id、name、description、available、preset_version、engine、unavailable_reason、parameters |
| POST /api/images | multipart 单张 file；201，图片信息及 preview_url |
| GET /api/images/{id} | 会话鉴权后的标准化 PNG 原图 |
| POST /api/tasks | 202，创建新任务，初始 queued |
| GET /api/tasks/{id} | 状态、时间、模式、原图/结果 URL、错误 |
| GET /api/tasks/{id}/result | 成功结果 PNG 预览 |
| GET /api/tasks/{id}/download | PNG 下载，文件名含 task_id |
| DELETE /api/tasks/{id} | 204，按用户确认请求删除终态任务及独有文件，包含已过期记录；活动任务 409 |
| GET /api/tasks | 当前会话最近 10 条未隐藏任务 |
| DELETE /api/history | 204，仅清除当前会话的最近列表记录 |

使用 `mode="anime"` 开始动漫化，默认风格为「暖光日漫」 (`style_id="anime_hd"`)。

增强后动漫化的请求示例

```json
{
  "image_id": "上传响应的 UUID",
  "mode": "combined",
  "style_id": "anime_hd",
  "options": {"brightness": 1.1, "contrast": 1.05, "sharpness": 0.4}
}
```

mode 允许 anime、enhance、combined、restore。enhance 和 restore 的 style_id 必须为 null；anime 和 restore 的增强参数必须为默认 1、1、0。工作台提供「暖光日漫」一个预设。具体版本和可用状态以 GET /api/styles 为准；历史任务的参数保持原样。风格使用服务端返回的 id，不允许上传权重路径或自由算法字段。

老照片清晰化提交示例：`{"image_id":"上传响应的 UUID","mode":"restore","style_id":null}`。成功时 width/height 仍表示标准化输入尺寸，result_width/result_height 表示 PNG 结果尺寸；restore 输出是输入的两倍。未安装该引擎时 capabilities.restoration=false，提交返回 503。快速任务运行上限 120 秒，AI 任务 300 秒，排队上限 1800 秒。

时间均为带时区 ISO 8601。queued/running 不提供进度百分比，result_url 与 download_url 均为 null。处理失败查询仍返回 HTTP 200，status=failed，error 说明失败原因。失败重试创建新 task_id。

API 错误格式：

```json
{"error": {"code": "INVALID_OPTIONS", "message": "可恢复的中文说明", "request_id": "请求追踪 UUID"}}
```

| HTTP | code | 含义 |
| --- | --- | --- |
| 400 | INVALID_IMAGE / INVALID_REQUEST | 空或损坏图片、不正确请求 |
| 413 | IMAGE_TOO_LARGE | 字节、请求体或像素超限 |
| 415 | UNSUPPORTED_MEDIA | 不支持的实际格式或动画 PNG |
| 422 | INVALID_OPTIONS | 模式、风格、参数越界或未知字段 |
| 403 | ORIGIN_REJECTED | 非同源写请求 |
| 404 | RESOURCE_NOT_FOUND | 不存在、无权访问或已过期 |
| 409 | TASK_BUSY | 未完成时下载/删除 |
| 429 | QUEUE_FULL | 5 个排队位置已满 |
| 503 | PROCESSOR_UNAVAILABLE | 风格模块或预设暂不可用 |
| 500 | INTERNAL_ERROR | 内部错误；响应不含堆栈或路径 |

终态 error code 还包括 PROCESSING_FAILED、PROCESSING_TIMEOUT、QUEUE_TIMEOUT、SERVICE_RESTARTED。
