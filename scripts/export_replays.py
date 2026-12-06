#!/usr/bin/env python3
"""把 round_data/ 抓取产物导出为账单系统可上传的回放数据包。

用法：
    .venv/bin/python scripts/export_replays.py \
        --source round_data --out round_data/export \
        --live-url http://192.168.1.110:8501

局序以 sessions.json 的 roundIndex 为准（index.json 旧版按 roundId 排序，会打乱局序）。

输出：
    export/all.zip / all.json                     全部场次
    export/matched.zip / matched.json             已上传得分、可关联的场次
    export/pending.zip / pending.json             尚无得分数据的场次（供测试上传）
    export/pending_sessions/<session_key>.json    每场一个单文件包
    export/manifest.json                          本次导出摘要
"""
from __future__ import annotations

import argparse
import datetime
import json
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.replays import find_best_match  # noqa: E402

FORMAT_NAME = "dzz-replay"
FORMAT_VERSION = 1


def _now_iso() -> str:
    tz = datetime.timezone(datetime.timedelta(hours=8))
    return datetime.datetime.now(tz).isoformat(timespec="seconds")


def _load_names(source: Path) -> dict:
    path = source / "names.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _apply_names_to_round(round_data: dict, names: dict) -> dict:
    players = round_data.get("players")
    if not isinstance(players, list):
        return round_data
    fixed = []
    for p in players:
        if not isinstance(p, dict):
            fixed.append(p)
            continue
        p = dict(p)
        jj = p.get("jjNick") or p.get("jjNickname") or p.get("nick") or ""
        if jj in names:
            p["nick"] = names[jj]
        elif p.get("nick") in names:
            p["nick"] = names[p["nick"]]
        fixed.append(p)
    out = dict(round_data)
    out["players"] = fixed
    return out


def load_round_order(source: Path) -> dict[str, list[int]]:
    """从 sessions.json 读取权威的 roundIndex 顺序。

    index.json 是旧版 parse_replay.py 生成的，里面的 rounds 按 roundId 排序，
    而 JJ 的 roundId 并非单调递增（一局结束后可能回到小号），直接用会把
    局序打乱。sessions.json 保留了 detail XML 的 dwRoundIndex，必须以它为准。
    """
    path = source / "sessions.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out: dict[str, list[int]] = {}
    for session in data if isinstance(data, list) else []:
        try:
            key = f"{session['matchId']}_{session['matchStartTime']}"
        except KeyError:
            continue
        rounds = sorted(
            session.get("rounds") or [],
            key=lambda r: (r.get("roundIndex") is None, r.get("roundIndex") or 0, r.get("roundId") or 0),
        )
        out[key] = [r["roundId"] for r in rounds if r.get("roundId") is not None]
    return out


