# JJ斗地主（微信小程序）战绩抓取与解析流程

> 适用环境：PVE 上的 LXC 容器里跑 Docker 微信（`nickrunning/wechat-selkies`，微信 Linux 4.0.6 + RadiumWMPF 小程序运行时）。
> 目标：拿到「好友约战 → 我的战绩」的场次列表、每场每局（roundId）、以及逐局回放（手牌/叫地主/底牌/出牌/结算）。

---

## 0. 一句话架构

```
微信 Linux (容器)
  └─ WMPF/WeChatAppEx（Chromium 内核）
       └─ JJ斗地主 小程序
            └─ wss://wxminigame.srv.jj.cn/   ← 8字节头 + JSON 明文
本地 TLS 中间人（LXC 上 443）
  ├─ 记录 WS 帧
  └─ 在已登录连接上“注入” queryhisbrokerindex / queryhisbrokerdata
replay.jj.cn 公开 HTTP 接口
  └─ 按 roundId 拉逐局回放 XML
```

关键结论：

- **不认用户 CA**：普通自签 CA 会被客户端在证书校验阶段拒绝（`CERTIFICATE_UNKNOWN`）。
- **用 Chromium 的测试开关绕过**：`--ignore-certificate-errors-spki-list=<证书SPKI的base64(sha256)>`，按 SPKI 放行，MITM 即可成功。
- **不需要手动滑界面**：在已认证的 WS 连接上直接注入分页/详情请求。
- **服务端 detail/回放只保留约 30 天**：更早的场次在列表里有摘要，但 detail 返回空，无法回放（与客户端“超过 30 天隐藏回放按钮”一致）。

---

## 1. 环境与前置

| 项 | 值（示例） |
|---|---|
| PVE 节点 | `pve` |
| LXC | `119`（`192.168.1.119`，Ubuntu，跑 Docker） |
| 容器 | `wechat-selkies`（`nickrunning/wechat-selkies`） |
| 容器数据目录 | 容器内 `/config` ↔ LXC `/data/compose/39/config` |
| X11 | `Xvfb :20`，Selkies 网页桌面（`http://192.168.1.119:3000`） |
| 代理所在 | LXC `192.168.1.119:443` |

容器内可用工具：`python3`、`openssl`、`xdotool`、`wmctrl`、`ffmpeg`、`xclip`、`certutil`（libnss3-tools）。
LXC 上可用：`python3`、`iptables`、`tcpdump`、`tshark`、`openssl`。

**动手前先做快照**（PVE 或 LXC 快照），所有改动都可回滚。

---

## 2. 数据链路与协议

### 2.1 战绩列表/详情：WebSocket

- 地址：`wss://wxminigame.srv.jj.cn/`（注意不是配置里写的 `.jjmatch.cn`，以抓包 SNI 为准）
- 帧格式：

```
[0:4]  消息类型，小端 uint32（lobby 通道常见 83969）
[4:8]  载荷长度，小端 uint32
[8:]   UTF-8 JSON
```

- 请求示例：

```json
{"lobby_req_msg":{"queryhisbrokerindex_req_msg":{
  "userid":767264394,"hid":8009,"start":1,"limit":200,
  "condition":"eyJnYW1laWQiOjExMzh9"}}}
```

`condition` 是 base64 的 JSON：`{"gameid":1138}`（1138 = 经典斗好友房）。
`start` 从 1 开始，服务端每页最多返回 50 场。

```json
{"lobby_req_msg":{"queryhisbrokerdata_req_msg":{
  "hisindex":"7715961241696862327","hid":8009}}}
```

`hisindex` 是场次 oid（19 位整数，按字符串传）。

- 响应示例：

```
queryhisbrokerindex_ack_msg.hisindex   = base64( JSON 数组，可能多段拼接 )
queryhisbrokerdata_ack_msg.hisdata     = base64( XML：MatchInfo/PlayerInfo/RoundInfo )
```

`hisindex` 数组元素字段：`tourneyid/matchid/stageid/tableid/gameid/gamecount/hostid/hostname/createtime/endtime/oid/nickname/matchscore/wingamecount/totalgamecount...`

`hisdata` XML 里 `RoundInfo/Info/P@dwRoundID` 就是每局的 `roundId`。

