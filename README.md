# sansheng-video · 叁笙视频

**单入口视频制作 Skill：把 AI 生成短片、代码与数理动画、真实媒体剪辑，以及封面/流媒体交付连成清晰的三线工程。**

[![MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE) [![CI](https://github.com/sanshengai/sansheng-video/actions/workflows/ci.yml/badge.svg)](https://github.com/sanshengai/sansheng-video/actions/workflows/ci.yml) [![Stars](https://img.shields.io/github/stars/sanshengai/sansheng-video)](https://github.com/sanshengai/sansheng-video) [![Release](https://img.shields.io/github/v/release/sanshengai/sansheng-video)](https://github.com/sanshengai/sansheng-video/releases)

中文说明在前，English guide 在文末。版本变化与 `v3.0.0` 迁移说明见 [CHANGELOG](CHANGELOG.md)。

## 核心定位（v3.0 顶层重构）

本 Skill 坚持**「铁血卡终态，松绑中间过程」**：只提供清晰的三线分流、真实生产踩出来的平台/工程深坑，以及大模型肉眼盯不住的确定性代码门禁（响度、解码、GOP/faststart、像素稳态、DOM/SVG 碰撞、提示词硬雷、EDL 合法性）；不靠冗长套话束缚前沿模型的导演与创作判断。

| 主线 | 覆盖场景 | 核心文档与工具链 |
|---|---|---|
| **路线 A · AI 生成视频** | 逐镜短片、动漫短剧、绘本/历史动画、参考片复刻与局部换品换人（Google Flow Omni 1.2 & Veo / Muse / Grok / Seedance / 可灵 / MiniMax H3 / Sora 等）；含默认明亮通透与宽景策略、多渠道整单元同源并行与防冲突租约 | [ai-video.md](references/ai-video.md)、[ai-adapters.md](references/ai-adapters.md)、[production-ops.md](references/production-ops.md)、[remake-swap.md](references/remake-swap.md)；`assemble_shot_requests.py`、`lint_video_prompt.py`、`unitctl.py`、`fleet_lease.py`、`compile_remake_plan.py`、`audit_clip_stability.py` |
| **路线 B · 代码与数理动画** | 文章/课程转视频、产品宣传片、真实网页演示、段落级单舞台科普图解、数理化推导（纯 HyperFrames 或可选 ManimGX + 离线 KaTeX 混血双引擎） | [code-animation.md](references/code-animation.md)、[explainer-motion.md](references/explainer-motion.md)、[stem-animation.md](references/stem-animation.md)；`production_timeline.py`、`explainer_kit.py`、`check_readability.py`、`audit_svg_dom_layout.mjs`、`render_production.py`、`stem_kit.py`、`stem_hybrid_kit.py` |
| **路线 C · 真实媒体剪辑** | 真人口播、软件录屏、实拍 B-roll 剪辑、补音降噪、调色与多画幅改版 | [media-edl.md](references/media-edl.md)；`validate_edl.py`、`check_merge_compat.py`、`assemble_edl.py`、`normalize_loudness.py`、`compare_frames.py` |
| **共享正交底座** | 唯一数字标准（LUFS/安全区/读速）、12 种生成期转场与穿插编排、声音与素材来源、在线流媒体导出、横竖 WebP 封面、浅层打包、A/B 构建溯源与干净上下文独立评审 | [standards.md](references/standards.md)、[transitions.md](references/transitions.md)、[audio-and-media.md](references/audio-and-media.md)、[delivery-and-qa.md](references/delivery-and-qa.md)；`qa_delivery.py`、`export_web_delivery.py`、`export_covers.py`、`package_delivery.py`、`provenance.py`、`export_publish.py` |

> **能力边界**：本包是面向 Agent 的制作规范与确定性工具集，不捆绑付费视频/配音/上传 API，也不替作者做最终审美签收；公开核心无固定作者水印，品牌与私有素材通过可选 `profile` 注入。

## 确认样片后批量制作

先看完整样片，用自然语言说出修改意见。Agent 记录每次改动，支持撤销和重做。模板确认后，图解系列可按同一规则批量出片。内置 17 种画面组件，检查数据引用、字幕读速和横竖排版，重跑时复用核验过的成片。详见[系列制作与示例](references/series.md)。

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
| **私有 Profile** | 注入自有品牌 Logo/色板、本地精选音效库与自定义响度/封面/上云工具 | 使用项目自选中性配置；运行 `python3 setup.py` 或设置 `SANSHENG_VIDEO_PROFILE_DIR` |
| **浏览器布局与 Seek 巡检** | `audit_svg_dom_layout.mjs` 拦 SVG 碰撞溢出、`check_timeline_seek.py` 验帧序稳定性；需 Playwright | 跳过浏览器巡检，其余工具正常；安装 Playwright 后用 `setup.py --check --browser-checks` |
| **成片技术测量** | `qa_delivery.py` 测 EBU R128 响度、冻结帧与三张联系表；需 `numpy`、`Pillow` | 不影响剪辑与编译；安装 `requirements.txt` 即可启用 |
| **数理化混血引擎（STEM B2）** | ManimGX 渲染矢量公式与 3D 舞台，经 `stem_hybrid_kit.py` 叠轨进 HyperFrames 外壳 + 离线 KaTeX；需自装 Python 3.13+ `manimgx` 与 `katex` | 默认走纯 HyperFrames + `stem_kit.py`（B1）；按 [stem-animation.md](references/stem-animation.md) 启用 |
| **Google Flow 网页自动化** | 用个人订阅额度按单会话常驻驱动 Omni 1.2 / Veo 3.1 Lite；需自装 `gflow-cli` 或 `flow-mcp`（MIT） | 仅使用通用提示词编译与机检；按 [ai-adapters.md](references/ai-adapters.md) 配置可见浏览器安全模式 |
| **本机任务队列包装** | 把重渲染命令交给已有本机调度锁 | 默认直接执行；设置 `SANSHENG_VIDEO_COMMAND_PREFIX` 为 JSON argv 数组 |

配置示例见 `.env.example` 与 `profile.example/profile.json`。

## 致谢与验证

- 改编代码、上游许可与可选运行时声明统一见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)（含 `video-director`、`music-video-director-skill`、`mcp-video`、HyperFrames、ManimGX、KaTeX、`gflow-cli`、`flow-mcp` 等）。
- 贡献与回归测试：安装 `requirements-dev.txt`，执行 `git config core.hooksPath .githooks` 启用脱敏护栏后运行 `python3 -m pytest tests -q`；安全问题见 [SECURITY.md](SECURITY.md)。

## 关于作者 · About the author

我是叁笙，一个用 AI 做内容、也用 AI 造工具的人。这套技能来自真实工作流，清理私料后公开，欢迎按你的业务改进。

[网站](https://sanshengai.top) · [小宇宙](https://namecard.xiaoyuzhoufm.com/nnl8x) · [微博](https://weibo.com/u/7546221967) · [小红书](https://www.xiaohongshu.com/user/profile/5c716b6d000000001000f5c4) · [邮箱](mailto:sandypoli@gmail.com)

<img src="assets/qrcode-gongzhonghao.png" alt="微信公众号：叁笙早安AI" width="180">

## English Guide

[Series production](references/series.md) supports reversible source edits for all three tracks. For explanatory animation, the Agent renders a complete sample, applies feedback and locks the confirmed template before batch rendering. Seventeen treatments share one timeline, with independent caption timing, attributed data, layout checks and resumable per-episode output.

**`sansheng-video` v3.0** is a single-entry, three-track Agent Skill for end-to-end video production, redesigned from the top down to stay lean (~80% less reference bloat, zero contradictory rules) and enforce deterministic gates without micromanaging frontier LLMs:

- **Track A -- AI Generated Video** (`references/ai-video.md`, `references/ai-adapters.md`, `references/production-ops.md`, `references/remake-swap.md`): keyframe-vs-delta prompting with opt-in bright-clear & wide-first defaults, unit-level backend pinning & zero-daemon SQLite WAL fleet leases (`unitctl.py`, `fleet_lease.py`), deterministic prompt compilation & linting (`assemble_shot_requests.py`, `lint_video_prompt.py`), clip stability & keyframe exposure auditing (`audit_clip_stability.py`), and reference-video remake with incremental slot swaps (`compile_remake_plan.py`).
- **Track B -- Code & STEM Animation** (`references/code-animation.md`, `references/explainer-motion.md`, `references/stem-animation.md`): HyperFrames 0.8.72 + GSAP single-timeline production (`timeline.json`), paragraph-level persistent explainer stages & deterministic motion primitives (`explainer_kit.py`), multi-beat DOM/SVG geometry collision preflight (`audit_svg_dom_layout.mjs`), promo/web walkthrough evidence tools, plus optional hybrid **HyperFrames shell x ManimGX** STEM workflow (`stem_hybrid_kit.py`).
- **Track C -- Real Media & EDL Editing** (`references/media-edl.md`): talking-head, screen-recording, and B-roll assembly via declarative FFmpeg EDL JSON (`validate_edl.py`, `check_merge_compat.py`, `assemble_edl.py`, `normalize_loudness.py`, `compare_frames.py`).
- **Shared Orthogonal Foundation** (`references/standards.md`, `references/transitions.md`, `references/audio-and-media.md`, `references/delivery-and-qa.md`): single source of truth for LUFS/TP/safe-zones/fps/readability, 12 generation-time transitions & genre choreography rules, portable CC audio/stock/TTS helpers, streaming web delivery (`export_web_delivery.py`), responsive WebP covers (`export_covers.py`), shallow packaging & neutral A/B build provenance (`package_delivery.py`, `provenance.py`, `export_publish.py`), and a clean-context independent review protocol (`qa_delivery.py`).

Install via `npx skills add sanshengai/sansheng-video` or clone once and symlink `SKILL.md` into your host's skill directory. No bundled paid APIs or hidden cloud credentials.

## License

Original code and docs: MIT. Adapted Apache-2.0 portions retain their upstream terms; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
