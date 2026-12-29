"""Windows launcher for the WSL service. Only relay the selected local subnet."""
import argparse
import asyncio
import contextlib
import ipaddress
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.request
import webbrowser

ROOT=Path(__file__).resolve().parents[1]
LOCAL="http://127.0.0.1:8765/"
STATE=ROOT/".runtime"/"lan.json"
HTTP=urllib.request.build_opener(urllib.request.ProxyHandler({}))


def health(base=LOCAL):
    try:
        with HTTP.open(base+"api/v1/health",timeout=2) as res:
            payload=json.load(res)
        return payload if payload.get("status")=="ok" and "orientation" in payload else None
    except (OSError,ValueError):
        return None


def wsl_command():
    # pathlib handles both \\wsl$\Ubuntu-24.04 and \\wsl.localhost\Ubuntu-24.04
    if os.name!="nt":
        return ["bash","scripts/start.sh"]
    if not ROOT.drive.lower().startswith((r"\\wsl.localhost",r"\\wsl$")):
        raise RuntimeError("请从 WSL 项目文件夹双击启动器。")
    distro=ROOT.drive.split("\\")[-1]
    folder="/"+"/".join(ROOT.parts[1:])
    return ["wsl.exe","-d",distro,"--cd",folder,"--exec","bash","scripts/start.sh"]


def addresses():
    if sys.platform == "darwin":
        import re
        out = subprocess.check_output(["/sbin/ifconfig", "-a"], text=True)
        found = []
        for block in re.split(r"(?m)^(?=\w+:)", out):
            if not re.match(r"en\d+:",block) or "status: active" not in block:
                continue
            for ip,mask in re.findall(r"inet ([\d.]+) netmask (0x[0-9a-fA-F]+)",block):
                nic = ipaddress.ip_interface(f"{ip}/{ipaddress.IPv4Address(int(mask,16))}")
                if any(nic.network.subnet_of(ipaddress.ip_network(n)) for n in
                       ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16")):
                    found.append(nic)
        return found
    if os.name!="nt":
        return []
    cmd=r'''
    foreach ($nic in [System.Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces()) {
        if ($nic.OperationalStatus -ne 'Up' -or $nic.NetworkInterfaceType -notin @('Wireless80211','Ethernet')) { continue }
        $props=$nic.GetIPProperties()
        foreach ($a in $props.UnicastAddresses) {
            if ($a.Address.AddressFamily -eq 'InterNetwork') {
                "$($props.GatewayAddresses.Count) $($nic.NetworkInterfaceType) $($a.Address)/$($a.PrefixLength)"
            }
        }
    }
    '''
    lines=subprocess.check_output(["powershell.exe","-NoProfile","-Command",cmd],
                                  encoding="ascii",errors="ignore").splitlines()
    picks=[]
    for line in lines:
        pieces=line.strip().split()
        if len(pieces)!=3:
            continue
        gateways,kind,cidr=pieces
        nic=ipaddress.ip_interface(cidr)
        if any(nic.ip in ipaddress.ip_network(n) for n in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16")):
            picks.append((gateways!="0",kind=="Wireless80211",nic))
    return [r[2] for r in sorted(picks,reverse=True)]


async def relay(reader,writer,network):
    endpoint=None
    async def flow(src,dst):
        while True:
            data=await asyncio.wait_for(src.read(65536),timeout=90)
            if not data:
                if dst.can_write_eof():
                    dst.write_eof()
                break
            dst.write(data)
            await dst.drain()

    try:
        peer=ipaddress.ip_address(writer.get_extra_info("peername")[0])
        if peer not in network:
            return
        receive,endpoint=await asyncio.wait_for(asyncio.open_connection("127.0.0.1",8765),timeout=5)
        await asyncio.gather(flow(reader,endpoint),flow(receive,writer))
    except (OSError,asyncio.TimeoutError):
        pass
    finally:
        writer.close()
        if endpoint is not None:
            endpoint.close()


async def launch(opts):
    child=None
    bridge=None
    started=time.monotonic()
    if not health():
        print("正在启动 ScanStar。初次安装需要联网下载依赖。",flush=True)
        child=subprocess.Popen(wsl_command(),cwd=ROOT)
        while not await asyncio.to_thread(health):
            if child.poll() is not None:
                raise RuntimeError("启动失败。请查看上方错误和 README.md。")
            if time.monotonic()-started>1800:
                raise RuntimeError("启动超时，请检查网络和运行环境。")
            await asyncio.sleep(.6)
    print("电脑访问",LOCAL,flush=True)
    if not opts.local:
        ifaces=addresses()
        nic=next((v for v in ifaces if str(v.ip)==opts.ip),None) if opts.ip else next(iter(ifaces),None)
        if nic is not None:
            dest=f"http://{nic.ip}:8766/"
            try:
                bridge=await asyncio.start_server(lambda r,w:relay(r,w,nic.network),host=str(nic.ip),port=8766)
                if await asyncio.to_thread(health,dest):
                    print("手机访问",dest,"  仅供同一可信局域网演示，HTTP 明文传输。",flush=True)
                else:
                    bridge.close()
                    bridge=None
                    print("本机未能连通局域网入口。")
            except OSError as exc:
                print("未开启局域网访问",exc)
        if not bridge:
            print("当前使用本机模式。若已开启启动器，请使用原窗口。",flush=True)
    if not opts.no_browser:
        webbrowser.open(LOCAL)
    if child is None and bridge is None:
        return
    print("请保持此窗口运行，按 Ctrl+C 结束。",flush=True)
    try:
        while child is None or child.poll() is None:
            if bridge:
                tmp=STATE.with_suffix(".tmp")
                tmp.write_text(json.dumps({"url":dest,"at":time.time()}),encoding="ascii")
                tmp.replace(STATE)
            await asyncio.sleep(5)
            if child is None and not await asyncio.to_thread(health):
                break
    finally:
        if bridge:
            bridge.close()
            await bridge.wait_closed()
            with contextlib.suppress(OSError):
                STATE.unlink()
        if child is not None and child.poll() is None:
            child.terminate()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--local",action="store_true",help="禁用手机入口")
    parser.add_argument("--ip",help="选择本机网卡的私有 IPv4 地址")
    parser.add_argument("--no-browser",action="store_true")
    parser.add_argument("--check",action="store_true")
    args=parser.parse_args()
    if args.check:
        print(wsl_command(),[str(i) for i in addresses()],health())
    else:
        with contextlib.suppress(KeyboardInterrupt):
            asyncio.run(launch(args))
