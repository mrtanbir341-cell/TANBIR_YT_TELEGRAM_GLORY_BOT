# -*- coding: utf-8 -*-
import asyncio, socket, time, os, json
from config import (
    TEAM_BOTS, TEAM_PEER_WAIT_TIMEOUT, TEAM_CREATE_WAIT, TEAM_READY_DELAY,
    AES_KEY, AES_IV,
)
from bot_state import bot_state
from auth import process_account_uid_pass
from clan import join_clan
from match_runner import play_game, _inc_match, _get_match_count, _dec_match
from storage import cache_get, cache_set, cache_invalidate
from crypto_utils import (
    build_tcp_startup_packet, send_keep_alive, decode_protobuf_dict,
    build_match_startup_packets,
)
from packets import (
    create_team as JXE_create_team,
    start_match as JXE_start_match,
    invite_player as invite_player_in_team,
    accept_invite as accept_team_invite,
    ready_for_game,
)

_team_states = {}
_global_match_counter = {}
_global_match_lock = asyncio.Lock()
MAX_CONCURRENT_MATCHES = 50


def set_bot_state(bs):
    global bot_state
    bot_state = bs


def sync_uid_pause(targets, state):
    pass


async def refresh_account_profile(account_data_or_uid):
    uid = account_data_or_uid.get("uid") if isinstance(account_data_or_uid, dict) else str(account_data_or_uid)
    bot_state.log(f"Refreshing account profile: {uid}", "info")


