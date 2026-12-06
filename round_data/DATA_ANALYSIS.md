# 对局数据 JSON 分析指南

> 面向“自己写展示界面”的读者。数据来自 `viewer.html` 同一套文件，字段名以实际 JSON 为准。
> 时间戳都是 **Unix 秒**；界面显示的是 **UTC+8** 本地时间。

---

## 1. 文件结构

```
data/
├── index.json                  # 回放器索引：场次列表 + 每场 roundId 列表（含场次元数据）
├── sessions.json               # 场次 + 每局 roundId（抓取阶段的中间文件，字段更全）
├── index_all.json              # 抓到的全部场次摘要（含无回放的更早场次）
├── names.json                  # JJ 昵称 → 微信昵称 映射
├── parsed/
│   └── <matchId>_<matchStartTime>/
│       └── <roundId>.json      # 单局：手牌、叫地主、底牌、逐手出牌、结算
├── replays/
│   └── <matchId>_<matchStartTime>/
│       └── <roundId>.xml       # 原始回放 XML（replay.jj.cn 返回）
└── export/                     # 由 scripts/export_replays.py 生成，可直接上传账单系统
    ├── all.zip / all.json
    ├── matched.zip / matched.json
    ├── pending.zip / pending.json
    ├── pending_sessions/<session_key>.json
    └── manifest.json
```

`<matchId>_<matchStartTime>` 是场次键，例如 `368884039_1796481260`。

---

## 2. `index.json`（推荐从它开始）

```json
[
  {
    "key": "368884039_1796481260",
    "rounds": [370, 2460, 4258, "..."],
    "session": {
      "productId": 503482,
      "tourneyId": 731166,
      "matchId": 368884039,
      "stageId": 1,
      "gameId": 1138,
      "matchStartTime": 1796481260,
      "matchName": "微信经典斗好友房(OB版)",
      "players": [
        {
          "nickname": "范艾迩",
          "userId": 1339235890,
          "figureId": 297,
          "winGameCount": 14,
          "totalMatchScore": -20,
          "jjNickname": "新手1339235890"
        }
      ]
    }
  }
]
```

| 字段 | 说明 |
|---|---|
| `key` | 场次键，等于 `<matchId>_<matchStartTime>` |
| `rounds` | 本场所有局的 `roundId`。旧版 `index.json` 里按 roundId 排序，**正确局序请用 `sessions.json[].rounds[].roundIndex`**（roundId 会回绕） |
| `session.players[].nickname` | **微信昵称**（已按 `names.json` 映射） |
| `session.players[].jjNickname` | 原始 JJ 昵称（保留用于对照） |
| `session.players[].totalMatchScore` | 本场该玩家总得分 |
| `session.players[].winGameCount` | 本场赢的局数 |
| `session.matchStartTime` | 本场开始时间（Unix 秒） |

> `sessions.json` 是抓取阶段的版本，额外带 `rounds[]`（含 `roundId`、起止时间、比分等），结构见抓取脚本；展示界面用 `index.json` 就够。


### 2.1 上传包（`dzz-replay` v1）

账单系统的「对局回放」页不直接读 `parsed/` 目录，而是读一个自包含的数据包。推荐用 `scripts/export_replays.py` 生成，格式如下。

**编号约定（与服务器数据一一对应）：**

| 编号 | 规则 | 示例 |
|---|---|---|
| `session_key` | `{matchId}_{matchStartTime}`，与 `parsed/` 目录同名 | `368884039_1796481260` |
| `round_id` | 服务器 `dwRoundID`，同一场内唯一 | `41010` |
| 单局路径 | `rounds/{session_key}/{round_id}.json` | `rounds/368884039_1796481260/41010.json` |
| 局序 | `sessions.json[].rounds[].roundIndex` | 0、1、2…；**不要用 roundId 排序** |

**ZIP 包（推荐）：**

```
manifest.json
sessions/<session_key>.json
rounds/<session_key>/<roundId>.json
```

`manifest.json` 只放场次元数据和 `round_ids`，单局数据按文件拆分。`round_ids` 必须按 `sessions.json` 里的 `roundIndex` 排序（roundId 会回绕，按 roundId 排序会导致局序错乱）。这样增量更新一局时只需要替换对应文件，上传接口按 `session_key + roundId` 幂等写入。

**单文件 JSON / JSON.GZ：**

