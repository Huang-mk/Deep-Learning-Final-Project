"""Check the running local service using only the supplied two-page PDF."""
from io import BytesIO
import re
import argparse

import httpx
import pikepdf
from docx import Document

from check_api import wait_for


def check(base):
    with httpx.Client(base_url=base, trust_env=False, timeout=45) as client:
        page = client.get("/").raise_for_status().text
        assets = re.findall(r'(?:href|src)="(/[^"]+)"', page)
        assert "ScanStar" in page and assets
        for path in assets:
            assert client.get(path).raise_for_status().content, path
        state = client.get("/api/v1/health").raise_for_status().json()
        assert state["status"] == "ok" and state["orientation"], state
        src = client.get("/api/v1/demo.pdf").raise_for_status().content
        assert src.startswith(b"%PDF")
        print("首页、静态资源、自训方向模型和示例 PDF 可用", flush=True)
        for action in ("compress", "ocr", "pdf-to-word"):
            response = client.post("/api/v1/" + action,
                                   files={"file": ("demo.pdf", src, "application/pdf")})
            url = "/api/v1/tasks/" + response.raise_for_status().json()["id"]
            try:
                task = wait_for(client, url)
                assert task["page_count"] == 2
                if action == "ocr":
                    text = "".join(b["text"] for b in task["pages"][1]["blocks"])
                    assert len(text.strip()) > 10, "扫描页文字识别失败"
                    print("OCR 扫描页识别字符数", len(text), flush=True)
                    continue
                data = client.get(url + "/download").raise_for_status().content
                if action == "compress":
                    with pikepdf.open(BytesIO(data)) as pdf:
                        assert len(pdf.pages) == 2
                    print("PDF 压缩前后字节数", len(src), len(data), flush=True)
                else:
                    doc = Document(BytesIO(data))
                    assert doc.paragraphs or doc.tables
                    print("Word 可打开，字节数", len(data), flush=True)
                    if task["result"]["preview"]:
                        assert client.get(url + "/preview").raise_for_status().content.startswith(b"%PDF")
                        print("Word 预览可用")
                    else:
                        print("本次未生成预览，请检查 LibreOffice。", task["warnings"])
            finally:
                client.delete(url).raise_for_status()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8765")
    check(parser.parse_args().base)
