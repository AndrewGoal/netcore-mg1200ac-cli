# -*- coding: utf-8 -*-
"""Minimal Python client for the 磊科 MG1200AC (360/奇虎 firmware) web CGI API.

Only the Python standard library and the ``openssl`` CLI are required.

The device exposes a small set of ``/router/*.cgi`` endpoints on top of Boa.
Two quirks matter (see docs/protocol.md for the full story):

* login is an AES-128-CBC exchange with a key handed out by the device,
* every authenticated CGI call needs ``token_id`` as the **last** query
  parameter, and parameters are only read from the query string.

Example
-------
>>> from mg1200ac import AP
>>> ap = AP("192.168.0.1", "guest", "secret")
>>> ap.show("5G")["channel_num"]
'36'
>>> ap.set_wifi("2.4", channel=1)
"""

from __future__ import annotations

import http.cookiejar
import json
import shutil
import subprocess
import time
import urllib.parse
import urllib.request

__all__ = ["AP", "APIError", "WIDTH_CODES", "MODE_CODES", "PORTS"]

AES_IV = b"360luyou@install"
UA = "Mozilla/5.0 (X11; Linux x86_64) mg1200ac-cli/1.0"

#: Friendly band names -> the ``port_id`` the firmware expects.
PORTS = {
    "2.4": "WIFI1",
    "2g": "WIFI1",
    "2.4g": "WIFI1",
    "5": "WIFI2",
    "5g": "WIFI2",
}

#: ``channel_width`` codes, taken from the firmware's language_CN.js.
WIDTH_CODES = {
    "2.4": {"auto": "4", "20": "2", "40": "3"},
    "5": {"auto": "6", "20": "2", "40": "3", "80": "5"},
}

#: ``radio_criterion`` (802.11 mode) codes.
MODE_CODES = {
    "2.4": {
        "802.11b": "0",
        "802.11g": "1",
        "802.11n": "7",
        "802.11b+g": "2",
        "802.11g+n": "9",
        "802.11b+g+n": "10",
    },
    "5": {
        "802.11a": "5",
        "802.11n": "7",
        "802.11a+n": "4",
        "802.11a+n+ac": "25",
    },
}

#: Fields the firmware expects when writing back a WiFi profile.
_WIFI_FIELDS = (
    "wire_enable",
    "wps_enable",
    "AP_SSID",
    "channel_band",
    "channel_width",
    "channel_num",
    "wire_mac",
    "network_mode",
    "radio_criterion",
    "SSID_broadcast",
    "waln_partition",
    "region",
    "5g_prior",
    "auto_turn_channel",
)


class APIError(RuntimeError):
    """The device answered, but not with what we expected."""


def _norm(port: str) -> str:
    key = port.strip().lower()
    if key in ("2.4", "2g", "2.4g"):
        return "2.4"
    if key in ("5", "5g"):
        return "5"
    raise ValueError("port must be '2.4' or '5G', got %r" % port)


def _aes_encrypt(plain: str, key_hex: str) -> str:
    """AES-128-CBC(plain) -> hex, matching CryptoJS in the web UI."""
    exe = shutil.which("openssl")
    if not exe:
        raise RuntimeError("openssl CLI not found (needed for the login handshake)")
    out = subprocess.run(
        [exe, "enc", "-aes-128-cbc", "-K", key_hex, "-iv", AES_IV.hex()],
        input=plain.encode(),
        capture_output=True,
        check=True,
    )
    return out.stdout.hex()


