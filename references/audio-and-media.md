# 共享底座 · 声音、素材与 Profile 接入

> 管理声音来源优先级、可选本地 `profile` 配置、开源在线音效/素材 CLI 与便携本地 TTS 入口。响度、真峰值与声音层级标准见 [standards.md](standards.md)。

## 一、资源与本地优先音频引擎（UCS-Lite v3）

每次会话先在 Skill 根目录运行 `python3 scripts/svideo.py capabilities`（或 `python3 setup.py --capabilities --json`）：
- **统一取用次序（配乐、音效、环境声、转场、品牌件都按这张表，不各走各的）**：

  | 级 | 来源 | 什么时候停在这一级 |
  |---|---|---|
  | 0 | **系列已锁定件**：制作单或系列契约指定的曲池、片头片尾、标志音 | 有锁定就用锁定，不拿素材库的“更好选择”替换 |
  | 1 | **镜头自带**：合格的原声与原生拟音；转场先靠硬切与匹配剪辑 | 原声干净、切点本身成立，就不再加素材 |
  | 2 | **素材库**：profile 挂载库（`library_first: true` 时唯一入口）；无 profile 时用 `audio_resolver.py` 通用目录 | 先看动作、画面节奏和旁白是否合适，同样贴合再按栏目和近期取用轮换 |
  | 3 | **在线开源素材**（Openverse 等，只收可商用许可） | 要求回执 `fallback_allowed: true`；适合真实录音类音效与环境声 |
  | 4 | **生成**（已授权的音乐、音效模型） | 同样要求回执；适合有明确结构或时长要求的配乐，用完入库 |

- **回执怎么读**：`needs_menu_review` = 没听懂或没把握，**不是缺素材**，看完库的菜单后在该条写 `asset_id` 点名；确认真没有，写 `confirmed_missing: true` 重跑，才会拿到放行回执。`pinned_asset_unusable` = 点名的素材已否决或限其他项目。
- **声音清单（`plan.audio_cues[]`）**：`{"id", "kind": "music|sfx|ambience", "brief": "一句话说清要什么", "at_s": 点音效必填, "gain_db", "under_dialogue", "asset_id", "skip"}`。挂载库优先看 `brief`；通用目录用 `class_id / mood / action`。有意留白写 `skip: true`。`build` 遇到没落实的声音会停下并逐条列出，不会静默丢掉。
- **通用目录的容差**：仅对 `audio_resolver.py` 生效，score 0.72–0.85 可近似采用并按需加 1.8kHz 人声口袋微调。它只按大类与情绪打分，满分也不等于贴合，采用前核对标题与用途。
- **正交封闭标签体系（`schemas/audio-catalog.schema.json`）**：10 大 BGM 功能类（`BGM_EXPLAIN / TECH / BIZ_NEWS / HISTORY / WARM / UPBEAT / TENSION / PROMO / REFLECT / OUTRO`）+ 12 大 SFX/环境主类（`SFX_UI / SWISH / IMPACT / BUILD / DATA / TIME / OFFICE / MEDIA / FOLEY / AMB_ROOM / AMB_CITY_NATURE / SFX_REACTION`）+ 4 正交轴（`mood / energy 1..5 / dialogue_fit / texture`），核心库零 `unknown`。
- **纯本机 DSP 分析、短曲无缝循环与精准混音**：
  ```sh
  # 1. 纯本机 DSP 自动提取 LUFS/BPM/人声频段占比/循环点与 15ms SFX 瞬态锚点
  python3 scripts/audio_dsp_ingest.py track.mp3 --kind music
  # 2. 本地优先检索（支持中英文同义词、具体动作词精准区分、防疲劳衰减与 10-20% 容差）
  python3 scripts/svideo.py resolve --audio-kind sfx --audio-class 键盘 --audio-action typing
  python3 scripts/audio_resolver.py --catalog catalog_v3.json resolve --kind music --class-id 理性科普 --mood 专注 --under-dialogue
  # 3. 核查核心编制覆盖率与缺口（通用目录的类型统计，不能代替逐镜判断）
  python3 scripts/audio_resolver.py --catalog catalog_v3.json coverage
  # 4. 短 BGM 节拍无缝循环拼接并保留自然尾奏（如 60s -> 180s）
  python3 scripts/bgm_stitcher.py short_bgm.mp3 --out bed_180s.wav --duration 180
  ```
- **已配置 Profile**（经 `SANSHENG_VIDEO_PROFILE_DIR` 或仓根 gitignored `profile/` 软链指向目录内的 `profile.json`）：读取 `context_file`、`brand`、`media_library` 与 `delivery` 覆盖项；`media_library` 声明 `tool` 与 `cue_protocol: 1` 时，`svideo.py resolve` 把声音清单整体交给它（stdin 传 `{project, cues}`，返回 `{results}`，形状同 `audio_resolver`），工具出错即停，不回落别处；未配置时走纯开源中性模式。

### 让同一份清单从选音跟到成片

常用配乐与音效争取有 80%–90% 或更多来自已有库。按项目复盘，单片不设配额。合适的声音可以重复，尤其同场动作和系列标志音。轮换时优先避开同源变体，不因重复开生成任务。缺口先复查菜单，确实欠缺再集中补。锁定、原声和有意安静的段落先排除。

例如给四张照片的出现时刻配上快门，随后加一个提示音。落点采用成片秒数，短音起点可以按库中测得的瞬态修整。音效的 `duck_db` 是旁白区间衰减量，设 0 保留音量。拟音、设计音效、环境默认分别衰减 2、3、4 dB。

