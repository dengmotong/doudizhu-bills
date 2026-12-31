"""回放数据包解析、规范化与账单自动匹配。

支持三种上传形态（格式名 ``dzz-replay``，版本 1）：

1. 单文件 JSON（``.json``，也支持 ``.json.gz``）：``{ format, version, sessions: [...] }``
2. ZIP（推荐，便于增量）：``manifest.json`` + ``sessions/<session_key>.json`` +
   ``rounds/<session_key>/<roundId>.json``
3. ZIP（兼容）：``sessions/*.json`` 每个文件是单场 bundle（内含 ``rounds``）

对局编号约定：
- 场次：``session_key = f"{match_id}_{match_start_time}"``，与抓取目录同名。
- 单局：``round_id`` 即服务器 ``dwRoundID``，在一场 session 内唯一。
"""
from __future__ import annotations

import gzip
import io
import json
import zipfile
from datetime import datetime, timedelta, timezone

FORMAT_NAME = "dzz-replay"
FORMAT_VERSION = 1
MAX_SESSIONS = 500
MAX_ROUNDS = 8000
MAX_UNCOMPRESSED_BYTES = 200 * 1024 * 1024
LOCAL_TZ = timezone(timedelta(hours=8))


class ReplayFormatError(ValueError):
    """上传内容不是合法的回放数据包。"""


# ---------------------------------------------------------------------------
# 基础类型转换
# ---------------------------------------------------------------------------
def _as_int(value, default=None):
    if value is None or value == "":
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return default


def _as_float(value, default=0.0):
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return default


def _pick(d: dict, *keys, default=None):
    for key in keys:
        if key in d and d[key] is not None:
            return d[key]
    return default


# ---------------------------------------------------------------------------
# 场次 / 单局规范化
# ---------------------------------------------------------------------------
def normalize_player(player: dict) -> dict:
    if not isinstance(player, dict):
        return {}
    nickname = _pick(player, "nickname", "nick", "jjNickname", "jj_nickname", default="") or ""
    jj_nickname = _pick(player, "jjNickname", "jj_nickname", "nickname", "nick", default="") or ""
    return {
        "nickname": nickname,
        "user_id": _as_int(_pick(player, "user_id", "userId", "id")),
        "figure_id": _pick(player, "figure_id", "figureId", "figure", default="") or "",
        "win_game_count": _as_int(_pick(player, "win_game_count", "winGameCount"), 0),
        "total_match_score": _as_float(_pick(player, "total_match_score", "totalMatchScore"), 0.0),
        "jj_nickname": jj_nickname,
    }


def normalize_session(raw: dict, names: dict | None = None) -> dict:
    if not isinstance(raw, dict):
        raise ReplayFormatError("sessions 中存在非对象元素")
    names = names or {}

    match_id = _as_int(_pick(raw, "match_id", "matchId", "match"))
    start_time = _as_int(_pick(raw, "match_start_time", "matchStartTime", "start_time"))
    session_key = _pick(raw, "session_key", "key")
    if not session_key:
        if match_id is None or start_time is None:
            raise ReplayFormatError("场次缺少 session_key，且无法用 match_id + match_start_time 推导")
        session_key = f"{match_id}_{start_time}"
    session_key = str(session_key)

    players = []
    for p in raw.get("players") or []:
        np = normalize_player(p)
        if not np:
            continue
        jj = np.get("jj_nickname") or ""
        if jj in names:
            np["nickname"] = names[jj]
        elif np.get("nickname") in names:
            np["nickname"] = names[np["nickname"]]
        players.append(np)

    rounds = raw.get("rounds")
    if rounds is None:
        rounds = raw.get("round_ids") or []

    return {
        "session_key": session_key,
        "match_id": match_id,
        "tourney_id": _as_int(_pick(raw, "tourney_id", "tourneyId", "tourney")),
        "stage_id": _as_int(_pick(raw, "stage_id", "stageId", "stage")),
        "product_id": _as_int(_pick(raw, "product_id", "productId")),
        "game_id": _as_int(_pick(raw, "game_id", "gameId", "gameid")),
        "match_name": _pick(raw, "match_name", "matchName", "title", default="") or "",
        "match_start_time": start_time,
        "match_end_time": _as_int(_pick(raw, "match_end_time", "matchEndTime")),
        "players": players,
        "rounds": rounds,
        "source": _pick(raw, "source", default="upload") or "upload",
    }


