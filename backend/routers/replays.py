"""回放对局：上传数据包、场次/单局查询、与账单场次关联。"""
import json

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile

from .. import database, replays, utils
from ..schemas import ReplayLink

router = APIRouter(prefix="/api/replays", tags=["replays"])

MAX_UPLOAD_BYTES = 80 * 1024 * 1024


@router.get("/summary")
def replay_summary():
    return database.get_replay_summary()


@router.get("/sessions")
def list_replay_sessions(
    linked: str = Query("all", pattern="^(all|linked|unlinked)$"),
    q: str = "",
    limit: int = Query(500, ge=1, le=2000),
):
    linked_flag = {"linked": True, "unlinked": False}.get(linked)
    items = database.list_replay_sessions(linked=linked_flag, q=q)
    return {
        "items": items[:limit],
        "total": len(items),
        "summary": database.get_replay_summary(),
    }


@router.get("/sessions/{replay_id}")
def get_replay_session(replay_id: int):
    session = database.get_replay_session(replay_id)
    if not session:
        raise HTTPException(status_code=404, detail="回放场次不存在")
    session["rounds"] = database.get_replay_rounds_meta(replay_id)
    return session


@router.get("/sessions/{replay_id}/rounds/{round_id}")
def get_replay_round(replay_id: int, round_id: int):
    if not database.get_replay_session(replay_id):
        raise HTTPException(status_code=404, detail="回放场次不存在")
    data = database.get_replay_round(replay_id, round_id)
    if data is None:
        raise HTTPException(status_code=404, detail="单局回放不存在")
    return data


@router.get("/sessions/{replay_id}/candidates")
def replay_link_candidates(replay_id: int):
    """列出可关联的账单场次，按得分与时间接近程度排序。"""
    session = database.get_replay_session(replay_id)
    if not session:
        raise HTTPException(status_code=404, detail="回放场次不存在")
    groups = database.get_all_game_session_groups()
    candidates = replays.score_group_candidates(session, groups)
    return {"items": candidates[:30]}


@router.post("/sessions/{replay_id}/link")
def link_replay(replay_id: int, body: ReplayLink):
    if not database.get_replay_session(replay_id):
        raise HTTPException(status_code=404, detail="回放场次不存在")
    ok = database.link_replay_session(replay_id, body.game_session_id, method="manual")
    if not ok:
        raise HTTPException(status_code=404, detail="账单场次不存在")
    return {"ok": True, "replay_session_id": replay_id, "game_session_id": body.game_session_id}


@router.post("/sessions/{replay_id}/create-game-session")
def create_game_session_from_replay(replay_id: int):
    """用未关联回放的玩家得分新建一条账单对局，并自动关联。"""
    session = database.get_replay_session(replay_id)
    if not session:
        raise HTTPException(status_code=404, detail="回放场次不存在")
    if session.get("game_session_id") is not None:
        raise HTTPException(status_code=400, detail="该回放已关联对局，无需新建")
    try:
        rounds_data = database.get_replay_rounds_data(replay_id)
        payload = replays.build_game_session_payload(
            session, utils.today_str(), rounds=rounds_data
        )
        raw_text = json.dumps({
            "source": "replay",
            "replay_session_id": replay_id,
            "session_key": session["session_key"],
        }, ensure_ascii=False)
        result = database.create_game_session_from_replay(
            replay_id,
            payload["game_date"],
            payload["game_time"],
            payload["players"],
            raw_text=raw_text,
        )
    except replays.ReplayFormatError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {
        "ok": True,
        **result,
        "game_date": payload["game_date"],
        "game_time": payload["game_time"],
    }


