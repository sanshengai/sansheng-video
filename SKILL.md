---
name: sansheng-video
description: 制作或修改视频、按反馈改稿、确认模板后批量出片：混合媒介全自动生产（零 Key 历史档案/新闻实拍/真实老照片寻源 + AI 生成短片 + 代码/数理图解动画 + 稀疏透明叠加）、参考片复刻换品、真人口播与录屏剪辑、本地优先精简配乐音效库、封面与流媒体成片交付。仅拆解研究他人成片交分析类 Skill，纯静图交图像类 Skill。
metadata:
  author: sanshengai
  version: "5.5.0"
  compatibility: Python >=3.10, Node >=22, FFmpeg and HyperFrames 0.8.72; optional yt-dlp for editorial section sourcing, Playwright for browser checks, NumPy/Pillow for DSP audio/overlays/QA, ManimGX/KaTeX for hybrid STEM
---

# Video：一个入口，三步

1. 按下表认出是哪类任务。
2. 读“开工读”那一列，最多三份；“碰到再读”等真遇到了再开。
3. 做到“怎样算完成”那一列有证据为止。

## 先认任务

| 任务 | 怎么认 | 开工读 | 碰到再读 | 怎样算完成 |
|---|---|---|---|---|
| **改已有的片子** | 换一句字幕、改一镜、修声音 | [制作单与数字](references/standards.md) | 那条片所属路线的手册；[系列改稿](references/series.md) | 写好修订卡 `revision-card.md`；只动了要改的地方，其余逐项比对没变 |
| **写或拍 AI 镜头** | 单镜提示词、首尾帧、参考图、几条短片 | [AI 视频](references/ai-video.md)、[镜头卡](references/shot-card.md) | [各模型用法](references/ai-adapters.md)、[Muse](references/muse.md)、[转场](references/transitions.md) | 镜头表能编译，`--lint` 没有拦截项；已生成的片子逐条过否决项 |
| **整集 AI 视频** | 多镜、有人物或故事 | [制作单与数字](references/standards.md)、[AI 视频](references/ai-video.md)、[连续性](references/continuity.md) | 上一行各份；[多窗口并行](references/production-ops.md) | 上一行全部；`continuity.py check` 没有冲突；成片通过交付检查 |
| **图解、课程、宣传片** | 文章转视频、数据图、公式、产品演示 | [制作单与数字](references/standards.md)、[代码动画](references/code-animation.md)、[图解](references/explainer-motion.md) 或 [数理](references/stem-animation.md) | [声音](references/audio-and-media.md) | 时间线检查通过；`check_readability.py` 的提示逐条改掉，要保留的在制作单写理由；成片通过交付检查 |
| **系列与批量** | 定了模板出多集、按反馈改稿 | [制作单与数字](references/standards.md)、[系列制作](references/series.md)、所属路线的手册 | [声音](references/audio-and-media.md) | 作者认可过样片；每集各自通过检查，失败的集单独列出 |
| **混编时事、历史、商业题材** | 要找真实影像、新闻、老照片 | [制作单与数字](references/standards.md)、[寻源](references/sourcing.md)、[版权](references/rights-and-credits.md) | [声音](references/audio-and-media.md)、[AI 视频](references/ai-video.md)、[代码动画](references/code-animation.md) | 来源总账和成片通过 `svideo.py verify` |
| **剪口播、录屏、实拍** | 手里已有素材 | [真实素材剪辑](references/media-edl.md)、[制作单与数字](references/standards.md) | [声音](references/audio-and-media.md) | 剪辑单校验通过；成片通过交付检查 |
| **照参考片复刻换品** | 有拆好的参考片 | [复刻换品](references/remake-swap.md)、[AI 视频](references/ai-video.md) | [版权](references/rights-and-credits.md) | 没有原片品牌词；参考图编号与上传顺序一致；不带原片音轨 |
| **只做封面、压缩、打包** | 成片已经有了 | [交付](references/delivery-and-qa.md) | [制作单与数字](references/standards.md) | 封面和成片的 `--check-only` 都通过 |

不归这里：单张静图和首帧图交图像类 Skill；只拆解别人的视频交分析类 Skill；发布到平台交分发类 Skill。

## 开工

- 命令在 Skill 根目录执行。先跑 `python3 scripts/svideo.py capabilities` 看本机能用什么。返回里有 `read_before_sourcing` 时，先读那些文件再选配乐、音效、转场和品牌件。
- 新片写 `brief.md`，用 `python3 scripts/check_brief.py brief.md --mode new` 检查。已有工程沿用原来的引擎和风格。
- 开工就定画幅、帧率、声音和[交付档位](references/standards.md#视频交付档位)，第一集按最终规格直出，验收后再批量。
- 整片只有一个时间源：混编用 `production_plan.json` 生成 EDL v2，代码动画用 `timeline.json`，真实素材用 EDL。改了时间就重新生成下游文件，新版本用新文件名。
- 混编成片的四条命令是 `svideo.py plan`、`resolve`、`build`、`verify`，参数见[寻源](references/sourcing.md)。

## 这几件事出错代价大，照做

1. **事实**：不编造事实、数据和界面状态。真实历史或新闻画面找不到时，用真实老照片或图解，不拿写实 AI 画面冒充。AI 镜头带生成标识。
2. **授权与花钱**：调用按量付费接口、对外发布，先得到明确同意。提交生成前报额度；状态不明时先查有没有出片，不重复提交。
3. **版权**：时事与纪录片短引由 `conform.py` 真实静音、限长、烧来源标；带水印或搬运的素材换源，不用镜像、变速躲检测。
4. **素材次序**：系列锁定件、镜头原声、素材库、外寻、生成，前一级确实没有才往下走，见[声音](references/audio-and-media.md)。每段声音写明保留、补素材或有意留白。图解、AI 与系列共用声音清单。用 `svideo.py resolve --audio-only` 在本机选音，已有画面走 `svideo.py mix`，装配新片走 `build --assemble`。
5. **隐私**：录屏和截图先脱敏再入片。
6. **如实**：没看、没听、没跑的写“待验”，不代填作者的认可。

镜头、节奏、景别和转场由你按内容判断，手册里给的是目标、原因和例子。

## 成片交付检查

有哪项就查哪项，把结果留在交付目录：

| 查什么 | 用什么 |
|---|---|
| 能完整解码；画幅、帧率、时长、音轨与制作单一致；没有卡顿和定格 | `qa_delivery.py final.mp4 --out qa/`、`qa_motion.py final.mp4 --fail-on-issues` |
| 有声片响度在平台目标 ±1 LU 内；无声片确认是有意的 | `qa_delivery.py`、制作单 |
| 在线播放版与横竖封面 | `export_web_delivery.py --check-only`、`export_covers.py --check-only` |
| AI 片：选片没有漏镜，原片与请求对得上 | `unitctl.py check --dispatch-manifest`、`audit_clip_stability.py` |
| 混编片：来源总账、剪辑单和成片互相对得上 | `svideo.py verify --edl … --grammar --ledger … --video …` |
| 代码动画：时间源合法，文字不重叠 | `production_timeline.py validate`、`check_readability.py`、`audit_svg_dom_layout.mjs` |
| 重要成片另请没看过制作单的人或会话评审 | [交付](references/delivery-and-qa.md)第三节 |
