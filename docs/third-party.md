# 参考来源与第三方许可

| 当前资产 | 来源与许可 |
| --- | --- |
| DCT-Net 场景、人脸和蒙版 | DAMO Academy / ModelScope，Apache-2.0；ONNX 转换来自 lensmith-app/lensmith-models |
| Animagine XL 4.0 opt | cagliostrolab，CreativeML Open RAIL++-M |
| SDXL Canny ControlNet small | diffusers，Apache-2.0 |
| Real-ESRGAN x2plus | xinntao，BSD-3-Clause；固定版本的 hlky safetensors 转换 |
| RRDB 网络 | 适配自 XPixelGroup/BasicSR，Apache-2.0 |
| LivePortrait 人像模型及核心推理源码 | Kuaishou / LivePortrait，固定版本和文件哈希见 video-manifest.json，保留上游 MIT LICENSE |
| LivePortrait 表情控制 | 参考官方 gradio_pipeline.py 的表情关键点定义，项目自行调整微笑和视线控制参数，保留上游 MIT 版权声明 |
| FFmpeg 视频编码器 | imageio-ffmpeg 发行包内的 FFmpeg，可执行文件及组件适用随附许可，编码使用 libx264 |

模型来源、版本、字节数与 SHA-256 见 `backend/models/manifest.json` 和 `backend/models/advanced-manifest.json`。第三方权重及所适配代码适用各自条款。

动态视频资产另见 `backend/models/video-manifest.json`。本项目使用 YuNet 替代 LivePortrait 上游默认的 InsightFace 检测器，没有安装 InsightFace 预训练模型。安装记录中的固定源码与权重属于运行依赖。项目自行实现 API、任务调度、动作时间曲线、眨眼校准、纹理融合和工作台交互。五种动作都使用本地参数控制，运行时无需第三方驱动视频。

YuNet 人脸检测模型来自 OpenCV Zoo，MIT 许可见 backend/models/YUNET-LICENSE.txt。模型直接用于本地推理，不会将照片发送到模型网站。

| 直接依赖 | 用途 | 许可 |
| --- | --- | --- |
| FastAPI / Starlette / Uvicorn | API 与 ASGI 服务 | MIT / BSD-3-Clause |
| Pydantic / AnyIO / python-multipart | 数据验证、异步运行与上传解析 | MIT / Apache-2.0 |
| Pillow | 图像解码、方向纠正和增强 | HPND |
| NumPy | 像素数组 | BSD-3-Clause |
| OpenCV | 图像变换、人脸定位与融合 | Apache-2.0 |
| ONNX Runtime | 本地神经网络推理 | MIT |
| Vue / Vite / TypeScript | 工作台与构建 | MIT / Apache-2.0 |
| pytest / Ruff / Vitest / Playwright | 测试、检查与浏览器回归 | MIT / Apache-2.0 |

准确许可证以发行包和上游 LICENSE 为准。Python 版本固定在 requirements 文件，前端依赖锁定在 package-lock.json。图标与风格示意使用本仓库 SVG/CSS 绘制，不包含第三方照片素材。