> 注意：`hisindex` 的 base64 解出来可能是**多个 JSON 数组首尾拼接**，必须用 `JSONDecoder.raw_decode` 循环解析，不能直接 `json.loads`。

### 2.2 逐局回放：公开 HTTP

```
GET https://replay.jj.cn/api/getmatch_video.php
    ?isReturnWithOid=true&charset=utf8&base64=1
    &str=<userId>|<tourneyId>|<matchId>|<stageId>|<roundId>|<matchStartTime>
```

- 一次返回**一局**（4–10 KB XML），无需登录、无签名。
- `userId` 用三家任意一个都能返回同样内容。
- `roundId` 必须是 detail 里的 `dwRoundID`，不能猜。
- 超过约 30 天的场次，detail 为空，roundId 拿不到。

---

## 3. 抓取方案演进（为什么最后是 MITM+注入）

| 方案 | 结果 | 原因 |
|---|---|---|
| 自签 CA + hosts + TLS 代理 | ❌ | 客户端证书校验拒绝用户 CA（`CERTIFICATE_UNKNOWN`） |
| 开 CDP 调试端口 | ❌ | XWeb 吞掉/不监听 `--remote-debugging-port` |
| Frida hook `SSL_write/read` | ❌ | 二进制 stripped，无导出符号 |
| Frida hook `PR_Write/PR_Read`（NSS） | ❌ | NSS 只做证书校验，游戏 TLS 不走它 |
| SSLKEYLOGFILE + tcpdump + tshark | ✅ 可解密 | 能拿明文，但**不能主动发请求**，只能被动看 |
| **SPKI 忽略开关 + MITM + 注入** | ✅ 最终方案 | 绕过校验，能在已登录连接上直接发查询 |

---

## 4. 详细操作步骤

以下命令假设：LXC `192.168.1.119`，代理目录 `/data/compose/39/config/jjmitm`（容器内 `/config/jjmitm`）。

### 4.1 生成 CA 与服务器证书

```bash
cd /data/compose/39/config/jjmitm

# CA
openssl req -x509 -newkey rsa:2048 -nodes -keyout ca.key -out ca.crt -days 3650 \
  -subj "/O=JJ Local Capture/CN=JJ Local Capture CA" \
  -addext "basicConstraints=critical,CA:TRUE" \
  -addext "keyUsage=critical,keyCertSign,cRLSign"

# 服务器证书（SAN 必须包含真实域名）
cat > san.ext <<'EOF'
subjectAltName=DNS:wxminigame.srv.jj.cn,DNS:wxminigame.srv.jjmatch.cn,DNS:replay.jj.cn
extendedKeyUsage=serverAuth
basicConstraints=CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
EOF

openssl req -newkey rsa:2048 -nodes -keyout server.key -out server.csr \
  -subj "/CN=wxminigame.srv.jj.cn"
openssl x509 -req -in server.csr -CA ca.crt -CAkey ca.key -CAcreateserial \
  -out server.crt -days 3650 -extfile san.ext

# 计算 SPKI（后面启动参数要用）
openssl x509 -in server.crt -pubkey -noout \
  | openssl pkey -pubin -outform der \
  | openssl dgst -sha256 -binary | base64
# 例：uWFciEPFD2abPhYna7IpkG2V4VuRWt2/sSZMASSpqPs=
```

### 4.2 部署代理

`proxy.py` 功能：

- 监听 `0.0.0.0:443`，用 `server.crt/server.key` 终止 TLS；
- 按 `Host`/SNI 只放行三个域名；
- WebSocket：转发握手、双向转发帧、记录每帧（base64 + 方向 + 头类型）；
- HTTP：转发并记录（`replay.jj.cn` 的响应体单独落盘）；
- 控制通道：轮询 `cmd.json`，把里面的 JSON 消息注入到当前 WS 连接；
- 可选自动注入：`JJ_INJECT=1` 时登录后自动发 index（`JJ_LIMIT`）并按 `oids.txt` 拉详情。

启动：

```bash
cd /data/compose/39/config/jjmitm
JJ_INJECT=0 setsid nohup python3 proxy.py >/tmp/jjmitm.log 2>&1 </dev/null &
ss -ltn | grep ':443 '
```

日志：`/data/compose/39/config/jjmitm/logs/events.jsonl`

### 4.3 容器侧配置

