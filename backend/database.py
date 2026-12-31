"""数据库层 — SQLite CRUD + 统计查询。

- SQLite WAL 模式。
- 每个函数独立打开/关闭连接，绝不跨函数共享连接。
- schema 与旧版 Streamlit 版本保持兼容，可直接沿用已有 bills.db 数据。
"""
import json
import sqlite3
from datetime import datetime
from pathlib import Path

from .config import DB_PATH


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = get_connection()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS players (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
        );

        CREATE TABLE IF NOT EXISTS game_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            game_date TEXT NOT NULL,
            game_time TEXT DEFAULT '',
            image_path TEXT,
            raw_text TEXT DEFAULT '',
            price_per_point REAL DEFAULT 5.0,
            settled INTEGER DEFAULT 0,
            settled_at TEXT DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
        );

        CREATE TABLE IF NOT EXISTS bills (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            game_session_id INTEGER,
            game_date TEXT NOT NULL,
            player_id INTEGER NOT NULL,
            win_points REAL NOT NULL DEFAULT 0,
            landlord_count INTEGER DEFAULT 0,
            landlord_win INTEGER DEFAULT 0,
            farmer_count INTEGER DEFAULT 0,
            farmer_win INTEGER DEFAULT 0,
            remark TEXT DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            FOREIGN KEY (player_id) REFERENCES players(id),
            FOREIGN KEY (game_session_id) REFERENCES game_sessions(id)
        );

        -- 回放场次：一场 = 好友房一次约战（与服务器抓取的 matchId + matchStartTime 对应）
        CREATE TABLE IF NOT EXISTS replay_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_key TEXT NOT NULL UNIQUE,
            match_id INTEGER,
            tourney_id INTEGER,
            stage_id INTEGER,
            product_id INTEGER,
            game_id INTEGER,
            match_name TEXT DEFAULT '',
            match_start_time INTEGER,
            match_end_time INTEGER,
            players_json TEXT DEFAULT '[]',
            round_count INTEGER DEFAULT 0,
            game_session_id INTEGER,
            link_method TEXT DEFAULT '',
            source TEXT DEFAULT 'upload',
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            FOREIGN KEY (game_session_id) REFERENCES game_sessions(id) ON DELETE SET NULL
        );

        -- 回放单局：一场下的每一局（与服务器 dwRoundID 对应）
        CREATE TABLE IF NOT EXISTS replay_rounds (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            replay_session_id INTEGER NOT NULL,
            round_id INTEGER NOT NULL,
            round_index INTEGER DEFAULT 0,
            start_time INTEGER,
            data_json TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            UNIQUE (replay_session_id, round_id),
            FOREIGN KEY (replay_session_id) REFERENCES replay_sessions(id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_replay_rounds_session
            ON replay_rounds (replay_session_id, round_index);
        CREATE INDEX IF NOT EXISTS idx_replay_sessions_game_session
            ON replay_sessions (game_session_id);
    """)
    _migrate(conn)
    conn.commit()
    conn.close()


def _migrate(conn: sqlite3.Connection):
    migrations = [
        # 旧字段兼容
        "ALTER TABLE game_sessions ADD COLUMN game_time TEXT DEFAULT ''",
        "ALTER TABLE game_sessions ADD COLUMN settled INTEGER DEFAULT 0",
        "ALTER TABLE game_sessions ADD COLUMN settled_at TEXT DEFAULT ''",
        "ALTER TABLE game_sessions ADD COLUMN price_per_point REAL DEFAULT 5.0",
        "ALTER TABLE bills ADD COLUMN win_points REAL NOT NULL DEFAULT 0",
        "ALTER TABLE bills ADD COLUMN game_session_id INTEGER",
        "ALTER TABLE bills ADD COLUMN landlord_count INTEGER DEFAULT 0",
        "ALTER TABLE bills ADD COLUMN landlord_win INTEGER DEFAULT 0",
        "ALTER TABLE bills ADD COLUMN farmer_count INTEGER DEFAULT 0",
        "ALTER TABLE bills ADD COLUMN farmer_win INTEGER DEFAULT 0",
    ]
    for sql in migrations:
        try:
            conn.execute(sql)
        except sqlite3.OperationalError:
            pass

    # 迁移：旧数据 win_amount → win_points
    try:
        conn.execute("""
            UPDATE bills SET win_points = (
                SELECT win_amount FROM bills AS b2 WHERE b2.id = bills.id
            ) WHERE win_points = 0 AND id IN (SELECT id FROM bills WHERE win_amount != 0)
        """)
    except sqlite3.OperationalError:
        pass  # win_amount 列不存在（全新数据库）


# ---- Player CRUD ----

def get_all_players() -> list[dict]:
    conn = get_connection()
    rows = conn.execute("SELECT * FROM players ORDER BY id").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def add_player(name: str) -> int:
    conn = get_connection()
    cur = conn.execute("INSERT INTO players (name) VALUES (?)", (name,))
    conn.commit()
    pid = cur.lastrowid
    conn.close()
    return pid


def delete_player(player_id: int):
    conn = get_connection()
    conn.execute("DELETE FROM bills WHERE player_id = ?", (player_id,))
    conn.execute("DELETE FROM players WHERE id = ?", (player_id,))
    conn.commit()
    conn.close()


def rename_player(player_id: int, new_name: str):
    conn = get_connection()
    conn.execute("UPDATE players SET name = ? WHERE id = ?", (new_name, player_id))
    conn.commit()
    conn.close()


# ---- Game Session CRUD ----

def add_game_session(game_date: str, game_time: str, image_path: str, raw_text: str) -> int:
    conn = get_connection()
    cur = conn.execute(
        "INSERT INTO game_sessions (game_date, game_time, image_path, raw_text) VALUES (?, ?, ?, ?)",
        (game_date, game_time, image_path, raw_text),
    )
    conn.commit()
    sid = cur.lastrowid
    conn.close()
    return sid


def get_all_game_sessions() -> list[dict]:
    conn = get_connection()
    rows = conn.execute(
        """SELECT * FROM game_sessions
           ORDER BY game_date DESC,
             CASE
               WHEN game_time IS NULL OR game_time = '' THEN ''
               WHEN instr(game_time, ':') = 2 THEN '0' || game_time
               ELSE game_time
             END DESC,
             id DESC"""
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def update_game_session(session_id: int, game_date: str, game_time: str) -> bool:
    """修改整局日期/时间，并同步该局下所有账单的日期。"""
    conn = get_connection()
    cur = conn.execute(
        "UPDATE game_sessions SET game_date = ?, game_time = ? WHERE id = ?",
        (game_date, game_time, session_id),
    )
    if cur.rowcount == 0:
        conn.close()
        return False
    conn.execute(
        "UPDATE bills SET game_date = ? WHERE game_session_id = ?",
        (game_date, session_id),
    )
    conn.commit()
    conn.close()
    return True


def update_game_session_image(session_id: int, image_path: str) -> bool:
    """更新整局的结算截图路径。"""
    conn = get_connection()
    cur = conn.execute(
        "UPDATE game_sessions SET image_path = ? WHERE id = ?",
        (image_path, session_id),
    )
    conn.commit()
    conn.close()
    return cur.rowcount > 0


def delete_game_session(session_id: int):
    conn = get_connection()
    conn.execute("DELETE FROM bills WHERE game_session_id = ?", (session_id,))
    conn.execute("DELETE FROM game_sessions WHERE id = ?", (session_id,))
    conn.commit()
    conn.close()


def settle_game_session(session_id: int, price_per_point: float):
    conn = get_connection()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        "UPDATE game_sessions SET settled = 1, settled_at = ?, price_per_point = ? WHERE id = ?",
        (now, price_per_point, session_id),
    )
    conn.commit()
    conn.close()


def unsettle_game_session(session_id: int):
    conn = get_connection()
    conn.execute(
        "UPDATE game_sessions SET settled = 0, settled_at = '' WHERE id = ?",
        (session_id,),
    )
    conn.commit()
    conn.close()


def get_session(session_id: int) -> dict | None:
    conn = get_connection()
    row = conn.execute("SELECT * FROM game_sessions WHERE id = ?", (session_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def get_session_bills(session_id: int) -> list[dict]:
    conn = get_connection()
    rows = conn.execute("""
        SELECT b.id, b.game_session_id, b.game_date, p.name AS player_name,
               b.win_points, b.landlord_count, b.landlord_win,
               b.farmer_count, b.farmer_win, b.remark, b.created_at
        FROM bills b
        JOIN players p ON b.player_id = p.id
        WHERE b.game_session_id = ?
        ORDER BY b.win_points DESC
    """, (session_id,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ---- Bill CRUD ----

def add_bills(bills: list[dict]):
    """bills: [{"game_session_id": int, "game_date": str, "player_id": int,
               "win_points": float, "landlord_count": int, ...}]"""
    conn = get_connection()
    conn.executemany(
        """INSERT INTO bills
           (game_session_id, game_date, player_id, win_points,
            landlord_count, landlord_win, farmer_count, farmer_win, remark)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (
                b.get("game_session_id"),
                b["game_date"],
                b["player_id"],
                b["win_points"],
                b.get("landlord_count", 0),
                b.get("landlord_win", 0),
                b.get("farmer_count", 0),
                b.get("farmer_win", 0),
                b.get("remark", ""),
            )
            for b in bills
        ],
    )
    conn.commit()
    conn.close()