async def run_account_worker(account_data, auth_uid, region_override=None, clan_override=None, group_id="default"):
    uid_str = str(account_data["uid"])
    account_id = str(account_data.get("account_id") or uid_str)
    region = (region_override or account_data.get("region") or "BD").upper()

    bot_state.register_account(
        uid=uid_str,
        nickname=account_data.get("nickname", "Ꭲᴀɴʙɪʀ_¹₂³₄⁵"),
        region=region,
        level=account_data.get("level", 1),
        exp=account_data.get("exp", 0),
        likes=account_data.get("likes", 0),
        token=account_data.get("token"),
        auth_uid=auth_uid,
        group_id=group_id,
        clan_id=clan_override,
    )

    clan_id = clan_override or ""
    if clan_id and account_data.get("token"):
        asyncio.create_task(join_clan(account_data["token"], clan_id, region=region,
                                       server_url=account_data.get("server_url")))

    if group_id not in _team_states:
        _team_states[group_id] = {
            "lock": asyncio.Lock(), "members_lock": asyncio.Lock(),
            "peers": {}, "members": set(),
            "leader_uid": None, "group_id": group_id,
            "team_code": None, "status": "LOBBY",
        }

    team_state = _team_states[group_id]
    key = account_data.get("aes_ak", AES_KEY)
    iv = account_data.get("iv_i", AES_IV)

    async def _team_coordinator(writer):
        try:
            deadline = time.time() + TEAM_PEER_WAIT_TIMEOUT
            while time.time() < deadline:
                async with team_state["lock"]:
                    n = len(team_state["peers"])
                if n >= TEAM_BOTS or bot_state.is_paused(uid_str): break
                await asyncio.sleep(0.05)

            async with team_state["lock"]:
                is_leader = (team_state["leader_uid"] == uid_str)
                peers_copy = dict(team_state["peers"])
            if not is_leader: return

            bot_state.log(f"[TEAM {group_id}] {uid_str} Leader — creating squad", "success")
            await asyncio.sleep(TEAM_READY_DELAY)
            pkt = JXE_create_team(key, iv, region=region)
            if not writer.is_closing():
                writer.write(pkt); await writer.drain()
            await asyncio.sleep(TEAM_CREATE_WAIT)

            targets = [int(p["account_id"]) for u, p in peers_copy.items() if u != uid_str and str(p.get("account_id")).isdigit()]
            for tuid in targets:
                try:
                    inv = invite_player_in_team(tuid, key, iv, region=region)
                    if not writer.is_closing():
                        writer.write(inv); await writer.drain()
                    bot_state.log(f"[TEAM {group_id}] Invited {tuid}", "info")
                except Exception: pass
                await asyncio.sleep(0.02)

            last_start_at = 0.0
            while not bot_state.is_paused(uid_str):
                if (time.time() - last_start_at) >= 12.0:
                    try:
                        rdy = ready_for_game(int(account_id), key, iv, region=region)
                        if not writer.is_closing():
                            writer.write(rdy); await writer.drain()
                        await asyncio.sleep(0.15)
                        sm = JXE_start_match(int(account_id), key, iv, region=region)
                        if not writer.is_closing():
                            writer.write(sm); await writer.drain()
                            last_start_at = time.time()
                            bot_state.log(f"[TEAM {group_id}] Match Search Started by {uid_str}", "info")
                    except Exception: pass
                await asyncio.sleep(0.5)
        except asyncio.CancelledError: pass
        except Exception as e:
            bot_state.log(f"Coordinator error: {e}", "error")

    ka_task = None; coord_task = None; writer = None
    try:
        addrs = str(account_data.get("functional_addrs") or "202.81.106.94:39699").strip()
        if ":" in addrs:
            server_host, sport_s = addrs.split(":", 1)
            server_port = int(sport_s)
        else:
            server_host = addrs; server_port = 39699

        rip = await asyncio.wait_for(
            asyncio.get_event_loop().getaddrinfo(server_host, None, family=socket.AF_INET),
            timeout=4.0
        )
        rip = rip[0][4][0] if rip else server_host

        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(rip, server_port, family=socket.AF_INET), timeout=8.0)
        bot_state.register_writer(uid_str, writer)

        tcp_online = await build_tcp_startup_packet(
            account_id=account_id,
            token=account_data.get("token") or "",
            server_time=account_data.get("server_time") or int(time.time()),
            key=key, iv=iv, region=region, typ="OnLine"
        )
        writer.write(bytes.fromhex(tcp_online)); await writer.drain()

        ka = await send_keep_alive(region)
        if ka:
            writer.write(ka); await writer.drain()

        bot_state.log(f"[GATEWAY] {uid_str} connected to {rip}:{server_port}", "success")
        bot_state.update_status(uid_str, "ONLINE")

        async def _keepalive_loop():
            while not bot_state.is_paused(uid_str):
                await asyncio.sleep(3.0)
                try:
                    if writer and not writer.is_closing():
                        ka_pkt = await send_keep_alive(region)
                        if ka_pkt:
                            writer.write(ka_pkt); await writer.drain()
                except Exception: break

        ka_task = asyncio.create_task(_keepalive_loop())

        async with team_state["lock"]:
            team_state["peers"][uid_str] = {"writer": writer, "account_id": account_id}
            if team_state["leader_uid"] is None or uid_str < str(team_state["leader_uid"]):
                team_state["leader_uid"] = uid_str

        coord_task = asyncio.create_task(_team_coordinator(writer))

        recv_buf = bytearray()
        async def _read_next_frame():
            while True:
                if len(recv_buf) >= 5:
                    if recv_buf[1] == 0:
                        flen = int.from_bytes(recv_buf[2:5], "big")
                        total_len = 5 + flen
                        if 0 < flen <= 65536:
                            while len(recv_buf) < total_len:
                                more = await asyncio.wait_for(reader.read(8192), timeout=2.0)
                                if not more: return b""
                                recv_buf.extend(more)
                            frame = bytes(recv_buf[:total_len])
                            del recv_buf[:total_len]
                            return frame
                    frame = bytes(recv_buf); recv_buf.clear()
                    return frame
                if recv_buf:
                    try:
                        more = await asyncio.wait_for(reader.read(8192), timeout=0.15)
                        if not more: return b""
                        recv_buf.extend(more); continue
                    except asyncio.TimeoutError:
                        frame = bytes(recv_buf); recv_buf.clear()
                        return frame
                chunk = await asyncio.wait_for(reader.read(8192), timeout=1.0)
                if not chunk: return b""
                recv_buf.extend(chunk)

        play_matches = []
        while not bot_state.is_paused(uid_str):
            try:
                data = await _read_next_frame()
            except asyncio.TimeoutError:
                continue
            if not data: break
            hex_data = data.hex()

            if hex_data.startswith("05") and len(data) > 10:
                try:
                    if team_state["leader_uid"] != uid_str:
                        acc = accept_team_invite(int(team_state["leader_uid"] or 0), group_id, key, iv, region=region)
                        if not writer.is_closing():
                            writer.write(acc); await writer.drain()
                        rdy = ready_for_game(int(account_id), key, iv, region=region)
                        if not writer.is_closing():
                            writer.write(rdy); await writer.drain()
                        bot_state.log(f"[TEAM {group_id}] {uid_str} joined squad", "success")
                except Exception: pass
                continue

            if hex_data.startswith("0300") and len(data) >= 150:
                bot_state.log(f"[MATCH FOUND] {uid_str} got a match!", "success")
                try:
                    body = data[5:]
                    dec = decode_protobuf_dict(body)
                    r5 = dec.get("5", {}).get("data", {}) if isinstance(dec.get("5"), dict) else {}
                    server_ip_port = r5.get("2", {}).get("data")
                    udp_key = r5.get("3", {}).get("data")
                    token = r5.get("4", {}).get("data")
                    match_code = dec.get("42", {}).get("data") or r5.get("42", {}).get("data") or "30142"
                    block_val = r5.get("1", {}).get("data") or 0

                    if server_ip_port and udp_key and token:
                        thunder, sharma = await build_match_startup_packets(
                            token=token, udp_key=udp_key, match_code=match_code,
                            account_id=account_id, block_val=block_val,
                            server_ip=server_ip_port, region=region,
                            client_version="1.132.21",
                        )
                        match_index = await _inc_match(uid_str)
                        bot_state.increment_match_started()
                        cnt = await _get_match_count(uid_str)
                        bot_state.update_status(uid_str, "IN_MATCH", cnt)
                        nm = asyncio.create_task(play_game(
                            server_ip_port=server_ip_port, thunder=thunder, sharma=sharma,
                            udp_key=udp_key, match_code=match_code, account_id=account_id,
                            player_region=region, client_version="1.132.21",
                            key=key, iv=iv, match_index=match_index,
                            on_match_complete=lambda: refresh_account_profile(account_data),
                        ))
                        play_matches.append(nm)
                except Exception as me:
                    bot_state.log(f"Match parse error: {me}", "error")

        if coord_task and not coord_task.done(): coord_task.cancel()
        if ka_task and not ka_task.done(): ka_task.cancel()
        if writer and not writer.is_closing():
            writer.close()
            try: await writer.wait_closed()
            except Exception: pass

    except Exception as e:
        bot_state.log(f"Worker error {uid_str}: {e}", "error")
    finally:
        bot_state.update_status(uid_str, "OFFLINE")
        async with team_state["lock"]:
            team_state["peers"].pop(uid_str, None)


