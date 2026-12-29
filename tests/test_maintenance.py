import subprocess
import sys
import time
from threading import Event

from scanstar import app as api
from scanstar.cleanup import sweep
from scripts.package import members, ROOT


def test_macos_release_files():
    for full in (False, True):
        if full and not (ROOT/"fixtures/generated/manifest.json").exists():
            continue
        names=set(members(full))
        assert {"README-macOS.md","Start-ScanStar.command","Start-ScanStar-LAN.command",
                "requirements-mac.txt","requirements-paddle-mac.txt","scripts/setup-mac.sh",
                "scanstar/cleanup.py","web/dist/index.html"} <= names
        assert not any(name.startswith((".tasks/",".runtime/",".venv/")) for name in names)


def test_sweep_ignores_unrelated_files_and_links(tmp_path):
    store=tmp_path/"jobs"
    store.mkdir()
    keep=tmp_path/"keep"
    keep.mkdir()
    (store/("a"*32)).symlink_to(keep)
    (store/"other").mkdir()
    (store/("b"*32)).mkdir()
    sweep(store)
    assert keep.exists() and (store/("a"*32)).is_symlink()
    assert (store/"other").exists() and not (store/("b"*32)).exists()


def test_crash_cleanup(tmp_path):
    script="""
import asyncio, os, sys
from pathlib import Path
from scanstar import app
app.STORE=Path(sys.argv[1])
async def run():
    async with app.lifespan(app.app):
        path=app.STORE/("a"*32)
        path.mkdir()
        (path/"input.pdf").write_bytes(b"test")
        os._exit(17)
asyncio.run(run())
"""
    result=subprocess.run([sys.executable,"-c",script,str(tmp_path)],cwd=ROOT,timeout=30)
    assert result.returncode==17
    path=tmp_path/("a"*32)
    for _ in range(100):
        if not path.exists():
            return
        time.sleep(.05)
    assert not path.exists()


def test_queued_cancel_removes_files_immediately(tmp_path,monkeypatch):
    monkeypatch.setattr(api,"STORE",tmp_path)
    monkeypatch.setattr(api,"jobs",{})
    gate=Event()
    monkeypatch.setattr(api.engine,"process",lambda *args: gate.wait(10))
    tasks=[]
    try:
        for i in range(2):
            uid=f"{i:032x}"
            path=tmp_path/uid
            path.mkdir()
            src=path/"input.pdf"
            src.write_bytes(b"test")
            job=api.Job(uid,"owner","analyze",src.name,src,"balanced",False)
            api.jobs[uid]=job
            tasks.append(job)
            job.submit()
        assert "前方还有 1 个任务" in tasks[1].view()["message"]
        api.discard(tasks[1])
        assert not tasks[1].work.exists() and tasks[0].src.exists()
    finally:
        gate.set()
        for job in tasks:
            if job.future and not job.future.cancelled():
                job.future.result(timeout=10)
