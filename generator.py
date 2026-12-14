# -*- coding: utf-8 -*-
"""
Guest Account Generator.
Uses Garena guest oauth to create fresh Free Fire accounts.
"""
import time, random, string, uuid, json, os
import asyncio
import aiohttp
from config import HEX_KEY, AES_KEY, AES_IV, ACCOUNTS_FILE


class AccountGenerator:
    @staticmethod
    def _rand_password(prefix="JXE"):
        suffix = "".join(random.choices(string.ascii_uppercase + string.digits, k=10))
        return f"{prefix}{suffix}"

    @staticmethod
    def _rand_device():
        return {
            "unique_device_id": f"Google|{uuid.uuid4()}",
            "client_ip": random.choice([
                f"103.{random.randint(4,15)}.{random.randint(0,255)}.{random.randint(1,254)}",
                f"27.{random.randint(123,147)}.{random.randint(0,255)}.{random.randint(1,254)}",
                f"202.{random.randint(134,140)}.{random.randint(0,255)}.{random.randint(1,254)}",
            ]),
            "brand": "Xiaomi",
            "model": "Xiaomi POCO X3",
            "gpu_renderer": "Adreno (TM) 618",
            "system_software": "Android OS 10 / API-29 (QQ3A.200805.001/135998ea76)",
        }

    @staticmethod
    def _build_major_payload(access_token, open_id, platform=4, app_version="1.132.21", device_id=""):
        major = b"\x0a" + bytes([len(access_token)]) + access_token.encode()
        major += b"\x12" + bytes([len(str(open_id))]) + str(open_id).encode()
        major += b"\x18" + bytes([int(platform) & 0x7F])
        major += b"\x22" + bytes([len(app_version)]) + app_version.encode()
        if device_id:
            d = device_id.encode()
            major += b"\x2a" + bytes([len(d) & 0x7F]) + d if len(d) < 128 else b"\x2a\x80" + bytes([len(d) & 0x7F]) + d
        return major

    @staticmethod
    async def _generate_one(region="BD", prefix="JXE", callback=None):
        pwd = AccountGenerator._rand_password(prefix)
        dev = AccountGenerator._rand_device()
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as cli:
                hdrs = {
                    "Host": "100067.connect.garena.com",
                    "User-Agent": "Dalvik/2.1.0 (Linux; U; Android 12; SM-G998B Build/SP1A.210812.016)",
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Accept-Encoding": "gzip, deflate, br",
                    "Connection": "close",
                }
                reg_url = "https://100067.connect.garena.com/oauth/guest/register"
                reg_data = {
                    "password": pwd,
                    "client_type": "2",
                    "client_secret": HEX_KEY,
                    "client_id": "100067",
                }
                async with cli.post(reg_url, headers=hdrs, data=reg_data) as r:
                    if r.status != 200:
                        grant_url = "https://100067.connect.garena.com/oauth/guest/token/grant"
                        grant_data = {
                            "uid": "", "password": pwd, "response_type": "token",
                            "client_type": "2", "client_secret": HEX_KEY, "client_id": "100067",
                        }
                        async with cli.post(grant_url, headers=hdrs, data=grant_data) as r2:
                            if r2.status != 200:
                                return None
                            rj = await r2.json()
                            open_id = rj.get("open_id")
                            access_token = rj.get("access_token")
                            platform = rj.get("platform", 4)
                    else:
                        rj = await r.json()
                        open_id = rj.get("open_id") or rj.get("uid")
                        access_token = rj.get("access_token") or rj.get("token")
                        platform = rj.get("platform", 4)

                if not (open_id and access_token):
                    return None

                major = AccountGenerator._build_major_payload(
                    access_token, open_id, platform, device_id=dev["unique_device_id"])
                login_url = "https://loginbp.ppmainecoonghj.com/MajorLogin"
                mh = dict(hdrs)
                mh.update({
                    "Host": "loginbp.ppmainecoonghj.com",
                    "Authorization": "Bearer ",
                    "ReleaseVersion": "OB55",
                    "X-GA": "v1 1",
                    "X-Unity-Version": "2018.4.12f1",
                    "Content-Type": "application/x-www-form-urlencoded",
                })
                async with cli.post(login_url, headers=mh, data=major) as r:
                    if r.status != 200:
                        return None
                    resp = await r.read()

                from crypto_utils import decode_varint, decode_protobuf_dict
                parsed = None
                for off in [0, 48, 32, 16, 8, 64]:
                    if off >= len(resp): continue
                    cand = decode_protobuf_dict(resp[off:])
                    if cand and ("8" in cand):
                        parsed = cand; break
                if not parsed: return None

                def _gd(rj, k):
                    v = rj.get(str(k))
                    if isinstance(v, dict) and "data" in v: return v["data"]
                    return None

                jwt_token = _gd(parsed, 8)
                account_id = _gd(parsed, 1) or open_id
                server_time = _gd(parsed, 21) or int(time.time())

                if not jwt_token: return None

                return {
                    "uid": str(open_id),
                    "password": pwd,
                    "account_id": str(account_id),
                    "name": "Ꭲᴀɴʙɪʀ_¹₂³₄⁵",
                    "level": 2, "exp": 48, "likes": 0,
                    "jwt_token": jwt_token,
                    "server_url": "https://clientbp.ppmainecoonghj.com",
                    "functional_addrs": "202.81.106.94:39699",
                    "informational_addrs": "202.81.106.13:39801",
                    "access_token": access_token,
                    "server_time": int(server_time),
                    "aes_ak": AES_KEY.hex(),
                    "iv_i": AES_IV.hex(),
                    "region": region,
                }
        except Exception as e:
            if callback:
                try: callback(f"[GEN-ERR] {e}")
                except Exception: pass
            return None

    @staticmethod
    def generate_batch(count=4, region="BD", prefix="JXE", active_mode=True, callback=None):
        """Sync wrapper — run async generations sequentially."""
        loop = asyncio.new_event_loop()
        results = []
        try:
            for i in range(count):
                if callback:
                    try: callback(f"[GEN] {i+1}/{count} generating...")
                    except Exception: pass
                try:
                    acc = loop.run_until_complete(AccountGenerator._generate_one(region, prefix, callback))
                except Exception:
                    acc = None
                if acc:
                    results.append(acc)
                    if callback:
                        try: callback(f"[GEN] {i+1}/{count} OK — UID {acc['uid']}")
                        except Exception: pass
                else:
                    if callback:
                        try: callback(f"[GEN] {i+1}/{count} FAILED")
                        except Exception: pass
        finally:
            loop.close()

        if results:
            try:
                existing = []
                if os.path.exists(ACCOUNTS_FILE):
                    with open(ACCOUNTS_FILE, "r", encoding="utf-8") as f:
                        existing = json.load(f) or []
                if not isinstance(existing, list): existing = []
                existing.extend(results)
                with open(ACCOUNTS_FILE, "w", encoding="utf-8") as f:
                    json.dump(existing, f, indent=2)
            except Exception:
                pass
        return results


def build_login_and_data_payloads(access_token, open_id, platform, version, lang_code="en",
                                  region="BD", client_ip=None, device_id=None):
    major, login = None, None
    major = b"\x0a" + bytes([len(access_token)]) + access_token.encode()
    major += b"\x12" + bytes([len(str(open_id))]) + str(open_id).encode()
    major += b"\x18" + bytes([int(platform) & 0x7F])
    major += b"\x22" + bytes([len(version)]) + version.encode()
    if device_id:
        d = device_id.encode()
        major += b"\x2a" + (bytes([len(d) & 0x7F]) + d if len(d) < 128 else b"\x80" + bytes([len(d) & 0x7F]) + d)
    login = b"\x0a" + bytes([len(str(open_id))]) + str(open_id).encode()
    login += b"\x12" + bytes([len(access_token)]) + access_token.encode()
    login += b"\x1a" + bytes([len(region)]) + region.encode()
    login += b"\x20" + bytes([int(platform) & 0x7F])
    return major, login
