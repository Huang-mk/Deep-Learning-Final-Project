from io import BytesIO
from pathlib import Path
import time

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.utils import ImageReader

from scanstar import app as api, vision, paragraph, word, layout


def wait(cl,task):
    assert task.status_code==202,task.text
    url='/api/v1/tasks/'+task.json()['id']
    for _ in range(1200):
        data=cl.get(url).json()
        if data['status'] in ('done','failed'):
            assert data['status']=='done',data
            return url,data
        time.sleep(.05)
    raise AssertionError("timeout")


def test_ocr_modes_and_reprocess(monkeypatch,tmp_path):
    monkeypatch.setattr(api,'STORE',tmp_path/'jobs')
    pic=BytesIO()
    Image.new('RGB',(290,90),'white').save(pic,'PNG')
    files={'file':('one.png',pic.getvalue())}
    def rows(text):
        return [dict(text=text,bbox=[10,10,221,35],confidence=.99)]
    monkeypatch.setattr(vision,'orientation',lambda x:(0,1))
    monkeypatch.setattr(vision,'recognize_lite',lambda img:rows('fast'))
    monkeypatch.setattr(vision.paddle,'call',lambda op,img:rows('main'))
    with TestClient(api.app) as cl:
        assert cl.post('/api/v1/ocr',files=files,data={'ocr_mode':'other'}).status_code==422
        for mode in ['fast','smart','accurate']:
            url,data=wait(cl,cl.post('/api/v1/ocr',files=files,data={'ocr_mode':mode}))
            assert data['ocr_mode']==mode
            _,data=wait(cl,cl.post(url+'/reprocess',json={'page':0,'rotation':0}))
            assert data['pages'][0]['blocks'][0]['text']==('fast' if mode=='fast' else 'main')
        assert 'https://' not in cl.get('/docs').text


def test_recover_without_duplicates(monkeypatch):
    img=np.zeros((600,600,3),np.uint8)
    rows=[dict(text='confirmed',bbox=[10,10,300,40],confidence=.99)]
    monkeypatch.setattr(vision,'fine_lines',lambda _: [
        dict(text='duplicate',bbox=[20,20,600,80],confidence=.99),
        dict(text='missed',bbox=[20,120,600,180],confidence=.99)])
    assert vision.recover_lines(img,rows,True)==1
    assert [r['text'] for r in rows]==['confirmed','missed']
    assert rows[-1]['bbox']==[10,60,300,90]


def test_size_variants_and_limits(monkeypatch,tmp_path):
    monkeypatch.setattr(api,'STORE',tmp_path/'jobs')
    data=BytesIO()
    pdf=Canvas(data,pagesize=(450,600))
    image=Image.fromarray(np.tile(np.arange(1100,dtype=np.uint16)%256,(1400,1)).astype('uint8'))
    pdf.drawImage(ImageReader(image),0,0,450,600)
    pdf.drawString(24,24,'Page '*30)
    pdf.save()
    files={'file':('paper.pdf',data.getvalue())}
    with TestClient(api.app) as cl:
        def submit(n):
            return cl.post('/api/v1/compress',files=files,data={'mode':'lossless','target_bytes':n})
        assert submit(0).status_code==422
        for limit in [len(data.getvalue()),1]:
            url,obj=wait(cl,submit(limit))
            result=obj['result']
            assert result['target_met']==(limit==len(data.getvalue()))
            assert result['target_bytes']==limit
            assert cl.get(url+'/preview?version=target').status_code==404
            assert cl.get(url+'/download?version=bogus').status_code==422
        # Exercise two downloadable and separately validated PDFs on the real scan.
        source=Path(__file__).resolve().parents[1]/'fixtures/demo.pdf'
        files={'file':('demo.pdf',source.read_bytes())}
        limit=int(source.stat().st_size*.54)
        url,obj=wait(cl,submit(limit))
        result=obj['result']
        assert result['target_met'] and result['target_version']['size']<=limit<result['size']
        for suffix,expected in [('',result),('?version=target',result['target_version'])]:
            actual=cl.get(url+'/download'+suffix)
            assert len(actual.content)==expected['size']
            assert actual.content==cl.get(url+'/preview'+suffix).content
            assert actual.content.startswith(b'%PDF')


def test_model_and_style_preservation():
    assert paragraph.load() is not None
    assert paragraph.probability((0,0,400,10),(0,13,390,23),'continued','line',400)>.6
    runs=[{'text':'First ','style':{'bold':True}},{'text':'body','style':{'size':12}}]
    updated=word._edited_runs(runs,'First copy',{})
    assert ''.join(r['text'] for r in updated)=='First copy'
    assert updated[0]['style']['bold'] and updated[-1]['style']['size']==12


def test_asymmetric_columns(tmp_path):
    from docx import Document
    from docx.oxml.ns import qn
    blocks=[]
    for i in range(5):
        for x,end in ((36,137),(171,556)):
            box=[x,70+i*20,end,82+i*20]
            blocks.append(dict(text='Headline test',bbox=box,layout_bbox=box,type='text'))
    ordered=layout._reading_order(blocks,595)
    assert [x['column'] for x in ordered]==[0]*5+[1]*5
    target=tmp_path/'columns.docx'
    word.write_docx([dict(width=595,height=842,blocks=ordered)],target)
    doc=Document(target)
    cols=doc._element.xpath('.//w:cols[@w:num="2"]/w:col')
    assert len(cols)==2 and int(cols[0].get(qn('w:w')))<int(cols[1].get(qn('w:w')))*.5
