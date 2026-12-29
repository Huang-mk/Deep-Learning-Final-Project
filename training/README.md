# ScanStar 训练与复现

## Word 段落模型

本模型学习两行相邻文字是否属于同一个标注区域，供 `scanstar/word.py` 还原原生 PDF 段落。输入包括行间距、行高比例、缩进、行宽、右边界和标点等 15 个特征。隐藏层为 48 和 24 个单元，输出为同一块的概率。推理用 NumPy 读取 `models/paragraph.npz`，无需安装训练环境。

数据来自 IBM 团队的 [DocLayNet 1.0](https://github.com/DS4SD/DocLayNet)，使用前请阅读[数据许可 CDLA-Permissive-1.0](https://github.com/DS4SD/DocLayNet/blob/main/LICENSE)。下载器通过 HTTP Range 读取官方 ZIP 目录、COCO 标注和 PDF 文字坐标。训练不下载 28 GiB 的整套页面图片。缓存和原文位于 `training/.cache/doclaynet`，不会进入发行包。

在 WSL 项目根目录准备下文的训练环境后执行。复现前请另存已有权重和实验报告。以下最后两条命令会更新它们。

```bash
.trainenv/bin/python training/fetch_layout.py
.trainenv/bin/python training/fetch_layout.py --cells 82000
.trainenv/bin/python training/paragraph_data.py
.trainenv/bin/python training/train_paragraph.py --epochs 32 --device cuda
.venv/bin/python training/eval_paragraph.py
```

预处理使用 Linux 多进程。训练脚本也可在装有 PyTorch 和 NumPy 的 Windows 环境运行，未配置 CUDA 时可改用 `--device cpu`。32 轮训练用验证集准确率选权重，官方测试集只用于报告。重启服务后新权重才会加载。

同一个标注区域可能包含多个视觉行。预处理按文字单元中心点分配区域，合并同一基线的片段，在下方寻找水平投影重叠的候选行。标签来自区域编号是否相同。跨页段落、扫描 OCR 错字和表格结构不属于该分类任务。线上判断把强置信度结果交给模型，模糊样例仍使用排版规则。

需要检查真实导出时，可执行以下命令。前者从每类官方测试样本选择前四页，后者按文件摘要跳过首轮看过的样本，只输出匿名统计。删除 `--exclude` 及其参数可测试全部缓存 PDF。

```bash
.trainenv/bin/python training/fetch_layout.py --pairs 4
.venv/bin/python scripts/eval_fidelity.py training/.cache/doclaynet --exclude reports/paragraph/word-regression.json
```

## 文档方向分类训练与复现

服务直接读取项目的 `models/orientation.onnx`。日常运行无须安装 PyTorch 或重新训练。完整实验记录见[文档方向分类实验](../reports/orientation/README.md)。

## 训练环境

在 Ubuntu 24.04 或 WSL 项目根目录运行。训练环境使用 Python 3.12，并与 PDF 服务独立安装。默认从 `/mnt/c/Windows/Fonts` 读取系统字体，其他环境可设置 `SCANSTAR_FONTS`。所需字体文件名见 `generate.py` 的 `render` 函数。

```bash
uv venv --python /usr/bin/python3 .trainenv
uv pip install --python .trainenv/bin/python -r training/requirements.txt
.trainenv/bin/python training/generate.py --jobs 5
.trainenv/bin/python training/train.py --epochs 12 --batch 64 --device cuda
.trainenv/bin/python training/export.py
.trainenv/bin/python training/chart.py
```

若没有可用的 NVIDIA GPU，可将 `--device cuda` 改成 `--device cpu`。首次训练会下载 torchvision 的 MobileNetV3-Small ImageNet 权重。训练缓存保存在 `training/.cache/`，其中 `best.pt` 是验证集选出的模型。导出脚本会更新项目的 ONNX 文件和精度记录，实验前可复制保留已有版本。改用新权重后请重启服务，进程会缓存加载过的 ONNX 模型。

## 数据及训练

1. 用种子 20917 构造正文、双栏、表格、课程笔记和图文混排五类版式。每类 20 个模板，随机分配 16 个训练、2 个验证、2 个测试。每模板 30 张原稿。
2. 每张原稿缓存一个整页和一个局部裁剪，奇数编号页叠加透视、阴影、噪声及随机模糊。训练时每张原稿生成四个方向，每个方向有 25% 的机会以局部图替代整页，并加入小角度倾斜、位移、缩放和亮度扰动。验证和测试始终使用整页。
3. 微调 MobileNetV3-Small 全网络，将末层改为四分类。使用 AdamW、OneCycleLR、最大学习率 0.001、标签平滑 0.018 和 GPU 混合精度。检查点先比较验证集准确率，相同时选交叉熵较小者。
4. ONNX 使用 opset 17，输入 `image` 为 float32 RGB 的 `N × 3 × 224 × 224`，先除以 255，按 ImageNet 均值和标准差归一化。输出 `logits` 为 `N × 4`，对应源页面相对正常阅读方向的顺时针 0°、90°、180° 和 270°。纠正时逆时针旋回预测角度。

## 独立复测

以下脚本使用实际服务依赖。合成复测读取前述生成的模板缓存。公开样本第一次使用时会下载，各自保存于训练缓存，测试图不随代码分发。

```bash
.venv/bin/python training/eval_direction.py synthetic
.venv/bin/python training/benchmark.py
.venv/bin/python training/eval_direction.py dev
.venv/bin/python training/eval_direction.py holdout
```

公开开发集用于选择推理策略。独立集下载清单及 SHA-256 见 `holdout.json`。合成材料、开发图片和独立图片分别计分。推理脚本对原图及其三种旋转变体分别运行服务中的方向函数，并额外报告 0.65 阈值下强制保留输入方向的对照结果。

对自己拥有使用权的照片，可单独运行下列命令。目录内应只包含按 EXIF 信息自动转正后仍可正常阅读的 JPG 或 PNG 照片，脚本以此方向作为真值。结果保存在本地缓存 `training/.cache/multiview-local.json`，不会上传照片或调用第三方 OCR。

```bash
.venv/bin/python training/eval_direction.py local --upright /path/to/upright_photos
```
