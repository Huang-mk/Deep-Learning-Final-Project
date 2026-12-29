from io import BytesIO
from pathlib import Path
import time
import pytest
from fastapi.testclient import TestClient
from reportlab.pdfgen.canvas import Canvas
import pikepdf as pk
from docx import Document

from scanstar import app as api


@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setattr(api,"STORE",tmp_path/"jobs")
    with TestClient(api.app) as cl:
        yield cl


def sample():
    f=BytesIO()
    c=Canvas(f)
    c.drawString(45,740,"First paragraph of a test document.")
    c.drawString(45,700,"Second paragraph for editing.")
    c.showPage()
    c.drawString(45,740,"Something on the second page.")
    c.save()
    return f.getvalue()


def put(cl,kind,data=None,name="foo.pdf",mode="balanced"):
    r=cl.post("/api/v1/"+kind,files={"file":(name,data or sample())},data={"mode":mode})
    assert r.status_code==202,r.text
    return "/api/v1/tasks/"+r.json()["id"]


def poll(cl,path):
    for _ in range(1500):
        r=cl.get(path)
        assert r.status_code==200,r.text
        item=r.json()
        if item["status"] in ("failed","done"):
            return item
        time.sleep(.05)
    pytest.fail("No result")


def test_edit_reexport_and_isolation(client):
    u=put(client,"pdf-to-word")
    data=poll(client,u)
    assert data["status"]=="done",data
    assert data["page_count"]==2 and len(data["pages"])==2
    assert client.get(u+"/download").content.startswith(b"PK")
    if (api.ROOT/".runtime/office/usr/lib/libreoffice/program/soffice").exists():
        assert client.get(u+"/preview").content.startswith(b"%PDF"),data["warnings"]
        checks=data["result"]["layout_checks"]
        assert [c["page"] for c in checks]==[1,2]
        assert all(c["editable_chars"] and not c["raster_text"] for c in checks)
    assert not any("image_path" in str(p) for p in data["pages"])
    key=data["pages"][0]["blocks"][0]["id"]
    stranger=TestClient(api.app)
    for action in ["","/source","/preview","/download"]:
        assert stranger.get(u+action).status_code==404
    assert stranger.delete(u).status_code==404
    assert client.patch(u+"/content",json={"edits":{"missing":"x"}}).status_code==422
    edited="用户已校对内容 123"
    r=client.patch(u+"/content",json={"edits":{key:edited}})
    assert r.status_code==200
    assert not r.json().get("result") and "source_text" not in r.text
    assert client.get(u+"/download").status_code==409
    for fmt in ("txt","docx"):
        assert client.post(u+"/export",json={"format":fmt}).status_code==202
        assert poll(client,u)["status"]=="done"
        raw=client.get(u+"/download").content
        if fmt=="txt":
            assert edited in raw.decode("utf-8-sig")
        else:
            assert edited in "\n".join(p.text for p in Document(BytesIO(raw)).paragraphs)
    assert client.delete(u).status_code==204
    assert client.get(u).status_code==404
    assert not any(p for p in api.STORE.iterdir() if p.is_dir())


@pytest.mark.parametrize("mode",["lossless","balanced","strong"])
def test_compress(client,mode):
    raw=sample()
    u=put(client,"compress",raw,mode=mode)
    result=poll(client,u)
    assert result["status"]=="done",result
    out=client.get(u+"/download").content
    assert len(out)<=len(raw)
    with pk.open(BytesIO(out)) as p:
        assert len(p.pages)==2


def test_invalid(client):
    assert client.post("/api/v1/ocr",files={"file":("foo.exe",b"abc")}).status_code==415
    assert client.post("/api/v1/ocr",files={"file":("foo.png",b"")}).status_code==422
    for name in ["broken.pdf","broken.png"]:
        assert poll(client,put(client,"ocr",b"not a document",name))["status"]=="failed"
    with pk.open(BytesIO(sample())) as p:
        out=BytesIO()
        p.save(out,encryption=pk.Encryption(owner="test",user="secret"))
    assert "加密" in poll(client,put(client,"analyze",out.getvalue()))["error"]
    assert client.post("/api/v1/ocr",headers={"Origin":"http://other.invalid"}).status_code==403


def test_cancel(client):
    path=put(client,"analyze")
    assert client.delete(path).status_code==204
    assert client.get(path).status_code==404


def test_analysis(client):
    u=put(client,"analyze")
    report=poll(client,u)
    assert report["page_count"]==2 and report["analysis"]["image_count"]==0
    assert report["analysis"]["text_bytes"]>0
    assert client.post(u+"/export",json={"format":"txt"}).status_code==409


def test_reprocess_keeps_edits_and_invalidates_old_file(client,monkeypatch):
    import copy
    u=put(client,"ocr")
    original=poll(client,u)
    key=original["pages"][0]["blocks"][0]["id"]
    corrected="审核后文本 1029"
    assert client.patch(u+"/content",json={"edits":{key:corrected}}).status_code==200
    assert client.post(u+"/export",json={"format":"txt"}).status_code==202
    assert poll(client,u)["status"]=="done"
    assert client.get(u+"/download").status_code==200
    assert client.post(u+"/reprocess",json={"page":2,"rotation":90}).status_code==422
    assert client.post(u+"/reprocess",json={"page":0,"rotation":45}).status_code==422
    def repeat(src,index,work,rotation,unwarp):
        assert (index,rotation,unwarp)==(0,90,False)
        page=copy.deepcopy(original["pages"][index])
        page["blocks"][0].update(id="fresh",text="OCR mistake")
        return page
    monkeypatch.setattr(api.engine,"parse",repeat)
    assert client.post(u+"/reprocess",json={"page":0,"rotation":90}).status_code==202
    result=poll(client,u)
    changed=result["pages"][0]["blocks"][0]
    assert changed["id"]==key and changed["edited"] and changed["text"]==corrected
    assert result["pages"][1]==original["pages"][1]
    assert client.get(u+"/download").status_code==409
    assert client.get(u+"/preview").status_code==404


def test_qr_only_for_live_bridge(client,monkeypatch,tmp_path):
    import json
    monkeypatch.setattr(api,"ROOT",tmp_path)
    monkeypatch.delenv("SCANSTAR_LAN_URL",raising=False)
    state=tmp_path/".runtime"/"lan.json"
    state.parent.mkdir()
    url="http://192.168.1.17:8766/"
    for target,age in ((url,60),("http://127.0.0.1:8766/",0),("http://8.8.8.8:8766/",0)):
        state.write_text(json.dumps({"url":target,"at":time.time()-age}))
        assert client.get("/api/v1/qr.png").status_code==409
    state.write_text(json.dumps({"url":url,"at":time.time()}))
    assert client.get("/api/v1/health").json()["lan"]==url
    assert client.get("/api/v1/qr.png").content.startswith(b"\x89PNG")
