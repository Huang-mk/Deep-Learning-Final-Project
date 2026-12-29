"""Small live end-to-end test for a ScanStar client. Uses synthetic input only."""
from io import BytesIO
import argparse
import time

from docx import Document
from reportlab.pdfgen.canvas import Canvas
import httpx


def wait_for(client, url, timeout=300):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = client.get(url).raise_for_status().json()
        if job["status"] == "failed":
            raise RuntimeError(job["error"])
        if job["status"] == "done":
            return job
        time.sleep(.75)
    raise TimeoutError("Task has not completed")


def sample():
    buf = BytesIO()
    doc = Canvas(buf)
    doc.drawString(55, 760, "March lending report")
    doc.drawString(55, 690, "Draft reading room statistics.")
    doc.showPage()
    doc.save()
    return buf.getvalue()


def check(base):
    options = dict(base_url=base.rstrip("/")+"/api/v1/", timeout=30, trust_env=False)
    with httpx.Client(**options) as client, httpx.Client(**options) as other:
        content = sample()
        job = client.post("ocr",files={"file":("reading.pdf",content,"application/pdf")}).raise_for_status().json()
        url = "tasks/"+job["id"]
        try:
            task = wait_for(client,url)
            assert client.get(url+"/source").content == content
            assert other.get(url).status_code == other.delete(url).status_code == 404
            blocks = task["pages"][0]["blocks"]
            key = next(b["id"] for b in blocks if "Draft" in b["text"])
            edited = "三月份阅读统计已核对 320"
            client.patch(url+"/content",json={"edits":{key:edited}}).raise_for_status()
            for fmt in ("docx","txt"):
                client.post(url+"/export",json={"format":fmt}).raise_for_status()
                task = wait_for(client,url)
                assert task["result"]["format"] == fmt
                data = client.get(url+"/download").raise_for_status().content
                assert len(data)==task["result"]["size"]
                if fmt=="docx":
                    assert edited in "".join(p.text for p in Document(BytesIO(data)).paragraphs)
                    assert task["result"]["preview"], task["warnings"]
                    assert client.get(url+"/preview").content.startswith(b"%PDF")
                else:
                    assert edited in data.decode("utf-8-sig")
                assert other.get(url+"/download").status_code == 404
            print("Passed: isolated sessions, edit, DOCX, rendered preview and TXT")
        finally:
            client.delete(url).raise_for_status()
        assert client.get(url).status_code == 404
        print("Passed: removal")


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--base",default="http://127.0.0.1:8765")
    check(parser.parse_args().base)
