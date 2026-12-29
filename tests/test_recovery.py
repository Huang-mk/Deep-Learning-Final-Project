"""A transient converter failure must not erase a corrected document."""
from io import BytesIO
import time

import pytest
from fastapi.testclient import TestClient
from reportlab.pdfgen.canvas import Canvas

from scanstar import app as api


def wait(client, url):
    for _ in range(500):
        job=client.get(url).raise_for_status().json()
        if job["status"] in {"failed","done"}:
            return job
        time.sleep(.02)
    pytest.fail("Task did not finish")


@pytest.mark.parametrize("action",["export","reprocess"])
def test_recover_corrected_text(tmp_path,monkeypatch,action):
    monkeypatch.setattr(api,"STORE",tmp_path/"jobs")
    data=BytesIO()
    doc=Canvas(data)
    doc.drawString(48,732,"Editable text")
    doc.save()
    with TestClient(api.app) as client:
        uid=client.post("/api/v1/ocr",files={"file":("test.pdf",data.getvalue())}).json()["id"]
        url="/api/v1/tasks/"+uid
        key=wait(client,url)["pages"][0]["blocks"][0]["id"]
        corrected="保存后的修改 1368"
        client.patch(url+"/content",json={"edits":{key:corrected}}).raise_for_status()
        def fail(*args,**kwargs):
            raise api.engine.InputError("转换中断")
        with monkeypatch.context() as context:
            context.setattr(api.engine,"parse" if action=="reprocess" else "export",fail)
            args={"page":0,"rotation":180} if action=="reprocess" else {"format":"docx"}
            assert client.post(url+"/"+action,json=args).status_code==202
            info=wait(client,url)
            assert info["status"]=="failed" and info["recoverable"]
            assert info["pages"][0]["blocks"][0]["text"]==corrected
            assert client.get(url+"/download").status_code==409
        assert client.post(url+"/export",json={"format":"txt"}).status_code==202
        updated=wait(client,url)
        assert updated["status"]=="done" and not updated["recoverable"]
        assert corrected in client.get(url+"/download").content.decode("utf-8-sig")


def test_openapi_matches_delivery():
    import json
    assert api.app.openapi()==json.loads((api.ROOT/"docs/openapi.json").read_text())