**(a) 把 `WeChatAppEx` 换成带 SPKI 开关的 wrapper**

```bash
R=/opt/wechat/RadiumWMPF/runtime
mv $R/WeChatAppEx.bin $R/WeChatAppEx.real

cat > $R/WeChatAppEx.bin <<'EOF'
#!/bin/sh
exec /opt/wechat/RadiumWMPF/runtime/WeChatAppEx.real "$@" \
  --ignore-certificate-errors-spki-list=uWFciEPFD2abPhYna7IpkG2V4VuRWt2/sSZMASSpqPs=
EOF
chmod +x $R/WeChatAppEx.bin
```

> SPKI 换成本次 `server.crt` 计算出的值。

**(b) hosts 指向代理**

```
192.168.1.119 wxminigame.srv.jj.cn wxminigame.srv.jjmatch.cn replay.jj.cn
```

> 容器 `/etc/hosts` 是 bind mount，不能用 `sed -i`（会 `Device or resource busy`），用 Python 重写或 `cat > /etc/hosts`。

**(c) 可选：把 CA 装进 NSS/系统库**

```bash
certutil -A -d sql:/config/.pki/nssdb -t "C,," -n "JJ Local Capture CA" -i /config/jjmitm/ca.crt
cp /config/jjmitm/ca.crt /usr/local/share/ca-certificates/jj-local-capture.crt
update-ca-certificates
```

> 有 SPKI 开关时这步不是必须，但装上便于对照实验。

### 4.4 重启运行时并验证

```bash
# 杀掉浏览器进程（容器内），微信会在打开小程序时用 wrapper 重新拉起
# 注意：只杀 --type= 为空、非 crashpad 的 WeChatAppEx 进程
# 然后通过微信搜索“JJ斗地主”打开小程序
```

验证代理日志：

```bash
grep tls_ok logs/events.jsonl | tail -1
# 期望：{"k":"tls_ok","sni":"wxminigame.srv.jj.cn",...}
grep '"k": "ws"' logs/events.jsonl | tail -3
# 期望：能看到 lobby_ack_msg 等帧
```

如果看到 `CERTIFICATE_UNKNOWN`，说明 SPKI 没生效：检查 SPKI 值、wrapper 是否被重新拉起、hosts 是否正确。

### 4.5 注入分页查询

代理的控制通道每 0.8s 检查一次 `cmd.json`，读取后删除并逐条发送。

```bash
cat > /data/compose/39/config/jjmitm/cmd.json <<'EOF'
[{"lobby_req_msg":{"queryhisbrokerindex_req_msg":{
  "userid":767264394,"hid":8009,"start":51,"limit":200,
  "condition":"eyJnYW1laWQiOjExMzh9"}}}]
EOF
```

- `start=1`、`51`、`101`… 每页 50 场；
- 返回空数组即到底；
- 用 `jq`/Python 从日志里解 `hisindex` 合并去重。

> 如果不想手动写 `cmd.json`，可以 `JJ_INJECT=1` 启动，代理登录后自动拉第一页并按 `oids.txt` 拉详情。

### 4.6 注入详情查询

把要拉的 oid 列表写成 JSON 数组，注入：

```bash
python3 - <<'EOF'
import json
oids=[l.strip() for l in open('/data/compose/39/config/jjmitm/oids.txt') if l.strip()]
cmds=[{"lobby_req_msg":{"queryhisbrokerdata_req_msg":{"hisindex":o,"hid":8009}}} for o in oids]
json.dump(cmds, open('/data/compose/39/config/jjmitm/cmd.json','w'))
EOF
```

建议每批 10–20 条、间隔 0.3–0.5s，避免服务端限流。响应里的 `hisdata` 为空的场次就是超出保留期的。

### 4.7 从日志提取

每条 WS 帧日志形如：

```json
{"k":"ws","cid":2,"dir":"s2c","host":"wxminigame.srv.jj.cn","n":29656,"hdr_type":0,"b64":"..."}
```

解析步骤：

1. `base64.b64decode(b64)`；
2. 取 `[0:4]` 类型、`[4:8]` 长度（都是小端）；
3. `body=[8:8+len]`，`json.loads(body)`；
4. `lobby_ack_msg.queryhisbrokerindex_ack_msg.hisindex` → base64 解码 → **raw_decode 循环**拿数组；
5. `lobby_ack_msg.queryhisbrokerdata_ack_msg.hisdata` → base64 解码 → XML。

