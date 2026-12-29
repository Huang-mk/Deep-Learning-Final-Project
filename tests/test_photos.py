"""UVDoc geometry and routing regression tests, without downloaded model assets."""
import base64
import numpy as np
from PIL import Image

from scanstar import vision


def identity():
    y,x=np.mgrid[-1:1:45j,-1:1:31j]
    return np.stack([x,y],axis=-1).astype("float32")


def test_projective_shift_uses_normal_reader():
    grid=identity()
    grid=grid*[.72,.8]+[.05,-.04]
    assert not vision.curved_document(grid)
    rows=[dict(bbox=[100,200,250,400])]
    vision.remap_grid(rows,grid,1001,1001)
    np.testing.assert_allclose(rows[0]["bbox"],[237,240,345,400],atol=.01)


def test_unwarp_remaps_curved_edges(monkeypatch):
    grid=identity()
    grid[:,:,1]+=.09*(1-grid[:,:,0]**2)
    assert vision.curved_document(grid)
    lines=[dict(text="Text",confidence=.95,bbox=[0,30,100,40])]
    def worker(op,img):
        if op=="grid":
            return grid.tolist()
        assert op=="unwarp"
        return base64.b64encode(vision.cv.imencode(".png",img)[1])
    monkeypatch.setattr(vision.paddle,"call",worker)
    monkeypatch.setattr(vision,"fine_lines",lambda img:lines)
    doc=vision.Reader(0,photo=True,unwarp=True)
    result=doc.read(Image.new("RGB",(101,101),"white"))
    np.testing.assert_allclose(result[0]["bbox"],[0,30,100,44.5],atol=.01)
    assert doc.stats[0]["unwarped"]