def normalize_round(raw: dict, session: dict, names: dict | None = None) -> dict:
    if not isinstance(raw, dict):
        raise ReplayFormatError("rounds 中存在非对象元素")
    names = names or {}
    data = dict(raw)
    round_id = _as_int(_pick(data, "roundId", "round_id", "id"))
    if round_id is None:
        raise ReplayFormatError("单局缺少 roundId")

    data["roundId"] = round_id
    data["time"] = _as_int(_pick(data, "time", "start_time", "startTime"))
    data["match"] = _as_int(_pick(data, "match", "matchId", "match_id"), session.get("match_id"))
    data["tourney"] = _as_int(_pick(data, "tourney", "tourneyId", "tourney_id"), session.get("tourney_id"))
    data["stage"] = _as_int(_pick(data, "stage", "stageId", "stage_id"), session.get("stage_id"))
    data["gameid"] = _as_int(_pick(data, "gameid", "gameId", "game_id"), session.get("game_id"))
    data.setdefault("title", session.get("match_name") or "")

    # 手牌 key 统一为字符串座位号
    hands = data.get("hands")
    if isinstance(hands, dict):
        data["hands"] = {str(k): v for k, v in hands.items()}

    # 单局玩家昵称也套用同名映射
    players = data.get("players")
    if isinstance(players, list):
        fixed = []
        for p in players:
            if not isinstance(p, dict):
                fixed.append(p)
                continue
            p = dict(p)
            jj = _pick(p, "jjNick", "jj_nickname", "nickname", "nick")
            if jj in names:
                p["nick"] = names[jj]
            elif p.get("nick") in names:
                p["nick"] = names[p["nick"]]
            fixed.append(p)
        data["players"] = fixed

    return data


# ---------------------------------------------------------------------------
# 包解析
# ---------------------------------------------------------------------------
def _decode_json(data: bytes):
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ReplayFormatError("文件不是 UTF-8 文本") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ReplayFormatError(f"JSON 解析失败：第 {exc.lineno} 行 {exc.msg}") from exc


def _round_from_manifest_id(rid, sess: dict, zf_map: dict, names: dict) -> dict:
    key = sess["session_key"]
    rid_int = _as_int(rid)
    candidates = [
        f"rounds/{key}/{rid_int}.json",
        f"rounds/{key}/{rid}.json",
        f"rounds/{rid_int}.json",
    ]
    for path in candidates:
        blob = zf_map.get(path)
        if blob is not None:
            return normalize_round(_decode_json(blob), sess, names)
    raise ReplayFormatError(f"ZIP 中缺少单局文件 rounds/{key}/{rid_int}.json")


def _parse_sessions_payload(payload, names: dict) -> list[dict]:
    """把单个 JSON 对象展开成 session 列表（不保证 rounds 已解析）。"""
    if isinstance(payload, list):
        return [normalize_session(x, names) for x in payload]
    if not isinstance(payload, dict):
        raise ReplayFormatError("JSON 根节点必须是对象或数组")

    if isinstance(payload.get("sessions"), list):
        local_names = payload.get("names") if isinstance(payload.get("names"), dict) else names
        return [normalize_session(x, local_names) for x in payload["sessions"]]

    # 单场包裹：{session: {...}, rounds: [...]}
    if isinstance(payload.get("session"), dict):
        merged = dict(payload["session"])
        if "rounds" not in merged and "rounds" in payload:
            merged["rounds"] = payload["rounds"]
        return [normalize_session(merged, names)]

    # 单场直出：{session_key: ..., rounds: [...]}
    if "session_key" in payload or ("rounds" in payload and ("match_id" in payload or "matchId" in payload)):
        return [normalize_session(payload, names)]

    raise ReplayFormatError("JSON 中没有 sessions / session 数据")


def _parse_json_bytes(data: bytes) -> dict:
    payload = _decode_json(data)
    names = {}
    if isinstance(payload, dict) and isinstance(payload.get("names"), dict):
        names = payload["names"]
    sessions = _parse_sessions_payload(payload, names)
    meta = {
        "format": payload.get("format") if isinstance(payload, dict) else FORMAT_NAME,
        "version": payload.get("version") if isinstance(payload, dict) else FORMAT_VERSION,
        "exported_at": payload.get("exported_at") if isinstance(payload, dict) else None,
        "names": names,
    }
    return {"meta": meta, "sessions": sessions, "names": names}