```json
{
  "format": "dzz-replay",
  "version": 1,
  "exported_at": "2026-12-06T10:30:00+08:00",
  "names": {"百晓生横扫安娜": "莫", "禊娑装文": "-"},
  "sessions": [
    {
      "session_key": "368884039_1796481260",
      "match_id": 368884039,
      "tourney_id": 731166,
      "stage_id": 1,
      "product_id": 503482,
      "game_id": 1138,
      "match_name": "微信经典斗好友房(OB版)",
      "match_start_time": 1796481260,
      "players": [
        {"nickname": "莫", "user_id": 767264394, "figure_id": 269,
         "win_game_count": 15, "total_match_score": 31,
         "jj_nickname": "百晓生横扫安娜"}
      ],
      "rounds": [
        {"roundId": 756, "time": 1796481300, "players": [], "hands": {},
         "bottom": [], "actions": [], "results": []}
      ]
    }
  ]
}
```

**字段说明：**

| 字段 | 说明 |
|---|---|
| `format` | 固定 `dzz-replay`（可选校验） |
| `version` | 当前 `1` |
| `names` | 可选。JJ 昵称 → 微信昵称，后端写入前会套用（也建议在导出前套用） |
| `sessions[].session_key` | 场次唯一键；缺省时用 `match_id + match_start_time` 推导 |
| `sessions[].match_start_time` | Unix 秒（UTC）；显示按 UTC+8 |
| `sessions[].players` | 三家场次总分；用于和账单 `win_points` 自动匹配 |
| `sessions[].rounds` | 单局数组（单文件包）或 `round_ids` 数组（ZIP manifest） |
| `rounds[].roundId` | 必填；服务器 `dwRoundID` |
| `rounds[].time` | 本局开始时间，Unix 秒（UTC） |
| 其余 round 字段 | 与 §3 的 `parsed/<key>/<roundId>.json` 完全一致，原样保留 |

> 解析器同时接受 camelCase（`matchId`/`roundId`）和 snake_case（`match_id`/`round_id`），但导出时统一用上表写法，便于人工核对。

---

## 3. 单局 JSON（`parsed/<key>/<roundId>.json`）

```json
{
  "roundId": 370,
  "time": 1796482931,
  "tourney": 731166,
  "match": 368884039,
  "stage": 1,
  "gameid": 1138,
  "title": "微信经典斗好友房(OB版)",
  "players": [
    {"id": 767264394, "nick": "莫", "jjNick": "百晓生横扫安娜", "seat": 0, "figure": "269"},
    {"id": 1339235890, "nick": "范艾迩", "jjNick": "新手1339235890", "seat": 1, "figure": "297"},
    {"id": 1259744067, "nick": "pale", "jjNick": "新手1259744067", "seat": 2, "figure": "262"}
  ],
  "hands": {
    "0": ["大王", "♣2", "♥A", "♦K", "..."],
    "1": ["小王", "♠2", "♣A", "..."],
    "2": ["♦2", "♣K", "..."],
  },
  "bottom": ["♥2", "♦A", "♥K"],
  "actions": [
    {"t": "start", "v": ""},
    {"t": "deal", "s": 0},
    {"t": "deal", "s": 1},
    {"t": "deal", "s": 2},
    {"t": "bid", "s": 0, "v": "1", "label": "1分"},
    {"t": "bid", "s": 1, "v": "0", "label": "不叫"},
    {"t": "bid", "s": 2, "v": "2", "label": "2分"},
    {"t": "deal", "s": 0},
    {"t": "deal", "s": 1},
    {"t": "deal", "s": 2},
    {"t": "bottom", "cards": ["♥2", "♦A", "♥K"]},
    {"t": "play", "s": 2, "cards": ["♣6", "♦6"], "raw": "C6D6"},
    {"t": "pass", "s": 0, "cards": [], "raw": ""},
    {"t": "play", "s": 1, "cards": ["♦A"], "raw": "DA"},
    {"t": "event", "id": 28, "s": 2, "o": "..."}
  ],
  "results": [
    {"seat": 0, "score": -2},
    {"seat": 1, "score": -2},
    {"seat": 2, "score": 4}
  ],
  "scorebase": 1,
  "property": "1,30,30,2,5,5,0,0,1,1,..."
}
```

### 3.1 字段表

