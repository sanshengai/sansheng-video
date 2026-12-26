# sansheng-video · 叁笙视频

**单入口全自动视频制作 Skill：把零 Key 实证寻源、AI 生成短片、代码与数理动画、真实媒体剪辑、本地优先配乐音效与封面/流媒体交付连成一条统一的整数帧时间线工程。**

[![MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE) [![CI](https://github.com/sanshengai/sansheng-video/actions/workflows/ci.yml/badge.svg)](https://github.com/sanshengai/sansheng-video/actions/workflows/ci.yml) [![Stars](https://img.shields.io/github/stars/sanshengai/sansheng-video)](https://github.com/sanshengai/sansheng-video) [![Release](https://img.shields.io/github/v/release/sanshengai/sansheng-video)](https://github.com/sanshengai/sansheng-video/releases)

中文说明在前，English guide 在文末。版本变化与迁移说明见 [CHANGELOG](CHANGELOG.md)。

## 核心定位（单时间线 · 混合媒介全自动架构）

本 Skill 坚持**「铁血卡终态，松绑中间过程」**：前期制作单确认后中后段全自动直出，整片以 `production_plan.json` → `EDL JSON v2` 为唯一时间真源，各镜头按叙事责任自主选择「零 Key 实证寻源 / AI 生成 / 代码图解与稀疏叠加 / 真实剪辑」，并由确定性代码守住响度、解码、CFR/BT.709 同化、中性五级版权总账、DOM/SVG 碰撞与提示词硬雷。

| 主线 | 覆盖场景 | 核心文档与工具链 |
|---|---|---|
| **混合媒介寻源与同化** | 时事新闻、科技发布会、历史纪录片/新闻片、真实历史老照片与评论性极短影视引用（Internet Archive / Wikimedia / NASA / `yt-dlp` 零 Key 主力，自然风光与氛围空镜直走 AI） | [sourcing.md](references/sourcing.md)、[rights-and-credits.md](references/rights-and-credits.md)；`svideo.py`、`production_plan.py`、`source_triage.py`、`source_fulfill.py`、`segment_locator.py`、`conform.py`、`rights.py`、`source_ledger.py` |
| **路线 A · AI 生成视频** | 逐镜短片、自然风光与氛围空镜、动漫短剧、绘本/历史动画、参考片复刻与局部换品换人（Google Flow Omni 1.2 & Veo / Muse / Grok / Seedance / 可灵 / MiniMax H3 / Sora 等）；含默认明亮通透与宽景策略、连续组同源锁定与防冲突租约 | [ai-video.md](references/ai-video.md)、[ai-adapters.md](references/ai-adapters.md)、[Muse 分镜与验片](references/muse.md)、[production-ops.md](references/production-ops.md)、[remake-swap.md](references/remake-swap.md)；`assemble_shot_requests.py`、`lint_video_prompt.py`、`unitctl.py`、`fleet_lease.py`、`compile_remake_plan.py`、`audit_clip_stability.py` |
| **路线 B · 代码动画与稀疏叠加** | 文章/课程转视频、产品宣传片、真实网页演示、段落级单舞台科普图解、数理化推导，以及叠在实拍/AI 底片上的稀疏 Alpha 透明信息卡 | [code-animation.md](references/code-animation.md)、[explainer-motion.md](references/explainer-motion.md)、[stem-animation.md](references/stem-animation.md)；`production_timeline.py`、`explainer_kit.py`、`render_overlay.py`、`check_readability.py`、`audit_svg_dom_layout.mjs`、`render_production.py`、`stem_kit.py`、`stem_hybrid_kit.py` |
| **路线 C · 真实媒体剪辑** | 真人口播、软件录屏、实拍 B-roll 剪辑、补音降噪、调色与多画幅改版 | [media-edl.md](references/media-edl.md)；`compile_edl.py`、`validate_edl.py`、`check_merge_compat.py`、`assemble_edl.py`、`normalize_loudness.py`、`compare_frames.py` |
| **共享正交底座** | 唯一数字标准（LUFS/安全区/读速）、12 种生成期转场、本地优先 UCS-Lite 音频引擎与短曲节拍循环拼接、五级中性版权总账、中心 ROI 四象限流畅度门禁、在线流媒体导出、横竖 WebP 封面与干净上下文独立评审 | [standards.md](references/standards.md)、[transitions.md](references/transitions.md)、[audio-and-media.md](references/audio-and-media.md)、[delivery-and-qa.md](references/delivery-and-qa.md)；`audio_dsp_ingest.py`、`audio_resolver.py`、`bgm_stitcher.py`、`qa_motion.py`、`qa_delivery.py`、`export_web_delivery.py`、`export_covers.py`、`package_delivery.py`、`provenance.py`、`export_publish.py` |

> **能力边界**：本包是面向 Agent 的制作规范与确定性工具集，不捆绑付费视频/配音/上传 API，也不替作者做最终审美签收；公开核心无固定作者水印，品牌与私有素材通过可选 `profile` 注入。

## 一份成片直接交付

开工时选定[规格](references/standards.md#视频交付档位)。默认故事与图文配乐用 `drama`，长片、口播与静音开屏分别选 `documentary`、`speech`、`splash`。首集先验，后续逐集检查。网页、App 和归档复用同一文件。需要高码率剪辑母版的旧工作流请显式使用 `assemble_edl.py --profile master`。[验收命令与例外](references/delivery-and-qa.md)

## 确认样片后批量制作

先看完整样片，用自然语言说出修改意见。Agent 记录每次改动，支持撤销和重做。模板确认后，图解系列可按同一规则批量出片。内置 17 种画面组件，检查数据引用、字幕读速和横竖排版，重跑时复用核验过的成片。详见[系列制作与示例](references/series.md)。

## 多镜 AI 片：前后镜对得上，改稿只动该动的

看完一条片，记下人物、服装、道具的实际样子，后面对不上的镜头会列出来。改了设定后，对比新旧镜头表，分成要重做、先看一眼、不用动三组。生成前可把首帧拼成一张图整段看，并附预计积分。做法见[连续性手册](references/continuity.md)。

单镜提示词可选用[镜头卡](references/shot-card.md)：写清谁、怎么动、动多少、结果如何，再按目标模型的结构翻译。该写法未经实拍验证，默认仍是原来的写法。

## 30 秒离线试跑（零 API 密钥）

[时间线示例](examples/timeline.json)、[EDL 示例](examples/edl.json) 与 [参考片复刻换品最小示例](examples/remake-minimal/README.md) 均为脱敏合成输入。无需任何密钥即可体验参考片槽位替换、提示词硬拦截与离线拉幕对照工作台：

```sh
python3 scripts/compile_remake_plan.py examples/remake-minimal/remake_plan.json \
  --swap-file examples/remake-minimal/swap_round1.json \
  --platform seedance --segment-max-s 5 --out /tmp/remake-demo --lint \
  --workbench-html /tmp/remake-demo/workbench.html
```

## 安装：保留一份工作源

### 方式一：跨宿主一键安装（推荐，支持 Claude Code / Codex / Cursor 等）

```sh
npx skills add sanshengai/sansheng-video
```

### 方式二：Git 克隆唯一副本

```sh
git clone https://github.com/sanshengai/sansheng-video.git
```

在宿主的技能目录（如 `~/.claude/skills/` 或 `~/.agents/skills/`）建立指向这一份 clone 的软链接，不复制第二份副本。

### 方式三：Claude Code 插件市场安装

```text
/plugin marketplace add sanshengai/sansheng-video
/plugin install sansheng-video@sansheng-video-marketplace
```

### 运行依赖与环境自检

- 核心工具：Python >= 3.10、FFmpeg / ffprobe；路线 B 代码渲染另需 Node >= 22、项目内显式安装 `hyperframes@0.8.72` 与 `gsap@3.14.2` 及本机 Chromium/Chrome。
- 运行环境自检：

```sh
python3 setup.py --check --runtime /path/to/project/node_modules/hyperframes --browser /path/to/browser
```

### 可选模块（默认静默，未启用零干扰）

| 模块 | 能做什么 / 需用户自备 | 不启用会怎样 / 如何启用 |
|---|---|---|
| **私有 Profile 与本地音频库** | 注入自有品牌 Logo/色板、本地 UCS-Lite 精简配乐音效库（`catalog_v3.json`）与自定义响度/封面/上云工具；素材库声明 `cue_protocol: 1` 后由它统一挑选声音，没把握会停下而不是乱配 | 使用项目自选中性配置；运行 `python3 setup.py` 或设置 `SANSHENG_VIDEO_PROFILE_DIR` / `SANSHENG_AUDIO_CATALOG` |
| **新闻/公开视频分段截取（`yt-dlp`）** | `ytdlp_editorial.py` 按章节/字幕/heatmap 零全片下载抓取 R3 时事与发布会短片段 | Internet Archive / Wikimedia / NASA 三条零 Key 渠道照常工作；装好 `yt-dlp` 自动解锁 |
| **可选免费图库插件（`PIXABAY_API_KEY` / `PEXELS_API_KEY`）** | 为现代办公/城市 B-roll 增加 Pixabay（当前免费秒发 Key，内置 24h 缓存）或既有 Pexels CC0 通道 | 默认零 Key 已覆盖历史档案、新闻实拍与真实老照片；写入 `.env` 自动生效 |
| **浏览器布局与 Seek 巡检** | `audit_svg_dom_layout.mjs` 拦 SVG 碰撞溢出、`check_timeline_seek.py` 验帧序稳定性；需 Playwright | 跳过浏览器巡检，其余工具正常；安装 Playwright 后用 `setup.py --check --browser-checks` |
| **成片技术测量** | `qa_delivery.py` 测 EBU R128 响度、冻结帧与三张联系表；需 `numpy`、`Pillow` | 不影响剪辑与编译；安装 `requirements.txt` 即可启用 |
| **数理化混血引擎（STEM B2）** | ManimGX 渲染矢量公式与 3D 舞台，经 `stem_hybrid_kit.py` 叠轨进 HyperFrames 外壳 + 离线 KaTeX；需自装 Python 3.13+ `manimgx` 与 `katex` | 默认走纯 HyperFrames + `stem_kit.py`（B1）；按 [stem-animation.md](references/stem-animation.md) 启用 |
| **Google Flow 手动提交** | 用自己的订阅额度拍 Omni / Veo Lite：本 Skill 编译提示词和提交清单，由本人在浏览器里提交，再把片子交回来验收 | 其他模型照常可用；2026-12 实测自动化提交会被判为异常活动，做法见 [ai-adapters.md](references/ai-adapters.md) |
| **本机任务队列包装** | 把重渲染命令交给已有本机调度锁 | 默认直接执行；设置 `SANSHENG_VIDEO_COMMAND_PREFIX` 为 JSON argv 数组 |

配置示例见 `.env.example` 与 `profile.example/profile.json`。

## 致谢与验证

- 改编代码、上游许可与可选运行时声明统一见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)（含 `video-director`、`music-video-director-skill`、`mcp-video`、HyperFrames、ManimGX、KaTeX 等）。
- 贡献与回归测试：安装 `requirements-dev.txt`，执行 `git config core.hooksPath .githooks` 启用脱敏护栏后运行 `python3 -m pytest tests -q`；安全问题见 [SECURITY.md](SECURITY.md)。

## 关于作者 · About the author

我是叁笙，一个用 AI 做内容、也用 AI 造工具的人。这套技能来自真实工作流，清理私料后公开，欢迎按你的业务改进。

[网站](https://sanshengai.top) · [小宇宙](https://namecard.xiaoyuzhoufm.com/nnl8x) · [微博](https://weibo.com/u/7546221967) · [小红书](https://www.xiaohongshu.com/user/profile/5c716b6d000000001000f5c4) · [邮箱](mailto:sandypoli@gmail.com)

<img src="assets/qrcode-gongzhonghao.png" alt="微信公众号：叁笙早安AI" width="180">

## English Guide

Choose a [delivery profile](references/standards.md#视频交付档位) before rendering. The default assembly produces one checked MP4 for web, app and archive. Validate a pilot, then check each episode. Use `assemble_edl.py --profile master` for a high-bitrate editing master. Existing compliant files pass through unchanged.

[Series production](references/series.md) supports reversible source edits for all three tracks. For explanatory animation, the Agent renders a complete sample, applies feedback and locks the confirmed template before batch rendering. Seventeen treatments share one timeline, with independent caption timing, attributed data, layout checks and resumable per-episode output.

For multi-shot AI films, [continuity checks](references/continuity.md) compare later shots with what was actually generated, and turn a design change into three lists: redo, review and keep. The optional [shot card](references/shot-card.md) describes one shot once and compiles it for each model's documented structure. It has not yet been validated on filmed blind comparisons, so the classic prompt style remains the default.

**`sansheng-video`** is a single-entry, hands-free Agent Skill for hybrid-media video production. It shares one integer-frame master timeline (`production_plan.json` -> `EDL JSON v2`) across online archival/editorial sourcing, AI video generation, code/STEM animation + sparse alpha overlays, and real media editing, enforcing deterministic end-state gates without micromanaging frontier LLMs:

- **Unified Hybrid Pipeline & Zero-Key Sourcing** (`scripts/svideo.py`, `references/sourcing.md`, `references/rights-and-credits.md`): offline triage & shot clustering (nature/mood/scenery go straight to AI at 0 ms; web sourcing focuses strictly on current news, tech keynotes, archival documentaries, real historical photos via Ken Burns, and brief commentary clips), zero-key primary providers (**Internet Archive**, **Wikimedia Commons**, **NASA**, plus **`yt-dlp`** section-only editorial capture and optional free **Pixabay / Pexels** video plugins with `.env` auto-loading), single-pass FFmpeg segment locator, BT.709/CFR visual conform (`conform.py`), and hands-free **R0--R4 neutral copyright guardrails** (`rights.py`, `source_ledger.py` -- automatic mute, duration clamp, source badge, and R4 watermark rejection with zero fingerprint evasion).
- **Track A -- AI Generated Video** (`references/ai-video.md`, `references/ai-adapters.md`, `references/production-ops.md`, `references/remake-swap.md`): keyframe-vs-delta prompting with opt-in bright-clear & wide-first defaults, unit-level & continuity-group backend pinning with zero-daemon SQLite WAL fleet leases (`unitctl.py`, `fleet_lease.py`), deterministic prompt compilation & linting (`assemble_shot_requests.py`, `lint_video_prompt.py`), clip stability & keyframe exposure auditing (`audit_clip_stability.py`), and reference-video remake with incremental slot swaps (`compile_remake_plan.py`).
- **Track B -- Code, STEM Animation & Sparse Overlays** (`references/code-animation.md`, `references/explainer-motion.md`, `references/stem-animation.md`): HyperFrames 0.8.72 + GSAP single-timeline production (`timeline.json`), paragraph-level persistent explainer stages & deterministic motion primitives (`explainer_kit.py`), sparse alpha overlay compositing (`render_overlay.py`), multi-beat DOM/SVG geometry collision preflight (`audit_svg_dom_layout.mjs`), promo/web walkthrough evidence tools, plus optional hybrid **HyperFrames shell x ManimGX** STEM workflow (`stem_hybrid_kit.py`).
- **Track C -- Real Media & EDL v2 Editing** (`references/media-edl.md`): talking-head, screen-recording, and hybrid B-roll assembly via declarative FFmpeg EDL JSON v2 (`compile_edl.py`, `validate_edl.py --grammar`, `check_merge_compat.py`, `assemble_edl.py`, `normalize_loudness.py`, `compare_frames.py`).
- **Local-First Audio Engine & Shared Foundation** (`references/standards.md`, `references/transitions.md`, `references/audio-and-media.md`, `references/delivery-and-qa.md`): pure-local FFmpeg+NumPy DSP ingestion (`audio_dsp_ingest.py`), UCS-Lite closed-taxonomy resolver with pragmatic 10%--20% soft-preference tolerance and anti-fatigue decay (`audio_resolver.py`), beat-seamless BGM loop stitching (`bgm_stitcher.py`), optional vocal-pocket EQ mixing (`mix_production_audio.py --vocal-eq-nudge`), center-ROI four-quadrant motion smoothness gate (`qa_motion.py`, `qa_delivery.py --fail-on-stutter`, `svideo.py verify --check-motion`), streaming web delivery (`export_web_delivery.py`), responsive WebP covers (`export_covers.py`), shallow packaging & neutral A/B build provenance (`package_delivery.py`, `provenance.py`, `export_publish.py`), and a clean-context independent review protocol (`qa_delivery.py`).

Install via `npx skills add sanshengai/sansheng-video` or clone once and symlink `SKILL.md` into your host's skill directory. No bundled paid APIs or hidden cloud credentials.

## License

Original code and docs: MIT. Adapted Apache-2.0 portions retain their upstream terms; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