def _parse_zip_bytes(data: bytes) -> dict:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ReplayFormatError("ZIP 文件损坏或不是有效压缩包") from exc

    with zf:
        names = zf.namelist()
        total = sum(info.file_size for info in zf.infolist())
        if total > MAX_UNCOMPRESSED_BYTES:
            raise ReplayFormatError("ZIP 解压后体积过大")
        zf_map = {}
        for info in zf.infolist():
            if info.is_dir():
                continue
            norm = info.filename.replace("\\", "/")
            while norm.startswith("./"):
                norm = norm[2:]
            if norm.startswith("/") or ".." in norm.split("/"):
                raise ReplayFormatError("ZIP 中包含非法路径")
            zf_map[norm] = zf.read(info)

        meta = {"format": FORMAT_NAME, "version": FORMAT_VERSION, "exported_at": None, "names": {}}
        manifest_blob = zf_map.get("manifest.json")
        if manifest_blob is not None:
            manifest = _decode_json(manifest_blob)
            if not isinstance(manifest, dict):
                raise ReplayFormatError("manifest.json 根节点必须是对象")
            names = manifest.get("names") if isinstance(manifest.get("names"), dict) else {}
            meta.update({
                "format": manifest.get("format", FORMAT_NAME),
                "version": manifest.get("version", FORMAT_VERSION),
                "exported_at": manifest.get("exported_at"),
                "names": names,
            })
            raw_sessions = manifest.get("sessions")
            if not isinstance(raw_sessions, list):
                raise ReplayFormatError("manifest.json 缺少 sessions 数组")
            sessions = []
            for raw in raw_sessions:
                sess = normalize_session(raw, names)
                raw_rounds = raw.get("rounds")
                if isinstance(raw_rounds, list) and raw_rounds and isinstance(raw_rounds[0], dict):
                    sess["rounds"] = [normalize_round(r, sess, names) for r in raw_rounds]
                else:
                    ids = raw.get("round_ids")
                    if ids is None:
                        ids = raw_rounds or []
                    sess["rounds"] = [
                        _round_from_manifest_id(rid, sess, zf_map, names) for rid in ids
                    ]
                sessions.append(sess)
            return {"meta": meta, "sessions": sessions, "names": names}

        # 没有 manifest：兼容 sessions/*.json 单场文件
        sessions = []
        for path, blob in sorted(zf_map.items()):
            if not path.endswith(".json"):
                continue
            if path.startswith("rounds/"):
                continue
            parsed = _parse_json_bytes(blob)
            for sess in parsed["sessions"]:
                raw_rounds = sess.get("rounds") or []
                if raw_rounds and isinstance(raw_rounds[0], dict):
                    sess["rounds"] = [normalize_round(r, sess, names) for r in raw_rounds]
                else:
                    raise ReplayFormatError(
                        f"ZIP 中的 {path} 没有内联单局数据；请使用 manifest.json + rounds/ 结构"
                    )
                sessions.append(sess)
        if not sessions:
            raise ReplayFormatError("ZIP 中没有找到 manifest.json 或 sessions/*.json")
        return {"meta": meta, "sessions": sessions, "names": names}


def parse_bundle_bytes(data: bytes, filename: str = "") -> dict:
    """解析上传的 JSON / JSON.GZ / ZIP，返回 {meta, sessions, names}。"""
    if not data:
        raise ReplayFormatError("上传文件为空")
    if data[:2] == b"\x1f\x8b":
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(data)) as gz:
                data = gz.read(MAX_UNCOMPRESSED_BYTES + 1)
        except OSError as exc:
            raise ReplayFormatError("gzip 解压失败") from exc
        if len(data) > MAX_UNCOMPRESSED_BYTES:
            raise ReplayFormatError("gzip 解压后体积过大")
    if data[:4] == b"PK\x03\x04":
        parsed = _parse_zip_bytes(data)
    else:
        parsed = _parse_json_bytes(data)

    sessions = parsed["sessions"]
    if not sessions:
        raise ReplayFormatError("数据包中没有场次")
    if len(sessions) > MAX_SESSIONS:
        raise ReplayFormatError(f"单次最多上传 {MAX_SESSIONS} 场")

    total_rounds = 0
    seen_keys = set()
    for sess in sessions:
        key = sess["session_key"]
        if key in seen_keys:
            raise ReplayFormatError(f"数据包中 session_key 重复：{key}")
        seen_keys.add(key)
        rounds = sess.get("rounds")
        if not isinstance(rounds, list) or not rounds:
            raise ReplayFormatError(f"场次 {key} 没有任何单局")
        corrected = []
        seen_rounds = set()
        for rnd in rounds:
            if not isinstance(rnd, dict):
                raise ReplayFormatError(f"场次 {key} 的单局数据必须是对象")
            rnd = normalize_round(rnd, sess, parsed["names"])
            rid = rnd.get("roundId")
            if rid in seen_rounds:
                raise ReplayFormatError(f"场次 {key} 中 roundId 重复：{rid}")
            seen_rounds.add(rid)
            corrected.append(rnd)
        sess["rounds"] = corrected
        total_rounds += len(corrected)
    if total_rounds > MAX_ROUNDS:
        raise ReplayFormatError(f"单次最多上传 {MAX_ROUNDS} 局")
    return parsed


