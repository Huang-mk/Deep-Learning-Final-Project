# 公开实拍文档的英文 OCR 抽样

**同一批 8 张照片，22 个预先标注区域，共 964 个参考字符。** 初版产生 395 次编辑，字符准确率为 59.02%。加入按需书页展平、细字检测及坐标回映后，实际 Reader 整图复测产生 5 次编辑，字符准确率为 **99.48%**。完全正确的区域从 12 个增至 18 个，未检出任何文字行的区域从 3 个降至 0 个。

这些照片包括强阴影、折页、斜拍和弯曲书页。样本未用于训练。查看初版错误后，开发时比较了检测分辨率、展平和取样方案，因此复测属于**同集回归**。不能据此推断未见过的日常中文拍照也达到 92%。还需要独立手机拍摄的中英文整页和真实设备上传下载测试。

## 逐张对比

| 照片 | 场景 | 展平 | 参考字符 | 初版错误 | 复测错误 | 区域全对 | 复测准确率 | 复测秒数 |
|---|---|---|---:|---:|---:|---:|---:|---:|
| [63_2%20copy.png](https://raw.githubusercontent.com/fh2019ustc/DocGeoNet/main/distorted/63_2%20copy.png) | 折页乐谱 | 是 | 87 | 1 | 0 | 2/2 | 100.00% | 8.00 |
| [208_in.png](https://raw.githubusercontent.com/ZZZHANG-jx/DocRes/master/input/208_in.png) | 大面积阴影 | 是 | 150 | 11 | 0 | 2/2 | 100.00% | 8.05 |
| [for_end2end.png](https://raw.githubusercontent.com/ZZZHANG-jx/DocRes/master/input/for_end2end.png) | 弯曲图文页 | 是 | 133 | 99 | 0 | 3/3 | 100.00% | 6.93 |
| [42_2%20copy.png](https://raw.githubusercontent.com/fh2019ustc/DocScanner/main/distorted/42_2%20copy.png) | 斜拍装饰标题 | 是 | 102 | 73 | 0 | 3/3 | 100.00% | 5.59 |
| [27_2%20copy.png](https://raw.githubusercontent.com/fh2019ustc/DocScanner/main/distorted/27_2%20copy.png) | 浅色折痕 | 是 | 97 | 68 | 1 | 3/4 | 98.97% | 6.02 |
| [for_appearance.png](https://raw.githubusercontent.com/ZZZHANG-jx/DocRes/master/input/for_appearance.png) | 竖折杂志 | 否 | 115 | 1 | 1 | 2/3 | 99.13% | 32.48 |
| [189_origin.png](https://raw.githubusercontent.com/ZZZHANG-jx/DocRes/master/input/189_origin.png) | 双栏论文小字 | 是 | 152 | 139 | 0 | 2/2 | 100.00% | 10.86 |
| [151_in.png](https://raw.githubusercontent.com/ZZZHANG-jx/DocRes/master/input/151_in.png) | 户外折页报告 | 是 | 128 | 3 | 3 | 1/3 | 97.66% | 11.43 |

## 原因与改进

初版的双栏论文右栏开头、斜拍杂志第一行和浅色折页署名三处漏行，共涉及 268 个字符。仅在有框的文字里寻找低置信度候选无法找回漏行。提高平面检测分辨率后仍存在连行和漏读。

系统用 UVDoc 输出的 45 × 31 网格拟合单应变换，测量网格偏离平面透视的程度，以此区分普通斜拍和曲面。此次自动展平 7 张。展平时使用模型原生全分辨率输出，照片上采用不扩张二值检测掩膜的 PP-OCRv4，普通平面继续走 PP-OCRv5。校对时对文字框边界与网格线的交点做双线性插值，再映射到原图。低分辨率网格对应原图的位置存在近似误差，尤其是褶皱和裁切边缘。

剩余差错应逐区域复核。数字和编号保留候选，不能把系统给出的高置信度当作金额、日期或编号已经核实的依据。五张合成照片复测仍是 2245 个参考字符、2 次编辑，详见[合成回归](../ocr/photo-test-updated.json)。

## 测试口径和复现

1. 从 [10 张公开方向验证照片](../../training/holdout.json) 中选取 8 张。在查看首次 OCR 前，在原图等比缩放至宽 1350 像素的坐标系内目视转录部分标题、署名与正文，保存为[区域标注](regions.json)。文本由一次目视转写得到，未经双人校对。
2. 调用 `Reader(photo=True).read` 对整张照片进行识别。标注只用于评分。按文字框中心点归入标注区域，按识别顺序连接。字符比较前执行 NFKC 规范化并移除空白，保留标点和大小写。编辑次数为插入、删除和替换次数之和。字符准确率按 1 减总编辑次数除以总参考字符计算。定位错误和顺序错误也扣分。
3. [首轮记录](baseline.json)与[复测记录](metrics.json)使用相同照片及相同标注的 SHA-256。复测整图识别共 89.36 秒，单张中位数 8.03 秒。含首次模型加载，不包括完整布局和 DOCX 导出。运行时主机负载不同，不能直接由两次总时长推断加速比例。
4. 按[训练说明](../../training/README.md)准备公开样图。在项目根目录运行 `.venv/bin/python scripts/eval_real.py`，或者加 `--cached` 核对已有本地识别缓存。原图与全文识别输出不会写入报告。

原图权利归原权利人所有。样图来自 DocGeoNet、DocScanner、DocRes 的公开研究示例。完整图像和全文 OCR 缓存不随项目分发。

最后在[用户可校对的输出块](delivered.json)上使用同一组标注复测，亦为 5 / 964 次编辑。定位、版面分割与导出复核见[交付记录](../release.md)。
