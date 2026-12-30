# ScanStar · Apple Silicon

双击 Start-ScanStar.command 在本机启动，浏览器会打开 http://127.0.0.1:8765/ 。保持终端开启，下载结果后按 Control+C 停止。重新启动会清理旧任务。若系统询问是否允许终端访问桌面，请允许访问项目所在的目录。

需要手机扫码时，在可信 Wi-Fi 下双击 Start-ScanStar-LAN.command，允许局域网连接。手机入口使用 8766 端口，未加密，仅适合脱敏材料。多网卡时可在终端为此启动器传入 --ip 和指定的本机私有 IPv4 地址。

本机使用原生 Python 3.11。主程序在 .venv，PaddleOCR 在 .runtime/pp。GitHub 下载包在首次安装时从 web/frontend.zip 自动恢复 web/dist。换机请重新创建两套环境，勿直接复制虚拟环境。在项目目录运行 bash scripts/setup-mac.sh 可联网重装依赖。命令行启动服务可运行 bash scripts/start.sh 。

Word 预览优先使用应用程序中的 LibreOffice，也可使用 PATH 中的 soffice。缺少组件时仍可下载 Word。若预览不可用，可安装 LibreOffice 到应用程序目录再重启。不同字体可能影响分页。

## 安装与交付

使用 Apple Silicon 版 Python 3.11.4 或更高的 3.11 补丁版本。运行 `bash scripts/setup-mac.sh` 会检查两套 Python 环境并补齐缺失的 Paddle 模型。完整包自带模型，源码包首次安装需额外联网下载模型并校验。安装依赖需要网络或本地缓存。

安装后执行 `.venv/bin/python scripts/package.py` 可生成源码 ZIP。另行准备好 fixtures/generated 测试库后才可加 --full 打包完整开发版。解压后进入 ScanStar 目录，执行 `shasum -a 256 -c SHA256SUMS` 可核对包内文件。请勿直接打包整个工作目录，以免带入本机环境和上传文件。

## 排队与文件保留

文档依次处理。排队时会显示前方任务数，取消排队会立即移除临时文件。已在处理的任务要等当前处理步骤退出才能清理。完成或最后保存约一小时后，服务会清理任务，长时间校对请及时保存。

退出时服务会清理任务，独立清理进程也会在服务意外退出后尝试清理。断电或两个进程同时被强制终止可能留下文件，下次启动时会清理旧任务。需要保留的结果请在退出前下载。
