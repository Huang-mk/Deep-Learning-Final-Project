# ScanStar 智能文档处理系统

ScanStar 在本机完成 PDF 转 Word、PDF 压缩和中英文 OCR。电脑和手机浏览器共用 FastAPI 服务。项目训练了文档方向和相邻文字行分组模型，文字识别、版面检测和书页展平使用本地预训练模型。

[Word 排版和可编辑性核验](reports/editable/README.md) · [训练与导出评测](reports/paragraph/README.md) · [段落模型复现](training/README.md#word-段落模型)

PDF 转 Word 后可以选择「叠加对照」，拖动分隔线比较原稿和实际生成的 Word 预览。页面会标明可编辑字符和表格数量。原稿定位适合改字和修改数字，增删大段文字时请复核分页与重叠。公式、竖排标签及部分扫描内容可能仍为图像。

原生文字 PDF 支持按字号、编号和描边识别多级标题，保留中英文字体、段落缩进、表格底纹及独立形状。简单独立算式可在 Word 中双击编辑。内置预览用文字或局部图片兼容显示公式。在网页校对框改写公式后，按校对文字导出。详见[复杂版面处理与复测](docs/word-layout.md)。

更新后请保存现有任务，关闭旧服务，再双击 `Start-ScanStar.cmd`。首次安装可联网，已安装的运行环境直接从本机读取依赖。如需修复，请在 WSL 项目根目录执行 `bash scripts/setup.sh --reuse-web`。本次的测试范围与旧版答辩报告不同。

[六页答辩讲稿](reports/defense/ScanStar.pdf) · [实测结果和局限](reports/README.md) · [交付复核](reports/release.md) · [接口文档](docs/API.md) · [训练复现](training/README.md) · [可编辑 Word 示例](reports/blind/inventory.docx)

![桌面首页](reports/defense/home.png)

## 在这台电脑上运行

1. 在 Windows 资源管理器中打开 WSL 项目文件夹，双击 [Start-ScanStar.cmd](Start-ScanStar.cmd)。首次在新环境启动需要联网安装依赖。已有环境可直接运行，保持启动窗口打开。
2. 打开 [电脑端](http://127.0.0.1:8765/)，选取工具，拖入文件或点击上传按钮选择本地文件。
3. 需要手机演示时，将手机与电脑接入同一可信 Wi-Fi 或热点，点击右上角“手机访问”扫码。电脑端应用监听 127.0.0.1 的 8765 端口，Windows 启动器单独在选定私有 IPv4 的 8766 端口转发同子网请求。网络变更后重新启动。无可用网卡时仅提供本机访问。
4. 任务完成后下载结果。点击“清理并返回”移除任务。启动窗口按 Ctrl+C 退出，重启服务不保留旧任务。

只需电脑端时，可直接在项目根目录的 WSL 终端运行 `bash scripts/start.sh`。Windows PowerShell 也支持以下选项。

```powershell
python.exe -X utf8 scripts/launch.py --local
python.exe -X utf8 scripts/launch.py --check
```

`--local` 仅在此次启动时不创建手机入口，`--check` 只显示启动命令、可选网卡和健康状态。多网卡时可使用 `--ip` 指定本机私有 IPv4。系统不会替你改动防火墙。校园网的设备隔离、跨子网或防火墙拦截都可能让手机无法访问。

**演示边界**　同一子网中的其他设备也可能访问上传入口。当前使用 HTTP 和会话 Cookie，只使用可信网络和脱敏材料。没有账号、HTTPS 或多租户资源隔离。正式部署需要完成身份认证、传输加密和资源限制。

## 三个操作流程

| 工具 | 操作 | 如何判断处理结果 |
|---|---|---|
| PDF 转 Word | 上传 PDF，查看原稿和实际 DOCX 的 LibreOffice 渲染结果 | 复杂页会尝试按原稿坐标重新定位文字。表格可能按行导出，公式和图形可能局部保图。修改内容后请重新导出并检查分页 |
| PDF 压缩 | 选无损、均衡或强力，可填 KB 或 MB 上限。切换版本后放大核对细节 | 下载当前预览版本。目标大小版可以有损，具体以实际文件字节数为准，无法达到上限时会提示 |
| OCR 文字识别 | 上传前选择快速、智能（默认）或高精度，支持 PDF、JPG 和 PNG | 智能模式按需复核，高精度模式另外分区补识。可强制展平、校对、旋转、导出 TXT 或 Word。金额、日期及编号须核对原文 |

上传限制为单文件 100 MiB、PDF 最多 150 页、独立图片不超过 4,000 万像素。密码保护和损坏文档会提示错误。每个浏览器会话只能读取自身任务。文档、预览和中间文件保存在本项目的 `.tasks/`。任务完成或最后保存约一小时后自动清理。关闭前记得下载，未保存的浏览器输入可能丢失。

## 换一台电脑

本项目以 Windows、WSL 2 和 Ubuntu 24.04 x86-64 为验证环境。Windows 端使用 Python 3.12。将交付包解压到 Ubuntu 的 Linux 文件系统，例如 `~/projects/ScanStar`，避免直接在压缩包、Windows 系统盘或只读位置启动。WSL 侧需要 Python 3.12、uv、curl、可用的 Ubuntu 软件包索引和基础解包命令。演示和测试文档用到 Windows 的微软雅黑和宋体，默认从 `/mnt/c/Windows/Fonts` 读取。

```bash
# 项目根目录，复用压缩包中的网页构建
bash scripts/setup.sh --reuse-web
bash scripts/start.sh
```

- `ScanStar-source.zip` 包含完整源码、网页构建、自训 PT 和 ONNX、测试生成器、报告、示例及接口定义。首次准备从模型清单拉取 Paddle 模型并核对摘要。
- `ScanStar-full.zip` 另外带有六组 Paddle 权重和 65 份生成测试文件。两个包均不包含本机虚拟环境、Office 安装目录、第三方公开实拍原图或用户任务。新机器仍需为 Python 依赖及预览引擎联网安装。
- 运行 `bash scripts/setup.sh` 会安装开发工具并重新构建网页。依赖安装默认采用清华 PyPI 镜像，可用 `UV_DEFAULT_INDEX` 覆盖。LibreOffice 优先使用项目内运行时，已有 Ubuntu 系统安装时可复用。若下载软件包时报版本不存在，请在 Ubuntu 更新软件包索引后重试。
- 应用服务、Paddle 和训练使用独立环境。GPU 用于训练，日常识别按页使用 CPU。Paddle 不可用时切换到本地轻量识别，部分复杂版面能力受限。首次加载模型较慢。勿为同一项目开启多个服务进程。

## 代码与复核

| 目录 | 主要内容 |
|---|---|
| [scanstar](scanstar/) | 任务与会话、结构分析、OCR、Word 重建、实际预览、压缩与质量回退 |
| [web](web/README.md) | Vue 3、TypeScript、Vite、PDF.js，本地资源与触控布局 |
| [models](models/) 和 [training](training/README.md) | 自训方向权重、Paddle 清单、模板分组、PyTorch 微调、导出和评测 |
| [fixtures](fixtures/README.md) 和 [scripts](scripts/) | 示例、合成库、盲测、实拍抽样、评测和打包脚本 |
| [docs](docs/API.md) | REST、会话、错误恢复、可运行客户端示例及 [OpenAPI](docs/openapi.json) |
| [reports](reports/README.md) | 分类型指标、失败案例、耗时、峰值内存、对照实验及答辩素材 |

服务未启动也可运行单元测试。接口示例和浏览器回归要求先启动服务。

```bash
.venv/bin/python -m pytest -q
.venv/bin/python scripts/check_api.py
python3 scripts/report.py
```

另见 [浏览器及手机核对清单](web/QA.md)、[公开实拍评测](reports/real/README.md)、[版面与表格](reports/layout/README.md)、[已有文字层复核](reports/layout/textlayer.md)、[双栏改进](reports/layout/columns.md)、[本机 Word 兼容性](reports/layout/word-compatibility.md)、[三份首轮盲测原件与导出文件](reports/blind/README.md)、[图像处理消融](reports/ablation/README.md)。

**实拍整页验收**　准备用户有权使用、未参与模型选择的脱敏照片，配对同名 UTF-8 文本，例如 `001.jpg` 与 `001.txt`。真值按预期阅读顺序包含页眉页脚和表格。把不同拍摄条件分目录，分别运行 `.venv/bin/python scripts/eval_phone.py /path/to/folder`。工具逐页处理，统计规范化后整页编辑距离、耗时和内存，失败图片按整页漏字计入。输出只有统计值和按文件名排序的序号。公开照片少量英文区域的同集复测与手机整页验收分开报告。

交接开发时在 WSL 运行 `python3 scripts/package.py --full-only`，只生成 `release/ScanStar-full.zip` 和摘要。需要同时生成源码包时可用 `--full`。包内含逐文件 SHA256SUMS，可在解压目录运行 `sha256sum -c SHA256SUMS` 复核。换机步骤见[接手开发先读](接手开发先读.md)。演示讲稿的打印和更新方法见[答辩说明](reports/defense/README.md)。
