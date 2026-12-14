# -*- coding: utf-8 -*-
import socket
import aiohttp
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad
from config import AES_KEY, AES_IV, normalize_server_url
from crypto_utils import encode_varint
from bot_state import bot_state


def _create_clan_payload(clan_id):
    try:
        raw = encode_varint(0x08) + encode_varint(int(clan_id))
        return AES.new(AES_KEY, AES.MODE_CBC, AES_IV).encrypt(pad(raw, AES.block_size))
    except Exception:
        return None


async def join_clan(jwt_token, clan_id, region="BD", server_url=None):
    try:
        payload = _create_clan_payload(clan_id)
        if not payload:
            return False, "Payload construction failed"
        base_url = normalize_server_url(server_url, region)
        url = f"{base_url}/RequestJoinClan"
        host = base_url.replace("https://", "").replace("http://", "").split("/")[0]
        hdrs = {
            "Expect": "100-continue",
            "Authorization": f"Bearer {jwt_token}",
            "X-Unity-Version": "2018.4.12f1",
            "X-GA": "v1 1", "ReleaseVersion": "OB55",
            "Content-Type": "application/octet-stream",
            "User-Agent": "Dalvik/2.1.0 (Linux; U; Android 11; SM-A305F)",
            "Host": host, "Connection": "Keep-Alive",
        }
        conn = aiohttp.TCPConnector(family=socket.AF_INET)
        async with aiohttp.ClientSession(connector=conn, timeout=aiohttp.ClientTimeout(total=12)) as session:
            async with session.post(url, headers=hdrs, data=payload) as resp:
                if resp.status == 200:
                    bot_state.log(f"[CLAN] Join Request Sent for Guild {clan_id} ({region})", "success")
                    return True, ""
                text = await resp.text()
                return False, text[:100]
    except Exception as e:
        return False, str(e)