# ---------------------------------------------------------------------------
# 与账单场次自动匹配
# ---------------------------------------------------------------------------
def _score_vector(players: list[dict]) -> list[float]:
    return sorted(_as_float(p.get("total_match_score")) for p in players)


def _parse_db_dt(game_date: str, game_time: str) -> datetime | None:
    game_time = (game_time or "").strip() or "00:00"
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(f"{game_date} {game_time}", fmt)
        except ValueError:
            continue
    return None


def session_local_dt(session: dict) -> datetime | None:
    ts = session.get("match_start_time")
    if ts is None:
        return None
    return datetime.fromtimestamp(int(ts), tz=LOCAL_TZ).replace(tzinfo=None)


def landlord_seat_from_actions(actions: list[dict] | None) -> int | None:
    """按叫分最高者确定地主座位；没有有效叫分返回 None。"""
    best_seat = None
    best_bid = 0
    for action in actions or []:
        if not isinstance(action, dict) or action.get("t") != "bid":
            continue
        try:
            value = int(action.get("v") or 0)
        except (TypeError, ValueError):
            continue
        if value > best_bid:
            seat = _as_int(action.get("s"))
            if seat is None:
                continue
            best_bid = value
            best_seat = seat
    return best_seat if best_bid > 0 else None


def compute_role_stats(rounds: list[dict] | None, session: dict) -> dict[str, dict]:
    """统计每位玩家在回放中的地主/农民盘数与胜盘。

    每局以叫分最高者为地主，地主得分为正算地主胜，为负算农民胜；
    无法判定地主或缺少结算的局不计入统计。返回 ``{玩家名: {...}}``。
    """
    players = session.get("players") or []
    stats: dict[str, dict] = {}
    name_by_uid: dict[int, str] = {}
    name_by_nick: dict[str, str] = {}
    for p in players:
        if not isinstance(p, dict):
            continue
        name = str(p.get("nickname") or "").strip()
        if not name:
            continue
        stats.setdefault(name, {
            "landlord_count": 0,
            "landlord_win": 0,
            "farmer_count": 0,
            "farmer_win": 0,
        })
        uid = _as_int(p.get("user_id"))
        if uid is not None:
            name_by_uid[uid] = name
        for key in ("nickname", "jj_nickname"):
            value = p.get(key)
            if value:
                name_by_nick[str(value).strip()] = name
    if not stats:
        return stats

    for rnd in rounds or []:
        if not isinstance(rnd, dict):
            continue
        landlord = landlord_seat_from_actions(rnd.get("actions") or [])
        if landlord is None:
            continue
        results: dict[int, float] = {}
        for row in rnd.get("results") or []:
            if not isinstance(row, dict):
                continue
            seat = _as_int(row.get("seat"))
            if seat is not None:
                results[seat] = _as_float(row.get("score"), 0.0)
        landlord_score = results.get(landlord)
        if landlord_score is None:
            continue
        landlord_won = landlord_score > 0
        farmers_won = landlord_score < 0

        seat_names: dict[int, str] = {}
        for p in rnd.get("players") or []:
            if not isinstance(p, dict):
                continue
            seat = _as_int(p.get("seat"))
            if seat is None:
                continue
            name = None
            uid = _as_int(_pick(p, "user_id", "userId", "id"))
            if uid is not None:
                name = name_by_uid.get(uid)
            if name is None:
                for key in ("nick", "nickname", "jjNick", "jjNickname", "jj_nickname"):
                    value = p.get(key)
                    if value is None:
                        continue
                    matched = name_by_nick.get(str(value).strip())
                    if matched:
                        name = matched
                        break
            if name is None:
                continue
            seat_names[seat] = name

        for seat, name in seat_names.items():
            st = stats[name]
            if seat == landlord:
                st["landlord_count"] += 1
                if landlord_won:
                    st["landlord_win"] += 1
            else:
                st["farmer_count"] += 1
                if farmers_won:
                    st["farmer_win"] += 1
    return stats