def load_sessions(source: Path) -> list[dict]:
    index_path = source / "index.json"
    if not index_path.exists():
        raise SystemExit(f"缺少 {index_path}")
    index = json.loads(index_path.read_text(encoding="utf-8"))
    names = _load_names(source)
    round_order = load_round_order(source)
    sessions = []
    warnings = []

    for entry in sorted(index, key=lambda x: x.get("session", {}).get("matchStartTime", 0)):
        key = entry.get("key")
        session = entry.get("session") or {}
        if not key:
            warnings.append("跳过缺少 key 的场次")
            continue
        players = []
        for p in session.get("players") or []:
            jj = p.get("jjNickname") or p.get("nickname") or ""
            nickname = names.get(jj) or names.get(p.get("nickname")) or p.get("nickname") or jj
            players.append({
                "nickname": nickname,
                "user_id": p.get("userId"),
                "figure_id": p.get("figureId"),
                "win_game_count": p.get("winGameCount", 0),
                "total_match_score": p.get("totalMatchScore", 0),
                "jj_nickname": jj,
            })

        entry_rounds = list(entry.get("rounds") or [])
        order = round_order.get(key) or []
        if order:
            wanted = set(entry_rounds)
            ordered = [rid for rid in order if rid in wanted]
            ordered_set = set(ordered)
            ordered += [rid for rid in entry_rounds if rid not in ordered_set]
        else:
            ordered = entry_rounds
            warnings.append(f"{key}: sessions.json 中没有 roundIndex，退回 index.json 顺序")

        rounds = []
        for rid in ordered:
            round_path = source / "parsed" / key / f"{rid}.json"
            if not round_path.exists():
                warnings.append(f"{key}: 缺少单局文件 {round_path}")
                continue
            try:
                round_data = json.loads(round_path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                warnings.append(f"{key}/{rid}: 读取失败 {exc}")
                continue
            round_data.setdefault("roundId", rid)
            round_data.setdefault("match", session.get("matchId"))
            round_data.setdefault("tourney", session.get("tourneyId"))
            round_data.setdefault("stage", session.get("stageId"))
            round_data.setdefault("gameid", session.get("gameId"))
            round_data.setdefault("title", session.get("matchName") or "")
            rounds.append(_apply_names_to_round(round_data, names))

        if not rounds:
            warnings.append(f"{key}: 没有可用单局，跳过")
            continue

        sessions.append({
            "session_key": key,
            "match_id": session.get("matchId"),
            "tourney_id": session.get("tourneyId"),
            "stage_id": session.get("stageId"),
            "product_id": session.get("productId"),
            "game_id": session.get("gameId"),
            "match_name": session.get("matchName") or "",
            "match_start_time": session.get("matchStartTime"),
            "players": players,
            "rounds": rounds,
        })

    for warning in warnings:
        print(f"[warn] {warning}", file=sys.stderr)
    return sessions


def _session_meta(session: dict) -> dict:
    return {
        "session_key": session["session_key"],
        "match_id": session.get("match_id"),
        "tourney_id": session.get("tourney_id"),
        "stage_id": session.get("stage_id"),
        "product_id": session.get("product_id"),
        "game_id": session.get("game_id"),
        "match_name": session.get("match_name") or "",
        "match_start_time": session.get("match_start_time"),
        "match_end_time": session.get("match_end_time"),
        "players": session.get("players") or [],
        "round_ids": [r.get("roundId") for r in session.get("rounds") or []],
    }


def write_json_bundle(path: Path, sessions: list[dict], names: dict):
    payload = {
        "format": FORMAT_NAME,
        "version": FORMAT_VERSION,
        "exported_at": _now_iso(),
        "source": "wechat-jj",
        "names": names,
        "sessions": sessions,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")


def write_zip_bundle(path: Path, sessions: list[dict], names: dict):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        manifest = {
            "format": FORMAT_NAME,
            "version": FORMAT_VERSION,
            "exported_at": _now_iso(),
            "source": "wechat-jj",
            "names": names,
            "sessions": [_session_meta(s) for s in sessions],
        }
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
        for session in sessions:
            key = session["session_key"]
            zf.writestr(
                f"sessions/{key}.json",
                json.dumps(_session_meta(session), ensure_ascii=False, indent=1),
            )
            for round_data in session.get("rounds") or []:
                rid = round_data.get("roundId")
                zf.writestr(
                    f"rounds/{key}/{rid}.json",
                    json.dumps(round_data, ensure_ascii=False),
                )


def fetch_live_sessions(live_url: str) -> list[dict]:
    url = live_url.rstrip("/") + "/api/sessions"
    with urllib.request.urlopen(url, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def load_match_file(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit("match-file 必须是 {session_key: game_session_id} 或 {session_key: {...}}")
    out = {}
    for key, value in data.items():
        if isinstance(value, dict):
            gid = value.get("game_session_id")
        else:
            gid = value
        if gid is not None:
            out[key] = int(gid)
    return out


def split_sessions(sessions: list[dict], live_url: str | None, match_file: Path | None):
    """返回 (matched_sessions, pending_sessions, match_info)。"""
    if match_file:
        manual = load_match_file(match_file)
        matched = [s for s in sessions if s["session_key"] in manual]
        pending = [s for s in sessions if s["session_key"] not in manual]
        info = {s["session_key"]: {"game_session_id": manual[s["session_key"]], "source": "match-file"}
                for s in matched}
        return matched, pending, info

    if not live_url:
        return [], list(sessions), {}

    groups = fetch_live_sessions(live_url)
    groups = [g for g in groups if (g.get("session") or {}).get("id") is not None]
    matched, pending, info = [], [], {}
    for session in sessions:
        probe = {
            "players": session.get("players") or [],
            "match_start_time": session.get("match_start_time"),
        }
        best = find_best_match(probe, groups)
        if best:
            matched.append(session)
            info[session["session_key"]] = {
                "game_session_id": best["game_session_id"],
                "game_date": best.get("game_date"),
                "game_time": best.get("game_time"),
                "delta_minutes": best.get("delta_minutes"),
                "source": "live-auto",
            }
        else:
            pending.append(session)
    return matched, pending, info


def write_set(out: Path, name: str, sessions: list[dict], names: dict, formats: set[str]):
    if not sessions:
        # 清理上一次运行留下的旧文件，避免 manifest 说 0 场但目录里还有旧包
        for ext in formats:
            (out / f"{name}.{ext}").unlink(missing_ok=True)
        return
    if "zip" in formats:
        write_zip_bundle(out / f"{name}.zip", sessions, names)
    if "json" in formats:
        write_json_bundle(out / f"{name}.json", sessions, names)


def main():
    parser = argparse.ArgumentParser(description="导出回放数据包")
    parser.add_argument("--source", default=str(ROOT / "round_data"))
    parser.add_argument("--out", default=str(ROOT / "round_data" / "export"))
    parser.add_argument("--live-url", default="", help="账单系统地址，用于自动区分已/未上传得分的场次")
    parser.add_argument("--match-file", default="", help="手工映射 JSON：{session_key: game_session_id}")
    parser.add_argument("--formats", default="zip,json", help="zip,json 组合")
    parser.add_argument("--no-split", action="store_true", help="只导出 all.*，不做已/未匹配拆分")
    args = parser.parse_args()

    source = Path(args.source).resolve()
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    formats = {x.strip() for x in args.formats.split(",") if x.strip()}

    sessions = load_sessions(source)
    names = _load_names(source)
    print(f"载入 {len(sessions)} 场 / {sum(len(s['rounds']) for s in sessions)} 局")

    write_set(out, "all", sessions, names, formats)

    manifest = {
        "exported_at": _now_iso(),
        "format": FORMAT_NAME,
        "version": FORMAT_VERSION,
        "source": str(source),
        "sessions": len(sessions),
        "rounds": sum(len(s["rounds"]) for s in sessions),
    }

    if not args.no_split:
        match_file = Path(args.match_file).resolve() if args.match_file else None
        matched, pending, info = split_sessions(sessions, args.live_url or None, match_file)
        write_set(out, "matched", matched, names, formats)
        write_set(out, "pending", pending, names, formats)

        pending_dir = out / "pending_sessions"
        pending_dir.mkdir(exist_ok=True)
        for old in pending_dir.glob("*.json"):
            old.unlink()
        for session in pending:
            payload = {
                "format": FORMAT_NAME,
                "version": FORMAT_VERSION,
                "exported_at": _now_iso(),
                "source": "wechat-jj",
                "names": names,
                "sessions": [session],
            }
            (pending_dir / f"{session['session_key']}.json").write_text(
                json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
            )

        matched_dir = out / "matched_sessions"
        matched_dir.mkdir(exist_ok=True)
        for old in matched_dir.glob("*.json"):
            old.unlink()
        for session in matched:
            payload = {
                "format": FORMAT_NAME,
                "version": FORMAT_VERSION,
                "exported_at": _now_iso(),
                "source": "wechat-jj",
                "names": names,
                "sessions": [session],
            }
            (matched_dir / f"{session['session_key']}.json").write_text(
                json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
            )

        manifest.update({
            "matched": len(matched),
            "pending": len(pending),
            "matched_rounds": sum(len(s["rounds"]) for s in matched),
            "pending_rounds": sum(len(s["rounds"]) for s in pending),
            "matches": info,
        })
        print(f"已上传得分（自动/手工匹配）：{len(matched)} 场")
        print(f"尚无得分数据（待测试上传）：{len(pending)} 场")
        for key, m in info.items():
            print(f"  {key} -> game_session_id={m['game_session_id']} ({m.get('game_date')} {m.get('game_time')})")

    manifest["files"] = sorted(p.name for p in out.iterdir() if p.is_file())
    (out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(f"输出目录：{out}")


if __name__ == "__main__":
    main()