### 4.8 下载逐局回放

对每场每个 `roundId`：

```
https://replay.jj.cn/api/getmatch_video.php?isReturnWithOid=true&charset=utf8&base64=1&str=<uid>|<tourney>|<match>|<stage>|<roundId>|<matchStartTime>
```

- 限速 1–2 请求/秒，失败重试 1 次；
- 返回体以 `<round` 开头即成功，否则是 `-$error$-`；
- 1477 局用 4 个 worker、约 0.8–1s/请求，约 5–8 分钟。

### 4.9 解析与昵称映射

- `parse_docs.py`：detail XML → `data/sessions.json`（含每局 roundId）
- `parse_replay.py`：逐局 XML → `data/parsed/<场次>/<roundId>.json`，并生成 `data/index.json`
- `data/names.json`：JJ 昵称 → 微信昵称映射

```json
{"百晓生横扫安娜":"莫","新手1259744067":"pale","新手1339235890":"范艾迩"}
```

映射方法：战绩界面每场的三人得分是唯一的，把界面截图里的得分与 detail XML 的 `TotalMatchScore` 对上即可（界面时间是**结束时间**，XML 是开始时间，差 30–50 分钟属正常）。

### 4.10 还原环境（务必）

```bash
# 1) 恢复原二进制
R=/opt/wechat/RadiumWMPF/runtime
rm -f $R/WeChatAppEx.bin && mv $R/WeChatAppEx.real $R/WeChatAppEx.bin
# 2) 清 hosts
# 3) 删 CA（certutil -D / 系统库）
# 4) 停代理与临时 HTTP 服务
# 5) 重启小程序运行时，确认恢复正常联网
```

---

## 5. 排错

| 现象 | 原因/处理 |
|---|---|
| `CERTIFICATE_UNKNOWN` + SNI 正确 | SPKI 开关没生效：检查 wrapper 是否被拉起、SPKI 值、hosts |
| SNI 为空/对不上 | hosts 写错域名；以抓包实际 SNI 为准（`.jj.cn`） |
| 握手后无 ServerHello、直接随机字节 | 该连接可能走 MMTLS/非标准 TLS，换连接或改用 keylog |
| `hisdata` 为空 | 场次超过约 30 天保留期，无法回放 |
| 每页只有 50 场 | 服务端分页上限，用 `start=51/101...` 翻页 |
| `hisindex` 解析报 `Extra data` | 多段 JSON 拼接，用 `raw_decode` 循环 |
| oid 精度丢失 | oid 按字符串处理，不要转 float |
| 注入后无响应 | 连接未登录完成；等 `commonlogin_ack_msg` 后再发 |

---

## 6. 脚本清单

| 文件 | 作用 |
|---|---|
| `mitm/proxy.py` | TLS MITM + WS 日志 + 注入 + 控制通道 |
| `mitm/uploader.py` | 临时 HTTP 上传（把文件送进 LXC/容器） |
| `parse_docs.py` | detail XML → sessions.json |
| `parse_replay.py` | 回放 XML → parsed JSON + index.json |
| `fetch_replays.py` / `fetch_parallel.py` | 批量下载回放 XML |
| `data/names.json` | 昵称映射（新增昵称时补一行即可，导出脚本会自动套用） |
| `viewer.html` | 本地回放器 |
| `../scripts/export_replays.py` | 把 `round_data/` 导出为账单系统可上传的 `.zip` / `.json` 回放包，并按账单系统里是否已有得分自动拆分 |

---

## 7. 上传到账单系统（回放包格式 v1）

账单系统（本项目）的「对局回放」页可以直接上传这里抓到的逐局数据。为避免每次手工挑文件，导出脚本会一次性生成：

```
round_data/export/
├── all.zip / all.json              # 全部 50 场 / 1477 局
├── matched.zip / matched.json      # 账单系统里已有得分、可自动关联的场次
├── pending.zip / pending.json      # 账单系统里还没有得分数据的场次
├── matched_sessions/<key>.json     # 每场一个单文件包（调试用）
├── pending_sessions/<key>.json     # 每场一个单文件包（测试上传用）
└── manifest.json                   # 本次导出摘要 + 自动匹配结果
```

