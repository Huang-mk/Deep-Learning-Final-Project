"""Evaluate the final editable blocks after segmentation, in source coordinates."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scanstar import engine
from scripts.eval_real import LABELS, OUT, PHOTO, LIST, totals, digest, grade, paddle


def main():
    expected=json.loads(LABELS.read_text())
    files={row["url"].rsplit("/",1)[1]:row for row in json.loads(LIST.read_text())}
    records=[]
    for sample in expected:
        name=sample["name"]
        src=PHOTO/name
        assert digest(src)==files[name]["sha256"]
        with TemporaryDirectory() as tmp:
            start=time.monotonic()
            page=engine.visible(engine.parse(src,0,Path(tmp)))
            seconds=time.monotonic()-start
        rows=[r for r in page["blocks"] if r["type"]!="image"]
        assert all(0<=x<=r<=page["width"]+.01 and 0<=y<=b<=page["height"]+.01
                    for x,y,r,b in (v["bbox"] for v in rows))
        details=grade(sample["regions"],dict(width=page["width"],rows=rows))
        stats=totals(details)
        print(name,stats,"editable blocks",len(rows),round(seconds,1),flush=True)
        records.append(dict(name=name,**stats,seconds=round(seconds,3),blocks=len(rows),
                            processing=page["processing"],warnings=page["warnings"],details=details))
    total=totals([d for row in records for d in row["details"]])
    print(total)
    result=dict(totals=total,labels_sha256=digest(LABELS),
        versions={file.name:digest(file) for file in (ROOT/"scanstar").glob("*.py")},results=records)
    (OUT/"delivered.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")


if __name__=="__main__":
    try:
        main()
    finally:
        paddle.stop()
