# 回放数据包（可直接上传）

本目录由 `scripts/export_replays.py` 生成，格式 `dzz-replay` v1。
场次编号 `session_key = {matchId}_{matchStartTime}`，单局编号沿用服务器 `dwRoundID`。

> 2026-12-06：线上 http://192.168.1.110:8501 已有 50 场 / 1477 局回放（47 场已关联对局记录，3 场暂无得分数据）。
> `matched.zip`（22 场）与 `pending.zip`（28 场）是当时的拆分快照，仍可用于重复上传/测试；上传是幂等的。

## 文件

| 文件 | 内容 | 用途 |
|---|---|---|
| `matched.zip` / `matched.json` | 22 场 / 646 局 | 对局记录里已有得分、已自动关联的场次 |
| `pending.zip` / `pending.json` | 28 场 / 831 局 | 对局记录里还没有得分数据的场次，用于测试上传 |
| `pending_sessions/<key>.json` | 每场一个单文件包 | 想逐场测试时上传 |
| `matched_sessions/<key>.json` | 每场一个单文件包 | 调试用 |
| `all.zip` / `all.json` | 50 场 / 1477 局 | 全量数据 |
| `manifest.json` | 导出摘要 + 自动匹配结果 | 核对场次 → 对局记录 id |

## 上传

网页：**对局回放 → 上传回放数据**，选择 `pending.zip` 或任意单文件包即可。

接口：

```bash
curl -F "file=@pending.zip" -F "auto_link=true" \
  http://192.168.1.110:8501/api/replays/upload
```

上传是幂等的：重复上传同一场/同一局只会更新，不会重复插入。

## 重新生成

```bash
# 在 doudizhu-bills 项目根目录
.venv/bin/python scripts/export_replays.py \
  --source round_data --out round_data/export \
  --live-url http://192.168.1.110:8501
```

详细格式见 `round_data/DATA_ANALYSIS.md` §2.1 / `round_data/CAPTURE.md` §7。