| 字段 | 类型 | 说明 |
|---|---|---|
| `roundId` | int | 局 ID，与回放 XML 文件名一致 |
| `time` | int | 本局开始时间（Unix 秒） |
| `tourney` / `match` / `stage` | int | 赛事 / 场次 / 阶段 ID |
| `gameid` | int | 1138 = 经典斗好友房 |
| `players` | array | 三家：`id` 用户 ID、`nick` 微信昵称、`jjNick` JJ 昵称、`seat` 座位（0/1/2）、`figure` 头像 ID |
| `hands` | object | 初始手牌（**不含底牌**），key 是座位号字符串，value 是牌面数组，17 张/人 |
| `bottom` | array | 底牌 3 张（流局可能为空） |
| `actions` | array | 动作序列，见 §5 |
| `results` | array | 三家结算得分，`{seat, score}`，通常合计为 0（有癞子/加倍时会变） |
| `scorebase` | int | 本局底分 |
| `property` | string | 玩法参数（逗号分隔），如 `1,30,30,2,5,5,...` |

---

## 4. 牌面编码

解析后的是给界面直接用的字符串，规则：

- 普通牌：`花色 + 点数`，花色 `♠ ♥ ♣ ♦`，点数 `2 3 4 5 6 7 8 9 10 J Q K A`
  - 例：`♠A`、`♥10`、`♦2`
- 大小王：`大王`、`小王`

原始 XML 里是 2 字符编码（还原时用）：

| 原始 | 含义 |
|---|---|
| `S`/`H`/`D`/`C` + `2..9,T,J,Q,K,A` | 黑桃/红桃/方块/梅花 + 点数（`T`=10） |
| `GB` | 大王 |
| `GL` | 小王 |
| `GBGL` | 王炸 |

> 解析器已处理“`G` + 下一字符”合并成 2 字符王牌的细节。

---

## 5. 动作类型（`actions`）

| `t` | 含义 | 字段 |
|---|---|---|
| `start` | 开局 | `v`（空） |
| `deal` | 发牌事件（信息性） | `s` 座位 |
| `bid` | 叫地主 | `s` 座位，`v` = `0/1/2/3`，`label` = `不叫/1分/2分/3分` |
| `bottom` | 亮底牌 | `cards` 三张 |
| `play` | 出牌 | `s` 座位，`cards` 牌数组，`raw` 原始编码 |
| `pass` | 不出 | `s` 座位，`cards: []` |
| `event` | 其它事件 | `id`（6/19/28/42/101 等），`s` 座位，`o` 附加信息 |

动作顺序通常是：`start → deal×n → bid×3 →（deal×n）→ bottom → play/pass...`

> `event` 的具体语义（炸弹、春天、托管、断线等）未逐一确认；做统计时建议**从 `cards` 自行判断**（四张同点=炸弹，`大王+小王`=王炸），不要依赖 `event.id`。

---

## 6. 从 actions 重建牌局

### 6.1 地主

- 找 `bid` 里 `v` 最大的玩家；最高分者当地主。
- 三家都 `不叫`（`v=0`）→ 流局/重新发牌（此时通常没有 `bottom`）。

### 6.2 手牌

- 初始 `hands[seat]` 是 17 张（不含底牌）。
- 地主手牌 = `hands[ landlord ] + bottom`（20 张）。
- 出牌从 `actions` 的 `play` 里扣减，用于验证/播放。

### 6.3 出牌顺序

- 从 `bottom` 之后的第一个 `play` 开始，按 `actions` 顺序播放；
- `pass` 表示该家不要；
- 一轮结束（其余两家都 `pass`）后，由最后出牌者重新出牌；
- 某家手牌出完 → 本局结束，`results` 给出结算。

### 6.4 胜负

- `results[i].score > 0` 的玩家为赢家（地主赢或农民赢）；
- 地主身份 + 得分可以推出“地主胜/农民胜”。

---

## 7. 可做的统计

| 指标 | 算法 |
|---|---|
| 场次/局数 | `index.json` 长度、`rounds` 总数 |
| 胜率 | 每局 `results` 中该玩家 `score > 0` 的占比 |
| 地主率 | 该玩家是最高叫分者的局数 / 总局数 |
| 地主胜率 / 农民胜率 | 按地主身份分组后算胜率 |
| 场均得分 | 每局 `results[seat].score` 求平均 |
| 炸弹/王炸数 | 遍历 `play.cards`：4 张同点数 = 炸弹；`大王+小王` = 王炸 |
| 春天 | 地主出完时农民一次都没出过牌（反之亦然） |
| 叫分分布 | 统计 `bid.v` |
| 手牌强度 | 可用 `hands` 算大牌数量、王/2 数量 |

---

## 8. 展示界面建议

1. **场次列表**：时间（`matchStartTime` 转 UTC+8）、三家昵称、比分（`totalMatchScore`）、局数。
2. **局列表**：`rounds`，显示 `roundId` 和时间，点开进入牌桌。
3. **牌桌视图**：
   - 三个座位（0/1/2），显示昵称、手牌数、当前出牌；
   - 顶部显示地主标记、底牌；
   - 中间是出牌区/提示区；
   - 底部是操作时间轴（叫分 → 底牌 → 逐手）。