@router.post("/unlinked/create-game-sessions")
def create_all_unlinked_game_sessions():
    """一键处理所有未关联回放：先尝试自动关联，关联不上再新建对局。"""
    groups = database.get_all_game_session_groups()
    unlinked = database.get_replay_unlinked_sessions()
    linked = 0
    created = 0
    failed = 0
    details = []

    for item in unlinked:
        replay_id = item["id"]
        fresh = database.get_replay_session(replay_id)
        if not fresh or fresh.get("game_session_id") is not None:
            continue

        best = replays.find_best_match(fresh, groups)
        if best:
            game_session_id = best["game_session_id"]
            if database.link_replay_session(replay_id, game_session_id, method="auto"):
                linked += 1
                details.append({
                    "replay_session_id": replay_id,
                    "session_key": fresh["session_key"],
                    "created": False,
                    "linked_game_session_id": game_session_id,
                })
                # 一个账单场次只匹配一场回放，避免后续回放抢走同一场
                groups = [
                    g for g in groups
                    if (g.get("session") or {}).get("id") != game_session_id
                ]
                continue

        try:
            rounds_data = database.get_replay_rounds_data(replay_id)
            payload = replays.build_game_session_payload(
                fresh, utils.today_str(), rounds=rounds_data
            )
            raw_text = json.dumps({
                "source": "replay",
                "replay_session_id": replay_id,
                "session_key": fresh["session_key"],
            }, ensure_ascii=False)
            result = database.create_game_session_from_replay(
                replay_id,
                payload["game_date"],
                payload["game_time"],
                payload["players"],
                raw_text=raw_text,
            )
            created += 1
            game_session_id = result["game_session_id"]
            details.append({
                "replay_session_id": replay_id,
                "session_key": fresh["session_key"],
                "created": True,
                "linked_game_session_id": game_session_id,
            })
            # 后续回放优先复用刚新建的对局，避免重复新建
            gs = database.get_session(game_session_id)
            if gs:
                groups.append({
                    "session": gs,
                    "bills": database.get_session_bills(game_session_id),
                })
        except (replays.ReplayFormatError, ValueError, LookupError) as exc:
            failed += 1
            details.append({
                "replay_session_id": replay_id,
                "session_key": fresh["session_key"],
                "created": False,
                "error": str(exc),
            })

    return {
        "ok": True,
        "total": len(unlinked),
        "linked": linked,
        "created": created,
        "failed": failed,
        "details": details,
        "summary": database.get_replay_summary(),
    }


@router.delete("/sessions/{replay_id}/link")
def unlink_replay(replay_id: int):
    if not database.get_replay_session(replay_id):
        raise HTTPException(status_code=404, detail="回放场次不存在")
    database.link_replay_session(replay_id, None)
    return {"ok": True}


@router.get("/by-game-session/{game_session_id}")
def replay_by_game_session(game_session_id: int):
    session = database.get_replay_by_game_session(game_session_id)
    if not session:
        raise HTTPException(status_code=404, detail="该账单场次暂无回放")
    return session


@router.get("/map")
def replay_map():
    """账单场次 id -> 回放场次 id 的映射，供账单记录页显示回放入口。"""
    items = database.list_replay_sessions()
    return {
        str(item["game_session_id"]): item["id"]
        for item in items
        if item.get("game_session_id") is not None
    }


@router.post("/rematch")
def rematch():
    groups = database.get_all_game_session_groups()
    matched = 0
    for session in database.get_replay_unlinked_sessions():
        best = replays.find_best_match(session, groups)
        if not best:
            continue
        game_session_id = best["game_session_id"]
        if database.link_replay_session(session["id"], game_session_id, method="auto"):
            matched += 1
            groups = [
                g for g in groups
                if (g.get("session") or {}).get("id") != game_session_id
            ]
    return {"ok": True, "matched": matched}


@router.delete("/sessions/{replay_id}")
def delete_replay_session(replay_id: int):
    if not database.get_replay_session(replay_id):
        raise HTTPException(status_code=404, detail="回放场次不存在")
    database.delete_replay_session(replay_id)
    return {"ok": True}


