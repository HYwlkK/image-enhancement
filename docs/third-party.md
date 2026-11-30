# 参考来源与第三方许可

| 当前资产 | 来源与许可 |
| --- | --- |
| DCT-Net 场景、人脸和蒙版 | DAMO Academy / ModelScope，Apache-2.0；ONNX 转换来自 lensmith-app/lensmith-models |
| Animagine XL 4.0 opt | cagliostrolab，CreativeML Open RAIL++-M |
| SDXL Canny ControlNet small | diffusers，Apache-2.0 |
| Real-ESRGAN x2plus | xinntao，BSD-3-Clause；固定版本的 hlky safetensors 转换 |
| RRDB 网络 | 适配自 XPixelGroup/BasicSR，Apache-2.0 |

模型来源、版本、字节数与 SHA-256 见 `backend/models/manifest.json` 和 `backend/models/advanced-manifest.json`。第三方权重及所适配代码适用各自条款。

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