def get_all_bills() -> list[dict]:
    conn = get_connection()
    rows = conn.execute("""
        SELECT b.id, b.game_session_id, b.game_date, p.name AS player_name,
               b.win_points, b.landlord_count, b.landlord_win,
               b.farmer_count, b.farmer_win, b.remark, b.created_at
        FROM bills b
        JOIN players p ON b.player_id = p.id
        ORDER BY b.game_date DESC, b.id DESC
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_bills_grouped_by_session() -> list[dict]:
    """按 game_session 分组返回每局数据（跳过无账单的会话）"""
    conn = get_connection()
    sessions = conn.execute("""
        SELECT gs.* FROM game_sessions gs
        WHERE EXISTS (SELECT 1 FROM bills b WHERE b.game_session_id = gs.id)
        ORDER BY gs.game_date DESC,
          CASE
            WHEN gs.game_time IS NULL OR gs.game_time = '' THEN ''
            WHEN instr(gs.game_time, ':') = 2 THEN '0' || gs.game_time
            ELSE gs.game_time
          END DESC,
          gs.id DESC
    """).fetchall()
    result = []
    for s in sessions:
        bills = conn.execute("""
            SELECT b.id, b.game_session_id, b.game_date, p.name AS player_name,
                   b.win_points, b.landlord_count, b.landlord_win,
                   b.farmer_count, b.farmer_win, b.remark, b.created_at
            FROM bills b
            JOIN players p ON b.player_id = p.id
            WHERE b.game_session_id = ?
            ORDER BY b.win_points DESC
        """, (s["id"],)).fetchall()
        result.append({
            "session": dict(s),
            "bills": [dict(b) for b in bills],
        })
    # 零散账单
    orphan = conn.execute("""
        SELECT b.id, b.game_session_id, b.game_date, p.name AS player_name,
               b.win_points, b.landlord_count, b.landlord_win,
               b.farmer_count, b.farmer_win, b.remark, b.created_at
        FROM bills b
        JOIN players p ON b.player_id = p.id
        WHERE b.game_session_id IS NULL
        ORDER BY b.game_date DESC, b.id DESC
    """).fetchall()
    conn.close()
    if orphan:
        result.append({
            "session": {"id": None, "game_date": "未分组", "game_time": "", "image_path": "", "price_per_point": 5.0, "settled": 0},
            "bills": [dict(b) for b in orphan],
        })
    return result


def update_bill(bill_id: int, game_date: str, player_id: int, win_points: float,
                landlord_count: int, landlord_win: int,
                farmer_count: int, farmer_win: int, remark: str):
    conn = get_connection()
    conn.execute(
        """UPDATE bills SET game_date=?, player_id=?, win_points=?,
           landlord_count=?, landlord_win=?, farmer_count=?, farmer_win=?, remark=?
           WHERE id=?""",
        (game_date, player_id, win_points,
         landlord_count, landlord_win, farmer_count, farmer_win, remark, bill_id),
    )
    conn.commit()
    conn.close()


def delete_bill(bill_id: int):
    conn = get_connection()
    conn.execute("DELETE FROM bills WHERE id = ?", (bill_id,))
    conn.commit()
    conn.close()


# ---- Stats ----

def get_player_cumulative_stats() -> list[dict]:
    conn = get_connection()
    rows = conn.execute("""
        SELECT p.name AS player_name,
               SUM(b.win_points) AS total_points,
               SUM(b.landlord_count) AS total_landlord,
               SUM(b.landlord_win) AS total_landlord_win,
               SUM(b.farmer_count) AS total_farmer,
               SUM(b.farmer_win) AS total_farmer_win,
               COUNT(DISTINCT b.game_session_id) AS game_count,
               MIN(b.game_date) AS first_game,
               MAX(b.game_date) AS last_game
        FROM bills b
        JOIN players p ON b.player_id = p.id
        GROUP BY p.name
        ORDER BY total_points DESC
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_player_stats_by_month() -> list[dict]:
    conn = get_connection()
    rows = conn.execute("""
        SELECT p.name AS player_name,
               strftime('%Y-%m', b.game_date) AS month,
               SUM(b.win_points) AS total_points,
               COUNT(DISTINCT b.game_session_id) AS game_count
        FROM bills b
        JOIN players p ON b.player_id = p.id
        GROUP BY p.name, month
        ORDER BY month
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_player_stats_by_day() -> list[dict]:
    conn = get_connection()
    rows = conn.execute("""
        SELECT p.name AS player_name,
               b.game_date AS day,
               SUM(b.win_points) AS total_points,
               COUNT(DISTINCT b.game_session_id) AS game_count
        FROM bills b
        JOIN players p ON b.player_id = p.id
        GROUP BY p.name, day
        ORDER BY day
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_player_stats_by_session() -> list[dict]:
    """按每局统计每个玩家的得分"""
    conn = get_connection()
    rows = conn.execute("""
        SELECT b.game_session_id, gs.game_date, gs.game_time,
               p.name AS player_name, b.win_points
        FROM bills b
        JOIN players p ON b.player_id = p.id
        JOIN game_sessions gs ON b.game_session_id = gs.id
        ORDER BY gs.game_date DESC, gs.id DESC, b.win_points DESC
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_settled_sessions_with_money() -> list[dict]:
    """获取已结账的会话及对应的金额统计"""
    conn = get_connection()
    rows = conn.execute("""
        SELECT gs.id, gs.game_date, gs.game_time, gs.price_per_point, gs.settled_at,
               p.name AS player_name, b.win_points,
               ROUND(b.win_points * gs.price_per_point, 2) AS win_money
        FROM game_sessions gs
        JOIN bills b ON b.game_session_id = gs.id
        JOIN players p ON b.player_id = p.id
        WHERE gs.settled = 1
        ORDER BY gs.game_date DESC, gs.id DESC
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ---- Replay CRUD ----

def _replay_session_dict(row) -> dict:
    d = dict(row)
    try:
        d["players"] = json.loads(d.pop("players_json") or "[]")
    except (TypeError, ValueError):
        d["players"] = []
    d["linked"] = d.get("game_session_id") is not None
    return d


def get_replay_session_by_key(session_key: str) -> dict | None:
    conn = get_connection()
    row = conn.execute(
        "SELECT * FROM replay_sessions WHERE session_key = ?", (session_key,)
    ).fetchone()
    conn.close()
    return _replay_session_dict(row) if row else None


def upsert_replay_session(session: dict, rounds: list[dict]) -> dict:
    """写入/更新一场回放及其单局，按 session_key + round_id 幂等。

    session: 已规范化的场次字段（session_key / match_id / players / ...）
    rounds: 已规范化的单局 dict 列表（含 roundId）
    返回统计信息。
    """
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT id FROM replay_sessions WHERE session_key = ?",
            (session["session_key"],),
        ).fetchone()
        created = row is None
        if created:
            cur = conn.execute(
                """INSERT INTO replay_sessions
                   (session_key, match_id, tourney_id, stage_id, product_id, game_id,
                    match_name, match_start_time, match_end_time, players_json,
                    round_count, game_session_id, link_method, source, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    session["session_key"],
                    session.get("match_id"),
                    session.get("tourney_id"),
                    session.get("stage_id"),
                    session.get("product_id"),
                    session.get("game_id"),
                    session.get("match_name") or "",
                    session.get("match_start_time"),
                    session.get("match_end_time"),
                    json.dumps(session.get("players") or [], ensure_ascii=False),
                    len(rounds),
                    session.get("game_session_id"),
                    session.get("link_method") or "",
                    session.get("source") or "upload",
                    now,
                    now,
                ),
            )
            replay_session_id = cur.lastrowid
        else:
            replay_session_id = row["id"]
            conn.execute(
                """UPDATE replay_sessions
                   SET match_id=?, tourney_id=?, stage_id=?, product_id=?, game_id=?,
                       match_name=?, match_start_time=?, match_end_time=?,
                       players_json=?, updated_at=?
                   WHERE id=?""",
                (
                    session.get("match_id"),
                    session.get("tourney_id"),
                    session.get("stage_id"),
                    session.get("product_id"),
                    session.get("game_id"),
                    session.get("match_name") or "",
                    session.get("match_start_time"),
                    session.get("match_end_time"),
                    json.dumps(session.get("players") or [], ensure_ascii=False),
                    now,
                    replay_session_id,
                ),
            )

        rounds_created = 0
        rounds_updated = 0
        for idx, rnd in enumerate(rounds):
            round_id = rnd.get("roundId")
            if round_id is None:
                continue
            exists = conn.execute(
                "SELECT id FROM replay_rounds WHERE replay_session_id = ? AND round_id = ?",
                (replay_session_id, round_id),
            ).fetchone()
            payload = json.dumps(rnd, ensure_ascii=False)
            if exists:
                conn.execute(
                    """UPDATE replay_rounds
                       SET round_index=?, start_time=?, data_json=?, updated_at=?
                       WHERE id=?""",
                    (idx, rnd.get("time"), payload, now, exists["id"]),
                )
                rounds_updated += 1
            else:
                conn.execute(
                    """INSERT INTO replay_rounds
                       (replay_session_id, round_id, round_index, start_time,
                        data_json, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (replay_session_id, round_id, idx, rnd.get("time"), payload, now, now),
                )
                rounds_created += 1

        total_rounds = conn.execute(
            "SELECT COUNT(*) FROM replay_rounds WHERE replay_session_id = ?",
            (replay_session_id,),
        ).fetchone()[0]
        conn.execute(
            "UPDATE replay_sessions SET round_count=?, updated_at=? WHERE id=?",
            (total_rounds, now, replay_session_id),
        )
        conn.commit()
        return {
            "replay_session_id": replay_session_id,
            "created": created,
            "rounds_created": rounds_created,
            "rounds_updated": rounds_updated,
            "round_count": total_rounds,
        }
    finally:
        conn.close()


def list_replay_sessions(linked: bool | None = None, q: str = "") -> list[dict]:
    conn = get_connection()
    sql = """
        SELECT rs.*, gs.game_date AS game_session_date,
               gs.game_time AS game_session_time, gs.settled AS game_session_settled
        FROM replay_sessions rs
        LEFT JOIN game_sessions gs ON gs.id = rs.game_session_id
        WHERE 1=1
    """
    params: list = []
    if linked is True:
        sql += " AND rs.game_session_id IS NOT NULL"
    elif linked is False:
        sql += " AND rs.game_session_id IS NULL"
    if q:
        like = f"%{q}%"
        sql += " AND (rs.session_key LIKE ? OR rs.match_name LIKE ? OR rs.players_json LIKE ?)"
        params += [like, like, like]
    sql += " ORDER BY rs.match_start_time DESC, rs.id DESC"
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return [_replay_session_dict(r) for r in rows]


def get_replay_session(replay_id: int) -> dict | None:
    conn = get_connection()
    row = conn.execute("SELECT * FROM replay_sessions WHERE id = ?", (replay_id,)).fetchone()
    conn.close()
    return _replay_session_dict(row) if row else None


def get_replay_by_game_session(game_session_id: int) -> dict | None:
    conn = get_connection()
    row = conn.execute(
        "SELECT * FROM replay_sessions WHERE game_session_id = ? ORDER BY id LIMIT 1",
        (game_session_id,),
    ).fetchone()
    conn.close()
    return _replay_session_dict(row) if row else None


def get_replay_summary() -> dict:
    conn = get_connection()
    total = conn.execute("SELECT COUNT(*) FROM replay_sessions").fetchone()[0]
    linked = conn.execute(
        "SELECT COUNT(*) FROM replay_sessions WHERE game_session_id IS NOT NULL"
    ).fetchone()[0]
    rounds = conn.execute("SELECT COUNT(*) FROM replay_rounds").fetchone()[0]
    conn.close()
    return {
        "sessions": total,
        "rounds": rounds,
        "linked": linked,
        "unlinked": total - linked,
    }


def _landlord_seat(round_data: dict) -> int | None:
    best_seat = None
    best_bid = 0
    for action in round_data.get("actions") or []:
        if action.get("t") != "bid":
            continue
        try:
            value = int(action.get("v") or 0)
        except (TypeError, ValueError):
            continue
        if value > best_bid:
            best_bid = value
            best_seat = action.get("s")
    return best_seat


def get_replay_rounds_meta(replay_session_id: int) -> list[dict]:
    """返回单局列表（不含完整 data_json，避免详情页首屏过大）。"""
    conn = get_connection()
    rows = conn.execute(
        """SELECT round_id, round_index, start_time, data_json
           FROM replay_rounds WHERE replay_session_id = ?
           ORDER BY round_index, round_id""",
        (replay_session_id,),
    ).fetchall()
    conn.close()
    out = []
    for r in rows:
        try:
            data = json.loads(r["data_json"])
        except (TypeError, ValueError):
            data = {}
        out.append({
            "round_id": r["round_id"],
            "round_index": r["round_index"],
            "start_time": r["start_time"],
            "results": data.get("results") or [],
            "landlord_seat": _landlord_seat(data),
            "action_count": len(data.get("actions") or []),
            "bottom_count": len(data.get("bottom") or []),
        })
    return out


def get_replay_round(replay_session_id: int, round_id: int) -> dict | None:
    conn = get_connection()
    row = conn.execute(
        "SELECT data_json FROM replay_rounds WHERE replay_session_id = ? AND round_id = ?",
        (replay_session_id, round_id),
    ).fetchone()
    conn.close()
    if not row:
        return None
    try:
        return json.loads(row["data_json"])
    except (TypeError, ValueError):
        return None


def get_replay_rounds_data(replay_session_id: int) -> list[dict]:
    """返回一场回放的全部单局完整数据（供新建对局时统计角色/胜负）。"""
    conn = get_connection()
    rows = conn.execute(
        "SELECT data_json FROM replay_rounds WHERE replay_session_id = ? "
        "ORDER BY round_index, round_id",
        (replay_session_id,),
    ).fetchall()
    conn.close()
    out = []
    for row in rows:
        try:
            out.append(json.loads(row["data_json"]))
        except (TypeError, ValueError):
            continue
    return out


def delete_replay_session(replay_session_id: int):
    conn = get_connection()
    conn.execute("DELETE FROM replay_rounds WHERE replay_session_id = ?", (replay_session_id,))
    conn.execute("DELETE FROM replay_sessions WHERE id = ?", (replay_session_id,))
    conn.commit()
    conn.close()


def link_replay_session(replay_session_id: int, game_session_id: int | None,
                        method: str = "manual") -> bool:
    conn = get_connection()
    if game_session_id is not None:
        exists = conn.execute(
            "SELECT id FROM game_sessions WHERE id = ?", (game_session_id,)
        ).fetchone()
        if not exists:
            conn.close()
            return False
        # 一个账单场次只对应一场回放：先解除旧关联
        conn.execute(
            "UPDATE replay_sessions SET game_session_id=NULL, link_method='' "
            "WHERE game_session_id=? AND id<>?",
            (game_session_id, replay_session_id),
        )
    conn.execute(
        "UPDATE replay_sessions SET game_session_id=?, link_method=?, updated_at=datetime('now','localtime') "
        "WHERE id=?",
        (game_session_id, method if game_session_id is not None else "", replay_session_id),
    )
    conn.commit()
    conn.close()
    return True


def get_replay_unlinked_sessions() -> list[dict]:
    return list_replay_sessions(linked=False)


def create_game_session_from_replay(
    replay_session_id: int,
    game_date: str,
    game_time: str,
    players: list[dict],
    raw_text: str = "",
) -> dict:
    """为未关联的回放场次新建账单对局：建缺失玩家、写账单并关联回放（单事务）。

    players: ``[{"name": str, "win_points": float}, ...]``，同名由调用方合并。
    回放场次不存在抛 ``LookupError``，已关联或有非法数据抛 ``ValueError``。
    """
    conn = get_connection()
    try:
        replay = conn.execute(
            "SELECT id, session_key, game_session_id FROM replay_sessions WHERE id = ?",
            (replay_session_id,),
        ).fetchone()
        if not replay:
            raise LookupError("回放场次不存在")
        if replay["game_session_id"] is not None:
            raise ValueError("该回放已关联对局，无需新建")
        if not players:
            raise ValueError("回放场次缺少玩家得分，无法新建对局")
        total = sum(float(p.get("win_points") or 0) for p in players)
        if abs(total) >= 0.01:
            raise ValueError(f"回放玩家得分合计必须为 0，当前为 {total:+.2f}")

        player_ids = {
            row["name"]: row["id"]
            for row in conn.execute("SELECT id, name FROM players").fetchall()
        }
        created_players = []
        cur = conn.execute(
            "INSERT INTO game_sessions (game_date, game_time, image_path, raw_text) "
            "VALUES (?, ?, ?, ?)",
            (game_date, game_time, "", raw_text),
        )
        game_session_id = cur.lastrowid
        for p in players:
            name = str(p.get("name") or "").strip()
            if not name:
                raise ValueError("回放场次存在玩家昵称为空，无法新建对局")
            win_points = float(p.get("win_points") or 0)
            player_id = player_ids.get(name)
            if player_id is None:
                cur_player = conn.execute("INSERT INTO players (name) VALUES (?)", (name,))
                player_id = cur_player.lastrowid
                player_ids[name] = player_id
                created_players.append(name)
            conn.execute(
                """INSERT INTO bills
                   (game_session_id, game_date, player_id, win_points,
                    landlord_count, landlord_win, farmer_count, farmer_win, remark)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, '')""",
                (
                    game_session_id,
                    game_date,
                    player_id,
                    win_points,
                    int(p.get("landlord_count") or 0),
                    int(p.get("landlord_win") or 0),
                    int(p.get("farmer_count") or 0),
                    int(p.get("farmer_win") or 0),
                ),
            )
        conn.execute(
            "UPDATE replay_sessions SET game_session_id = ?, link_method = 'create', "
            "updated_at = datetime('now', 'localtime') WHERE id = ?",
            (game_session_id, replay_session_id),
        )
        conn.commit()
        return {
            "game_session_id": game_session_id,
            "replay_session_id": replay_session_id,
            "created_players": created_players,
            "bill_count": len(players),
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_all_game_session_groups() -> list[dict]:
    """账单场次 + 玩家得分，供回放自动匹配。"""
    return [g for g in get_bills_grouped_by_session() if g["session"].get("id") is not None]


# 初始化数据库
init_db()
