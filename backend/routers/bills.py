import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi import File, UploadFile
from fastapi.responses import FileResponse

from .. import database
from ..config import IMAGES_DIR
from ..schemas import BillUpdate, SessionUpdate
from ..utils import normalize_date

router = APIRouter(prefix="/api", tags=["bills"])

MAX_SESSION_IMAGE_BYTES = 20 * 1024 * 1024


@router.get("/sessions")
def list_sessions():
    """按局分组返回所有账单（含零散账单）。"""
    return database.get_bills_grouped_by_session()


@router.get("/bills")
def list_bills():
    return database.get_all_bills()


@router.delete("/sessions/{session_id}")
def delete_session(session_id: int):
    database.delete_game_session(session_id)
    return {"ok": True}


@router.put("/sessions/{session_id}")
def update_session(session_id: int, body: SessionUpdate):
    """修改整局的游戏日期/时间，同时同步该局所有账单日期。"""
    try:
        game_date = normalize_date(body.game_date)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"日期格式不正确：{body.game_date}")
    if not game_date:
        raise HTTPException(status_code=400, detail="日期不能为空")
    game_time = (body.game_time or "").strip()
    if not database.update_game_session(session_id, game_date, game_time):
        raise HTTPException(status_code=404, detail="对局不存在")
    return {"ok": True, "game_date": game_date, "game_time": game_time}


@router.post("/sessions/{session_id}/image")
async def upload_session_image(session_id: int, file: UploadFile = File(...)):
    """为整局上传/更换结算截图。"""
    session = database.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="对局不存在")
    data = await file.read(MAX_SESSION_IMAGE_BYTES + 1)
    if not data:
        raise HTTPException(status_code=400, detail="上传文件为空")
    if len(data) > MAX_SESSION_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="图片超过 20MB 限制")
    content_type = (file.content_type or "").lower()
    if content_type and not content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="只能上传图片文件")

    original_name = (file.filename or "image").replace("\\", "/").rsplit("/", 1)[-1]
    original_name = Path(original_name).name.strip() or "image"
    saved_filename = f"{uuid.uuid4().hex[:8]}_{original_name}"
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    with open(IMAGES_DIR / saved_filename, "wb") as fh:
        fh.write(data)

    if not database.update_game_session_image(session_id, saved_filename):
        raise HTTPException(status_code=404, detail="对局不存在")
    return {
        "ok": True,
        "session_id": session_id,
        "image_path": saved_filename,
        "image_url": f"/api/images/{saved_filename}",
    }


@router.put("/bills/{bill_id}")
def update_bill(bill_id: int, body: BillUpdate):
    try:
        game_date = normalize_date(body.game_date)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"日期格式不正确：{body.game_date}")
    if not game_date:
        raise HTTPException(status_code=400, detail="日期不能为空")
    database.update_bill(
        bill_id,
        game_date=game_date,
        player_id=body.player_id,
        win_points=body.win_points,
        landlord_count=body.landlord_count,
        landlord_win=body.landlord_win,
        farmer_count=body.farmer_count,
        farmer_win=body.farmer_win,
        remark=body.remark,
    )
    return {"ok": True}


@router.delete("/bills/{bill_id}")
def delete_bill(bill_id: int):
    database.delete_bill(bill_id)
    return {"ok": True}


@router.get("/images/{filename}")
def serve_image(filename: str):
    """提供已保存的结算截图。"""
    base = IMAGES_DIR.resolve()
    target = (IMAGES_DIR / filename).resolve()
    if not target.is_relative_to(base) or not target.is_file():
        raise HTTPException(status_code=404, detail="图片不存在")
    return FileResponse(target)
