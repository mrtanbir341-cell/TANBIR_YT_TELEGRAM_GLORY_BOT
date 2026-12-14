# -*- coding: utf-8 -*-
import time, ssl, socket, asyncio
import aiohttp
from config import (
    API_KEY, HEX_KEY, AES_KEY, AES_IV,
    normalize_server_url, default_client_url,
)
from crypto_utils import decode_varint, decode_protobuf_dict
from storage import cache_get, cache_set, get_device_for_uid
from bot_state import bot_state

_VER_CACHE = None
_VER_CACHE_TIME = 0.0


async def _get_version_config_cached():
    global _VER_CACHE, _VER_CACHE_TIME
    if _VER_CACHE and (time.time() - _VER_CACHE_TIME) < 7200.0:
        return _VER_CACHE
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=6)) as s:
            url = (
                "https://version.ggwhitehawk.com/live/ver.php"
                "?version=1.132.21&lang=hi&device=android&channel=android"
                "&appstore=googleplay&region=BD&whitelist_version=1.3.0&whitelist_sp_version=1.0.0"
            )
            async with s.get(url) as r:
                if r.status == 200:
                    d = await r.json()
                    rel = d.get("latest_release_version") or "OB55"
                    cv = d.get("remote_version") or "1.132.21"
                    su = d.get("server_url") or "https://loginbp.ppmainecoonghj.com/"
                    _VER_CACHE = (rel, cv, su)
                    _VER_CACHE_TIME = time.time()
                    return _VER_CACHE
    except Exception:
        pass
    return ("OB55", "1.132.21", "https://loginbp.ppmainecoonghj.com/")


def _extract_raw_key_iv(resp_bytes, offset=0):
    try:
        buf = resp_bytes[offset:]
        pos = 0
        raw_fields = {}
        while pos < len(buf):
            tag, pos = decode_varint(buf, pos)
            if tag is None: break
            fn, wt = tag >> 3, tag & 7
            if wt == 0:
                _, pos = decode_varint(buf, pos)
            elif wt == 2:
                ln, pos = decode_varint(buf, pos)
                if ln is None or pos + ln > len(buf): break
                raw_fields[fn] = buf[pos:pos + ln]
                pos += ln
            elif wt == 1: pos += 8
            elif wt == 5: pos += 4
            else: break
        for kf, vf in ((22, 23), (24, 25), (6, 7)):
            k = raw_fields.get(kf); v = raw_fields.get(vf)
            if isinstance(k, (bytes, bytearray)) and len(k) == 16 and isinstance(v, (bytes, bytearray)) and len(v) == 16:
                return bytes(k), bytes(v)
    except Exception:
        pass
    return AES_KEY, AES_IV


async def gl_major_login(payload, login_url, release_version):
    url = f"{login_url.rstrip('/')}/MajorLogin"
    hdrs = {
        "Host": "loginbp.ppmainecoonghj.com",
        "Accept": "*/*",
        "Accept-Encoding": "deflate, gzip",
        "Authorization": "Bearer ",
        "Content-Type": "application/x-www-form-urlencoded",
        "ReleaseVersion": release_version,
        "User-Agent": "UnityPlayer/2018.4.12f1 (UnityWebRequest/1.0, libcurl/8.5.0-DEV)",
        "X-GA": "v1 1",
        "X-GA-SV": str(int(time.time())),
        "X-Unity-Version": "2018.4.12f1",
    }
    _BAN_STATUS = {2, 3, 8, 9, 10, 14, 15}
    _BAN_WORDS = ("protection bypass", "ban", "suspend", "frozen", "freeze", "terminated", "block", "disabled", "restricted")
    try:
        ssl_ctx = ssl.create_default_context()
        ssl_ctx.check_hostname = False
        ssl_ctx.verify_mode = ssl.CERT_NONE
        conn = aiohttp.TCPConnector(family=socket.AF_INET, ssl=ssl_ctx)
        async with aiohttp.ClientSession(connector=conn, timeout=aiohttp.ClientTimeout(total=12)) as s:
            async with s.post(url, headers=hdrs, data=payload) as r:
                if r.status != 200:
                    return None
                resp_bytes = await r.read()
                low_raw = resp_bytes.decode("latin1", errors="ignore").lower()
                if any(w in low_raw for w in ("protection bypass", "suspended", "account banned")):
                    return "BANNED"
                best = None; best_score = -1; best_off = 0
                for off in [0, 64, 48, 32, 80, 16, 128, 8, 96, 60, 56, 40, 24, 20]:
                    if off >= len(resp_bytes): continue
                    cb = resp_bytes[off:]
                    cand = decode_protobuf_dict(cb)
                    if not cand: continue
                    keys = set(cand.keys())
                    has_jwt = ("8" in keys) or (8 in keys)
                    has_url = ("10" in keys) or (10 in keys)
                    if not has_jwt:
                        st = cand.get("2", {}).get("data") if isinstance(cand.get("2"), dict) else cand.get("2")
                        msg = cand.get("5", {}).get("data") if isinstance(cand.get("5"), dict) else cand.get("5")
                        if st in _BAN_STATUS or (msg and any(w in str(msg).lower() for w in _BAN_WORDS)):
                            return "BANNED"
                    score = len(cand) + (100 if has_jwt else 0) + (50 if has_url else 0)
                    if score > best_score:
                        best = cand; best_score = score; best_off = off
                    if has_jwt and has_url: break
                if best:
                    ak, iv = _extract_raw_key_iv(resp_bytes, best_off)
                    best["__AES_AK__"] = ak
                    best["__IV_I__"] = iv
                return best
    except Exception:
        return None


