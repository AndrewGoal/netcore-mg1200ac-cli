#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Command line front end for the 磊科 MG1200AC CGI API.

Examples
--------
    export NC_HOST=192.168.0.1 NC_USER=guest NC_PASS=secret

    ./apctl.py show
    ./apctl.py set --port 2.4 --channel 1
    ./apctl.py set --port 5G --channel 36 --width 80
    ./apctl.py best --port 5G
    ./apctl.py raw /router/lan_show.cgi
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from mg1200ac import APIError, AP, WIDTH_CODES

#: 本地设备表（不进版本库）。格式见 hosts.example.json。
HOSTS_FILE = os.environ.get("NC_HOSTS") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "hosts.local.json"
)

WIDTH_BY_CODE = {
    "2.4": {"4": "auto", "2": "20", "3": "40"},
    "5": {"6": "auto", "2": "20", "3": "40", "5": "80"},
}
MODE_BY_CODE = {
    "2.4": {"0": "802.11b", "1": "802.11g", "7": "802.11n", "2": "802.11b+g",
            "9": "802.11g+n", "10": "802.11b+g+n"},
    "5": {"5": "802.11a", "7": "802.11n", "4": "802.11a+n", "25": "802.11a+n+ac"},
}


def load_hosts() -> dict:
    try:
        with open(HOSTS_FILE, encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return {}
    except json.JSONDecodeError as e:
        sys.exit(f"{HOSTS_FILE} 不是合法 JSON: {e}")
    return {k: v for k, v in data.items() if isinstance(v, dict)}


def connect(args) -> AP:
    ap_name = args.ap or os.environ.get("NC_AP")
    if ap_name:
        hosts = load_hosts()
        if ap_name not in hosts:
            known = ", ".join(sorted(hosts)) or "（空）"
            sys.exit(f"未知设备 {ap_name!r}；{HOSTS_FILE} 里只有: {known}")
        entry = hosts[ap_name]
        return AP(entry["host"], entry["user"], entry["password"])
    host = args.host or os.environ.get("NC_HOST")
    user = args.user or os.environ.get("NC_USER")
    password = args.password or os.environ.get("NC_PASS")
    missing = [n for n, v in (("--host/NC_HOST", host), ("-u/NC_USER", user),
                              ("-p/NC_PASS", password)) if not v]
    if missing:
        sys.exit("missing: " + ", ".join(missing))
    return AP(host, user, password)


def band_of(port: str) -> str:
    return "5" if port.strip().lower().startswith("5") else "2.4"


def print_row(label, cfg):
    band = band_of(label)
    ch = cfg.get("status_channel_num", cfg.get("channel_num"))
    configured = cfg.get("channel_num")
    width = WIDTH_BY_CODE[band].get(cfg.get("channel_width"), cfg.get("channel_width"))
    mode = MODE_BY_CODE[band].get(cfg.get("radio_criterion"), cfg.get("radio_criterion"))
    print(f"{label:<5} SSID={cfg.get('AP_SSID')!r:<22} ch={ch:<4} "
          f"(设置={'自动' if configured == '0' else configured})  "
          f"带宽={width:<4} 模式={mode:<12} 开启={cfg.get('wire_enable')} "
          f"WPS={cfg.get('wps_enable')}")


def cmd_show(ap: AP, args):
    out = {}
    for port in ("2.4", "5G"):
        cfg = ap.show(port)
        out[port] = cfg
        if not args.json:
            print_row(port, cfg)
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))


def cmd_set(ap: AP, args):
    kwargs = {}
    if args.channel is not None:
        kwargs["channel"] = args.channel
    if args.width is not None:
        kwargs["width"] = args.width
    if args.ssid is not None:
        kwargs["ssid"] = args.ssid
    if args.mode is not None:
        kwargs["mode"] = args.mode
    if args.broadcast is not None:
        kwargs["broadcast"] = args.broadcast == "on"
    if not kwargs:
        sys.exit("nothing to change: pass --channel/--width/--ssid/--mode/--broadcast")
    before = ap.show(args.port)
    print("before:", {k: before[k] for k in ("channel_num", "status_channel_num",
                                              "channel_width", "AP_SSID")})
    after = ap.set_wifi(args.port, settle=args.settle, **kwargs)
    print("after :", {k: after[k] for k in ("channel_num", "status_channel_num",
                                            "channel_width", "AP_SSID")})
    print_row(args.port, after)


