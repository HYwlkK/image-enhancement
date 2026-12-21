# 漫像交融 image-enhancement

将一张照片转换为暖光日漫、增强老照片细节，并把单人人像生成轻柔的动态短视频。项目由 Vue 3 + TypeScript 工作台和 FastAPI 后端组成，默认只在本机运行，照片、任务和结果保留在本机数据目录。

项目当前包含三条处理链：基础图片处理、AI 图片处理和人像动态化。基础处理可以在普通 Python 环境中运行，暖光日漫与老照片清晰化使用独立 AI 环境，视频功能使用独立视频环境。模型清单、来源和哈希记录在 `backend/models/`，运行时模型位于仓库根目录 `models/`。

## 主要功能

### 图片处理

- 上传单张 JPEG 或 PNG，自动校正 EXIF 方向、合成透明背景，并在超过限制时按比例缩放。
- 提供仅动漫化、仅增强、先增强后动漫化和老照片清晰化四种图片模式。
- 「暖光日漫」使用 DCT-Net、原图轮廓、Animagine XL 4.0 和 ControlNet 进行重绘，保留构图、人物表情和主要配饰。
- 老照片清晰化使用降噪、轻度去模糊、Real-ESRGAN x2plus 和对比度调整，输出宽高各放大 2 倍。
- 处理完成后可以并排对比、滑动对比和局部放大，结果支持 PNG 预览与下载。

### 任务和资源管理

- 图片和视频任务使用有界异步队列，页面显示真实的排队、运行、完成和失败状态。
- AI 处理使用独立子进程，支持超时终止、失败重试和服务重启后的状态恢复。
- 每个浏览器会话只能访问自己的图片、任务和结果，资源接口使用 HttpOnly、SameSite Strict 会话 Cookie。
- 当前会话显示最近 10 条任务。清除历史只隐藏已结束任务，删除任务才会删除独有的结果文件。
- 预览资源默认有效 24 小时，自动删除默认关闭，是否清理由用户在工作台确认。

### 老照片动态化

- 只需一张单人人像照片，不需要上传驱动视频。
- 连续动作包括「老照片复活」和「回眸一笑」。
- 基础动作包括「自然眨眼」「轻柔微笑」和「轻微转头」。
- 每种动作支持 3、4、5 秒，输出 25 帧/秒的无声 MP4，最长边不超过 1280 像素。
- 默认选择 5 秒「老照片复活」。连续动作适合使用 5 秒，可以看到眨眼、微笑、点头或回眸的完整过程。
- 生成后会抽帧检查眼睛开合、嘴角变化、头部位移、帧率、尺寸和视频解码状态，检查不通过时任务会返回失败原因。

上传、任务和资源接口遵循[需求基线](requirements.md)。算法、模型和限制见[高级引擎说明](docs/advanced-engines.md)，视频动作与失败处理见[视频功能说明](docs/video.md)，接口字段见[API 说明](docs/api.md)。

## Windows 快速启动

推荐使用 Python 3.12 或 3.13，并在安装时勾选加入 PATH。首次启动需要联网安装普通 Python 依赖，前端依赖会在需要时自动安装并构建。启动脚本会复用已有环境和构建结果，模型校验失败时会停止并保留现有文件。

### 1. 启动基础工作台

在仓库根目录双击 `start.cmd`，或在 PowerShell 中运行：

```powershell
./start.cmd
```

脚本会按以下顺序完成工作：

1. 创建或复用仓库内的 `.venv`。
2. 根据 `backend/requirements.txt` 的哈希安装或更新后端依赖。
3. 如果 `frontend/dist/index.html` 不存在，执行 `npm ci` 和 `npm run build`。
4. 校验 `models/` 中的模型和清单。
5. 启动 FastAPI 和图片任务队列。

浏览器打开 <http://127.0.0.1:8000>。服务窗口按 Ctrl+C 停止。

如果 8000 端口已经被本项目占用，脚本会检测同一个数据目录的实例并直接打开已有页面。端口属于其他程序时，可以使用：

```powershell
./start.cmd -Port 8001
```

强制重新安装前端并重新构建：

```powershell
./start.cmd -Rebuild
```

### 2. 准备图片 AI 引擎

基础上传、任务管理和 CPU 处理可以先直接使用。第一次使用暖光日漫或老照片清晰化时，先在服务窗口按 Ctrl+C，再执行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/setup_ai.ps1
```

只安装老照片清晰化：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/setup_ai.ps1 -Group restoration
```

