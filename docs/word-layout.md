# PDF 转 Word 的复杂版面处理

## 核对下载的文档

打开 Word 的导航窗格核对标题层级。点击表格单元格检查是否可以插入行列。从“选择窗格”检查可单独移动的背景和线条。单击公式查看 Word 是否显示公式编辑工具。网页预览由 LibreOffice Writer 生成，不能据此判断对象能否在 Word 里编辑。

| 内容 | 导出行为 | 需复核的情况 |
| --- | --- | --- |
| 标题和字体 | 优先使用 PDF 字符上的 H1 至 H6 标签，结合正文字号、编号和描边识别标题。按字形片段写入字体、字号、颜色、粗斜体与基线偏移 | PDF 缺少语义标记时靠版面推断。未嵌入字体文件，缺少原字体时 Word 会替换字形 |
| 段落 | 用各行的起点、终点推断缩进和对齐，允许首行缩进和悬挂缩进。不同字体的段落分开处理 | 密集页可能采用按页定位的段落框。框内文字增长时可能超出原区域 |
| 表格 | 从表格线、窄填充条或重复对齐的列推断网格。尽量保留合并、列宽、行高、底纹、边线、混合字体和原始换行 | 复杂嵌套表格、列间无明显空隙或含不可解码符号时可能保留为文字行或局部图 |
| 数学公式 | 独立简单等式、上下标和可可靠区分分子分母的单层分式生成 Word 公式。内置预览使用兼容分支 | 复杂积分、多行公式和无法安全解析的组合优先保留局部外观。正文内的上下标通常属于普通文字。网页校对公式后按新文字输出 |
| 形状 | 用独立的 Word 图形表示矩形、线条、部分曲线路径和简单嵌套图形，保留透明度和覆盖顺序。标题色带随相应行移动 | PDF 不一定保留原始 Word 分组。复杂裁剪、渐变、大量路径或特殊字体可能转为图像，原始对象层级无法保证 |
| 扫描件 | 按现有 OCR 流程识别 | 无可靠文字层时无法从像素确定原字体或完整数学结构 |

## 复测

在项目根目录的 WSL 终端运行以下命令。测试按需生成无个人信息的样本。渲染相关测试需要安装项目自带的 Writer，合成文档评测需要先生成测试库。

```bash
.venv/bin/python -m pytest -q
.venv/bin/python scripts/eval_layout.py --split test --out .runtime/verify-layout
```

[公式用例](../tests/test_equations.py)检查 Word 公式节点、上下标和分式、局部保图及校对覆盖。[表格用例](../tests/test_native_tables.py)检查合并、颜色、换行和三线表。[形状用例](../tests/test_shapes.py)检查前后顺序、曲线、嵌套变换和表内标记。[文字用例](../tests/test_typography.py)检查多页标题、字体切换、上下标与段落缩进。

## 参考实现

- [pdf2docx 的版面解析](https://github.com/ArtifexSoftware/pdf2docx/blob/master/pdf2docx/layout/Layout.py)、[段落对齐](https://github.com/ArtifexSoftware/pdf2docx/blob/master/pdf2docx/text/TextBlock.py)和[表格结构](https://github.com/ArtifexSoftware/pdf2docx/blob/master/pdf2docx/table/TableStructure.py)提供了先处理表格和图形、再根据行边界推断段落的思路。
- [PyMuPDF4LLM 的 IdentifyHeaders](https://github.com/pymupdf/pymupdf4llm/blob/main/src/helpers/pymupdf_rag.py)按各字号涉及的字符数估计正文大小。此处按页估计，再在导出时统一跨页标题层级。
- [mathml2omml 的公式节点](https://github.com/amedama41/mathml2omml/blob/master/mathml2omml/__init__.py)用于理解 Word 公式的分式和上下标结构。

项目继续使用 pdfplumber、PDFium 和 python-docx 在本机执行转换，无需下载新模型或上传 PDF。