class AP:
    """A logged-in session against one MG1200AC."""

    def __init__(self, host: str, user: str, password: str, timeout: float = 10.0):
        host = host.strip()
        self.base = host if host.startswith("http") else "http://" + host
        self.base = self.base.rstrip("/")
        self.user = user
        self._password = password
        self.timeout = timeout
        self.token = None
        self._jar = http.cookiejar.CookieJar()
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self._jar)
        )
        self.login()

    # ------------------------------------------------------------------ HTTP
    def _request(self, path: str, params: dict | None = None) -> str:
        query = urllib.parse.urlencode(params) if params else ""
        if self.token:
            # Quirk: token_id has to come last or the CGI answers with the
            # login page instead of JSON.
            query = (query + "&" if query else "") + "token_id=" + self.token
        url = self.base + path + ("?" + query if query else "")
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with self._opener.open(req, timeout=self.timeout) as resp:
            return resp.read().decode("utf-8", "replace")

    def _json(self, path: str, params: dict | None = None):
        text = self._request(path, params)
        if "360LoginFlag" in text:
            raise APIError("session rejected (login page returned), re-login needed")
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            raise APIError("unexpected response from %s: %r" % (path, text[:200]))

    # ----------------------------------------------------------------- login
    def _rand_key(self) -> tuple[str, str]:
        text = self._request("/router/get_rand_key.cgi", {"noneed": "noneed", "key_index": ""})
        try:
            raw = json.loads(text)["rand_key"]
        except (KeyError, json.JSONDecodeError):
            raise APIError("could not fetch a login key: %r" % text[:120])
        return raw[:32], raw[32:64]

    def login(self) -> None:
        key_index, aes_key = self._rand_key()
        body = urllib.parse.urlencode(
            {
                "user": self.user,
                "pass": key_index + _aes_encrypt(self._password, aes_key),
                "from": "1",
            }
        ).encode()
        req = urllib.request.Request(
            self.base + "/router/web_login.cgi",
            data=body,
            headers={
                "User-Agent": UA,
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        with self._opener.open(req, timeout=self.timeout) as resp:
            data = json.loads(resp.read().decode())
        if data.get("success") != "1" or not data.get("token_id"):
            raise APIError("login failed: %s" % data)
        self.token = data["token_id"]

    # ------------------------------------------------------------------ API
    def call(self, path: str, params: dict | None = None):
        """Raw CGI call, returns parsed JSON."""
        return self._json(path, params)

    def show(self, port: str = "2.4") -> dict:
        """Current WiFi profile of one band (SSID, channel, width, mode, ...)."""
        band = _norm(port)
        return self._json(
            "/router/wireless_base_show.cgi",
            {"network_mode": "999", "port_id": PORTS[band], "ap_id": "0"},
        )

    def best_channel(
        self, port: str = "5G", width: str | None = None, restore: bool = True, settle: float = 8.0
    ) -> dict:
        """Run the device's own channel scan ("智能优化无线").

        Warning: the CGI does **not** only return a suggestion. It persists the
        scanned channel into ``channel_num`` (and possibly ``channel_width``),
        which the radio applies later. With ``restore=True`` the previous
        settings are written back, so the call is read-only from the caller's
        point of view.

        Returns ``{"best_channel": str, "best_bandwidth": str, ...}``.
        """
        band = _norm(port)
        before = self.show(band)
        if width is None:
            width = before.get("channel_width", WIDTH_CODES[band]["auto"])
        width = str(width)
        width = WIDTH_CODES[band].get(width, width)
        res = self._json(
            "/router/wireless_get_best_channel.cgi",
            {"port_id": PORTS[band], "channel_width": width},
        )
        if not restore:
            return res

        after = self.show(band)
        old_ch, old_w = before.get("channel_num"), before.get("channel_width")
        if after.get("channel_num") != old_ch or after.get("channel_width") != old_w:
            self.set_wifi(band, channel=old_ch, width=old_w, settle=settle)
            res["_restored"] = {"channel_num": old_ch, "channel_width": old_w}
        else:
            res["_restored"] = None
        return res

    def set_wifi(
        self,
        port: str = "2.4",
        *,
        channel: int | str | None = None,
        width: int | str | None = None,
        ssid: str | None = None,
        mode: str | None = None,
        broadcast: bool | None = None,
        enabled: bool | None = None,
        verify: bool = True,
        settle: float = 8.0,
    ) -> dict:
        """Write a WiFi profile, changing only the fields you pass.

        Everything else is written back exactly as the device reported it, so
        SSIDs, keys and WPS settings are never touched by accident.
        """
        band = _norm(port)
        cur = self.show(band)
        params = {k: cur[k] for k in _WIFI_FIELDS if k in cur}
        params.update({"ap_id": "0", "port_id": PORTS[band], "need_reboot": "0"})
        params.setdefault("network_mode", "0")
        if band == "2.4":
            params["5g_prior"] = "0"
            params["auto_turn_channel"] = "0"

        if channel is not None:
            params["channel_num"] = str(channel)
        if width is not None:
            params["channel_width"] = WIDTH_CODES[band].get(str(width), str(width))
        if ssid is not None:
            params["AP_SSID"] = ssid
        if mode is not None:
            if mode not in MODE_CODES[band]:
                raise ValueError("unknown mode %r, use one of %s" % (mode, list(MODE_CODES[band])))
            params["radio_criterion"] = MODE_CODES[band][mode]
        if broadcast is not None:
            params["SSID_broadcast"] = "1" if broadcast else "0"
        if enabled is not None:
            params["wire_enable"] = "1" if enabled else "0"

        resp = self._json("/router/wire_bas_ap_set.cgi", params)
        ok = resp == ["SUCCESS"] or resp == "SUCCESS" or resp.get("err_no") in (None, "0")
        if not ok:
            raise APIError("device refused the change: %s" % resp)
        if not verify:
            return resp
        time.sleep(settle)
        return self.show(band)

    def lan(self) -> dict:
        return self._json("/router/lan_show.cgi")

    def wan_status(self) -> dict:
        return self._json("/router/interface_status_show.cgi")