```json
{"project":"旅行/第一集","audio_cues":[
  {"id":"click","kind":"sfx","role":"foley","brief":"单次快门","at_s":[0.4,0.9,1.4,1.9],"gain_db":-11},
  {"id":"done","kind":"sfx","role":"design","brief":"提示短铃","at_s":2.05,"duck_db":3}
]}
```

```sh
python3 scripts/svideo.py resolve --audio-only --plan sound.json --work-dir picks
python3 scripts/svideo.py mix --video picture.mp4 --plan picks/audio_plan.json --narration voice.wav --speech-intervals speech.json --stems-dir stems --out-mp4 mix.mp4
python3 scripts/svideo.py verify --video mix.mp4 --plan picks/audio_plan.json
python3 scripts/compare_audio.py mix.mp4 revision.mp4 --start 0.25 --duration 3 --out listen
```

- `speech.json` 是旁白区间数组，如 `[[0,2.85]]`。没有旁白就省去两个人声参数。已有画面默认保留原声，已有渲染回执时给 `mix` 传 `--parent-receipt`。新片在制作单写同一份 `audio_cues`，用 `build --assemble --stems-dir stems`。保留源声须指定 `--audio-mode source`。已有 `.mix.json` 的成片不能再默认叠加原声。优先使用干净底片，确认要舍弃全部旧声轨时给 `mix` 传 `--source-audio replace`，并重新提供需保留的旁白等分轨。每版用新输出名和分轨目录。多段配乐先编成一条连续音轨。
- `kind: ambience` 也写 `at_s`。锁定素材填完整 `asset_id`、`locked: true`，可加母版 `sha256`。锁定混音则复制上版 `.mix.json` 中对应分轨的哈希到清单顶层，如 `locked_stems` 的 `narration` 字段。分轨为总线响度处理前的 48 kHz 浮点 WAV，静音占位轨不计作选用。局部对比保留动态，两段相差超过 0.3 LU 会报错。听感要另外复核。
- 商用项目在清单顶层写 `commercial: true`，或解析时传 `--commercial`。商用混音和装配要用无声画面或替换旧音轨。每条配乐、音效和环境声都要经受信任的本机库按项目和用途实时复核，包括旧版、手填或通用目录中的选择。先将外来录音及授权依据交库审核。路径、哈希、作者、许可、来源和署名须与制作单一致。需挂载库显式返回 `commercial_checked: true`。在 `selected` 返回 `library_usage: 1` 的库需支持按编号和 `expected_sha256` 复核，成功混音才接收 `used_in` 成片路径。只查找、试选和验证不登记。离线工具故障先恢复索引，不能据此改走外部来源。旧协议仍可解析普通清单。
- `mix` 将音频总账与署名清单写入相邻的 `<片名>.inputs/`，画面沿用原总账。`verify` 同时传计划和成片才能对照落点与分轨。成片需继续按对应路线检查交付格式、听感和实际片尾署名。
- `.mix.json` 中的 `audio_tracks` 列出每个落点，`library_tracks` 只列经库复核的部分。`origin_kind` 区分既有库 `library`、当次生成 `generated`、外部 `external` 和未知 `unknown`。AI 标志与入库时间独立，未知留空。涉及 AI 披露时先把提示做进成片，再按实际填写 `ai_disclosure_embedded`。
- 未入库音频可在原文件名后附加 `.source.json`，记录 `project`、`asset_id`、`output_sha256`、`origin_kind` 和已知的 `ai_generated`。生成记录还需 `engine` 和 `generated_at`。外部记录的 `creator`、`license` 和 `source_page` 应匹配制作单。此记录仅用于溯源。

## 二、声音来源与许可

1. **取用顺序**：按第一节统一次序，不另设一套。
2. **许可**：统一按 [rights-and-credits.md](rights-and-credits.md) 的 R0–R4 写入 `source-ledger.json`；CC BY 与片内署名曲目（如 SoundImage）必须完整履行对应署名位置；NC/ND/SA 与未知许可禁入常规商用成片。
3. **混音与响度命令**：
   - 双轨/多轨确定性包络混音（支持 `--vocal-eq-nudge` 温和挖出 1.8kHz 人声口袋）：`python3 scripts/mix_production_audio.py`
   - 独立两遍 EBU R128 响度归一：`python3 scripts/normalize_loudness.py input.mp4 --platform shipinhao --out output.mp4`（支持 `--lufs` 显式覆盖目标值，自动保持 48 kHz 采样率防时长漂移）。
4. **计划有声的无对白/弱对白叙事片混音要点**：
   - **适用边界**：仅适用于计划有声的无对白/弱对白叙事片；计划无声片（`--silent`）保持零音轨不补音，有旁白或对白片仍按 [standards.md](standards.md) 人声领衔。
   - **按实听决定镜头原声去留**：干净贴画的原生拟音保留；含人声、配乐串音或明显失真时，在终混用 `svideo.py mix --source-audio replace` 替换。该参数会舍弃整条旧声轨，要留的原生拟音须另作声音条目传入；`raw/` 原片保留不可变。
   - **重叠频段先听再微调**：拟音、环境声与配乐打架时先实听再小幅处理重叠频段，不套用一刀切频点。
   - **情绪节点短暂留白**：允许在情绪节点短暂留白（在声音清单记 `skip: true`），静音起止做短淡化防爆音。
   - **可选声音样片预演**：多镜开工前可先做短声音样片预演声景层级，计划无声片与单镜短片不适用。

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