@router.post("/upload")
async def upload_replays(
    file: UploadFile = File(...),
    auto_link: bool = Form(True),
    link_game_session_id: int | None = Form(None),
    unmatched_action: str = Form("skip"),
):
    """上传回放数据包（.json / .json.gz / .zip），幂等写入并自动尝试关联账单。

    unmatched_action:
    - ``skip``：自动关联失败时暂不关联（默认）
    - ``create``：自动关联失败时用回放玩家得分新建账单对局并关联
    """
    if unmatched_action not in ("skip", "create"):
        raise HTTPException(status_code=400, detail="unmatched_action 只能是 skip 或 create")
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="文件超过 80MB 限制")
    if not data:
        raise HTTPException(status_code=400, detail="上传文件为空")

    try:
        parsed = replays.parse_bundle_bytes(data, file.filename or "")
    except replays.ReplayFormatError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if link_game_session_id is not None and not database.get_session(link_game_session_id):
        raise HTTPException(status_code=404, detail="要关联的账单场次不存在")

    groups = database.get_all_game_session_groups() if auto_link else []
    sessions_created = 0
    sessions_updated = 0
    rounds_created = 0
    rounds_updated = 0
    linked = 0
    unlinked = 0
    created_game_sessions = 0
    create_failed = 0
    details = []
    forced_link = link_game_session_id if len(parsed["sessions"]) == 1 else None

    for session in parsed["sessions"]:
        existing = database.get_replay_session_by_key(session["session_key"])
        link_id = None
        link_method = ""
        if forced_link is not None:
            link_id = forced_link
            link_method = "manual"
        elif existing and existing.get("game_session_id"):
            link_id = existing["game_session_id"]
            link_method = existing.get("link_method") or "auto"
        elif auto_link:
            best = replays.find_best_match(session, groups)
            if best:
                link_id = best["game_session_id"]
                link_method = "auto"

        result = database.upsert_replay_session(session, session["rounds"])
        if result["created"]:
            sessions_created += 1
        else:
            sessions_updated += 1
        rounds_created += result["rounds_created"]
        rounds_updated += result["rounds_updated"]

        created_for_replay = None
        create_error = None
        if link_id is not None:
            database.link_replay_session(result["replay_session_id"], link_id, method=link_method)
            linked += 1
        elif auto_link and unmatched_action == "create":
            try:
                rounds_data = database.get_replay_rounds_data(result["replay_session_id"])
                payload = replays.build_game_session_payload(
                    session, utils.today_str(), rounds=rounds_data
                )
                raw_text = json.dumps({
                    "source": "replay",
                    "replay_session_id": result["replay_session_id"],
                    "session_key": session["session_key"],
                }, ensure_ascii=False)
                created = database.create_game_session_from_replay(
                    result["replay_session_id"],
                    payload["game_date"],
                    payload["game_time"],
                    payload["players"],
                    raw_text=raw_text,
                )
                created_for_replay = created["game_session_id"]
                link_id = created_for_replay
                created_game_sessions += 1
                linked += 1
                # 同一批后续场次也能匹配到刚新建的对局
                gs = database.get_session(created_for_replay)
                if gs:
                    groups.append({
                        "session": gs,
                        "bills": database.get_session_bills(created_for_replay),
                    })
            except (replays.ReplayFormatError, ValueError) as exc:
                create_failed += 1
                create_error = str(exc)
                unlinked += 1
        else:
            unlinked += 1
        detail = {
            "session_key": session["session_key"],
            "replay_session_id": result["replay_session_id"],
            "rounds": result["round_count"],
            "created": result["created"],
            "linked_game_session_id": link_id,
            "created_game_session_id": created_for_replay,
        }
        if create_error:
            detail["create_error"] = create_error
        details.append(detail)

    return {
        "ok": True,
        "format": parsed["meta"].get("format") or replays.FORMAT_NAME,
        "version": parsed["meta"].get("version") or replays.FORMAT_VERSION,
        "sessions_total": len(parsed["sessions"]),
        "sessions_created": sessions_created,
        "sessions_updated": sessions_updated,
        "rounds_created": rounds_created,
        "rounds_updated": rounds_updated,
        "linked": linked,
        "unlinked": unlinked,
        "created_game_sessions": created_game_sessions,
        "create_failed": create_failed,
        "unmatched_action": unmatched_action if auto_link else "skip",
        "forced_link_game_session_id": forced_link,
        "details": details,
        "summary": database.get_replay_summary(),
    }
