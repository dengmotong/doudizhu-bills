"""回放对局：上传数据包、场次/单局查询、与账单场次关联。"""
from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile

from .. import database, replays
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
        if database.link_replay_session(session["id"], best["game_session_id"], method="auto"):
            matched += 1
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
):
    """上传回放数据包（.json / .json.gz / .zip），幂等写入并自动尝试关联账单。"""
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

        if link_id is not None:
            database.link_replay_session(result["replay_session_id"], link_id, method=link_method)
            linked += 1
        else:
            unlinked += 1
        details.append({
            "session_key": session["session_key"],
            "replay_session_id": result["replay_session_id"],
            "rounds": result["round_count"],
            "created": result["created"],
            "linked_game_session_id": link_id,
        })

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
        "forced_link_game_session_id": forced_link,
        "details": details,
        "summary": database.get_replay_summary(),
    }
