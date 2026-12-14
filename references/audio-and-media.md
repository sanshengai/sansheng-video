# 共享底座 · 声音、素材与 Profile 接入

> 管理声音来源优先级、可选本地 `profile` 配置、开源在线音效/素材 CLI 与便携本地 TTS 入口。响度、真峰值与声音层级标准见 [standards.md](standards.md)。

## 一、资源与本地优先音频引擎（UCS-Lite v3）

每次会话先在 Skill 根目录运行 `python3 scripts/svideo.py capabilities`（或 `python3 setup.py --capabilities --json`）：
- **本地优先强制顺序**：保留合格镜头原声 → 查询本地精简核心音频库（`scripts/audio_resolver.py` 或 `profile` 挂载库）→ 软偏好在 **10%–20% 容差内（score 0.72–0.85）直接近似采用并按需加 1.8kHz 人声口袋微调** → 仅当拿到明确 `gap_receipt`（且 `fallback_allowed: true`）才在线检索开源素材或走已授权生成通道。
- **正交封闭标签体系（`schemas/audio-catalog.schema.json`）**：10 大 BGM 功能类（`BGM_EXPLAIN / TECH / BIZ_NEWS / HISTORY / WARM / UPBEAT / TENSION / PROMO / REFLECT / OUTRO`）+ 12 大 SFX/环境主类（`SFX_UI / SWISH / IMPACT / BUILD / DATA / TIME / OFFICE / MEDIA / FOLEY / AMB_ROOM / AMB_CITY_NATURE / SFX_REACTION`）+ 4 正交轴（`mood / energy 1..5 / dialogue_fit / texture`），核心库零 `unknown`。
- **纯本机 DSP 分析、短曲无缝循环与精准混音**：
  ```sh
  # 1. 纯本机 DSP 自动提取 LUFS/BPM/人声频段占比/循环点与 15ms SFX 瞬态锚点
  python3 scripts/audio_dsp_ingest.py track.mp3 --kind music
  # 2. 本地优先检索（支持中英文同义词、具体动作词精准区分、防疲劳衰减与 10-20% 容差）
  python3 scripts/svideo.py resolve --audio-kind sfx --audio-class 键盘 --audio-action typing
  python3 scripts/audio_resolver.py --catalog catalog_v3.json resolve --kind music --class-id 理性科普 --mood 专注 --under-dialogue
  # 3. 核查核心编制覆盖率与缺口（公开最低编制 136 条：40 BGM + 96 SFX）
  python3 scripts/audio_resolver.py --catalog catalog_v3.json coverage
  # 4. 短 BGM 节拍无缝循环拼接并保留自然尾奏（如 60s -> 180s）
  python3 scripts/bgm_stitcher.py short_bgm.mp3 --out bed_180s.wav --duration 180
  ```
- **已配置 Profile**（经 `SANSHENG_VIDEO_PROFILE_DIR` 或仓根 gitignored `profile/` 软链指向目录内的 `profile.json`）：读取 `context_file`、`brand`、`media_library` 与 `delivery` 覆盖项；未配置时走纯开源中性模式。

## 二、声音来源优先级与许可红线

1. **取用顺序**：保留合格原声 → 本地核心/扩展库（`audio_resolver.py`）→ 确实缺件（带 `gap_receipt`）再在线检索开源素材或生成。
2. **许可硬底线**：统一按 [rights-and-credits.md](rights-and-credits.md) 的 R0–R4 写入 `source-ledger.json`；CC BY 与片内署名曲目（如 SoundImage）必须完整履行对应署名位置；NC/ND/SA 与未知许可禁入常规商用成片。
3. **混音与响度命令**：
   - 双轨/多轨确定性包络混音（支持 `--vocal-eq-nudge` 温和挖出 1.8kHz 人声口袋）：`python3 scripts/mix_production_audio.py`
   - 独立两遍 EBU R128 响度归一：`python3 scripts/normalize_loudness.py input.mp4 --platform shipinhao --out output.mp4`（支持 `--lufs` 显式覆盖目标值，自动保持 48 kHz 采样率防时长漂移）。

## 三、便携开源素材与配音 CLI（无外部服务时可用）

### 1. Openverse 开源音效（`scripts/openverse_audio.py`）
- 仅检索可商用许可（CC0 / CC BY），外寻前先持本地 `audio_resolver.py` 产出的 `gap_receipt`（`--gap-receipt` 强验 `fallback_allowed: true`），每轮最多浏览 3 条候选并保存来源回执：
  ```sh
  python3 scripts/openverse_audio.py search "soft page turn" --limit 3 --gap-receipt work/gap.json --out assets/candidates.json
  python3 scripts/openverse_audio.py fetch --record assets/candidates.json --id <asset_id> --output assets/page_turn.mp3
  ```

### 2. 可选现代办公/城市实拍补充（`providers/pixabay.py`、`scripts/stock_media.py`）
- 配置 `PIXABAY_API_KEY`（当前免费开放，自动 24h 缓存）或既有 `PEXELS_API_KEY` 时，仅对现代办公/城市实拍镜头启用（不搜自然风光与通用空镜）：
  ```sh
  python3 scripts/stock_media.py search "modern tech office" --orientation landscape --out stock/candidates.json
  ```

### 3. 便携本地配音接口与对话表演（`scripts/synthesize_narration.py`）
- 若宿主或 `profile` 已指定专用配音服务（如云端批处理或统一旁白脚本），优先走宿主/profile 指定入口；纯离线便携环境可使用 `scripts/synthesize_narration.py`（支持用户自装的 Kokoro / VoxCPM2，配置示例见 `examples/tts/`，未安装时不自动下载）。
- **角色对话表演要点**：切分自然句间气口，按情绪而非固定机械倍率控速；多角色对白每句切点保留 0.1–0.2s 呼吸，避免字头字尾互咬。
