# API 使用说明

默认地址 `http://127.0.0.1:8000`。浏览器同源访问；先 POST `/api/session` 获得 HttpOnly Cookie，后续请求携带 Cookie。值和资源内部路径不会出现在 JSON。交互文档在 `/docs`。

| 接口 | 行为 |
| --- | --- |
| POST /api/session | 200，创建或继续当前会话 |
| GET /api/health | status、processor_ready、version、limits、resource_policy、capabilities.restoration、capabilities.video |
| GET /api/styles | items：id、name、description、available、preset_version、engine、unavailable_reason、parameters |
| POST /api/images | multipart 单张 file；201，图片信息及 preview_url |
| GET /api/images/{id} | 会话鉴权后的标准化 PNG 原图 |
| POST /api/tasks | 202，创建新任务，初始 queued |
| GET /api/tasks/{id} | 状态、时间、模式、原图/结果 URL、错误 |
| GET /api/tasks/{id}/result | 成功结果 PNG 预览 |
| GET /api/tasks/{id}/download | PNG 下载，文件名含 task_id |
| DELETE /api/tasks/{id} | 204，按用户确认请求删除终态任务及独有文件，包含已过期记录；活动任务 409 |
| GET /api/tasks | 当前会话最近 10 条未隐藏任务 |
| DELETE /api/history | 204，仅隐藏当前会话已结束的任务，保留进行中任务和文件 |
| GET /api/video-presets | 已登记的动作模板、说明与版本 |
| POST /api/video-tasks | 202，校验源图片并创建 queued 视频任务 |
| GET /api/video-tasks/{id} | 视频状态、阶段、真实帧进度、时长及结果地址 |
| GET /api/video-tasks/{id}/result | 会话鉴权 MP4，支持 Range |
| GET /api/video-tasks/{id}/poster | 会话鉴权的 PNG 视频封面 |
| GET /api/video-tasks/{id}/download | 下载 MP4，支持 Range |
| DELETE /api/video-tasks/{id} | 删除本会话终态视频任务及独有文件 |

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

`anime_strength` 适用于 anime/combined，可选 gentle、natural（默认）或 vivid；`restoration_strength` 适用于 restore，可选 light、standard（默认）或 strong。其他模式只能保留相应默认值，否则返回 422。任务响应和历史记录会返回创建时使用的 options 及适用强度；旧任务缺失强度时按默认值读取。

`GET /api/health` 返回 `queue_ready`。处理队列停止时 status 为 degraded，创建图片或视频任务返回 503 / WORKER_UNAVAILABLE，重启服务后重试。

老照片清晰化提交示例：`{"image_id":"上传响应的 UUID","mode":"restore","style_id":null}`。成功时 width/height 仍表示标准化输入尺寸，result_width/result_height 表示 PNG 结果尺寸；restore 输出是输入的两倍。未安装该引擎时 capabilities.restoration=false，提交返回 503。快速任务运行上限 120 秒，AI 任务 300 秒，排队上限 1800 秒。

时间均为带时区 ISO 8601。图片任务在 queued/running 阶段不提供进度百分比，视频任务另有进度字段。两类任务在这两个阶段的 result_url 与 download_url 均为 null。处理失败查询仍返回 HTTP 200，status=failed，error 说明失败原因。失败重试创建新 task_id。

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

## 视频任务

向 `POST /api/video-tasks` 提交 `source_image_id` 或 `source_task_id`，两者必须且只能填写一个。后者指向本会话已成功的图片任务，服务端保存结果快照。仅提交来源时，服务端默认使用 `motion_preset="revive"`、`duration_seconds=5`。

`GET /api/video-presets` 返回 `items`、`duration_seconds`、`fps` 和 `max_edge`。五种模板当前版本均为 `2.1.0`，时长均可选整数 3、4 或 5 秒。输出固定 25 帧/秒，最长边 1280 像素。`motion_intensity` 可选 gentle、natural（默认）或 vivid；任务响应与历史保留所选值，旧任务按 natural 读取。

| `motion_preset` | 动作 |
| --- | --- |
| `revive` | 老照片复活（默认） |
| `glance` | 回眸一笑 |
| `blink` | 自然眨眼 |
| `smile` | 轻柔微笑 |
| `turn` | 轻微转头 |

生成 5 秒的「回眸一笑」时，可提交以下请求体。

```json
{"source_image_id":"已上传图片的UUID","motion_preset":"glance","duration_seconds":5,"motion_intensity":"gentle"}
```

`GET /api/tasks` 同时返回图片与视频历史。视频返回 `media_type="video"`、motion_preset、preset_version、duration_seconds、fps、poster_url、source_image_id、source_task_id、stage 和 progress。历史任务保留创建时的模板版本。progress 根据已生成帧数增加，编码及动作、播放检查通过后才返回结果地址。视频与图片共用 5 个排队位置，视频运行上限独立为 300 秒。

动作过弱或出现明显跳变时，生成器最多自动调整一次并重新检查。仍然过弱或所有解码帧完全相同会返回 `VIDEO_MOTION_WEAK`，仍有明显跳变会返回 `VIDEO_UNSTABLE`。查询仍为 HTTP 200，任务 `status="failed"`，原因见 error.code。建议换用双眼清晰、无遮挡的单人正面照片，或选择其他动作后重新提交。其他错误包括 FACE_NOT_FOUND、FACE_TOO_SMALL、MULTIPLE_FACES、VIDEO_OUT_OF_MEMORY、VIDEO_ENCODING_FAILED 和 VIDEO_INVALID_OUTPUT。未安装视频环境时 `capabilities.video=false`，提交返回 503。所有视频任务接口沿用同源检查和会话归属验证。