async def gl_get_login_data(payload, jwt_token, server_url, release_version):
    base = (server_url or "https://clientbp.ppmainecoonghj.com").rstrip("/")
    url = f"{base}/GetLoginData"
    host = base.replace("https://", "").replace("http://", "").split("/")[0] or "clientbp.ppmainecoonghj.com"
    hdrs = {
        "Host": host, "Accept": "*/*", "Accept-Encoding": "deflate, gzip",
        "Authorization": f"Bearer {jwt_token}",
        "Content-Type": "application/x-www-form-urlencoded",
        "ReleaseVersion": release_version,
        "User-Agent": "UnityPlayer/2018.4.12f1 (UnityWebRequest/1.0, libcurl/8.5.0-DEV)",
        "X-GA": "v1 1", "X-GA-SV": str(int(time.time())),
        "X-Unity-Version": "2018.4.12f1",
    }
    try:
        ssl_ctx = ssl.create_default_context()
        ssl_ctx.check_hostname = False
        ssl_ctx.verify_mode = ssl.CERT_NONE
        conn = aiohttp.TCPConnector(family=socket.AF_INET, ssl=ssl_ctx)
        async with aiohttp.ClientSession(connector=conn, timeout=aiohttp.ClientTimeout(total=10)) as s:
            async with s.post(url, headers=hdrs, data=payload) as r:
                if r.status != 200: return None
                content = await r.read()
                for off in [0, 64, 48, 32, 80, 16, 128, 8]:
                    if off >= len(content): continue
                    cand = decode_protobuf_dict(content[off:])
                    if cand and len(cand) >= 3: return cand
        return None
    except Exception:
        return None


def _build_login_payloads(access_token, open_id, platform, app_version, region="BD", client_ip="0.0.0.0", device_id=""):
    """
    Build MajorLogin & GetLoginData payloads.
    """
    major = b"\x0a" + bytes([len(access_token)]) + access_token.encode()
    major += b"\x12" + bytes([len(str(open_id))]) + str(open_id).encode()
    major += b"\x18" + bytes([int(platform) & 0x7F])
    major += b"\x22" + bytes([len(app_version)]) + app_version.encode()
    if device_id:
        d = device_id.encode()
        major += b"\x2a" + bytes([len(d) & 0x7F]) + d if len(d) < 128 else b"\x2a\x80" + bytes([len(d) & 0x7F]) + d
    login = b""
    login += b"\x0a" + bytes([len(str(open_id))]) + str(open_id).encode()
    login += b"\x12" + bytes([len(access_token)]) + access_token.encode()
    login += b"\x1a" + bytes([len(region)]) + region.encode()
    login += b"\x20" + bytes([int(platform) & 0x7F])
    return major, login


