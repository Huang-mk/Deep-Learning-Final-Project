# ScanStar 本地接口

基础路径为 `http://127.0.0.1:8765/api/v1`。手机使用首页二维码所示的主机和端口。所有路径均相对基础路径书写。离线查看 [OpenAPI 定义](openapi.json)，运行中可在 `/docs` 查阅本地接口目录。

若导出或重识别失败且 `recoverable` 为真，界面仍可读取上次保存的校对内容。客户端可在原任务上继续校对和导出。

首次响应设置 HttpOnly 的 `scanstar` 会话 Cookie。网页使用同源请求，原生客户端应为每个用户保留独立 Cookie 容器。先完成第一次请求，再并发上传。服务对其他会话的任务统一返回 404。不要转发 Cookie 或把用户文件交给公共代理。

## 创建与轮询

上传使用 `multipart/form-data`，文件字段为 `file`。成功受理返回 202 和任务快照。一个进程按队列逐文档、逐页处理，页面资源和推理引擎由本机管理。

| 方法与路径 | 输入和行为 |
|---|---|
| POST `/analyze` | 接受 PDF、JPG、JPEG、PNG，返回结构分析，不生成下载文件 |
| POST `/pdf-to-word` | PDF，解析后自动生成可编辑 DOCX 和预览 |
| POST `/compress` | PDF，表单字段 `mode` 可选 `lossless`、`balanced`（默认）或 `strong`，可选 `target_bytes` 为 1 到 104857600 的整数字节数 |
| POST `/ocr` | PDF、JPG、JPEG、PNG。表单字段 `ocr_mode` 可选 `fast`、`smart`（默认）、`accurate`，单页重识别沿用原任务模式。可选布尔字段 `unwarp` 强制书页展平 |
| GET `/tasks/{id}` | 取得最新状态。建议间隔 0.7 至 2 秒轮询，网络中断后使用原任务 ID 续查 |
| DELETE `/tasks/{id}` | 返回 204，立即撤销访问。执行中的任务在下次进度检查时中止并清理文件 |

文件上限 100 MiB。PDF 为 1 至 150 页，独立图片最多 4000 万像素。加密、损坏及资源异常的文档会返回具体原因。提交成功只表明任务已入队，客户端须检查最终状态。

| 快照字段 | 含义 |
|---|---|
| `id / filename / kind / size` | 随机标识、原文件名、操作、原始字节数 |
| `status / progress / message` | queued、running、done 或 failed，进度 0 至 100，中文提示 |
| `elapsed / page_count` | 本次操作经过秒数（含排队）和页数 |
| `warnings / error` | 质量提示列表，失败时另有错误原因 |
| `analysis` | 图片数、编码流字节数、重复资源数、预估可节省比例及最多 150 条图片信息。`text_bytes` 估算页面内容流，包含绘图指令 |
| `pages` | 完成解析后返回可校对页。分析、压缩任务不输出文字块 |
| `result` | 有文件时给出 `format`、`size`、`preview`、`ratio`。压缩还返回实际 `mode` 和 `checks` |

设置大小上限后，`result.target_bytes` 是上限，`target_met` 表示至少一份结果达到上限要求。若有 `target_version`，其中的 `size`、`checks` 对应独立的有损目标大小版，预览和下载路径均追加 `?version=target`。没有该版本时请求返回 404。省略参数始终取默认版。界面按 1 MB = 1,024 KB = 1,048,576 字节换算。

OCR 任务快照增加 `ocr_mode`。页内 `processing` 可包含实际引擎 `engine` 与局部补回的文字行数 `recovered_lines`。原生 PDF 文本直接提取时可能没有 OCR 记录。

压缩的 `ratio` 为节省比例，0.3 表示减少 30%。若质量检查未通过可逐页保护或降低档位。`mode=original` 表示保留原件。`checks` 中的 `page` 从 1 开始。`ssim` 是同条件渲染后的图像结构相似度，`drift` 表示抽查区域的 OCR 文本变化，不能代替与人工真值计算的字符错误率。

## 校对、旋转与下载

每页返回 `width`、`height`、`warnings`、`processing` 和 `blocks`。文字块含 `id`、`type`、`text`、`bbox`、`confidence`、`candidates` 和 `edited`。左上角为原点，坐标按左、上、右、下排列。横坐标除以页宽再乘显示宽度，纵坐标同理。原生块置信度默认 1，不代表已人工核实。自动方向预测记录的是原图相对正常阅读方向的顺时针角度，processing 内的 unwarped 表示已启用 UVDoc 书页展平，文字框经变形网格反向映射至原图，边缘位置可能有误差。

| 方法与路径 | 参数或响应 |
|---|---|
| PATCH `/tasks/{id}/content` | JSON `{"edits":{"块ID":"新文字"}}`。通过完整校验后一次保存，返回 200 和快照，旧结果失效 |
| POST `/tasks/{id}/reprocess` | JSON `{"page":0,"rotation":90}`。页索引从 0 开始，指定相对上传原件顺时针转动 0、90、180、270 度后重新识别。返回 202 |
| POST `/tasks/{id}/export` | JSON `{"format":"docx"}` 或 `{"format":"txt"}`，返回 202。TXT 编码为 UTF-8 带 BOM |
| GET `/tasks/{id}/source` | 上传的原文件 |
| GET `/tasks/{id}/preview` | 压缩后的 PDF 或实际 DOCX 的 LibreOffice 渲染结果，仅在 `result.preview` 为真时调用 |
| GET `/tasks/{id}/download` | 下载最新成果，文件名由 Content-Disposition 提供 |
| GET `/health` | 返回服务状态、自训权重与 Paddle 环境是否存在，以及当前演示地址。运行状态仍需实际推理验证 |
| GET `/qr.png` | 返回当前演示地址二维码，未开启时返回 409 |
| GET `/demo.pdf` | 两页虚构的校内图书馆报告 |

图片块不可编辑。表格行以换行符分隔，列以制表符分隔，校对时保持各行列数。重识别前先保存编辑，完成后重新读取块 ID。手工修订按位置迁移，无法匹配的内容保留在页末并提示复核。编辑和重导出共用同一份任务数据。

错误详情见 `detail`。403 表示来源不符合要求，404 表示不存在、任务已清理或预览缺失，409 表示操作时机不符，413 表示超限，415 表示格式不支持，422 表示参数无效，429 表示队列已满。每会话最多 5 个排队或执行中的任务。完成或失败后约 1 小时自动清理，保存或重处理会更新计时，单纯轮询不续期。服务重启不恢复任务。

## 可运行示例

在项目根目录运行 `.venv/bin/python scripts/check_api.py`。示例使用合成的一页文件，验证上传、查询、修改、导出、重开 DOCX、跨会话拒绝和主动清理。App 可按相同顺序实现。
