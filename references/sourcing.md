# 混合媒介寻源 · 导演结构化初筛、零 Key 实证渠道与真实视觉验片契约

> 适用场景：在同一主时间线上混编「网络真实视频/历史档案/真实历史照片 + 静帧动效 + AI 生成视频 + 代码/图解动画」。版权与总账规则见 [rights-and-credits.md](rights-and-credits.md)；本地音频优先见 [audio-and-media.md](audio-and-media.md)。

## 一、核心分工：LLM 导演负责语义，确定性脚本负责闸门

1. **导演结构化输出优先**：LLM 导演生成 `production_plan.json` 时，为每个镜头明确填写 `truth_mode`、`entity`、`entity_type`、`action`、`category`、`preferred_modality` 与双语 `search_queries: {en, zh}`（脚本内置正则仅作缺省兜底，不再拿纯数字年份去英文库盲搜）。
2. **五大视觉模态清晰分流**：
   - `sourced_video`：时事新闻、科技发布会、1880–2017 历史纪录片/新闻片、公开演讲、评论性极短影视引用；
   - `sourced_archival_photo`：真实历史老照片 Ken Burns 缓推（仅限历史/人物/事实类，严禁用写实 AI 冒充历史影像）；
   - `code_motion`：公式、图表、机制原理、软件 UI 推导；
   - `still_image_kenburns`：公元前/1880 前古代史插画、低运动概念静帧（省去高额视频大模型调用）；
   - `direct_ai`：自然风光、氛围空镜、虚构剧情与需要复杂动态的视频镜头。
3. **前期定策略 + 后台全自动 + 仅黄区例外单点确认**：常规项目零中途打扰；含高风险 `exact` 事实镜头且视觉复核置信度处于黄区（`0.55..0.82`）时，仅生成一张 `exception_review_sheet.png` 供作者一次性 30 秒拍板（不逐镜打断）。

## 二、四大零 Key 主力渠道与可选免费插件

| 渠道 | 适配器 | 覆盖内容 | Key 需求 |
|---|---|---|---|
| **Internet Archive** | `providers/archive_org.py` | 历史纪录片、20 世纪新闻片、Prelinger 档案、公有领域老电影 | 零 Key |
| **Wikimedia Commons** | `providers/wikimedia.py` | 公共历史/地标/科学视频 + **过滤地图/图标后的真实历史老照片** | 零 Key |
| **NASA** | `providers/nasa_dvids.py` | 航天发射、地球/科学实拍与历史航天任务高清视频/照片（自动识别第三方版权声明） | 零 Key |
| **YouTube / B站双路（`yt-dlp`）** | `providers/ytdlp_editorial.py` | 时事新闻、科技发布会、中文实拍（含 `bilisearch` 双路、24h 搜索缓存、深度章节/VTT 字幕定段与 `ffprobe` 物理静音核验） | 零 Key（需 `yt-dlp`；可选 `.env` 配 Cookie/代理） |
| **Pixabay（可选，推荐）** | `providers/pixabay.py` | 现代办公/城市通用实拍视频补充（免费商用 R1，24h 缓存，自动适配横竖屏；禁用于 `exact` 实证） | 可选免费 Key（`PIXABAY_API_KEY`） |
| **Pexels（可选）** | `providers/pexels.py` | 既有 Pexels Key 的现代实拍补充（无 Key 自动静默跳过） | 可选 Key（`PEXELS_API_KEY`） |

## 三、端到端可执行流水线（零假闭环）

