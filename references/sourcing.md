# 混合媒介寻源 · 直觉初筛、零 Key 档案/实事渠道与自动选段契约

> 适用场景：在同一主时间线上混编「网络真实视频/历史档案/真实历史照片 + AI 生成视频 + 代码/图解动画」。版权与署名规则见 [rights-and-credits.md](rights-and-credits.md)；本地音频库优先规则见 [audio-and-media.md](audio-and-media.md)。

## 一、核心原则：只搜 AI 拍不真、不能瞎编的高价值画面

1. **不做通用图片库，不盲搜自然风光**：常规配图与首帧静图交生图 Skill；自然风光、城市氛围、抽象隐喻与连续虚构剧情由 AI 视频通道直接生成（0 毫秒跳过网络检索）。
2. **网络寻源 100% 聚焦四类高价值实证画面**：
   - 时事新闻、公开演讲、政策/行业现场与科技产品发布会；
   - 历史纪录片、新闻片（Newsreel）、时代与工业实拍档案；
   - **真实历史/人物/事件老照片**（唯一保留的照片寻源能力：历史镜头缺真视频时拉取真实历史照片做 Ken Burns 缓推，严禁用写实 AI 假造历史影像）；
   - 真实地标/航天科研实景，以及评论/史料语境下的极短纪录片或经典影视引用。
3. **前期交互，中后段全自动直出**：开片前在 `brief.md` 一次性定好题材、画幅、区域（`cn` / `global`）与版权模式（默认 `auto_neutral` 直接放行执行），开跑后全程零中途人工卡点。

## 二、四大零 Key 主力渠道（开箱即用）与可选插件

| 渠道 | 适配器 | 覆盖内容 | Key 需求 |
|---|---|---|---|
| **Internet Archive** | `providers/archive_org.py` | 历史纪录片、20 世纪新闻片、Prelinger 时代实拍、FedFlix、公有领域老电影 | 零 Key |
| **Wikimedia Commons** | `providers/wikimedia.py` | 公共历史/地标/科学视频 + **最强真实历史照片库** | 零 Key |
| **NASA / DVIDS** | `providers/nasa_dvids.py` | 航天发射、地球/科学实拍与重大公共史料高清视频/照片 | 零 Key |
| **YouTube / B站官方频道 & Newsroom** | `providers/ytdlp_editorial.py` | 时事新闻、科技发布会、纪录片/影视评论短引（`yt-dlp` 章节/字幕定段局部拉流） | 零 Key（需本机 `yt-dlp`） |
| **Pixabay（可选，推荐）** | `providers/pixabay.py` | 现代职场/城市通用实拍视频补充（免费商用 Pixabay License，自带 24h 缓存，无 Key 静默跳过） | 可选免费 Key（`PIXABAY_API_KEY`） |
| **Pexels（可选）** | `providers/pexels.py` | 既有 Pexels Key 的现代实拍补充（无 Key 自动静默跳过，绝不阻塞） | 可选 Key（`PEXELS_API_KEY`） |

## 三、反向聚焦 G0–G4 闸门与全片簇化执行流

```sh
# 1. 校验统一整数帧生产计划并输出离线初筛与干跑预算报价（0 网络请求）
python3 scripts/svideo.py plan production_plan.json --quote-only

# 2. 全自动执行簇化寻源、局部选段、双证验片与真相感知回退
python3 scripts/svideo.py resolve --plan production_plan.json --work-dir work/

# 3. 视觉同化（禁 minterpolate、BT.709 tv 色阶、4:3 档案毛玻璃框、Pillow 来源微标）
python3 scripts/conform.py raw_clip.mp4 --out conformed/S01.mp4 --width 1920 --height 1080 --fps 30 --badge "资料画面：NASA"

# 4. 强制中性版权账本 + 编译 EDL JSON v2 + 媒介语法核验
python3 scripts/svideo.py build work/fulfilled_plan.json --out-edl work/edl.json
python3 scripts/svideo.py verify --edl work/edl.json --grammar --ledger work/source-ledger.json
```

### 四项硬门禁（由代码执行，不靠提示词自觉）
1. **整片先簇化再检索（`source_triage.py`）**：同类实体/年代镜头合并为检索簇（每簇 ≤8 镜），同源窗口间隔 ≥10s、单源占簇 ≤40%，减少 50%+ 无效查询并杜绝重复撞片。
2. **先文本定段、再局部拉流（`segment_locator.py`）**：长视频严禁整片下载——按 `chapters → 字幕时间戳 → heatmap 波峰 → [22%,60%]` 粗定 ~20s 窗，经 HTTP Range 或 `yt-dlp --download-sections` 局部拉流后，用原生单趟 FFmpeg `scdet + blackdetect + freezedetect + cropdetect`（首尾内缩 `0.4s`）切出零暗切、零黑场、零冻帧的黄金子段。
3. **双证据与真相感知回退（`source_review.py` / `source_fulfill.py`）**：`truth_mode="exact"` 必须通过「VLM 视觉 + 字幕/OCR/档案元数据」双证据才算精确事实；找不到真视频时按 `真实历史照片 Ken Burns → 代码时间线图解 → 标明「示意」的风格化画面` 回退，绝不静默用写实 AI 冒充真实历史。
4. **视觉同化与跨媒介语法（`conform.py` / `compile_edl.py`）**：禁用 `minterpolate` 光流插帧（30fps 无声空镜进 24fps 可走 `0.8x` 缓速）；强制 CFR + BT.709 `tv` + 2% 微颗粒；**AI 镜头与实拍镜头边界禁用叠化**（用硬切、动作接切或 0.35s J/L-Cut 声音桥）。AI 镜头仍按 `continuity_group` 保留 `unitctl.py` `exclusive` 锁，0 AI 镜头时零租约直出。
