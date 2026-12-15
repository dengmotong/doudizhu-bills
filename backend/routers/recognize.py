import json
import re
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from io import BytesIO

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from PIL import Image

from .. import database
from ..config import IMAGES_DIR
from ..llm import apply_win_rates, recognize_bill
from ..utils import merge_duplicate_players, normalize_date, today_str, validate_session_zero

router = APIRouter(prefix="/api", tags=["recognize"])


def parse_filename_datetime(filename: str) -> tuple[str | None, str]:
    """从文件名中解析日期与时间。

    兼容常见的截图命名：
    - ``Screenshot_2024-01-15-14-30-00``
    - ``Snipaste_2026-12-13_20-52-38``
    - ``2024-01-15 14-30-00`` 等
    - ``mmexport<13 位毫秒时间戳>``

    日期优先取文件名中第一个合法日期；没有时间片段时时间返回空字符串。
    """
    m = re.search(
        r"(?<!\d)(\d{4})[-_.](\d{2})[-_.](\d{2})"
        r"(?:[-_ T.](\d{1,2})[-_:.](\d{2})(?:[-_:.](\d{2}))?)?",
        filename,
    )
    if m:
        y, mo, d = int(m[1]), int(m[2]), int(m[3])
        try:
            parsed_date = date(y, mo, d).isoformat()
        except ValueError:
            parsed_date = None
        if parsed_date:
            if m[4] is not None and int(m[4]) < 24 and int(m[5]) < 60:
                return parsed_date, f"{int(m[4]):02d}:{m[5]}"
            return parsed_date, ""

    # 微信导出的图片常以 mmexport + 毫秒时间戳命名
    m = re.search(r"(?<!\d)(\d{13})(?!\d)", filename)
    if m:
        try:
            return normalize_date(int(m[1])), ""
        except ValueError:
            pass
    return None, ""


@router.post("/recognize")
async def recognize(
    files: list[UploadFile] = File(...),
    api_key: str = Form(""),
    base_url: str = Form(""),
    model: str = Form(""),
):
    """批量识别结算截图，返回结构化结果（不落库）。

    使用 OpenAI 兼容 API 并发识别，最多同时处理 5 张。
    """
    # 读取文件数据到内存
    file_data = []
    for f in files:
        data = await f.read()
        file_data.append((f.filename or "unknown", data))

    player_names = [p["name"] for p in database.get_all_players()]

    def recognize_one(filename: str, buf: bytes) -> dict:
        try:
            image = Image.open(BytesIO(buf))
            result = recognize_bill(
                image,
                api_key=api_key,
                base_url=base_url,
                model=model,
                player_names=player_names,
            )
            fn_date, fn_time = parse_filename_datetime(filename)
            try:
                ai_date = normalize_date(result.get("game_date"))
            except ValueError:
                ai_date = None
            # 截图中没有日期时模型会返回空/今天；文件名里的日期更可靠。
            # 优先文件名，其次模型真正从截图读出的日期，最后才是今天。
            game_date = fn_date or ai_date or today_str()
            result["game_date"] = game_date
            if not result.get("game_time") and fn_time:
                result["game_time"] = fn_time
            return {
                "file_name": filename,
                "status": "done",
                "result": result,
                "game_date": game_date,
                "fn_date": fn_date,
                "fn_time": fn_time,
                "error": None,
            }
        except Exception as e:  # noqa: BLE001
            return {
                "file_name": filename,
                "status": "error",
                "result": None,
                "game_date": None,
                "fn_date": None,
                "fn_time": "",
                "error": str(e),
            }

    results = []
    with ThreadPoolExecutor(max_workers=min(len(file_data), 5)) as executor:
        futures = [
            executor.submit(recognize_one, filename, buf)
            for filename, buf in file_data
        ]
        for fut in as_completed(futures):
            results.append(fut.result())

    return {"results": results}


@router.post("/sessions/batch")
async def save_sessions(
    files: list[UploadFile] = File(...),
    payload: str = Form(...),
):
    """批量保存：写入截图文件 + 创建会话 + 写入账单。payload 为 JSON 字符串列表。

    payload 每项形如：
    {
        "file_name": "a.png",
        "game_date": "2024-01-15",
        "game_time": "14:30",
        "raw_text": "...",
        "players": [{"name": "x", "win_points": 5, "landlord_count": 0, ...}, ...]
    }
    """
    try:
        items = json.loads(payload)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="payload 不是合法 JSON")

    file_map = {f.filename or "": f for f in files}
    player_id_map = {p["name"]: p["id"] for p in database.get_all_players()}

    saved = []
    for item in items:
        uf = file_map.get(item.get("file_name"))
        if not uf:
            raise HTTPException(status_code=400, detail=f"未找到文件 {item.get('file_name')}")

        # 胜负盘数一律由「盘数 × 胜率」在本地计算，不采信前端/模型传来的赢次
        apply_win_rates(item)
        players = merge_duplicate_players(item.get("players", []))
        is_valid, total = validate_session_zero(players)
        if not is_valid:
            raise HTTPException(
                status_code=400,
                detail=f"{item.get('file_name')} 总分必须为 0，当前为 {total:+.0f} 分",
            )

        # 保存图片
        content = await uf.read()
        saved_filename = f"{uuid.uuid4().hex[:8]}_{uf.filename}"
        with open(IMAGES_DIR / saved_filename, "wb") as fh:
            fh.write(content)

        # 确保玩家存在
        for p in players:
            if p["name"] not in player_id_map:
                new_id = database.add_player(p["name"])
                player_id_map[p["name"]] = new_id

        file_name = item.get("file_name") or ""
        fn_date, _ = parse_filename_datetime(file_name)
        try:
            game_date = normalize_date(item.get("game_date")) or fn_date or today_str()
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail=f"{file_name} 日期格式不正确：{item.get('game_date')!r}",
            ) from exc

        session_id = database.add_game_session(
            game_date=game_date,
            game_time=item.get("game_time", ""),
            image_path=saved_filename,
            raw_text=item.get("raw_text", ""),
        )

        database.add_bills([
            {
                "game_session_id": session_id,
                "game_date": game_date,
                "player_id": player_id_map[p["name"]],
                "win_points": p.get("win_points", 0),
                "landlord_count": p.get("landlord_count", 0),
                "landlord_win": p.get("landlord_win", 0),
                "farmer_count": p.get("farmer_count", 0),
                "farmer_win": p.get("farmer_win", 0),
                "remark": p.get("remark", ""),
            }
            for p in players
        ])
        saved.append({"file_name": item.get("file_name"), "session_id": session_id})

    return {"saved": saved}
