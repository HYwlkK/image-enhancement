# 部署与运行资源管理

本版本为单机本地应用，默认仅监听 127.0.0.1:8000。根目录 `start.cmd` / `start.sh` 创建仓库内 `.venv`，按 requirements 哈希检测并安装/更新锁定依赖；`.venv` 是运行环境，不应提交 Git。下载的模型文件位于仓库根目录 models，清单和许可位于 backend/models。启动时校验 SHA-256；缺失时下载，已有损坏文件报错并保留，绝不自动删除或覆盖。前端构建文件随本地交付保留，修改 Vue 源码后通过 `npm ci && npm run build` 更新。

## 配置

| 环境变量 | 默认与作用 |
| --- | --- |
| MANXIANG_AUTO_CLEANUP | 默认关闭；只有主动设置 1 才启用启动/定期到期文件自动删除 |
| MANXIANG_DATA_DIR | 系统临时目录/manxiang-runtime；必须是应用独占目录 |
| MANXIANG_PUBLIC_ORIGIN | 本地默认从请求 Host 构造同源地址；生产设完整 https origin |
| MANXIANG_ALLOWED_HOSTS | localhost,127.0.0.1,::1,testserver；生产设实际域名白名单 |
| MANXIANG_SECURE_COOKIE | 默认关闭；HTTPS 部署设置 1 |

不自动读取 `.env`，避免误将示例域名启用于本机。Windows 设置示例：

```powershell
$env:MANXIANG_DATA_DIR='D:/manxiang-runtime'
./start.cmd
```

服务用 SQLite 保存状态，在运行目录创建 images、results、metadata.sqlite3 与 service.lock。默认不启动文件自动清理，也不在重启时删除已有图片、结果或失败中间文件。预览有效期仍为 24 小时，到期文件留在磁盘。每个数据目录只允许一个实例，禁止多个服务共享该目录。

## 停止与清理

按 Ctrl+C 正常停止，工作子进程会被终止；未完成任务标记失败，已成功与失败产生的文件均保留，等待用户确认清理。清除最近记录只隐藏列表；删除任务清除结果及不再被其他任务引用的原图。

需要立即释放照片和数据库占用时，先停止服务，列出本项目专用目录的准确路径，取得用户点击同意后再删除。默认目录可以使用以下 PowerShell 命令，它只删除明确的默认目录：

```powershell
$runtimeTarget=[IO.Path]::GetFullPath((Join-Path $env:TEMP 'manxiang-runtime'))
if ([IO.Path]::GetFileName($runtimeTarget) -ne 'manxiang-runtime') { throw '运行路径检查失败' }
Remove-Item -LiteralPath $runtimeTarget -Recurse -Force
```

修改过 MANXIANG_DATA_DIR 时应确认实际专用目录后再清理。删除目录会丢失全部会话、记录和图片。

本仓库 `.venv` 和模型属于运行必需资产，默认保留。开发依赖目录只有明确列出路径并取得用户批准后才可移除；后续按 README 重新安装。本次模型升级测试使用单独临时目录；用户 2026-11-20 已授权直接清理本项目运行/测试产生的临时环境、测试数据和新增缓存。其他文件删除仍需用户明确授权。模型、源码、已有照片和运行环境不属于本次临时清理范围。

## HTTPS 单机部署

设置公共域名、Host 白名单和 Secure Cookie，通过 Caddy/Nginx 反向代理到 127.0.0.1:8000，代理限制请求体为 11 MiB 或更小，并保留原始 Host。代理信任范围应只含实际本地代理。验证浏览器 Cookie 标记 Secure/HttpOnly/SameSite=Strict。

本项目没有账号、访问配额或分布式队列；多用户运营需要另行设计鉴权、资源配额和存储。上传解码可能占用数十至数百 MiB；建议 8 GB 内存以上设备。

## 排错

- Python 不存在：安装 Python 3.12/3.13 并加入 PATH，重新打开终端。
- 首次依赖安装中断：运行 `.venv/Scripts/python -m pip install --no-cache-dir -r backend/requirements.txt`，完成后重启。
- 端口占用：Windows 启动脚本会打开同一项目和数据目录的运行实例。若端口属于其他服务，可关闭该服务，或执行 `start.cmd -Port 8001`。
- 前端空白：重新构建 frontend/dist，并确认 index.html 和 assets 同步。
- 动漫模块不可用：检查 models 目录内的模型及 SHA-256、ONNX Runtime 是否就绪，以及 styles.json 的模型白名单；仅增强仍可使用。
- 原图或下载 404：确认仍在同一个浏览器会话，资源未删除或超过 24 小时；重新上传即可恢复。
