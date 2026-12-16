# 实现架构与算法

单机 Web 应用，Vue 3/TypeScript 提供中文工作台，FastAPI 提供同源 API 与前端静态资源，SQLite 保存会话、图片和任务元数据。快速动漫和基础增强使用 CPU；高清动漫与老照片清晰化使用独立 AI 环境。照片只在本地处理。当前引擎、限制和验证见[高级引擎说明](advanced-engines.md)。

```mermaid
flowchart LR
  UI[Vue 工作台] --> API[FastAPI 上传与任务接口]
  API --> Guard[请求大小和同源检查]
  Guard --> Store[会话隔离与 SQLite]
  Store --> Queue[至多 5 个排队任务]
  Queue --> Worker[单个处理工作进程]
  Worker --> CPU[可终止子进程]
  Worker --> AI[独立 AI 子进程]
  AI --> HD[动漫化后进行结构约束扩散细化]
  AI --> Restore[Real-ESRGAN 降噪与 2 倍清晰化]
  HD --> PNG
  Restore --> PNG
  CPU --> Enhance[可选基础增强]
  Enhance --> Anime[可选动漫化]
  Anime --> PNG[PNG 结果]
  PNG --> Resource[鉴权预览和下载]
  Resource --> UI
  Store --> Cleanup[用户确认文件删除]
```

```mermaid
classDiagram
  Session "1" --> "0..*" Image : owns
  Session "1" --> "0..*" Task : owns
  Image "1" --> "0..*" Task : input
  Task "0..*" --> "0..1" Style : snapshot
  class Session {
    string hashed_token
    datetime touched_at
  }
  class Image {
    UUID image_id
    int width
    int height
    datetime expires_at
  }
  class Task {
    UUID task_id
    string mode
    string status
    datetime started_at
    datetime finished_at
    string error_code
  }
  class Style {
    string id
    string preset_version
    dict parameters
  }
```

## 模块职责

`main.py` 定义接口、边界检查、错误处理和静态工作台；`store.py` 管理 SQLite 与资源生命周期；`worker.py` 调度任务并执行超时；`processing.py` 负责图片解码和增强，`diffusion.py` 负责暖光日漫；`schemas.py` 约束模式和参数。处理模块接收输入路径、输出路径和经过白名单验证的参数，不依赖 HTTP。

初始部署只允许一个 API 实例、一个处理工作进程，最多 5 个 queued 任务；磁盘实例锁阻止多个 worker 共用同一目录。CPU 任务在 spawn 子进程内运行，AI 任务在独立环境子进程内运行；运行上限分别为 120 与 300 秒，默认保留失败输出待确认清理。Windows AI 超时会终止该任务的进程树；排队超过 1800 秒标记失败。SQLite 保存状态，启动时将遗留 queued/running 标记 SERVICE_RESTARTED。参数在提交时存为快照，服务端配置变化不会改写已接受任务的算法参数。

## 上传与动漫化

Pillow 验证 JPEG 或 PNG，完成 EXIF 方向纠正、透明区域白底合成。最长边超过 1920 时等比缩放。标准化文件为不带原始元数据的 RGB PNG。

暖光日漫使用 YuNet 获取面部关键点，DCT-Net 生成场景和清晰人脸底稿。原照和底稿的混合边缘交给 Canny ControlNet，约束 Animagine XL 全图重绘。生成后调整暖光并对远处人脸柔化补回有限的细节。权重哈希见 `backend/models/manifest.json` 和 `backend/models/advanced-manifest.json`。

增强顺序为亮度、对比度、锐化。锐化系数 `1 + sharpness`，因此参数 0 为中性，2 为较强锐化；亮度/对比度范围 0.5—1.5，锐化 0—2。组合模式先增强再动漫化；仅增强完全绕过动漫模块。

## 生命周期与安全

会话 Cookie 为随机 256 位 token，数据库只保存其 SHA-256 摘要。UUID 仅作资源标识，每次资源请求仍验证所属会话。写请求校验 Origin 与 Sec-Fetch-Site；生产部署必须配置公共 Origin、Host 白名单与 Secure Cookie，并由反向代理提供 HTTPS。

单张上传上限 10 MiB、2000 万像素，请求体额外允许最多 64 KiB multipart 开销；边接收边计数，带/不带 Content-Length 均有限制。文件使用服务端 UUID 保存，用户不能提供路径或自由算法参数。

上传资源初始保留 24 小时；运行任务会保护原图，任务完成时延长输入图片的保留期限以保证对比可用。终态资源预览按完成时间有效 24 小时；默认关闭自动文件删除，到期文件留在磁盘。用户确认删除任务后清除独有输出；主动设置 MANXIANG_AUTO_CLEANUP=1 时才启用到期清理。删除任务同时删除输出，原图只有在没有其他任务引用时才删除，以保证重试及同图多风格的任务不相互破坏。资源字节读取与删除在同一锁内处理，避免删除和下载竞态暴露内部错误。

最近记录清除仅将已结束任务的 metadata 标为 hidden，不删除文件，不改变任务状态；排队和运行中任务继续显示。最多返回当前会话最近 10 条；到期但尚未清理的记录标为 expired；已清理的记录从列表移除。

文件到期清理和输出清理遇到文件占用时记录失败类型并保留待重试记录，避免中断后续队列。上传解码、标准化图片保存、资源字节读取及模型完整性校验通过线程执行，避免长时间阻塞 API。健康接口报告队列是否仍在运行，队列停止后拒绝新建任务。

## 原有决策落实

ADR-001 为初始规划，已根据用户效果反馈由模型推理方案替代；变化见模型升级说明。ADR-002：单机有界队列、随机会话隔离；按用户最新文件保护要求将默认到期删除改为确认后删除。ADR-003：异常状态控制测试与真实图片处理测试分别记录，不把模拟返回当作算法效果证据。
