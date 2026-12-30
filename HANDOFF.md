# ScanStar 接手开发

下载 GitHub 源码时请按 [README](README.md) 安装。以下说明适用于另行生成的 `ScanStar-full.zip`。包内有前后端源码、依赖清单、网页构建、模型、训练脚本、65 份合成测试文件和报告。首次安装需联网。请在新目录解压，避免覆盖现有代码或运行中的任务。

当前版本改进了 PDF 转 Word 的公式、表格、形状、标题、字体与段落缩进。请先读[复杂版面处理与复测](docs/word-layout.md)。早期[版式评测](reports/paragraph/README.md)和[可编辑性记录](reports/editable/README.md)使用各自当时的代码。

后续可优先处理两类问题。扫描表格在原稿定位模式下有时只保留图文，无法增删行列。多行公式、积分和复杂图层可能退回局部图片。建议先用脱敏样本补充回归测试，再同时检查网页预览与 Microsoft Word 中的可编辑性。

## Windows 换机

已验证环境为 Windows + WSL 2，Ubuntu 24.04 x86-64，Ubuntu 自带 Python 3.12。Windows 端一键启动器另需 Windows Python 3.12。日常运行使用 CPU，无需显卡或重新训练。初次安装需要网络，完整包已带模型，但没有打包虚拟环境及系统组件。

1. 如果没有 Ubuntu，可在管理员 PowerShell 中运行 `wsl --install -d Ubuntu-24.04`，按提示重启并初始化 Ubuntu 用户。
2. 在 Ubuntu 终端准备工具。已安装的项目可以跳过。

```bash
sudo apt update
sudo apt install -y git unzip curl xz-utils pipx libgl1 libglib2.0-0t64
pipx install uv
export PATH="$HOME/.local/bin:$PATH"
mkdir -p ~/projects
cd ~/projects
explorer.exe .
```

3. 将完整压缩包复制到刚打开的文件夹。回到 Ubuntu 终端，在没有同名 ScanStar 目录的情况下解压。

```bash
unzip ScanStar-full.zip
cd ScanStar
sha256sum --quiet -c SHA256SUMS
bash scripts/setup.sh
.venv/bin/python -m pytest -q
bash scripts/start.sh
```

校验成功时没有输出。若校验失败，先重新获取完整文件。只运行项目时，可把安装命令换成 `bash scripts/setup.sh --reuse-web`，跳过前端开发依赖。浏览器打开 http://127.0.0.1:8765/ 使用内置示例。另开 Ubuntu 终端进入同一目录，运行 `.venv/bin/python scripts/check_api.py` 验证校对和实际导出。需要手机演示时先 Ctrl+C 关闭服务，再在项目目录运行 `explorer.exe .`，双击 Start-ScanStar.cmd。仅在可信局域网使用脱敏样本。

## 继续写代码

用支持 WSL 的编辑器打开 Linux 项目目录。主解释器为 .venv/bin/python，Paddle 进程使用 .runtime/pp/bin/python。后端改动后重启服务。前端源码位于 web/src。如果之前用了 `--reuse-web`，先在根目录运行一次 `bash scripts/setup.sh` 安装 Node 和网页依赖。保持后端运行，另开终端执行以下命令。

```bash
cd ~/projects/ScanStar
export PATH="$PWD/.devnode/bin:$PATH"
cd web
npm run dev
# 开发结束后 Ctrl+C，重新构建正式网页
npm run build
```

- 服务入口与任务调度见 scanstar/app.py、engine.py。更改接口时同步 contracts.py、docs/openapi.json 和 web/src/api.ts。
- 文档结构与 Word 导出见 scanstar 下的 layout.py、word.py、fidelity.py、preview.py。公式、表格线、图形和字体分别见 equations.py、table_ink.py、shapes.py 和 typography.py。不要混用原图点选坐标和校正后的排版坐标。
- OCR 见 vision.py、paddle_worker.py、direction.py。训练与复测见 training/README.md。
- PDF 压缩与质量回退见 compress.py。修改后用 scripts/eval_compress.py --split test 复核三档。
- 优先补充未参与调参的真实中英文手机整页测试，按 README.md 使用 scripts/eval_phone.py，并按 web/QA.md 做真机操作。报告见 reports/release.md。公开照片的 99.48% 是已知样本局部回归结果。
- 改动后运行后端测试与前端构建。在项目根目录执行 `python3 scripts/package.py --full-only` 重新生成 `release/ScanStar-full.zip` 和对应校验文件。原 release 中的同名文件会更新。

## 两人共同开发

交接包提供当前源码快照，不含 Git 历史。已有协作仓库时，在单独的分支中合入需要的修改。新建项目时由一人在解压目录执行 `git init -b main`，核对 `git status --short`，提交首版后推送到双方有权访问的私有仓库。另一人从该仓库克隆。

Git 忽略了模型下载目录、合成测试库和前端构建。从仓库克隆时，可先从完整包恢复 models/paddle、fixtures/generated 和 web/dist，然后运行 `bash scripts/setup.sh`。未复制测试库时可用 `.venv/bin/python scripts/corpus.py` 重建。训练需按 [training/README.md](training/README.md) 单独准备环境。请勿上传个人样本、任务目录、密钥或虚拟环境。