def cmd_best(ap: AP, args):
    band = band_of(args.port)
    width = None
    if args.width:
        width = WIDTH_CODES[band].get(args.width, args.width)
    res = ap.best_channel(args.port, width, restore=not args.apply)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if args.apply:
        print("\n已按建议落盘（--apply）。")
    elif res.get("_restored"):
        print("\n设备会把扫描结果直接写进配置，刚才已还原为 "
              f"{res['_restored']['channel_num']}。想采用建议就加 --apply。")
    else:
        print("\n配置未变动。想采用建议就加 --apply。")


def cmd_raw(ap: AP, args):
    params = {}
    for item in args.param or []:
        if "=" not in item:
            sys.exit(f"--param needs k=v, got {item!r}")
        k, v = item.split("=", 1)
        params[k] = v
    print(json.dumps(ap.call(args.cgi, params or None), ensure_ascii=False, indent=2))


def cmd_hosts(args):
    hosts = load_hosts()
    if not hosts:
        sys.exit(f"没有设备表: {HOSTS_FILE}\n照着 hosts.example.json 建一个即可")
    width = max(len(k) for k in hosts)
    print(f"{'别名':<{width}}  {'地址':<16} {'用户':<12} 备注")
    for name, e in sorted(hosts.items()):
        print(f"{name:<{width}}  {e.get('host',''):<16} {e.get('user',''):<12} {e.get('note','')}")
    print(f"\n(来自 {HOSTS_FILE}，密码不显示)")


def main(argv=None):
    p = argparse.ArgumentParser(description="磊科 MG1200AC WiFi 配置工具")
    p.add_argument("--ap", help=f"设备别名（见 {os.path.basename(HOSTS_FILE)}）")
    p.add_argument("--host", help="设备地址，如 192.168.0.1（或 NC_HOST）")
    p.add_argument("-u", "--user", help="登录用户名（或 NC_USER）")
    p.add_argument("-p", "--password", help="登录密码（或 NC_PASS，推荐用环境变量）")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("show", help="查看 2.4G / 5G 当前配置")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=cmd_show)

    sp = sub.add_parser("set", help="修改配置（只改你指定的字段）")
    sp.add_argument("--port", default="2.4", choices=["2.4", "2.4G", "5", "5G"])
    sp.add_argument("--channel", help="信道号，0=自动")
    sp.add_argument("--width", choices=["auto", "20", "40", "80"], help="频道带宽")
    sp.add_argument("--ssid")
    sp.add_argument("--mode", help="802.11 模式，如 802.11a+n+ac / 802.11b+g+n")
    sp.add_argument("--broadcast", choices=["on", "off"], help="是否隐藏 SSID")
    sp.add_argument("--settle", type=float, default=8.0, help="改完等待秒数再校验")
    sp.set_defaults(func=cmd_set)

    sp = sub.add_parser("best", help="让设备扫一遍给建议信道（默认只读，会自动还原配置）")
    sp.add_argument("--port", default="5G", choices=["2.4", "2.4G", "5", "5G"])
    sp.add_argument("--width", choices=["auto", "20", "40", "80"])
    sp.add_argument("--apply", action="store_true",
                    help="采用建议（注意：设备本来就会把建议写进配置，这个开关只是不还原）")
    sp.set_defaults(func=cmd_best)

    sp = sub.add_parser("raw", help="直接调用任意 CGI")
    sp.add_argument("cgi")
    sp.add_argument("--param", action="append", metavar="k=v")
    sp.set_defaults(func=cmd_raw)

    sp = sub.add_parser("hosts", help="列出本地设备别名（不含密码）")
    sp.set_defaults(func=None)

    args = p.parse_args(argv)
    if args.cmd == "hosts":
        cmd_hosts(args)
        return
    try:
        ap = connect(args)
        args.func(ap, args)
    except APIError as e:
        sys.exit(f"设备返回错误: {e}")
    except OSError as e:
        sys.exit(f"连不上设备: {e}")


if __name__ == "__main__":
    main()
