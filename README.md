# astrbot_plugin_chumai_stats

舞萌 DX（maimai）与中二节奏（CHUNITHM）音游情报与玩家实力画像 AstrBot 插件。

## 功能概览

- **多源融合曲库查歌（`chumai_query_song`）**：
  - 主体曲库与别名：落雪（LXNS）国服曲库与别名表
  - 舞萌拟合定数与诈称判定：水鱼（Diving-Fish）`chart_stats`
  - 中二物量与统计：水鱼 `chunithmprober/music_data` + `chunirec.net`（EXP/MAS/ULT SSS+/AJ/FC 率及同定数中位数诈称判定）
  - 日服最新定数与新曲：`otoge-db`（自动标注国服 vs 日服升降定数差，并收录日服未在国服配信的新曲）
- **玩家 B50 高密度实力画像（`chumai_query_profile`）**：
  - 通过落雪开发者接口查询舞萌 B50（B35+B15）或中二 B50（B30+N20）
  - 提炼为 400–700 字高密度实力画像（Rating、新旧曲均分与短板、定数区间分布、SSS+/AP(AJ) 统计、Top 5 代表曲与地板 3 曲），供 LLM 直接做高手向锐评与推分建议
- **管理员指令**：
  - `/chumai_refresh`：立即异步刷新本地多源曲库缓存并回报各源条数

## 配置说明

在 AstrBot 面板插件配置中设置：
- `developer_token`：落雪 Developer Token（查玩家画像必填，查歌免填）
- `default_game`：`auto` / `maimai` / `chunithm`
- `cache_refresh_hours`：自动刷新间隔（默认 24 小时）
- `enable_jp_diff`：是否启用 `otoge-db` 日服对照
- `enable_chunirec_stats`：是否启用 `chunirec` 统计与诈称判定
- `request_timeout`：HTTP 请求超时秒数（默认 15 秒）

## 本地测试

```bash
python -m unittest discover -s tests
```

## 许可

MIT
