# 本地验证与后续验收

2026-12-16 完成工作台与视频 2.1.0 本地回归：后端 128 项通过、4 项跳过，整体覆盖率 69.38%，Ruff 通过；前端类型检查、生产构建和 4 项单元测试通过。Edge 的桌面 1366×900 与移动 360×800 共 8 项用例通过，覆盖上传、实际增强/清晰化、局部放大同步、下载、清除和删除，以及动作强度提交、历史参数恢复和减少动态偏好。视频播放交互使用浏览器生成的受控片段，实际 GPU 生成独立验证。

3 张人像生成 8 段 3/4/5 秒 GPU 样片，覆盖老照片复活三档强度、回眸一笑两档强度和两种基础动作；均完整生成并通过动作检测。样片耗时约 14.37—40.52 秒，仅代表本机小样本。所有样片首次检查通过，因此没有证明自动重试后的视觉质量。关键帧可见点头、转向和微笑变化，人物保真、复杂姿态及自然程度仍需人工验收。原始照片和临时视频不提交 Git；指标见[工作台验证记录](verification/workbench-polish-checks.json)。

本轮提交源码、构建资源和对应说明。工作区原有的 Word、历史模型验证文件和动漫规划文档属于此前材料，保持原文件与正式副本，不混入本轮代码修改。

当前暖光日漫与老照片清晰化验证见[高级引擎说明](advanced-engines.md)。以下保留旧版验证记录。

以下首轮记录对应旧版 1.0.0 算法。早期 AnimeGANv2 升级验证见[模型升级说明](model-upgrade.md)。

2026-11-18 对本地实现进行验证。环境为 Windows 11、AMD Ryzen 9 7945HX、约 16 GB 内存、Python 3.13.13、Node.js 24.22.1、Edge 157.0.4341.60。依赖按 backend/requirements.txt 和 frontend/package-lock.json 锁定安装。

## 已执行检查

| 检查 | 结果 | 范围 |
| --- | --- | --- |
| 后端 Ruff | 通过 | app、tests 与性能测量脚本 |
| 后端 pytest | 40 通过 | 上传、参数、隔离、任务、文件、重启、清理与实际处理 |
| 后端覆盖率 | 92.03% | app 包；要求至少 40%，不包括 CLI |
| 前端类型检查与构建 | 通过 | Vue 3 + TypeScript，Vite 生产构建 |
| 前端 Vitest | 4 通过 | 上传前提示、结构化错误、网络中断和取消轮询 |
| Edge 浏览器端到端 | 4 通过 | 1366×900 与 360×800 各 2 条完整操作用例，无横向溢出 |

后端包含真实 spawn 子进程执行三种处理模式、有效 PNG 下载、故障后恢复以及超时子进程终止；使用程序生成的图片执行自动回归。两组动漫预设效果存在像素分区差异；增强默认参数保持中性，组合处理顺序与单独处理有可检测差异。错误、排队、重启与过期采用受控输入测试，不把受控失败当作图像效果证据。

浏览器验证实际上传 → 处理 → 并排/滑动对比 → PNG 下载 → 清除记录 → 删除文件，以及伪图片上传后的恢复和仅增强流程。测试使用生成的 PNG，不包含用户照片或外部下载照片。

验证摘要保存于 [local-checks.json](verification/local-checks.json)。该 JSON 的清理字段只描述旧版首轮验证，不能推断新版临时环境已清理。新版临时环境和新增缓存已按用户 2026-11-20 授权直接清理；原有 Word 文档本次保持原样。

## 性能自检的适用范围

20 张不同随机种子的 1280×720 RGB 合成输入，使用晴日手绘预设、预热后运行，处理模块输出均成功，P95 约 0.506 秒。此时间包括算法及 PNG 保存，不含子进程启动、上传解码和排队；合成数组不是照片，不能代替 AT-13 正式验收。

20 次健康接口在进程内 ASGI 测试下 P95 约 0.0013 秒，不包含浏览器/网络延迟，也不代替部署后的完整非处理 API 性能验收。

## 复现命令

项目根目录安装测试依赖：

```powershell
.venv/Scripts/python -m pip install --no-cache-dir -r backend/requirements-dev.txt
cd backend
../.venv/Scripts/python -m ruff check .
../.venv/Scripts/python -m pytest --cov=app --cov-report=term-missing --cov-fail-under=40
```

frontend 目录运行 `npm ci`、`npm test`、`npm run build`。浏览器测试使用已构建前端，在 Windows 有 Edge 时执行：

```powershell
$env:MANXIANG_BROWSER_CHANNEL='msedge'
npm run test:e2e
```

测试默认自行启动 8000 端口服务，运行前停止其他本项目服务。无 Edge 时可在 frontend 执行 `npx playwright install chromium`，清除 MANXIANG_BROWSER_CHANNEL 后测试。浏览器下载会占磁盘空间，测试完按工具文档清理；测试配置不主动下载浏览器。

端到端数据库默认在系统临时目录/manxiang-e2e-runtime，失败截图在 manxiang-e2e-results；测试结束并停止服务后可删除这两个本项目专用目录。不要把浏览器二进制、测试数据库或截图提交仓库。

## 正式验收仍需真实执行

- 至少 20 张自有或获授权照片，覆盖风景、人像、横竖图和复杂纹理；记录视觉效果与运行 P95。使用 `scripts/benchmark.py` 可记录算法耗时，完整 API 还需另外记录上传、排队、处理分段时间。
- Chrome 与 Edge 双浏览器人工操作；当前本机只有 Edge，Chrome 复核尚未执行。
- 至少 3 名目标用户试用、组外同学在新目录复现、教学设备性能复核。
- 上传后真实 GitHub CI、非作者 Review、成员各自提交和发布记录。

性能测量脚本示例：

```powershell
.venv-ai/Scripts/python scripts/benchmark.py 'D:/授权照片目录' --output 'D:/测试结果/照片性能记录.json'
```

脚本要求至少 20 张不同照片，使用配置的上传像素和边长限制，以暖光日漫预设测量推理时间与成功率。脚本将统计数据写入指定的 JSON。
