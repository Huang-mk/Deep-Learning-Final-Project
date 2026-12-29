"""Make the project-local Ubuntu build of LibreOffice relocatable."""
from pathlib import Path
import os

root = Path(__file__).resolve().parents[1] / ".runtime" / "office"
root.mkdir(parents=True,exist_ok=True)
program = root/"usr/lib/libreoffice/program"
for entry in (program.parent/"share/.registry").rglob("*.xcd"):
    dest = root/"etc/libreoffice/registry"/entry.relative_to(program.parent/"share/.registry")
    if not dest.exists() and not dest.is_symlink():
        dest.symlink_to(os.path.relpath(entry,dest.parent))
for cfg in (["fundamentalrc","sofficerc"] if program.exists() else []):
    path=program/cfg
    path.write_text(path.read_text().replace("file:///usr/lib/libreoffice","${ORIGIN}/..").replace("file:///etc/libreoffice","${ORIGIN}/../../../../etc/libreoffice"))
for item in program.parent.rglob("*"):
    if item.is_symlink() and item.readlink().is_absolute():
        dest = root / str(item.readlink()).lstrip("/")
        item.unlink()
        item.symlink_to(os.path.relpath(dest,item.parent))
fonts = root/"fonts.conf"
from xml.sax.saxutils import escape
root=escape(str(root))
fonts.write_text(f"""<?xml version="1.0"?><!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">
<fontconfig><include>/etc/fonts/fonts.conf</include><dir>/mnt/c/Windows/Fonts</dir>
<dir>{root}/usr/share/fonts</dir><cachedir>{root}/fontcache</cachedir>
<alias><family>宋体</family><prefer><family>SimSun</family></prefer></alias>
<alias><family>微软雅黑</family><prefer><family>Microsoft YaHei</family></prefer></alias></fontconfig>""")