```sh
# 1. 由旁白节拍生成累计边界零漂移的 production_plan.json，并跑离线初筛报价
python3 scripts/production_plan.py build beats.json --project demo --out work/plan.json
python3 scripts/svideo.py plan work/plan.json --out work/triaged.json --quote-only

# 2. 寻源 + 深度锚点切片 + 批量解析音频库（未附 --verdicts 时进入 PENDING_VISUAL_REVIEW 并产出单张拼图 sourcing_montage.png）
python3 scripts/svideo.py resolve --plan work/triaged.json --work-dir work/ --resolve-audio

# 3. 宿主多模态 Agent（或外部 VLM）看 sourcing_montage.png 产出 verdicts.json，经双证门禁正式晋升 ADMITTED
python3 scripts/svideo.py resolve --plan work/triaged.json --work-dir work/ --verdicts work/verdicts.json --resolve-audio

# 4. 物理批量同化（逐镜独立 CFR MP4、实测静音、真烧角标与 AI 元数据）-> 核验权利总账 -> 编译 EDL v2 -> 叠加+多轨混音直出成片
python3 scripts/svideo.py build work/fulfilled_plan.json --conform --assemble --apply-overlays \
  --narration work/narration.wav --out-edl work/edl.json --out-mp4 work/final.mp4

# 5. 全链跨文件终验（EDL + 语法 + 账本 + 磁盘真实 SHA-256 绑定 + 成片解码/画幅/音轨核验）
python3 scripts/svideo.py verify --edl work/edl.json --grammar --ledger work/source-ledger.json --video work/final.mp4 --plan work/fulfilled_plan.json
```

### 五项由代码核验的检查
1. **反重跑污染与动作级簇化（`source_triage.py`）**：重跑默认清除过期 `local_file/sha256`（仅指纹一致且已核验复用保留）；簇键含 `action` 与 `truth_mode`，杜绝不同动作共享同一搜词池。
2. **深度定段 + FFmpeg 返回码硬校验（`segment_locator.py`）**：先拉 `chapters / VTT subtitle_hints / heatmap` 再分段抓取；FFmpeg 扫描非零退出直接报错，绝不把报错日志误判成“零黑帧干净片段”。
3. **无视觉裁决绝不 `ADMITTED`（`source_review.py` / `source_fulfill.py`）**：`exact` 必须同时满足**显式视觉证据（`visual` + `semantic_match ≥ 0.80` + 显式 `era_match ≥ 0.70`）+ 独立非视觉佐证（`caption/ocr/metadata/archive_record`）**，仅凭 metadata 或联系表缺失一律拒收。
4. **先物理执行、后签发账本（`conform.py` → `rights.py`）**：`rights.py` 绝不虚构 `on_screen_verified`、`audio_stripped`、`ai_disclosure_embedded` 或 64 个零哈希；必须由 `conform.py` 真实转码、烧标、`ffprobe` 验音后才准放行。
5. **跨文件防篡改绑定（`svideo.py verify`）**：强制核对 EDL 与 `source-ledger.json` 同项目、逐镜覆盖、等级一致、实际剪辑时长未超授权区间、磁盘真实 SHA-256 匹配且成片画幅/帧率/音轨符合计划。

### 片名、章节标题与静态叠层

在无字底片上排标题。EDL 的 overlay_tracks 每项填写 timeline_start、timeline_end（秒）和 spec。直接运行 assemble_edl.py 时加 `--apply-overlays`。示例依次为章节卡和预排好的静态透明片名。

```json
[
  {"timeline_start":0,"timeline_end":2,"spec":{"template":"chapter_card","props":{"text":"春日来信","font_file":"fonts/title.ttf"}}},
  {"timeline_start":2,"timeline_end":6,"spec":{"image":"art/title.png","x":64,"y":120}}
]
```

字体和静态图用 EDL 或独立叠层 JSON 所在目录内的相对路径。制片单编成 EDL 时两者放同一目录。指定文件只影响卡片主行，保留副行和独立来源角标的原定样式。使用已授权文件的默认字面，缺字、文件无效、越界会终止。核对输出中的文件名、字面与 SHA-256。省略 font_file 时继续使用系统候选。静态图用 image，带透明通道的动态片段用 alpha_video，二者不能混用。未压入的来源角标会与标题分别编轨，确保位置互不遮挡。
