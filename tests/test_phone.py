import pytest
from scripts import eval_phone


def test_reference_required_and_failures_score_as_deletions(tmp_path,monkeypatch):
    a=tmp_path/"a.jpg"
    b=tmp_path/"b.png"
    a.touch()
    b.touch()
    with pytest.raises(ValueError,match="缺少"):
        eval_phone.evaluate(tmp_path)
    a.with_suffix(".txt").write_text("校对 １２")
    b.with_suffix(".txt").write_text("保密")
    def read(path,*args):
        if path==b:
            raise RuntimeError("simulated")
        return {"blocks":[{"type":"text","text":"校对12"}]}
    monkeypatch.setattr(eval_phone,"parse",read)
    result=eval_phone.evaluate(tmp_path)
    assert result["reference"]==6 and result["errors"]==2
    assert result["failures"]==1 and result["worst_index"]==2
    assert "保密" not in str(result) and "校对" not in str(result)
