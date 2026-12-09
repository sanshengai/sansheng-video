# 来源、采用与能力边界

本项目把多项参考的制作方法合并到单一流程；并不把安装这些上游当成默认执行链。

| 参考 | 采用内容 | 处理 |
|---|---|---|
| [观默的制作讲解](https://x.com/guanmo_ai/status/2112525216924807210)、[Gorden 的北京解说](https://x.com/Gorden_Sun/status/2112488511479902346)、[Miao 的系列讲解](https://x.com/WaterrrMiao/status/2112122511509065797) | 贯穿对象、多媒介的空间主线、逐步建立关系、主持人进退与标题阅读过程 | 作者说明、抽帧和局部时序观察转为可选知识解释方法；未据此声明完整视听或本地成片复现通过，不捆绑视频、音乐和未公开代码 |
| [nakazakifam 的多机位对话制作说明](https://x.com/nakazakifam/status/2104231262600700140) | 同一段讲话的机位覆盖、对白与镜头装配分工 | 方法转述；五机位是作者此前案例，不是数量要求，不证明本包已接入其模型或复现成片 |
| [yihui-dev/awesome-opus5-5-videos](https://github.com/yihui-dev/awesome-opus5-5-videos) | 精选案例的段落组织、对象连续和声音编排描述 | 固定 92aee2f586ac0715cb3cbcb6384834f98a33383d；8 条自写摘要与本地检索，原文选中才取，不捆绑视频、完整提示词或第二生产入口；视听和复现分别标记 |
| [showheyohtaki/motion-prompt](https://github.com/showheyohtaki/motion-prompt) | 动效／镜头术语、spec、纯时间 Canvas 代码和按需检索 | 原 CLI 最小捆绑，固定 770eefb7091cc725ab0eb6d4ef5cbf28b28e282c；MIT，目录和选中条目按需获取，保留单一制作入口 |
| [Kianzzz/xilo-opus-video](https://github.com/Kianzzz/xilo-opus-video) | 制作说明、动态验证、连续镜头、时间驱动、音画事件、混音、局部迭代与交付 | 方法适配；参考提交 f2cd828e2692e7186186408ee01a936707c2c38d，不捆绑原版导演 |
| [lemomo-ai/lemo-opuscar](https://github.com/lemomo-ai/lemo-opuscar) | 59种风格的用途/表达/音画机制、98条电影语法、绘制与镜头实现 | 取回与引用固定3961ddb3d24d8876e0e2754f7790d66908acee51；保留旧51项研究边界，补8项源码阅读；本地有界search/inspect，选中源码按SHA256缓存；新增固定git树候选更新器；原版实验可项目级临时加载 |
| [Vincentwei1021/mg-styles-15](https://github.com/Vincentwei1021/mg-styles-15) | 图形变化、节奏与音画 cue | 方法转述 |
| [chuspeeism/dashi-animationstyle](https://github.com/chuspeeism/dashi-animationstyle) | 中文词句锚点和字幕／动作关系 | 方法转述，不把估时包装成对齐 |
| [alchaincyf/huashu-motion](https://github.com/alchaincyf/huashu-motion) | 真实产品研究、信息形状、视觉性格、关键画面、原生声音/修订与经验回流 | 固定5f2608c2e12abcf518f74dde86093b19f7f88603；形成按需宣传片方法，本地原生工具实际试制；未捆绑运行器或采样，未把技术验绿当视听认可 |
| [alchaincyf/huashu-art-motion](https://github.com/alchaincyf/huashu-art-motion) | 大场景、构图、风格语言与故事母题分离、跨场景验证和正面经验 | 固定8a0d7d72ca65fcce6f8ba82c4a6c8dfe35b8422c；方法转述，与huashu-motion分别研究；不承诺未验证的透明渲染 |
| [win4r/video-director](https://github.com/win4r/video-director) | 计划用数字写、数字是默认值且偏离写理由；制作单固定标题；可读性与安全区默认值；干净上下文评审先复述主张再列缺陷；修订卡与范围外不变的证明；交付清单 | 固定4747e5c153509ef7f8f7fd1a0aad6acfda36280d；方法改写为中文模板与检查，数字先作提示、按真实片校准；`qa_video.py` 原样放入 vendor 由适配器调用（MIT）；不采用其评分、固定高潮比例与英文语境的读速 |
| [WaterDJiang/Wattter_openSkills](https://github.com/WaterDJiang/Wattter_openSkills) | 工程版本、素材与渲染关联、帧检查 | 复用本项目单套机制 |
| [Vincentwei1021/video-shotcraft](https://github.com/Vincentwei1021/video-shotcraft) | 镜头卡、构图、衔接和可编辑性 | 合并流程，不新建工作台 |
| [ManimCommunity/manim](https://github.com/ManimCommunity/manim)、[motion-canvas/motion-canvas](https://github.com/motion-canvas/motion-canvas) | 公式项级变形、色彩代数绑定、预采样动点轨迹，以及单变量状态同源驱动图形与读数 | 教学表达机制内化为自写 `scripts/stem_kit.py` 与 `references/stem-explainers.md`；未复制上游源码，不捆绑运行时 |
| [academa-labs/manimgx](https://github.com/academa-labs/manimgx)、[KaTeX/KaTeX](https://github.com/KaTeX/KaTeX) | 可选 STEM 混血双引擎：外层 HyperFrames + 本地离线 KaTeX 字幕／品牌壳与中层 ManimGX（Rust+wgpu GPU + 内置 Typst/mitex 与 Noto CJK）分幕无损叠轨、自动 2D 碰撞门禁与真 3D 立体几何 | 自写纯标准库工具 `scripts/stem_hybrid_kit.py`（裸 Unicode 上下标门禁、`manimgx inspect` 巡检解析、VFR→CFR 拼接与叠轨封装）；不捆绑 ManimGX 或 KaTeX 本体，由使用者按需在独立环境安装 |
| [HycJack/edu-explainer-video-skill](https://github.com/HycJack/edu-explainer-video-skill)、[liangdabiao/math-concept-film](https://github.com/liangdabiao/math-concept-film)、[AmitSubhash/3brown1blue](https://github.com/AmitSubhash/3brown1blue)、[bangtutorial/bang-motion](https://github.com/bangtutorial/bang-motion)、[BusyBee3333/animated-explainer-skills](https://github.com/BusyBee3333/animated-explainer-skills) | 中学数理正斜体符号规范、前 5 秒必演动画、过程动画主角、快慢节奏对比与高潮定格、去 PPT 化与无重叠巡检纪律 | 方法论吸收写入 `references/stem-explainers.md`；未复制上游源码或素材 |
| 公开广告复刻工作流思路（深度参考视频控运镜、未传默认沿用原片的槽位局部替换、原版与替换版双交付及离线拉幕对照） | 逐镜切点边界打包、扫光反光与物理运镜分离、源品牌词隔离、多轮累加槽位替换、SHA-256 绑定与单文件离线对照工作台 | 抽象为中性开源实现 `scripts/compile_remake_plan.py`、`references/remake-swap.md` 与 `lint_video_prompt.py` 三项机检；未复制任何闭源源码、提示词或素材，强制商用剥离原片音轨与版权边界 |
| [ffroliva/gflow-cli](https://github.com/ffroliva/gflow-cli)、[ByteLandTechnology/flow-mcp](https://github.com/ByteLandTechnology/flow-mcp) | Google Flow（Omni 1.2 Flash / Veo 3.1 Lite）的 Frames vs Ingredients 机制、`@Character` 实体与单人脸/去龄/胶片黑边/对白引号约束、0 积分 1080p 超分与安全节奏控制 | 提炼为中性入口适配卡 `references/flow-handoff.md`，并在 `assemble_shot_requests.py` 与 `lint_video_prompt.py` 新增 `flow-i2v` / `flow-r2v` / `flow-t2v` 编译档位与 6 项确定性机检；不捆绑第三方浏览器驱动，不绕过认证或验证码 |

来源未确认的 archival-doc 未安装、未捆绑、未计入能力。借鉴方法不代表逐项复制上游代码或已达到其成片质量。

## 工具与许可

HyperFrames 作为独立安装的运行依赖，不捆绑其包和字体、音乐等素材。实际版本和许可见依赖清单。`validate_edl.py` 衍生自 guigulaoshi/music-video-director-skill（MIT）；`normalize_loudness.py` 和 `check_merge_compat.py` 的借鉴来源及修改记录保留在文件头。完整许可见仓根第三方说明。干净环境测试与发布验证记录见[验证说明](verification.md)。

本包提供编导工作法和真实工具，不是任意内容一键大片生成器。确定性检查仅覆盖抽样时刻；工程检查不替代视听判断。本地 TTS 是可选依赖，付费服务、生成视频、复杂 3D 与上传仍需额外工具与实际授权。使用宿主额外工具时按其实际授权和输入输出验证，不因提示词写了能力就宣称已完成。