async def account_loop_guest(uid, password, region_override=None, clan_override=None, group_id="default"):
    uid_str = str(uid)
    bot_state.account_workers[uid_str] = asyncio.current_task()
    while True:
        try:
            bot_state.update_status(uid_str, "CONNECTING")
            ad = await process_account_uid_pass(uid_str, password, region_override)
            if ad == "BANNED":
                bot_state.update_status(uid_str, "ERROR")
                bot_state.log(f"[BANNED] {uid_str} is banned — stopping worker", "error")
                break
            if not ad:
                bot_state.log(f"Login failed {uid_str}. Retry 2s...", "warning")
                await asyncio.sleep(2)
                continue
            bot_state.log(f"[AUTH] {uid_str} ({ad.get('nickname')}) | Group: {group_id}", "success")
            await run_account_worker(ad, uid_str, region_override, clan_override, group_id=group_id)
            await asyncio.sleep(0.15)
        except asyncio.CancelledError:
            bot_state.update_status(uid_str, "OFFLINE")
            break
        except Exception as e:
            bot_state.log(f"Loop error {uid_str}: {e}", "error")
            await asyncio.sleep(1.5)


async def create_four_accounts(region, clan_id, count=4, password_prefix="JXE", owner_username=None):
    from generator import AccountGenerator
    from storage import save_team_file
    bot_state.creating = True
    bot_state.create_progress = []
    bot_state.create_meta = {
        "active": True, "step": 1, "done": 0, "total": count,
        "region": region, "clan_id": str(clan_id),
        "started_at": time.time(), "stage_text": f"Connecting to {region}...",
    }

    def _prog(s):
        bot_state.create_progress.append(s)
        bot_state.create_meta["stage_text"] = str(s)
        import re as _re
        m = _re.search(r"(\d+)\s*/\s*(\d+)", str(s))
        if m:
            try:
                bot_state.create_meta["done"] = min(count, int(m.group(1)))
                bot_state.create_meta["step"] = 2
            except Exception: pass
        bot_state.log(s, "info")

    try:
        _prog(f"[GEN] Starting guest generation ({count} bots, Region: {region})...")
        bot_state.create_meta["step"] = 2
        bot_state.create_meta["stage_text"] = f"Generating {count} accounts..."
        loop = asyncio.get_running_loop()
        accounts = await loop.run_in_executor(
            None,
            lambda: AccountGenerator.generate_batch(
                count=count, region=region, prefix=password_prefix,
                active_mode=True, callback=_prog
            )
        )
        if not accounts:
            _prog("[ERR] Generation failed")
            bot_state.create_meta["active"] = False
            return []
        bot_state.create_meta["done"] = len(accounts)
        bot_state.create_meta["step"] = 3
        bot_state.create_meta["stage_text"] = f"Saving group for clan {clan_id}..."

        team_accounts = [{
            "uid": str(a["uid"]),
            "password": str(a["password"]),
            "account_id": str(a.get("account_id", "")),
            "nickname": str(a.get("name", "")),
            "jwt_token": str(a.get("jwt_token") or a.get("token") or ""),
            "server_url": a.get("server_url") or "",
            "functional_addrs": str(a.get("functional_addrs") or ""),
            "informational_addrs": str(a.get("informational_addrs") or ""),
            "server_time": int(a.get("server_time") or time.time()),
            "aes_ak": a.get("aes_ak", ""),
            "iv_i": a.get("iv_i", ""),
        } for a in accounts]
        gid = save_team_file(clan_id, region, team_accounts)
        _prog(f"[TEAM] Saved Group {gid} ({len(accounts)} bots)")

        for a in accounts:
            uid_s = str(a["uid"])
            tok_val = a.get("jwt_token") or a.get("token")
            if not tok_val: continue
            ak_val = a.get("aes_ak")
            if isinstance(ak_val, str) and ak_val:
                try: ak_val = bytes.fromhex(ak_val)
                except Exception: ak_val = AES_KEY
            elif not isinstance(ak_val, (bytes, bytearray)):
                ak_val = AES_KEY
            iv_val = a.get("iv_i")
            if isinstance(iv_val, str) and iv_val:
                try: iv_val = bytes.fromhex(iv_val)
                except Exception: iv_val = AES_IV
            elif not isinstance(iv_val, (bytes, bytearray)):
                iv_val = AES_IV
            st_val = int(a.get("server_time") or time.time())
            entry = {
                "uid": uid_s, "password": str(a["password"]),
                "account_id": str(a.get("account_id") or uid_s),
                "nickname": str(a.get("name") or a.get("nickname") or "Ꭲᴀɴʙɪʀ_¹₂³₄⁵"),
                "region": region, "level": int(a.get("level", 2) or 2),
                "exp": int(a.get("exp", 48) or 48), "likes": 0,
                "token": tok_val, "server_url": a.get("server_url") or "",
                "functional_addrs": a.get("functional_addrs") or "",
                "informational_addrs": a.get("informational_addrs") or "",
                "access_token": a.get("access_token"),
                "auth_type": "guest", "auth_uid": uid_s,
                "auth_password": str(a["password"]),
                "release_version": "OB55", "client_version": "1.132.21",
                "aes_ak": ak_val, "iv_i": iv_val, "server_time": st_val,
            }
            if entry.get("access_token"):
                cache_set(uid_s, entry)

        _prog(f"[LAUNCH] Starting {len(accounts)} bot workers...")
        for i, a in enumerate(accounts):
            uid_s = str(a["uid"])
            acc_id_s = str(a.get("account_id") or uid_s)
            bot_state.register_account(
                uid=acc_id_s,
                nickname=str(a.get("name") or a.get("nickname") or "Ꭲᴀɴʙɪʀ_¹₂³₄⁵"),
                region=region, level=int(a.get("level", 2) or 2),
                exp=int(a.get("exp", 48) or 48), likes=0,
                token=a.get("jwt_token") or a.get("token"),
                auth_uid=uid_s, group_id=gid, clan_id=str(clan_id),
            )
            bot_state.update_status(acc_id_s, "CONNECTING", 0)
            task = asyncio.create_task(account_loop_guest(
                uid_s, a["password"], region_override=region,
                clan_override=clan_id, group_id=gid
            ))
            bot_state.account_workers[uid_s] = task
            _prog(f"   [OK] Bot {i+1}/{len(accounts)} active (UID: {a['uid']})")

        bot_state.create_meta["stage_text"] = f"Group ready · {len(accounts)}/{count} bots live!"
        _prog(f"[READY] All {len(accounts)} bots live & matchmaking")
        return accounts

    except Exception as e:
        _prog(f"[ERR] Squad creation failed: {e}")
        return []
    finally:
        bot_state.creating = False
        bot_state.create_meta["active"] = False
