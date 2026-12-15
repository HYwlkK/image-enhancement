# 漫像交融 image-enhancement

将照片转换为暖光日漫，提供老照片降噪与两倍清晰化，并将单人人像生成轻柔动态短视频。Vue 3 + TypeScript 工作台与 FastAPI 后端在本机运行，照片留在本机。模型位于仓库根目录 `models/`。

## 已实现功能

- 单张 JPEG/PNG 上传、方向纠正、透明背景合成和处理尺寸提示。
- 仅动漫化、仅增强、先增强后动漫化，以及独立的老照片清晰化模式。
- 「暖光日漫」结合 DCT-Net 底稿、原图轮廓和 Animagine XL，使用暖光、细线和分层阴影重绘。
- 老照片轻度降噪、纹理恢复与 2 倍尺寸输出，支持并排/滑动对比和 PNG 下载。
- 有界异步队列、真实任务状态、失败重试、独立子进程处理与超时终止。
- 原图/结果并排或滑动对比、PNG 下载、终态任务删除。
- HttpOnly 会话 Cookie、同源写入校验、资源隔离、24 小时预览有效期与确认后文件删除。
- 当前会话最近 10 条任务；清除记录与删除文件分别操作。
- 老照片动态化支持「老照片复活」「回眸一笑」两种连续动作，以及自然眨眼、轻柔微笑和轻微转头三种基础动作。可用原图或图片处理结果生成无声 MP4。

上传、任务和资源接口沿用[需求基线 V1.1](requirements.md)。暖光日漫、照片清晰化与实测结果见[高级引擎说明](docs/advanced-engines.md)。多样本和跨设备验证流程见[验收说明](docs/testing.md)。

## 快速启动 Windows

准备 Python 3.12 或 3.13，安装时勾选加入 PATH。仓库附带前端构建文件和约 12 MB 的 DCT-Net 与人脸检测资产，首次运行需要联网安装普通 Python 依赖。暖光日漫需要至少 8 GB 显存的 NVIDIA 显卡，高级模型约 7.3 GB。老照片清晰化支持 CPU，权重约 67 MB。两种功能的 AI 依赖与模型均由下文的安装脚本单独准备。

1. 双击仓库根目录的 `start.cmd`，等待依赖安装和服务启动。
   如果同一个项目和数据目录的工作台已在运行，双击会直接打开已有页面。
2. 首次使用暖光日漫或老照片清晰化时，可先在服务窗口按 Ctrl+C，再在仓库根目录运行 `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/setup_ai.ps1`。只安装清晰化时加 `-Group restoration`，只安装暖光日漫时加 `-Group advanced`。安装完成后重新双击 `start.cmd`。
3. 浏览器打开 <http://127.0.0.1:8000>。上传照片，选择处理模式，点击「开始创作」。完成后可对比和下载 PNG。
4. 服务窗口中按 Ctrl+C 停止。

也可以在项目根目录执行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/start.ps1
```

8000 端口被占用时：`powershell -NoProfile -ExecutionPolicy Bypass -File scripts/start.ps1 -Port 8001`，随后访问 <http://127.0.0.1:8001>。

默认仅本机可访问。运行图片和数据库位于系统临时目录下的 `manxiang-runtime`，不进入 Git 仓库。默认关闭自动文件删除；到期文件仍留在磁盘，删除前需用户确认。修改存储位置、部署 HTTPS 和手动清理见[部署说明](docs/deployment.md)。

## 老照片动态化

首次使用时，在仓库根目录运行 `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/setup_video.ps1`。脚本准备独立的 `.venv-video` 和 `models/video`，完成后重新启动工作台。人物动画需要可用的 NVIDIA 显卡，当前支持单人正面或轻微侧脸照片。

上传照片后选择「老照片动态化」，也可以从清晰化等图片结果点击「生成动态视频」。默认的「老照片复活」用 5 秒完成眨眼、微笑和轻点头。想看人物先看向一侧、再转头回望并微笑，可选「回眸一笑」。五种动作都可选 3、4 或 5 秒。

工作台使用本地动作模板，无需上传驱动视频。生成时根据照片校准眨眼幅度，让皮肤、发丝等细节随脸部移动，编码后检查动作是否明显。预览区并排显示原图和视频，支持暂停、拖动进度和下载。输出为 25 帧/秒、最长边不超过 1280 像素的无声 MP4。选图建议、效果局限和失败处理见[视频功能说明](docs/video.md)。

## Linux / macOS

```sh
sh start.sh
```

需要 Python 3.12/3.13 和 venv。默认同样访问 <http://127.0.0.1:8000>。Windows 已完成本地验证；其他系统由 CI 配置及后续实际部署核对。

## 开发与测试

修改前端时需要 Node.js 22 LTS 和 npm，依赖版本由 `frontend/package-lock.json` 固定。

```powershell
python -m venv .venv
.venv/Scripts/python -m pip install --no-cache-dir -r backend/requirements-dev.txt
cd backend
../.venv/Scripts/python -m app.cli
```

另开终端，在 `frontend` 目录运行：

```sh
npm ci --no-audit --no-fund
npm run dev
```

开发工作台访问 <http://127.0.0.1:5173>；Vite 将 `/api` 转发到后端，保持同源会话。正式构建执行 `npm run build`。前端源码变化后，应同时更新 `frontend/dist`。

后端在 `backend` 目录运行 `../.venv/Scripts/python -m pytest --cov=app --cov-fail-under=40`，前端运行 `npm test`。端到端测试、性能测量和本地结果见[测试记录](docs/testing.md)。GitHub Actions 检查后端测试、前端测试和构建。

API 交互文档：<http://127.0.0.1:8000/docs>；接口与错误约定见[API 说明](docs/api.md)。

## 仓库结构

```text
backend/
  app/                 API、会话资源服务、SQLite 元数据、CPU/AI 工作进程、图像算法
  models/              模型清单、哈希与许可证
  config/styles.json   风格预设与参数版本
  tests/               接口、安全、生命周期和真实处理回归
models/                下载的 ONNX、高级动漫、清晰化与视频模型
frontend/
  src/                 Vue 3 + TypeScript 中文工作台
  tests/               浏览器端到端测试
  dist/                可直接启动的前端构建文件
scripts/               启动、性能测量和文档校验
docs/                  架构、API、部署、测试及原有任务规划
第一阶段/              正式报告、需求规格说明书、分工计划
.github/               CI 和原有协作模板
```

## 算法与参考

暖光日漫用 DCT-Net 创建底稿，以原照和底稿的边缘约束 Animagine XL 重绘，再调整暖光与暗色瞳孔。老照片清晰化独立使用 Real-ESRGAN x2plus。来源、许可和模型清单见[第三方说明](docs/third-party.md)。

模型会估计或改变细节，背景小脸、遮挡和严重模糊仍需人工检查。当前结果不能保证完全不失真，也不能视为所有开源方案中的最优结果。实测与限制见[高级引擎说明](docs/advanced-engines.md)。

## 项目材料与协作

- [第一次项目进展报告](第一阶段/《软件工程与项目管理》第3组第1次项目进展报告.docx)
- [软件需求规格说明书](第一阶段/附件1_漫像交融软件需求规格说明书.docx)
- [分工与 GitHub 协作计划](第一阶段/附件2_第3组分工与GitHub协作计划.docx)
- [任务映射与已有证据](docs/planning/任务映射与证据.md)
- [贡献指南](CONTRIBUTING.md)
