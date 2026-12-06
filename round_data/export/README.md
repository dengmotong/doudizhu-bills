# 回放数据包（可直接上传）

本目录由 `scripts/export_replays.py` 生成，格式 `dzz-replay` v1。
场次编号 `session_key = {matchId}_{matchStartTime}`，单局编号沿用服务器 `dwRoundID`。
**局序以 `round_data/sessions.json` 的 `roundIndex` 为准**；`index.json` 旧版按 roundId 排序，不能用来判断先后。

> 2026-12-06 修正：线上 http://192.168.1.110:8501 当前为 50 场 / 1477 局，全部已关联对局记录。
> 本次重新导出的包已按真实局序重排；例如 `368884039_1795268537` 的第 24 局现在是 roundId 60214（对应截图 24/30）。

## 文件

| 文件 | 内容 | 用途 |
|---|---|---|
| `all.zip` / `all.json` | 50 场 / 1477 局 | 全量数据，推荐上传 |
| `matched.zip` / `matched.json` | 50 场 / 1477 局 | 对局记录里已有得分、可自动关联的全量场次 |
| `matched_sessions/<key>.json` | 每场一个单文件包 | 逐场上传/测试 |
| `pending.zip` / `pending.json` | 无 | 当前没有未匹配得分的场次；脚本会清理旧文件 |
| `manifest.json` | 导出摘要 + 自动匹配结果 | 核对场次 → 对局记录 id |

## 上传

网页：**对局回放 → 上传回放数据**，选择 `all.zip` 或任意单文件包即可。
单场补传也可以在对局记录页点「⬆ 上传回放」。

接口：

```bash
curl -F "file=@all.zip" -F "auto_link=true" \
  http://192.168.1.110:8501/api/replays/upload
```

上传是幂等的：重复上传同一场/同一局只会更新 `round_index` 等字段，不会重复插入。

## 重新生成

```bash
# 在 doudizhu-bills 项目根目录
.venv/bin/python scripts/export_replays.py \
  --source round_data --out round_data/export \
  --live-url http://192.168.1.110:8501
```

详细格式见 `round_data/DATA_ANALYSIS.md` §2.1 / `round_data/CAPTURE.md` §7。