只安装暖光日漫：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/setup_ai.ps1 -Group advanced
```

安装完成后重新运行 `start.cmd`。AI 依赖放在独立的 `.venv-ai`，不会替换普通运行环境。暖光日漫建议使用至少 8 GB 显存的 NVIDIA 显卡，老照片清晰化支持 CPU，但有 CUDA 时速度更快。

### 3. 准备视频环境

视频功能需要支持 CUDA 的 NVIDIA 显卡。先运行过一次 `start.cmd` 创建普通环境，再停止服务并执行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/setup_video.ps1
```

脚本会创建独立的 `.venv-video`，准备 `models/video` 资源并校验 FFmpeg、PyTorch、ONNX Runtime 和模型清单。完成后重新运行 `start.cmd`。

### 4. 在工作台中完成一次处理

1. 上传一张 JPEG 或 PNG。人物动画建议使用一张双眼清晰、无遮挡、单人正面或轻微侧脸照片。
2. 选择图片模式，或选择「老照片动态化」。
3. 图片任务点击「开始创作」，视频任务选择动作、时长和动作强度后点击「生成动态视频」。
4. 等待队列状态变为完成。页面会显示原图、结果图或视频封面。
5. 使用并排、滑动或局部放大检查细节，再下载 PNG 或 MP4。
6. 删除单条任务时，页面会清理该任务独有的结果文件。清除历史只隐藏已结束任务，进行中的任务不会被中断。

从老照片清晰化结果生成视频时，系统会创建独立的源图快照，因此删除原图片任务不会破坏已经提交的视频任务。

## Linux / macOS

仓库提供 `start.sh`。需要 Python 3.12/3.13、`venv` 和 Node.js：

```sh
sh start.sh
```

默认地址仍为 <http://127.0.0.1:8000>。Windows 已完成本机端到端验证，其他系统需要按实际 GPU、驱动和浏览器环境复核。

## 本地验证结果

以下结果来自仓库内的本机记录，涵盖代码回归、生产构建、Edge 工作台操作和少量 GPU 样片。它们用于说明当前实现状态，不能替代 20 张真实照片、Chrome、组外用户和新环境复现等正式验收。

| 验证项目 | 结果 |
| --- | --- |
| 后端回归 | 128 项通过，4 项跳过，覆盖率 69.38%，Ruff 通过 |
| 前端 | 4 项单元测试通过，TypeScript 检查通过，生产构建通过 |
| Edge 工作台 | 8 项通过，覆盖桌面 1366×900 和移动 360×800 |
| 图片 AI 实照 | 1920×1440 输入的暖光日漫成功输出同尺寸 PNG，老照片清晰化成功输出 3840×2880 PNG，源图保持不变 |
| GPU 视频样片 | 3 张人像生成 8 段 3/4/5 秒样片，覆盖两种连续动作和基础动作，均完整生成并通过动作检查，耗时约 14.37–40.52 秒 |
| 视频实机工作台 | 「老照片复活」约 32.4 秒，「回眸一笑」约 37.3 秒，下载文件哈希与生成文件一致，刷新后历史任务恢复正常 |
| 模型完整性 | 6 个 ONNX 模型和 19 个高级资产的 SHA-256 校验通过 |
| 文档校验 | `scripts/validate_project_docs.py` 通过全部项目文档、需求和链接检查 |

视频样片的动作指标只能证明视频里存在可检测的眼睛、嘴角和头部变化，不能证明每张照片都保持身份特征，也不能证明复杂姿态下的表情一定自然。当前记录没有覆盖自动重试后的视觉质量。

验证记录和复现命令见[测试记录](docs/testing.md)、[工作台验证记录](docs/verification/workbench-polish-checks.json)、[视频验证记录](docs/verification/video-checks.json)和[高级引擎验证记录](docs/verification/advanced-engine-checks.json)。

## 开发和测试

修改后端前，在项目根目录准备测试依赖：

```powershell
.venv/Scripts/python -m pip install --no-cache-dir -r backend/requirements-dev.txt
cd backend
../.venv/Scripts/python -m ruff check .
../.venv/Scripts/python -m pytest --cov=app --cov-report=term-missing --cov-fail-under=40
```

修改前端时需要 Node.js 22 LTS 或更高版本。在 `frontend` 目录运行：

```powershell
npm ci --no-audit --no-fund
npm test
npm run build
```

`npm run build` 同时执行 `vue-tsc --noEmit` 和 Vite 生产构建。浏览器端到端测试使用已经构建的前端：

```powershell
$env:MANXIANG_BROWSER_CHANNEL='msedge'
npm run test:e2e
```

