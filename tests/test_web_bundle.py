from pathlib import Path
import re
import pytest
from scripts import prepare_web


def test_clean_install_and_repair(tmp_path, monkeypatch):
    if not prepare_web.BUNDLE.exists():
        pytest.skip("Expanded release uses web/dist directly")
    dist = tmp_path / "web" / "dist"
    monkeypatch.setattr(prepare_web, "DIST", dist)
    prepare_web.prepare()
    html = (dist / "index.html").read_text(encoding="utf-8")
    files = [dist / name for name in re.findall(r'(?:href|src)="/([^"]+)"', html)]
    assert files and all(path.stat().st_size for path in files)
    assert list((dist / "assets").glob("pdf.worker*.mjs"))
    for folder in ("cmaps", "standard_fonts", "wasm", "iccs"):
        assert any((dist / "pdfjs" / folder).iterdir())
    data = files[0].read_bytes()
    files[0].write_bytes(b"broken")
    prepare_web.prepare()
    assert files[0].read_bytes() == data
