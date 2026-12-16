# astrbot_plugin_otoge_stats

舞萌 DX（maimai）、中二节奏（CHUNITHM）与音击（ONGEKI）查分，以及七款街机音游查歌的 AstrBot 插件（中文名：音游统计信息）。

## 功能概览

- **曲库数据源**：原七游以 `zetaraku/arcade-songs` 为主，保留落雪（LXNS）轻量 ID/别名、水鱼（Diving-Fish）拟合定数、`otoge-db` 日服对照与 `chunirec.net` 中二鸟率等补充数据。beatmania IIDX 使用独立的 Tachi 曲库。
- **多源融合查歌（`chumai_query_song`）**：
  - 主体曲库与别名：`arcade-songs` 曲库 + 落雪（LXNS）国服 ID/别名表
  - 舞萌拟合定数与诈称判定：水鱼（Diving-Fish）`chart_stats`
  - 中二物量与统计：水鱼 `chunithmprober/music_data` + `chunirec.net`（EXP/MAS/ULT SSS+/AJ/FC 率及同定数中位数诈称判定）
  - 日服最新定数与新曲：优先使用 `arcade-songs`，缺少日服定数时用 `otoge-db` 补充；支持国服/日服定数对照与仅日服曲目
  - 音击（ONGEKI）：`arcade-songs` 全量曲目、版本、物量（含 Bell）与日服定数
- **新增四游单曲卡**：Sound Voltex 与 jubeat 由 Tachi 补版本及别名；Groove Coaster 使用主曲库的版本、日期与 BPM；太鼓达人融合 taiko.wiki 谱面数据与 OurTaiko/ESEHelper 别名。补充源不可用时保留上次有效缓存，首次无缓存时仍可使用主曲库。四游另含内置中文别名，并与原三游按曲名及曲师兼容性双向共享别名。
- **beatmania IIDX 单曲卡**：使用 Tachi 的正式 SP / DP 谱面与社区别名，补充 textage BPM 及内置中文别名。BPM 优先按兼容的游戏内 ID 关联；两源编号体系不兼容时改用无歧义曲名。textage 不可用时保留旧 BPM 缓存，无缓存则显示「—」。八游按同曲名和曲师兼容性互通别名。
- **玩家成绩画像（`chumai_query_profile`）**：
  - 通过落雪开发者接口（或水鱼）查询舞萌 B50（B35+B15）或中二 B30+N20（含 S10 候补）
  - 汇总为结构化成绩画像文本（Rating、新旧曲均分与短板、定数区间分布、SSS+/AP(AJ) 统计、Top 5 代表曲与地板 3 曲、推分候选），直接作为工具结果返回给 LLM 参考
- **中二日服排行榜出图（`chumai_chuni_rate_rank`）**：
  - 按定数或定数区间查询 chunirec 日服鸟加率/鸟率排行，渲染 Y2K Retro OS 风格长图直接发图
- **管理员指令**：
  - `/refresh`：立即异步刷新本地多源曲库缓存并回报各源条数（兼容旧指令 `/chumai_refresh`）

## 用户指令

| 指令 | 说明 |
| --- | --- |
| `/rinbind <卡号>` | 绑定或更新 RinNET 数字卡号 / ExtId。不带参数查看脱敏绑定状态；建议私聊绑定。 |
| `/mai [lx\|df\|rin]` | 舞萌 DX B50：旧曲 B35 + 新曲 B15。默认合并可用的落雪、水鱼、RinNET 成绩，同曲同谱取最高成绩。渲染为 Y2K Retro OS 风格成绩图。 |
| `/chu` | 中二节奏三服汇总：合并可用成绩，展示全曲 Top 30 与 B30 均分（不计新歌榜）。 |
| `/chu lx`、`/chu df`、`/chu rin` | 中二节奏单服：旧曲榜（B30）＋新歌榜（N20）。落雪、水鱼按国服接口分组，RinNET 按曲库最新日服版本分组；总 Rating 按 50 首计算，不含 AI 文字画像的 S10 候补。 |
| `/鸟率 <定数> [最高\|最低] [exp\|mas\|ult] [数量]` | 查询中二日服鸟率（SSS）排行榜，支持精确小数（如 `14.7`）、等级（如 `14+`）或区间（如 `14.7-14.9`）。渲染为 Y2K Retro OS 风格排行图。 |
| `/鸟加率 <定数> [最高\|最低] [exp\|mas\|ult] [数量]` | 查询中二日服鸟加率（SSS+）排行榜，支持相同定数、排序、难度过滤与数量参数。 |
| `/churank <定数> [sss\|sss+] [高\|低] [exp\|mas\|ult] [数量]` | 中二日服鸟率/鸟加率排行榜英文别名，默认指标为 `sss`（鸟率）。 |
| `/maiinfo`、`/chuinfo`、`/gekiinfo` `<曲名/别名/ID>` | 生成指定游戏的单曲信息卡。 |
| `/sdvxinfo <曲名/别名/ID>` | Sound Voltex：等级 / 定数与收录地区（兼容旧指令 `/svinfo`）。 |
| `/jbinfo <曲名/别名/ID>` | jubeat：区分 STD 与 `[2]` 谱面。 |
| `/gcinfo <曲名/别名/ID>` | Groove Coaster：谱面等级与收录版本。 |
| `/taikoinfo <曲名/别名/ID>` | 太鼓达人：星级、最大连击、最大密度与分歧（以源数据为准）。 |
| `/iidxinfo <曲名/别名/ID>` | beatmania IIDX：世代徽章、SP / DP 等级、物量与可用定级（SP：NC / HC；DP：DP Tier）。支持 Tachi ID 和谱面提供的游戏内 ID。 |
| `/geki` | 音击 RinNET Re:Fresh B110：旧曲 B50 + 新曲 N10 + 白金 P50。渲染为 Y2K Retro OS 风格成绩图。 |
| `/音游帮助` | 发送指令帮助图（兼容旧指令 `/击中萌帮助`）。 |
| `/refresh` | 管理员刷新多源曲库（兼容旧指令 `/chumai_refresh`）；开启 `jacket_auto_sync` 时同时触发后台增量曲绘同步。 |

