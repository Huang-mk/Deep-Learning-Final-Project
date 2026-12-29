"""Regression for the ONNX recognizer shared between document tasks."""
from types import SimpleNamespace
import numpy as np

from scanstar import vision


def test_full_page_after_a_low_confidence_crop(monkeypatch):
    state={"use_det":True}
    def cached_engine(image,**settings):
        state.update(settings)
        row=SimpleNamespace(txts=["A123"],scores=[.99])
        if state["use_det"]:
            row.boxes=np.array([[[1,2],[49,2],[49,20],[1,20]]])
        return row
    monkeypatch.setattr(vision,"lite",lambda:cached_engine)
    image=np.zeros((60,160,3),np.uint8)
    line=dict(text="A128",confidence=.52,bbox=[1,2,49,20])
    vision.Reader()._second_pass(image,[line])
    assert not state["use_det"]
    assert line["text"]=="A128" and line["candidates"]==["A128","A123"]
    assert vision.recognize_lite(image)==[dict(text="A123",confidence=.99,bbox=[1,2,49,20])]
    assert state["use_det"] and state["use_rec"] and not state["use_cls"]