def build_game_session_payload(
    session: dict,
    fallback_date: str,
    rounds: list[dict] | None = None,
) -> dict:
    """从回放场次提取新建账单对局所需的日期/时间/玩家得分。

    回放里的玩家昵称已经过 ``names`` 映射，直接作为本地玩家名使用；
    同名玩家会累加得分。得分合计必须为零（误差 < 0.01）。
    同时按回放逐局统计每位玩家的地主/农民盘数与胜盘。
    """
    dt = session_local_dt(session)
    game_date = dt.strftime("%Y-%m-%d") if dt else fallback_date
    game_time = dt.strftime("%H:%M") if dt else ""

    players = []
    by_name: dict[str, dict] = {}
    for raw in session.get("players") or []:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("nickname") or "").strip()
        if not name:
            continue
        score = _as_float(raw.get("total_match_score"), 0.0)
        if name in by_name:
            by_name[name]["win_points"] = round(by_name[name]["win_points"] + score, 2)
        else:
            entry = {"name": name, "win_points": score}
            by_name[name] = entry
            players.append(entry)

    if not players:
        raise ReplayFormatError("回放场次缺少玩家得分，无法新建对局")
    total = round(sum(p["win_points"] for p in players), 2)
    if abs(total) >= 0.01:
        raise ReplayFormatError(f"回放玩家得分合计必须为 0，当前为 {total:+.2f}")

    role_stats = compute_role_stats(rounds, session)
    for p in players:
        st = role_stats.get(p["name"]) or {}
        p.update({
            "landlord_count": int(st.get("landlord_count", 0)),
            "landlord_win": int(st.get("landlord_win", 0)),
            "farmer_count": int(st.get("farmer_count", 0)),
            "farmer_win": int(st.get("farmer_win", 0)),
        })

    return {
        "game_date": game_date,
        "game_time": game_time,
        "players": players,
    }


def score_group_candidates(session: dict, groups: list[dict]) -> list[dict]:
    """给每个账单场次打分；分数越高越可能是同一场。"""
    target = _score_vector(session.get("players") or [])
    if not target:
        return []
    start_dt = session_local_dt(session)
    target_names = {p.get("nickname") for p in (session.get("players") or []) if p.get("nickname")}

    out = []
    for group in groups:
        gs = group.get("session") or {}
        bills = group.get("bills") or []
        if not bills:
            continue
        db_scores = sorted(_as_float(b.get("win_points")) for b in bills)
        if len(db_scores) != len(target) or any(abs(a - b) > 0.01 for a, b in zip(db_scores, target)):
            continue

        end_dt = _parse_db_dt(gs.get("game_date") or "", gs.get("game_time") or "")
        diff_min = None
        if start_dt and end_dt:
            diff_min = (end_dt - start_dt).total_seconds() / 60.0
            # 一局好友房通常 5~150 分钟；界面时间是结束时间
            if diff_min < -10 or diff_min > 180:
                continue

        db_names = {b.get("player_name") for b in bills}
        overlap = len(db_names & target_names)
        time_penalty = 0.0 if diff_min is None else abs(diff_min - 40.0)
        out.append({
            "game_session_id": gs.get("id"),
            "game_date": gs.get("game_date"),
            "game_time": gs.get("game_time"),
            "settled": gs.get("settled"),
            "bills": bills,
            "score_match": True,
            "name_overlap": overlap,
            "delta_minutes": round(diff_min, 1) if diff_min is not None else None,
            "score": (overlap * 100) - time_penalty,
        })
    out.sort(key=lambda x: (-x["score"], -x["name_overlap"]))
    return out


def find_best_match(session: dict, groups: list[dict]) -> dict | None:
    """返回最佳候选；若前两名分数完全一致则视为歧义，返回 None。"""
    candidates = score_group_candidates(session, groups)
    if not candidates:
        return None
    best = candidates[0]
    if len(candidates) > 1 and abs(candidates[1]["score"] - best["score"]) < 0.01:
        return None
    # 时间差明显不合理时不要自动关联，交给人工
    if best.get("delta_minutes") is not None and not (-5 <= best["delta_minutes"] <= 150):
        return None
    return best
