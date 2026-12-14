# -*- coding: utf-8 -*-
from crypto_utils import create_proto, create_packet

_BRR_14_1 = "08FBA33B0522052002041B0222220007000C00010004000547E265AE1080779546762514110104076fa2e8770e748c3f6a68ed75000000ff08080500cacfa16d"
_BRR_14_3 = "0107090a0b120f19202729"
_BRR_14_7 = "1002"
_BRR_14_11 = "0362625351"


def _br_prefix(region="BD"):
    reg = str(region or "BD").upper()
    if reg == "IND": return "0514"
    if reg == "BD": return "0519"
    return "0515"


def create_team(key, iv, game_version="1.132.21", region="BD"):
    reg = str(region or "BD").upper()
    fields = {
        1: 1,
        2: {
            2: bytes.fromhex("01"), 3: 1, 4: 3, 5: "en",
            8: [{1: "IDC2", 3: reg}, {1: "IDC3", 3: reg}, {1: "IDC1", 3: reg}],
            9: 2, 10: bytes.fromhex("01090a0b1219202729"),
            11: 1, 13: 1,
            14: {
                1: _BRR_14_1, 2: 181, 3: bytes.fromhex(_BRR_14_3),
                4: "vYY]", 6: 12, 7: bytes.fromhex(_BRR_14_7),
                8: str(game_version or "1.132.21"), 9: 6, 10: 1,
                11: b"\x03" + _BRR_14_11.encode(),
            },
            19: 329, 21: bytes.fromhex("374f521955"),
            24: [{1: 3, 2: 394}, {1: 4, 2: 391}, {1: 5, 2: 192},
                 {1: 29, 2: 204}, {1: 22, 2: 120}, {1: 14, 2: 175}, {1: 21}],
        }
    }
    return create_packet(create_proto(fields).hex(), _br_prefix(reg), key, iv)


def start_match(account_id, key, iv, region="BD"):
    reg = str(region or "BD").upper()
    fields = {1: 9, 2: {1: int(account_id), 7: {1: "IDC3", 2: 410, 3: reg}}}
    return create_packet(create_proto(fields).hex(), _br_prefix(reg), key, iv)


def invite_player(target_uid, key, iv, region="BD"):
    reg = str(region or "BD").upper()
    fields = {1: 2, 2: {1: int(target_uid), 3: {1: "IDC1", 2: 500, 3: reg}}}
    return create_packet(create_proto(fields).hex(), _br_prefix(reg), key, iv)


def accept_invite(target_uid, group_id, key, iv, region="BD"):
    reg = str(region or "BD").upper()
    fields = {1: 3, 2: {1: int(target_uid), 2: str(group_id), 3: {1: "IDC1", 2: 500, 3: reg}}}
    return create_packet(create_proto(fields).hex(), _br_prefix(reg), key, iv)


def ready_for_game(uid, key, iv, region="BD"):
    reg = str(region or "BD").upper()
    fields = {1: 5, 2: {1: int(uid), 2: 1, 3: {1: "IDC1", 2: 500, 3: reg}}}
    return create_packet(create_proto(fields).hex(), _br_prefix(reg), key, iv)