async def process_account_uid_pass(uid, password, region_override=None):
    import os, json
    from config import ACCOUNTS_FILE
    cached = cache_get(str(uid))
    if cached:
        return cached

    region = (region_override or "BD").upper()

    if os.path.exists(ACCOUNTS_FILE):
        try:
            with open(ACCOUNTS_FILE, "r", encoding="utf-8") as f:
                acc_list = json.load(f)
                if isinstance(acc_list, list):
                    for acc in acc_list:
                        if str(acc.get("uid")) == str(uid) and acc.get("jwt_token"):
                            ak = acc.get("aes_ak")
                            if isinstance(ak, str) and ak:
                                try: ak = bytes.fromhex(ak)
                                except Exception: ak = AES_KEY
                            elif not isinstance(ak, (bytes, bytearray)):
                                ak = AES_KEY
                            iv = acc.get("iv_i")
                            if isinstance(iv, str) and iv:
                                try: iv = bytes.fromhex(iv)
                                except Exception: iv = AES_IV
                            elif not isinstance(iv, (bytes, bytearray)):
                                iv = AES_IV
                            account_data = {
                                "uid": str(uid),
                                "password": password or str(acc.get("password")),
                                "account_id": str(acc.get("account_id") or uid),
                                "nickname": acc.get("name") or "Ꭲᴀɴʙɪʀ_¹₂³₄⁵",
                                "region": (region_override or acc.get("region") or region).upper(),
                                "level": int(acc.get("level", 2) or 2),
                                "exp": int(acc.get("exp", 48) or 48),
                                "likes": int(acc.get("likes", 0) or 0),
                                "token": acc["jwt_token"],
                                "server_url": acc.get("server_url") or "https://clientbp.ppmainecoonghj.com",
                                "functional_addrs": acc.get("functional_addrs") or "202.81.106.94:39699",
                                "informational_addrs": acc.get("informational_addrs") or "202.81.106.13:39801",
                                "access_token": acc.get("access_token", ""),
                                "aes_ak": ak, "iv_i": iv,
                                "server_time": int(acc.get("server_time") or time.time()),
                            }
                            cache_set(str(uid), account_data)
                            return account_data
        except Exception:
            pass

    release_v, app_version, login_url = await _get_version_config_cached()
    _BAN_CODES = {1013, 1014, 1015, 10013, 10014, 10015, 4026531857}
    _BAN_WORDS = ("ban", "suspend", "frozen", "freeze", "terminated", "blocked", "disabled", "restricted")

    try:
        access_token = open_id = None
        platform = 4
        hdrs_grant = {
            "Host": "100067.connect.garena.com",
            "User-Agent": "Dalvik/2.1.0 (Linux; U; Android 12; SM-G998B Build/SP1A.210812.016)",
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept-Encoding": "gzip, deflate, br",
            "Connection": "close",
        }
        grant_data = {
            "uid": str(uid), "password": password,
            "response_type": "token", "client_type": "2",
            "client_secret": HEX_KEY, "client_id": "100067",
        }
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12)) as cli:
            for attempt in range(4):
                async with cli.post("https://100067.connect.garena.com/oauth/guest/token/grant",
                                    headers=hdrs_grant, data=grant_data) as resp:
                    if resp.status == 403: return "BANNED"
                    if resp.status == 200:
                        rj = await resp.json()
                        open_id = rj.get("open_id")
                        access_token = rj.get("access_token")
                        platform = rj.get("platform", 4)
                        if open_id and access_token: break
                        ec = rj.get("error_code") or rj.get("code") or rj.get("errno")
                        em = str(rj.get("error_message") or rj.get("msg") or "").lower()
                        if (ec in _BAN_CODES) or any(w in em for w in _BAN_WORDS):
                            return "BANNED"
                    if resp.status == 429:
                        await asyncio.sleep(1.5 * (attempt + 1)); continue
                    await asyncio.sleep(0.4)

        if not (open_id and access_token):
            return None

        dev = get_device_for_uid(str(uid))
        major_payload, login_payload = _build_login_payloads(
            access_token, open_id, platform, app_version, region=region,
            client_ip=dev.get("client_ip"), device_id=dev.get("unique_device_id")
        )
        res_json = await gl_major_login(major_payload, login_url, release_v)
        if res_json == "BANNED": return "BANNED"
        if not res_json: return None

        def _gd(rj, k):
            v = rj.get(str(k))
            if isinstance(v, dict) and "data" in v: return v["data"]
            if k in rj and not isinstance(rj[k], dict): return rj[k]
            return None

        jwt_token = _gd(res_json, 8)
        region_res = _gd(res_json, 2) or region
        server_url_raw = normalize_server_url(_gd(res_json, 10), region_res)
        account_id = _gd(res_json, 1)
        server_time = _gd(res_json, 21)
        aes_ak = res_json.get("__AES_AK__") or AES_KEY
        iv_i = res_json.get("__IV_I__") or AES_IV

        if not jwt_token: return None

        ld_res = await gl_get_login_data(login_payload, jwt_token, server_url_raw, release_v)
        def _gf(k, d=None):
            if not ld_res: return d
            v = ld_res.get(str(k))
            if isinstance(v, dict) and "data" in v: return v["data"]
            return v if v is not None else d

        nickname = "Ꭲᴀɴʙɪʀ_¹₂³₄⁵"
        level = int(_gf(6, 1) or 1)
        exp = int(_gf(7, 0) or 0)
        likes = int(_gf(8, 0) or 0)
        func_addrs = _gf(14) or "202.81.106.94:39699"
        info_addrs = _gf(32) or "202.81.106.13:39801"

        account_data = {
            "uid": str(uid), "password": password,
            "account_id": str(account_id or uid),
            "nickname": nickname,
            "region": str(region_res or region).upper(),
            "level": level, "exp": exp, "likes": likes,
            "token": jwt_token, "server_url": server_url_raw,
            "functional_addrs": func_addrs,
            "informational_addrs": info_addrs,
            "access_token": access_token,
            "aes_ak": aes_ak, "iv_i": iv_i,
            "server_time": int(server_time) if (server_time and str(server_time).isdigit()) else int(time.time()),
        }
        cache_set(str(uid), account_data)
        return account_data

    except Exception as e:
        bot_state.log(f"Login error for {uid}: {e}", "error")
        return None