`lx`（也可写 `lxns`）为落雪，`df`（`divingfish`）为水鱼，`rin`（`rinnet`）为 RinNET。落雪、水鱼按发言人 QQ 匹配，RinNET 需要先 `/rinbind <卡号>`，默认游戏端直连无需登录；默认查询会跳过未绑定或未启用的 RinNET（Portal 模式还需要凭证）。若部分来源查询失败，仍展示其余成绩并在图上提醒。

问奶汐「XX是什么歌」即可出图：不指定游戏时检索全部八游，命中多款时，所有卡片合为一张高清 PNG；只命中一款或用「舞萌 XX是什么歌」等方式指定游戏时，直接发送单卡。仍可直接对话查询定数/升降/拟合、文字成绩画像或中二日服鸟率排行榜。

新增自然语言游戏前缀（与曲名之间加空格或冒号）：`sdvx` / `sv` / `声音漩涡` / `声涡` / `sound voltex`；`jubeat` / `jb` / `乐动魔方` / `乐动` / `魔方`；`gc` / `groove coaster` / `音炫轨道` / `音炫` / `过山车`；`taiko` / `太鼓` / `太鼓达人`；`iidx` / `二寺` / `beatmania` / `beatmania iidx` / `2dx` / `bm2dx`。

## 曲绘（封面）机制

- 曲绘主源统一为 `arcade-songs`：`https://dp4p6x0xfi5o9.cloudfront.net/{game}/img/cover/{image_name}`
- 本地落盘路径：`data/plugin_data/astrbot_plugin_otoge_stats/jackets/{game}/{image_name}`，并按魔数校验图片后原子写盘（tmp → replace）。
- `jacket_auto_sync`（默认开启）会在启动与曲库刷新时后台**增量**预下载六款有封面游戏的原尺寸曲绘，已缓存高清文件自动跳过，不阻塞对话。支持 JPG / PNG / GIF 原样缓存；太鼓达人不下载占位封面，信息卡以分类与星级徽章替代；IIDX 同样不下载曲绘，改用世代徽章。

## 配置说明

在 AstrBot 面板插件配置中设置：
- `developer_token`：落雪 Developer Token（查玩家画像必填，查歌免填）
- `diving_fish_token`：水鱼 Developer Token（选填）
- `rinnet_protocol`：默认 `game`（游戏端直连，无需账号、密码或 JWT）；`portal` 保留原有网页 JWT 查询。
- `rinnet_api_base`：直连默认 `http://aqua.naominet.live`，支持 HTTP 和 HTTPS（HTTPS 证书须受信任）；切换到 `portal` 时请同时将地址改为 `https://portal.naominet.live`，仅本机地址允许用 HTTP。留空禁用 RinNET。如果升级前已有 Portal 配置，请保留原地址并选择 `portal`，或切换到 `game` 并换成直连地址。
- `rinnet_aimedb_port`：仅直连使用，默认 TCP `22345`，与基础地址使用同一主机。直连模式下，去掉分组空格和连字符后，1–10 位纯数字按 ExtId（32 位正整数）解释，不访问 AimeDB；11–20 位数字按 Aime 卡号处理，左补零至 20 位后由 AimeDB 换算。建议私聊绑定，只查询自己的成绩并仅连接受信任的服务。
- `rinnet_username` / `rinnet_password`：仅 Portal 使用，用于自动登录获取 JWT，也可改用下面的 Token。
- `rinnet_access_token` / `rinnet_refresh_token`：仅 Portal 使用，选填 Refresh Token 以便全局 Access Token 遇到 401 时自动刷新。请在管理面板配置，不要在群聊发送凭证。
- `default_game`：`auto` / `maimai` / `chunithm` / `ongeki`
- `jacket_auto_sync`：是否在启动与刷新时后台增量预下载六款有封面游戏的原尺寸曲绘（默认开启）
- `cache_refresh_hours`：自动刷新间隔（默认 24 小时）
- `enable_jp_diff`：是否启用 `otoge-db` 日服对照
- `enable_chunirec_stats`：是否启用 `chunirec` 统计与诈称判定
- `chuni_rank_limit`：中二日服鸟率排行榜默认展示条数
- `request_timeout`：HTTP 请求超时秒数（默认 15 秒）

## 本地测试

```bash
python -B -m unittest discover -s tests -p "test*.py"
```

## 许可

MIT
