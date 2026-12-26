---
name: sansheng-video
description: 制作或修改视频、按反馈改稿、确认模板后批量出片：混合媒介全自动生产（零 Key 历史档案/新闻实拍/真实老照片寻源 + AI 生成短片 + 代码/数理图解动画 + 稀疏透明叠加）、参考片复刻换品、真人口播与录屏剪辑、本地优先精简配乐音效库、封面与流媒体成片交付。仅拆解研究他人成片交分析类 Skill，纯静图交图像类 Skill。
metadata:
  author: sanshengai
  version: "4.10.0"
  compatibility: Python >=3.10, Node >=22, FFmpeg and HyperFrames 0.8.72; optional yt-dlp for editorial section sourcing, Playwright for browser checks, NumPy/Pillow for DSP audio/overlays/QA, ManimGX/KaTeX for hybrid STEM
---

# Video · 单入口全自动视频导演与装配内核

先看交付范围与前期制作单。整片共用一条主时间线（唯一整数帧规划 `production_plan.json` → 唯一物理装配真源 `EDL JSON v2`），不同镜头按叙事责任自主选择最优履约方式，前期确认方向后中后段全自动直出。

**先定规格，单集直出。** 开工锁定画幅、原生帧率、声音意图和 [交付档位](references/standards.md#视频交付档位)。最后一次生成画面时套用档位，第一集验证清晰度、声音、起播和拖动后再批量。逐集验收，网页、App 与归档复用同一份合格 MP4。仅明确需要二次剪辑或其他交付规格时另存高码率母版。见 [验收与例外](references/delivery-and-qa.md)。

## 第一步：能力探测与统一入口（`scripts/svideo.py`）

1. 局改先定位工程和影响段。开工先在 Skill 根执行 `python3 scripts/svideo.py capabilities`（或 `python3 setup.py --capabilities --json`）获取实时本机能力快照（零 Key 渠道、可选 Key、硬编与本地音频库状态）；启用私有并发资源池时再跑 `python3 setup.py --check-fleet`。快照里的 `read_before_sourcing` 有值时，选任何配乐、音效、转场或品牌件之前先读完这些文件。
2. **混合媒介全自动总管入口（推荐用于时事/历史/商业/科技/科普混编）**：
   - 生成累计零漂移计划 + 离线初筛报价（`0` 网络请求）：`python3 scripts/svideo.py plan work/plan.json --out work/triaged.json --quote-only`
   - 簇化寻源 + 音频批量解析（未附 `--verdicts` 时进入 `PENDING_VISUAL_REVIEW` 并产出单张拼图 `sourcing_montage.png` 供多模态验片；支持 `--verdicts` 正式晋升 `ADMITTED`）：`python3 scripts/svideo.py resolve --plan work/triaged.json --work-dir work/ [--verdicts work/verdicts.json] --resolve-audio`
   - 物理批量同化 + 权利总账 + EDL v2 编译 + 叠加/多轨混音直出成片：`python3 scripts/svideo.py build work/fulfilled_plan.json --conform --assemble --apply-overlays --narration work/narration.wav --out-edl work/edl.json --out-mp4 work/final.mp4`
   - 跨文件绑定终态核验（EDL ↔ 账本 ↔ 磁盘真哈希 ↔ 成片解码/音轨/四象限流畅度）：`python3 scripts/svideo.py verify --edl work/edl.json --grammar --ledger work/source-ledger.json --video work/final.mp4 --plan work/fulfilled_plan.json --check-motion`
   - 详细寻源与视觉验片契约见 [sourcing.md](references/sourcing.md)；中性五级版权与物理核验见 [rights-and-credits.md](references/rights-and-credits.md)。
3. **四大专业履约执行器（按实际出现的镜头类型按需读取）**：

| 履约方式 | 适用画面（镜头级路由或单线专片） | 主手册 | 按需专项 |
|---|---|---|---|
| **网络实证与档案寻源** | 时事新闻、科技发布会、历史纪录片/新闻片、**真实历史老照片**、评论性极短影视引用（不搜通用图片库与自然风光） | [sourcing.md](references/sourcing.md)、[rights-and-credits.md](references/rights-and-credits.md) | `source_triage.py`、`source_fulfill.py`、`segment_locator.py`、`conform.py` |
| **路线 A · AI 生成视频** | 自然风光与氛围空镜、逐镜短片、动漫短剧、绘本/历史动画、参考片复刻与换品换人（Flow / Muse / 开源云 GPU / Grok / Seedance / 可灵等） | [ai-video.md](references/ai-video.md)、[ai-adapters.md](references/ai-adapters.md)、[Muse 分镜与验片](references/muse.md) | 12 种转场见 [transitions.md](references/transitions.md)；复刻换品见 [remake-swap.md](references/remake-swap.md)；连续组同源锁与多窗租约见 [production-ops.md](references/production-ops.md) |
| **路线 B · 代码动画与稀疏叠加** | 公式/数据图表、机制科普图解、产品界面演示，或作为**稀疏 Alpha 透明图层**（来源微标/章节卡/数据条）叠在实拍/AI 底片上 | [code-animation.md](references/code-animation.md) | 段落单舞台科普见 [explainer-motion.md](references/explainer-motion.md)；数理混血双引擎见 [stem-animation.md](references/stem-animation.md)；稀疏叠加用 `render_overlay.py` |
| **路线 C · 真实媒体剪辑** | 真人口播、录屏演示、实拍 B-roll 剪辑、视觉同化、补音、调色与多画幅改版 | [media-edl.md](references/media-edl.md) | `validate_edl.py --assemble --grammar`、`assemble_edl.py` |

4. **共享正交底座（按需读取，单真源零重复）**：
   - 制作单模板与全包唯一数字标准（帧率 / 响度 / 安全区 / 读速 / 转场时长）→ [standards.md](references/standards.md)
   - 生成期/分镜级 12 种转场工具箱、四级取用次序与防眩晕编排纪律 → [transitions.md](references/transitions.md)
   - 本地优先 UCS-Lite 精简音频库（10 BGM + 12 SFX + 10%–20% 凑合容差 + 节拍循环拼接 + 确定性包络混音）→ [audio-and-media.md](references/audio-and-media.md)
   - 封面、在线流媒体导出、浅层打包与干净上下文独立评审 → [delivery-and-qa.md](references/delivery-and-qa.md)

5. **入口裁剪**：局部修改只动受影响阶段与交付核验，沿用原引擎不重选风格；单做素材/首帧/字幕不启动全链；执行相对路径脚本时以 Skill 根为工作目录。

## 系列生产与反馈

系列、批量、确认模板或按反馈改稿时读[系列制作](references/series.md)。由 Agent 完成编排、出样、修订和质检，向作者交付成片。既有纯 AI 系列（`continuity_scope="episode"`）继续沿用整集 `exclusive` 同源锁，零回归。

## 五条全局铁律（全包只写这一次）

1. **事实与诚实边界**：不编造事实、数据或界面状态；`truth_mode="exact"` 的历史/新闻镜头寻源失败时走真实历史照片缓推或代码图解，**严禁用写实 AI 冒充真实历史影像**；AI 镜头带显式/隐式生成标识；未试听如实标「待验」，不代填人工批准。
2. **授权、中性版权与零虚假绿灯**：不自动安装 latest、不未经授权调用按量付费接口或对外发布；中性版权（默认 `auto_neutral`）下 R3 时事/纪录片短引须经 `conform.py` 真实物理静音、限长（国内 ≤5.5s / 海外 ≤6.5s）并烧入来源微标后才放行，绝不虚构校验布尔值或占位哈希；R4 水印/搬运硬拦截且**严禁镜像/变速规避指纹**。
3. **单一时间源**：混合成片以整数帧 `production_plan.json` → `EDL JSON v2` 为唯一真源（单线路线 B 保留 `timeline.json` 兼容）；改动时间数据必重建下游派生，修订产出新文件名并保留旧版。
4. **素材先用现成的、声音明确决定**：配乐、音效、转场、品牌件按 [audio-and-media.md](references/audio-and-media.md) 的统一次序取：系列锁定件 → 镜头原声 → 素材库 → 外寻 → 生成，前一级明确没有才进下一级，仅持 `fallback_allowed: true` 的 `gap_receipt` 才外寻或生成；每镜/每段明确「保留原声 / 补素材 / 有意留白」，声音没落实不出片；统一登记 `source-ledger.json` 并派生 `ATTRIBUTION.md`；录屏交付前必检脱敏。
5. **跨 Skill 清晰分工**：纯静图与视频首帧静图交图像生成 Skill（本 Skill 只做历史真实照片寻源，不建通用图片库）；拉片拆解他人视频交视频分析 Skill；社媒分发交分发 Skill（经 `publish-manifest.json` 交接）。

## 分路线终态门禁（交付前逐项有证据）

| 终态检查 | 适用范围 | 确定性证据 / 工具 |
|---|---|---|
| 完整解码，画幅、CFR 帧率、BT.709 色阶、时长、音轨与制作单一致，无硬复制跳帧、混合重影、短尾定格或整数推近阶梯 | 全部 | `ffprobe` / `conform.py` / `qa_motion.py --fail-on-issues` / `svideo.py verify --check-motion` |
| 响度在平台目标 ±1 LU 内，真峰值 ≤ −1.0 dBTP，缺轨即失败 | 计划有声 | `qa_delivery.py` |
| 允许无音轨，核对意外声音；意图未明先核制作单，不自动补音 | 计划无声或待核 | 轨道与制作单 |
| 首帧完整构图；发布成片一次产出在线播放版与横竖 WebP 封面 | 全部（发布片） | `export_web_delivery.py --check-only`、`export_covers.py --check-only` |
| 混合媒介寻源权利总账无 R4 漏网、R3 静音/限长/微标合规、AI↔实拍无违规叠化 | 混合/实拍 | `svideo.py verify --edl ... --grammar --ledger ...` |
| AI 连续组提示词零硬错、全集选片无漏镜、`request_hash` 与指纹核验通过 | AI 镜头 | `lint_video_prompt.py`、`unitctl.py check --dispatch-manifest`、`audit_clip_stability.py` |
| 路线 B 唯一时间源合法、可读性与 DOM/SVG 几何无碰撞、声音入轨 | 路线 B | `production_timeline.py validate`、`check_readability.py`、`audit_svg_dom_layout.mjs` |
| 干净上下文独立评审与如实交付报告 | 全部（成片） | [delivery-and-qa.md](references/delivery-and-qa.md) |
