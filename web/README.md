# ScanStar 网页与浏览器验收

生产页面由 FastAPI 在根路径提供。页面与 API 始终同源，浏览器自动带上会话 Cookie。字体、PDF.js 渲染线程、CMap 和 WASM 文件均由项目本地提供。上传文档与识别内容不写入浏览器持久存储，刷新恢复只使用会话内的任务标识、工具名和压缩档位。尚未保存的编辑在离开页面前会触发浏览器提醒。

## 构建

在 WSL 项目根目录运行以下命令。已有依赖时可以跳过 `npm ci`。

```bash
export PATH="$PWD/.devnode/bin:$PATH"
cd web
npm ci
npm run build
```

运行 `npm run dev` 可单独启动开发界面。Vite 将 `/api` 请求转到同一台机器的 8765 端口。

## 浏览器回归测试

需要项目已有示例和验收数据、已启动的 ScanStar 以及本机安装的 Chrome。见 `scripts/demo.py` 和 `scripts/corpus.py`。从项目根目录的 Windows PowerShell 运行。

```powershell
$env:CHROME_PATH = 'C:\Program Files\Google\Chrome\Application\chrome.exe'
$env:SCANSTAR_URL = 'http://127.0.0.1:8765'
node.exe .\web\tests\smoke.mjs
node.exe .\web\tests\smoke.mjs --edge-only
```

常规回归会启动隔离的无界面 Chrome 会话，并检查以下路径。

- 1440 × 900 桌面与 390 × 844 触控视口下的首页、无效格式拦截、书页展平开关、真实 PDF 和 JPEG 上传。
- 示例文件转 Word、实际 Word 预览、下载格式检查。
- 压缩前分析、均衡压缩、翻页、放大、调整对比分隔线、下载 PDF。
- 原图和文字互相定位、手工修改、保存、刷新后恢复任务，以及导出 TXT 并读取校对后的内容。
- 清理任务、脚本错误和页面横向溢出检查。

`--edge-only` 在 320 × 660 触控视口中覆盖加密 PDF、跨页保留表格修改、连续生成 Word 和 TXT、取消任务。`--home-only` 仅加载本地构建产物，适合开发时快速检查首页，不测试后端。

截图位于 `.runtime/ui/`。手机视口验证只覆盖布局与浏览器交互。真机验收时还须在同一可信网络内从手机扫码，检查系统相册选取、浏览器下载、Word 打开及电脑与手机会话隔离。
