import numpy as np
import pytest
from PIL import Image

from scanstar import engine, vision


def lines():
    return [dict(text="清晰的中文测试文字", confidence=.98, bbox=[10,y,240,y+22])
            for y in (40,80,120,160)]


def noisy():
    return [dict(text=t, confidence=.77, bbox=[10,y,36,y+22])
            for y,t in enumerate(("）","T","中","）））","亚","）"),30)]


@pytest.mark.parametrize("turn", [0,1,2,3])
def test_orientation_uses_horizontal_text(monkeypatch,turn):
    raw=np.zeros((420,350,3),dtype=np.uint8)
    raw[0,0]=255
    def read(view):
        if view[0,0,0]:
            return lines()
        if view.shape[0]<view.shape[1]:
            return [dict(row,bbox=[10,10,35,280]) for row in lines()]
        return noisy()
    monkeypatch.setattr(vision,"recognize_lite",read)
    sample=np.rot90(raw,turn)
    assert vision.photo_probe(sample,180)[1]==(-turn*90)%360


def test_inconclusive_evidence_keeps_manual_rotation(monkeypatch):
    monkeypatch.setattr(vision,"recognize_lite",lambda _:noisy())
    assert vision.photo_probe(np.zeros((360,440,3),dtype=np.uint8),90) is None
    monkeypatch.setattr(vision,"photo_probe",lambda *_:pytest.fail("manual override"))
    reader=vision.Reader(90,photo=True,enhance=False,ocr_mode="fast")
    reader.read(Image.new("RGB",(450,360)))
    assert reader.stats[0]["rotation"]==270
    assert any("符号" in msg for msg in reader.warnings)


@pytest.mark.parametrize("prob",[.54,.99])
def test_wrong_orientation_is_recovered_before_layout(monkeypatch,tmp_path,prob):
    path=tmp_path/"photo.png"
    Image.new("RGB",(400,500),"white").save(path)
    monkeypatch.setattr(vision,"orientation",lambda _:(90 if prob<.8 else 0,prob))
    target=0 if prob<.8 else 90
    def read(view):
        return lines() if (view.shape[0]==500)==(target==0) else noisy()
    monkeypatch.setattr(vision,"recognize_lite",read)
    page=engine.parse(path,0,tmp_path,enhance=False,ocr_mode="fast")
    assert page["rotation"]==target==page["processing"][0]["rotation"]
    assert page["layout_width"]==(400 if not target else 500)
    assert page["blocks"][0]["text"]==lines()[0]["text"]
    assert page["blocks"][0]["bbox"]==([10,40,240,62] if not target else [338,10,360,240])


def test_perspective_preserves_form_boundary():
    photo=np.full((880,660,3),235,dtype=np.uint8)
    for x in (52,240,430,608):
        vision.cv.line(photo,(x,60),(x,820),(0,0,0),3)
    for y in (60,300,600,820):
        vision.cv.line(photo,(52,y),(608,y),(0,0,0),3)
    flat,transform=vision.perspective(photo)
    corners=np.float32([[[52,60],[608,820]]])
    left,right=vision.cv.perspectiveTransform(corners,transform)[0]
    assert flat.shape[1]<660
    assert min(*left,*(flat.shape[1::-1]-right))>8


def test_faint_noise_needs_both_low_confidence_and_low_contrast():
    img=np.full((400,400,3),220,np.uint8)
    img[:200,::2]=80
    img[200:,::2]=195
    reference=[dict(text="正常正文",confidence=.98,bbox=[0,y,200,y+20]) for y in range(0,180,30)]
    faint=dict(text="字",confidence=.16,bbox=[20,220,60,260])
    keep=[dict(faint,text="3"),dict(faint,confidence=.97),dict(faint,bbox=[210,20,250,60])]
    assert vision.suppress_bleed(img,[faint])==[faint]
    assert vision.suppress_bleed(img,reference+[faint]+keep)==reference+keep