没有 Edge 时，可以安装 Playwright Chromium 后清除 `MANXIANG_BROWSER_CHANNEL` 再运行。端到端测试会使用系统临时目录中的专用数据库和结果目录，不要把浏览器二进制、测试截图、测试数据库或用户照片提交到仓库。

检查需求基线、任务登记和 Markdown 链接：

```powershell
python scripts/validate_project_docs.py
```

性能脚本需要至少 20 张不同且已获授权的照片。它适合记录一次可复现的本机处理耗时，不应把合成数组的自检结果当成真实照片验收：

```powershell
.venv-ai/Scripts/python scripts/benchmark.py 'D:/授权照片目录' --output 'D:/测试结果/照片性能记录.json'
```

## API 和架构入口

默认 API 地址为 <http://127.0.0.1:8000>，交互文档为 <http://127.0.0.1:8000/docs>。常用接口包括：

| 接口 | 作用 |
| --- | --- |
| `POST /api/session` | 创建或继续浏览器会话 |
| `GET /api/health` | 查看版本、队列、模型和能力状态 |
| `GET /api/styles` | 查看暖光日漫预设和可用状态 |
| `POST /api/images` | 上传并标准化图片 |
| `POST /api/tasks` | 创建图片处理任务 |
| `GET /api/tasks/{id}` | 查询图片任务状态和结果地址 |
| `GET /api/tasks/{id}/download` | 下载 PNG |
| `GET /api/video-presets` | 查看视频动作模板 |
| `POST /api/video-tasks` | 创建视频任务 |
| `GET /api/video-tasks/{id}` | 查询视频进度和结果地址 |
| `GET /api/video-tasks/{id}/download` | 下载 MP4 |
| `DELETE /api/tasks/{id}` / `DELETE /api/video-tasks/{id}` | 删除终态任务和独有文件 |

整体架构、队列、会话隔离和资源生命周期见[架构说明](docs/architecture.md)。部署参数、数据目录和 HTTPS 反向代理见[部署说明](docs/deployment.md)。

## 仓库结构

```text
backend/
  app/                 FastAPI 接口、队列、会话、SQLite 和图像/视频处理
  models/              模型清单、哈希和许可信息
  config/styles.json   暖光日漫预设和参数版本
  tests/               后端接口、安全、生命周期和处理回归
frontend/
  src/                 Vue 3 + TypeScript 工作台
  tests/               单元测试和 Playwright 端到端测试
  dist/                可直接启动的前端构建文件
models/                基础、高清动漫、清晰化和视频模型
scripts/               启动、AI/视频安装、性能测量和文档校验脚本
docs/                  架构、API、部署、测试和验证记录
.github/               GitHub Actions 和协作模板
```

## 数据、隐私和资源保留

默认运行目录是系统临时目录下的 `manxiang-runtime`，也可以使用 `MANXIANG_DATA_DIR` 指定独占目录。图片不会上传到第三方模型网站，推理使用本地模型。服务默认只监听 `127.0.0.1`，生产部署需要配置公共 Origin、Host 白名单、HTTPS 和 Secure Cookie。

默认不会自动删除到期文件。需要自动清理时，显式设置：

```powershell
$env:MANXIANG_AUTO_CLEANUP='1'
./start.cmd
```

修改存储位置、停止服务、清理专用目录和 HTTPS 部署说明见[部署说明](docs/deployment.md)。

## 已知限制

- 暖光日漫会估计或改变局部细节，远处小脸、遮挡、严重模糊和复杂背景需要人工复核。
- 老照片清晰化不能恢复原图中已经完全缺失的内容，强力修复可能改变局部纹理。
- 视频功能面向单人正面或轻微侧脸。合照需要先裁剪为单人，小人脸、眼镜边缘、发丝和大侧脸可能产生局部变形。
- 视频动作只覆盖头部和表情，不支持全身动作、多人互动和场景动画。
- 当前本机记录还没有完成 20 张授权照片的正式验收、Chrome 复核、三名目标用户试用、独立新环境复现和非作者 Review。

遇到模型缺失、端口占用、前端空白、资源 404 或视频动作过弱时，按[部署排错说明](docs/deployment.md)和[视频功能说明](docs/video.md)处理。视频任务失败时，优先换用双眼清晰、无遮挡、单人正面照片，或改选动作幅度较小的「老照片复活」。

## 需求与协作

- [软件需求规格](requirements.md)
- [任务映射与证据](docs/planning/任务映射与证据.md)
- [贡献指南](CONTRIBUTING.md)
- [第三方组件和模型许可](docs/third-party.md)
- [变更记录](CHANGELOG.md)