4. **播放控制**：上一步/下一步/自动播放/速度；到 `bottom` 时翻开底牌并把手牌补给地主。
5. **统计页**：用 §7 的指标做图表（胜率、场均得分、炸弹数、叫分分布）。

### 8.1 最小加载逻辑（JS）

```js
const index = await (await fetch('data/index.json')).json();       // 场次
const s = index[0];
const rounds = await Promise.all(s.rounds.map(id =>
  fetch(`data/parsed/${s.key}/${id}.json`).then(r => r.json())));  // 单局
```

### 8.2 牌面分组（展示用）

```js
function groupBySuit(cards) {
  const order = ['♠', '♥', '♣', '♦', '大', '小'];
  return order.map(suit => cards.filter(c => c.startsWith(suit)));
}
```

---

## 9. 已知限制

- **回放只保留约 30 天**：更早场次在 `index_all.json` 里有摘要，但 `hisdata` 为空，拿不到 `roundId`，无法回放。
- **`event.id` 语义未完全确认**：统计请优先基于 `cards`/`results`。
- **流局**：`bottom` 可能为空，`actions` 里可能没有完整出牌。
- **昵称映射是人工比对的**：新增好友需要更新 `names.json`（方法见抓取文档 §4.9）。
- `property` 字段是玩法参数串，未逐位解析；需要时可按逗号切分后对照客户端配置。

---

## 10. 与账单系统对接

账单系统（doudizhu-bills）把回放数据存成两张表，和抓取数据的关系是：

```
replay_sessions (1) ──< replay_rounds (N)
        │
        └── game_session_id ──► game_sessions (账单场次)
```

- `replay_sessions.session_key` = `{matchId}_{matchStartTime}`，唯一；
- `replay_rounds` 以 `(replay_session_id, round_id)` 唯一；
- `game_session_id` 可空。已上传得分的场次会在上传时自动关联；没有得分数据的场次先以「未关联」状态保存，等账单数据上传后再自动/手动关联。

### 10.1 自动关联规则

1. 场次三家 `total_match_score` 与账单 `win_points` 完全一致（多重集合，误差 < 0.01）；
2. 账单 `game_time`（界面上的结束时间）比 `match_start_time`（XML 开始时间）晚 5~150 分钟；
3. 同名玩家重叠越多、时间差越接近 40 分钟，排序越靠前；
4. 前两名候选得分完全相同时不自动关联，交给人工在「对局回放 → 关联账单」里选择。

### 10.2 上传接口

```http
POST /api/replays/upload
Content-Type: multipart/form-data

file=<.zip | .json | .json.gz>
auto_link=true
```

响应摘要：

```json
{
  "ok": true,
  "sessions_total": 22,
  "sessions_created": 22,
  "sessions_updated": 0,
  "rounds_created": 646,
  "rounds_updated": 0,
  "linked": 22,
  "unlinked": 0
}
```

幂等：重复上传同一份数据时 `sessions_created/rounds_created` 为 0，只更新已有记录。

### 10.3 生成导出包

```bash
# 在 doudizhu-bills 项目根目录执行
.venv/bin/python scripts/export_replays.py \
  --source round_data --out round_data/export \
  --live-url http://192.168.1.110:8501
```

`--live-url` 指向已运行的账单系统；脚本会读取其 `/api/sessions`，把 50 场拆成：
- `matched.*`：账单里已有得分、可自动关联的场次（直接上传）；
- `pending.*`：账单里还没有得分的场次（用于测试上传功能）；
- `pending_sessions/<key>.json`：每场一个单文件包，方便单独测试。

### 10.4 展示字段映射

| 账单系统字段 | 来源 |
|---|---|
| 场次编号 | `session_key` |
| 开始时间 | `match_start_time` → UTC+8 |
| 玩家/总分 | `session.players[].nickname / total_match_score` |
| 局数 | `rounds.length` / `round_count` |
| 单局 | `parsed/<key>/<roundId>.json` 原样 |
| 底牌/手牌/出牌 | `round.bottom` / `round.hands` / `round.actions` |
| 结算 | `round.results` |

> 如果新增了 JJ 昵称，先更新 `names.json`（例如本次新增 `"禊娑装文": "-"`），再重新导出；导出脚本会把 `players[].nickname` 和单局 `round.players[].nick` 一并替换。