### 7.1 编号约定（与服务器一一对应）

| 编号 | 规则 | 示例 |
|---|---|---|
| 场次编号 `session_key` | `{matchId}_{matchStartTime}`，与抓取目录同名 | `368884039_1796481260` |
| 单局编号 `round_id` | 服务器 detail 里的 `dwRoundID`；同一场内唯一 | `41010` |
| 单局全键 | `{session_key}/{round_id}`（文件路径）或 `session_id + round_id`（API） | `368884039_1796481260/41010` |

`matchStartTime` 是**Unix 秒（UTC）**；界面显示时统一换算为 **UTC+8**。账单系统里的 `game_date/game_time` 也是 UTC+8，因此自动匹配时会按「三家得分完全一致 + 结束时间比开始时间晚约 5~150 分钟」判断。

> **局序以 `sessions.json[].rounds[].roundIndex` 为准**。旧版 `parse_replay.py` 生成 `index.json` 时把 `rounds` 按 `roundId` 排序，而 JJ 的 `roundId` 会回绕（如 27 局之后出现 2048），按 roundId 排会打乱实际局序。导出脚本已改为优先读 `sessions.json` 的 `roundIndex`。

### 7.2 ZIP 包结构（推荐）

```
manifest.json
sessions/<session_key>.json
rounds/<session_key>/<roundId>.json
```

- `manifest.json`：包元信息 + 每场元数据 + 该场的 `round_ids` 数组（必须按 `roundIndex` 排序）；
- `rounds/<session_key>/<roundId>.json`：单局完整 JSON，内容与 `data/parsed/<key>/<roundId>.json` 完全一致；
- 上传接口按 `session_key + roundId` 幂等 upsert，重复上传只会更新，不会产生重复场次/单局。

`manifest.json` 示例：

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
      "game_id": 1138,
      "match_name": "微信经典斗好友房(OB版)",
      "match_start_time": 1796481260,
      "players": [
        {"nickname": "莫", "user_id": 767264394, "figure_id": 269,
         "win_game_count": 15, "total_match_score": 31,
         "jj_nickname": "百晓生横扫安娜"}
      ],
      "round_ids": [756, 8992, 10516]
    }
  ]
}
```

### 7.3 单文件 JSON 包

小批量或单场测试可以直接用 `.json`（也支持 `.json.gz`）：

```json
{
  "format": "dzz-replay",
  "version": 1,
  "exported_at": "2026-12-06T10:30:00+08:00",
  "names": {"百晓生横扫安娜": "莫"},
  "sessions": [
    {
      "session_key": "368884039_1796481260",
      "match_id": 368884039,
      "match_start_time": 1796481260,
      "players": [{"nickname": "莫", "total_match_score": 31}],
      "rounds": [
        {"roundId": 756, "time": 1796481300, "players": [], "hands": {},
         "bottom": [], "actions": [], "results": []}
      ]
    }
  ]
}
```

`rounds` 里直接放单局完整对象即可；也兼容 `{session: {...}, rounds: [...]}` 的单场包裹写法。

### 7.4 生成与上传

```bash
# 1) 在 doudizhu-bills 项目根目录生成导出包
.venv/bin/python scripts/export_replays.py \
  --source round_data --out round_data/export \
  --live-url http://192.168.1.110:8501

# 2) 上传到账单系统（网页：对局回放 → 上传回放数据）
curl -F "file=@round_data/export/matched.zip" \
     -F "auto_link=true" \
     http://192.168.1.110:8501/api/replays/upload
```

- `--live-url` 会读取账单系统的 `/api/sessions`，按得分/时间自动判断哪些场次已上传得分；
- 不加 `--live-url` 时只生成 `all.*`，不拆分；
- 也可以 `--match-file matches.json` 手工指定 `{session_key: game_session_id}`。

### 7.5 自动关联规则

1. 场次三家 `total_match_score` 与账单 `win_points` 的多重集合完全一致（误差 < 0.01）；
2. 账单 `game_date + game_time`（结束时间）比 `match_start_time`（开始时间）晚 5~150 分钟；
3. 同名玩家越多、时间差越接近 40 分钟，排序越靠前；前两名分数相同则视为歧义，不自动关联；
4. 自动关联不上的场次可在网页「关联账单」里手动选择，或等得分数据上传后点「自动关联」重新匹配。
