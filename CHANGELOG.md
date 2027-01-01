# Changelog

## [未发布]

## [5.5.0] -- 2027-01-01

片名和章节标题可以使用项目自带的字体，也可以直接叠上排好字的透明图片。

**新增**

- 章节卡主标题可用 `props.font_file` 指定已获授权的本地字体。缺字、缺文件或路径越界会停止合成。输出中能核对实际字体和 SHA-256。
- 静态片名可用 `image` 叠加单张 PNG 或 WebP，按设定时段持续显示。合成时加 `--apply-overlays`。把图片误填到 `alpha_video` 时会提示改用静态叠层。

**修复**

- 标题和来源角标可以同时出现。画面里已经确认带有来源说明时，不再重复叠加角标。
- 补充 macOS 和 Linux 的中文字体查找位置。未指定文件时优先沿用原先可用的字体。

## [5.4.3] -- 2026-12-31

补齐 24fps 叙事片、3D 与 AI 混合镜头、角色备图和无对白叙事片混音的操作说明。脚本接口与默认行为不变，旧项目无需改动。

**改进**

- **24fps 叙事片怎样接 3D 镜头** -- 手绘、动漫和 3D 混合剧情片的外部 3D 镜头直接按 24fps 渲染，验收时传 `--fps 24`。2D 细线镜头默认不做全片插帧。科普、图解和 HTML 渲染仍为 30fps。
- **3D 与视频模型怎样分工** -- 精确路线和高速贴近优先用 3D，情绪表演优先用视频模型。多人镜头先锁定首帧或分层合成。不同来源的画面只在最终合成时统一一次质感，生成提示词不写胶片和颗粒词。
- **720p 片段怎样进 1080p 成片** -- 写明网页免费放大只适用于 10 秒以内的 Omni 片段，其余片段改用独立视频超分。Muse Video 2 的 720p、24fps 规格已按官方文档核对。
- **角色备图分三级** -- 按是否跨镜重复、是否露正脸、是否有情绪戏，决定准备三视图、单面概念卡或剪影。公开或商用的原创项目，提示词优先描述媒介、纸张、笔触与光影，并检查成图是否撞上现成角色。
- **跨引擎转场** -- 可用前一镜尾帧作后一镜首帧。画质和人物漂移会累积，关键角色要回到审定的定妆图。
- **无对白叙事片混音** -- 先听再决定镜头原声去留，补充了替换旧声轨、处理重叠频段、短暂留白和声音预演的做法。计划无声片和旁白片的约定不变。

## [5.4.2] -- 2026-12-29

同一条音效可以分别放在多个时间点。没有给每个落点起名时，混音会保留所有落点，来源清单只记一次。

**修复**

- 单条声音指定商用时，选音前就要求回到可核验的素材库。静态目录副本不能证明商用许可。
- 遇到 AI 声音缺少披露时，提示先在画面或片尾标注，再确认计划中的披露字段。
- 同一录音在同一时点重复叠放、重名事件及来源信息冲突仍会报错。

## [5.4.1] -- 2026-12-29

制作商用视频时，手填和旧版清单里的每条配乐、音效和环境声都要回到素材库复核。混音回执可以区分本次新做的声音和库里的旧素材。

**修复**
- **商用许可复核**。混音、装配和验片都会检查来源、文件和署名。素材被停用、更换或缺少授权依据时，工具会指出原因。
- **核对声音来源**。成片回执逐条列出已有素材、当次生成、外部来源和来源不明的声音。是否由 AI 生成单独记录。
- **防止重混出现双声**。把有混音回执的成片再次当作底片时，工具会提示换用干净画面或明确替换旧声轨。

## [5.4.0] -- 2026-12-29

同一段画面可以反复调音。把连续动作逐个对准画面，单独改动一条声轨，再在相同响度下试听差别。

**新增**
- **按画面落点安排声音**。一条快门音可跟四张照片分别触发，最后接一声短铃。声音清单可以单独在本机解析，已有视频可以保留原声直接混音。
- **分轨与锁定**。旁白、拟音、环境、设计音效和配乐能分别导出，给旁白留出空间。锁定满意的声轨后，重混时会检查它有没有变。
- **局部试听**。从两版成片截取相同区间，按较轻的一版对齐响度，方便判断新增音效是否抢话。

**修复**
- 无旁白时也能混入选定的音效。有意跳过的声音不会重新入片。支持取用回执的本地库只在混音成功后登记，复核成片时会检查声音来源、落点和署名。

## [5.3.0] -- 2026-12-27

统一一步单代高清流媒体直出链路与超长片 `moov` 自适应保护，清零包内历史编码冲突、有损多代重压与辅助小字盲区；既有 CLI 参数保持向后兼容。

**新增**
- **超长片 `moov/ctts` 三级自适应保护与自动紧缩兜底** -- `scripts/export_web_delivery.py` 新增 `mux_args()`（默认 `-chunk_duration 500000`），在片长 `>420s`（或 `>12600` 帧）自动启用 `-bf 6` + `b-pyramid=none:bframes=6:b-adapt=0` + `-chunk_duration 1000000`，在 `>600s`（或 `>18000` 帧）升至 `-bf 8` + `b-pyramid=none:bframes=8:b-adapt=0`，消除硬编码 `-bf 3` 与 `bframes=6` 参数打架；`video_args(duration<=0)` 触发 `RuntimeWarning` 防漏传真实时长，`export_delivery()` 在边缘长片 `moov > max_moov_kb` 时自动紧缩重试。
- **1080p 主画幅底线、720p+ 零 B 帧拦截与 `speech` 双声道配乐兼容** -- `check_delivery_spec()` 对 `drama` / `documentary` / `speech` 默认要求短边 `>=1080p`（显式 `--size W H` 或 `--allow-sub1080` 可按计划豁免），将非纯静矢量 `0 B-frame` 硬件劣化拦截扩展至短边 `>=720p`，并支持 `audio_args("speech", channels=2)` 输出 `96k Stereo`（`<=104 kbps` 红线内）。
- **可读性辅助字号门禁与 `--strict-2pct` 严格流畅度档位** -- `scripts/check_readability.py` 新增 `'aux': 20`（兼容 `note/annotation/phonetic/gloss` 别名）并将 `'字号'` 纳入 `--strict-alignment` 非零退出阻断集合；`scripts/qa_delivery.py`、`scripts/qa_motion.py` 与 `scripts/svideo.py verify --check-motion` 统一支持 `--strict-2pct`（重复帧占比 `<=2%`）并自动探测挂载 `profile/`（通用默认响度对齐 `-16.0 LUFS`）。

**修复与调整**
- **老照片 Ken Burns 废除整数像素 `zoompan` 与 `-bf 0`** -- `scripts/source_review.py` 改用浮点双三次仿射亚像素缓推直通 `delivery.video_args()`，并默认校验源图物理尺寸 `>= round(target_w * zoom_end)`，原生通过 `qa_motion.py --still-zoom`。
- **STEM 混血工具链消除尾帧定格与 `.wav` 拷贝缺陷** -- `scripts/stem_hybrid_kit.py` 废除 `1.5s` `tpad=stop_mode=clone` 凑时长（分幕时长缺口 `>0.35s` 直接报错），`composite_hybrid()` 接入 `export_web_delivery` 参数并在输入 `.wav` / 非 48kHz 音频时自动编码为合规 `48kHz AAC`。
- **稀疏叠加合并为单代提取与硬件草稿隔离** -- `scripts/assemble_edl.py` 与 `scripts/svideo.py build --assemble` 将 `overlay_tracks` 下沉至命中镜头的单次分段提取编码，消除整片三代重压；`scripts/render_overlay.py` 与 `scripts/conform.py` 禁止 `--hw-encode` 用于正式交付（仅显式 `--draft-preview` 允许草稿硬编并写入 `draft_preview_only=1` 防误交付）。

## [5.2.0] -- 2026-12-27

加固 1080p 单档高清交付质量门禁与内嵌文字可读性规范，拦截硬件编码器无 B 帧低码率劣化流，并提升高动态剧情与古风画面的峰值码率余量；全部现有 CLI 参数向后兼容。

**新增**
- **1080p 硬件无 B 帧劣化流拦截与 `--self-test` 自检** -- `scripts/export_web_delivery.py` 在原有 `H.264 High@<=4.2` 门禁基础上，新增对 `>=1920` 画幅 `has_b_frames=0` 低码率劣化流的自动阻断（`<700 kbps` 纯静态矢量画面白名单正常放行），并支持 `--self-test` 一键运行正反例单测。
- **内嵌辅助文字字号与推拉源图分辨率标准** -- `references/standards.md` 明确 `1080p` 画布内嵌辅助正文（注释、译文、音标）字号 `>=20--22px`、对比度 `>=4.5:1`，`k` 倍放大推拉或展卷底图物理宽 `>=1920 x k`，并禁止拆落有损 JPEG 中间帧多代重编。

**调整**
- **`drama` 黄金单档编码参数升级** -- 默认采用 `libx264 -preset slow -crf 19 -maxrate 2800k -bufsize 5600k -bf 3`（总平均码率验收上限放宽至 `3000 kbps`），消除高动态画面 VBV 峰值压顶导致的涂抹，同时保持静态画面自动省码。

## [5.1.0] -- 2026-12-26

新增前后镜检查和改稿清单，入口改成“认任务、读几份、怎样算完成”。旧镜头表、旧命令和默认提示词写法不变。

**新增**
- **连续性**：`scripts/continuity.py`。看完一条片，记下人物、服装、道具和位置的实际样子，后面哪些镜头对不上会马上列出来。写明时间跳跃的变化只提示，不当成穿帮。
- **改稿清单**：对比新旧镜头表，分成要重做、先看一眼、不用动三组，各写理由。
- **生成前整段看**：首帧拼成一张图，同时给出预计积分。新画风认可一次后，后续集数不再问。
- **审片与返修**：逐项回答有没有问题，一项不行就不收，不打平均分。返修先分类，改写时脚本会确认只动了一处。
- **镜头卡（可选）**：一张卡写清谁、怎么动、动多少、结果如何，再按各模型的官方结构翻译。用 `--prompt-style card` 打开。该写法未经实拍验证，默认仍是原来的写法。
- **提示词检查**：新增四条提示，分别是指向上一镜的说法、色温数值或色号、`tripod`、一镜里叠多个运镜。都不拦截。
- **评测**：考题从 3 道增加到 11 道，补上单镜、首尾帧、参考图、整集连续性、改稿范围、旧命令和误触发。

**调整**
- **检查器分两级**：自相矛盾的才拦截。人物走出固定画面、室内镜提到室外、静物镜的两类风险物，改为提示。同时补上漏检：`Static camera` 与 `the camera pushes in` 写在一起，现在会被拦下。
- **模型信息单独成表**：时长、分辨率、参考图上限和积分单价放进 `references/model-facts.json`，带来源和核验日期。没重新核对的如实标明。
- **Omni 计费更正**：超过 10 秒的镜头，只有超出的秒数按更高单价算。
- **Google Flow**：自动化提交目前会被判为异常活动，手册改为编译好清单、由本人在浏览器里提交，不再推荐第三方自动化工具。
- **镜头表写错时**：缺 `locks`、把画风写成一句话这类错误，报错会直接给出正确写法。手册补上一份能直接编译的完整例子。
- **手册措辞**：逐条看过“必须、严禁”这类说法。编码、版权、扣费等代价大的保留，镜头、节奏、转场改成目标、原因和例子。

## [5.0.1] -- 2026-12-26

修正提示词编译里的自相矛盾，并恢复公开仓的自动测试。旧镜头表和旧命令照常可用，重新编译后部分提示词文字会变化。

**修复**
- **尾帧与参考图**：Flow 图生视频不再把尾帧文件名写进提示词。H3 同时有参考图和尾帧时，两者都会出现在提示词里。Flow 参考图模式改用“第一张、第二张”指认图片。
- **光线变化**：白天变黄昏这类镜头不再同时要求“保持光线一致”。检查器会拦住这种矛盾。推断不准时可用 `light_change: true / false` 指定。
- **镜头结尾**：动作匹配、甩镜等要在运动中切走的镜头，不再默认加上定住不动。Grok 没有对白时不再写“说完后停留”。
- **H3 声音与开头**：没有动作声时不再出现 `none`，`[Shot 1]` 先写画风和初始构图。
- **Muse 旧镜头表**：没写 `muse` 时，时间段跟随 `seconds` 缩放，6 秒镜头不再套用 10 秒时间表。
- **Flow 声音写法**：统一为 `SFX / Ambient noise / No music`，与手册一致。
- **给制作人看的话**：`Generate once only` 这类说明会从提示词里去掉，直接写在原始提示词里时检查器会报错。
- **参考图信息不全**：缺图片路径或用途时，直接说明是哪个镜头、哪张图、该补什么。
- **脚本导入**：合成、混音、响度、叠加和渲染脚本从其他目录加载时不再报错。
- 时间流逝转场的示例去掉 `tripod`，避免画面里真的出现三脚架。

## [5.0.0] -- 2026-12-26

默认合成直接生成一份可播放、可归档的 MP4。先验首集，再逐集检查，减少重复编码和磁盘占用。

**迁移**
- 过去依赖高码率剪辑母版的流程，请在 `assemble_edl.py` 显式使用 `--profile master`。常规合成默认选 `drama`。系列编码规则参与样片签名，旧签名需重新验收。

**新增**
- `svideo.py build --delivery-profile` 让最终合成、叠加和混音共用规格。按帧率计算关键帧间隔，静音开屏省去音轨。
- 只读验收可指定画幅、帧率、静音意图和标识。合规文件跳过编码。高质量系列渲染在签发回执前验收，交付失败时暂停后续集。

## [4.10.0] -- 2026-12-26

将多镜拼接母片裁切防跨槽闪切、双轨口播注音替换词上屏泄漏检查与命令式代码绘帧包围盒/缓存污染钩子下沉至现有脚本，并合并路线 B 文档中的重复渲染约束，在增强确定性门禁的同时保持说明文档精简零膨胀；全部现有 CLI 参数向后兼容。

**新增**
- **多镜拼接合片固定槽位跨界拦截（`scripts/conform.py --slot-duration-s`）**：新增 `check_concat_slot_boundary()` 并在 `conform_clip()` / `conform_plan()`（支持 `fulfillment.concat_slot_s`）中执行确定性单槽位校验；当从固定时长拼接母片（如 `N x 10.0s` 批次导出合片）按区间裁切子镜头跨过槽位切点时直接阻断 `CONCAT_SLOT_BOUNDARY_CROSS`，杜绝为凑时长越界带入下一镜头首帧造成的末尾闪切（未声明槽位的常规单镜素材完全不受影响）。
- **双轨口播 TTS 同音注音词上屏泄漏检查（`scripts/check_readability.py`）**：新增 `check_phonetic_leak()`，针对分离维护规范显示文本（`display_text` / `script_text`）与 TTS 发音引导文本（`say` / `tts_text` / `phonetic_text`）的时间线事件，自动提取仅用于引导多音字/古音破读的同音替换片段，一旦误入上屏 `caption` 即报 `注音词上屏`（`--strict-alignment` 下硬阻断；与原文共享的常规汉字零误报）。
- **命令式代码绘帧包围盒碰撞与缓存写脏审计钩子（`scripts/render_overlay.py`）**：新增 `audit_imperative_draw_calls()` 与 `audit_frame_renderer()`，供 Python（Pillow / OpenCV / NumPy）逐帧图版渲染器在启动 FFmpeg 编码前采样关键进度点（默认 `u = 0.25 / 0.60 / 0.90`），一次性拦截同帧文字包围盒重叠（`TEXT_BOX_OVERLAP`）、循环缩进失误导致的同坐标重复叠绘（`DUPLICATE_LOOP_DRAW`）、画幅贴边（`EDGE_MARGIN_CLIP`）及 `@lru_cache` 底图原地修改残影（`CACHE_BUFFER_MUTATION`）。

**改进**
- **路线 B 说明去重收口（`references/code-animation.md`、`references/explainer-motion.md`）**：合并两份手册中关于双模 Seek 时钟与 `will-change: transform` 位图糊字的重复段落，统一归口单一真源。

## [4.9.0] -- 2026-12-26

补齐叠加层二次烘焙防重影门禁、同帧屏幕文字重叠检查与片头片尾及播放器预览帧高清抽检表，在合成前拦住带字中间片二次叠字与同区轨道互压，并消除仅抽正片节拍漏检片头预览帧的盲区；既有 CLI 参数保持 100% 向后兼容。

**新增**
- **已烘焙底片二次叠字拦截与同区叠加轨道防碰撞门禁（`scripts/render_overlay.py`）**：叠加合成产物自动写入容器级 `sansheng_overlays_baked=1` 标记；当已带字中间成片被误当作干净底片二次送入 `apply_sparse_overlays()` 时直接阻断 `DOUBLE_OVERLAY_ON_BAKED_MASTER`（确需二次叠加可显式传 `allow_reoverlay=True`），并在调用 FFmpeg 前自动校验同时段 `overlay_tracks` 是否在同一区域重叠超过 `10%`（`OVERLAY_TRACK_COLLISION`，不同方位角标或顺序错开时段正常放行）。
- **时间线屏幕文字同帧重叠与重复叠绘检查（`scripts/check_readability.py`）**：新增 `check_text_overlaps()`，对 `texts[]` 与各镜头 `reads[]` 检测同时段 `box` 包围盒交叠（`>10%`）及同一文字在同一镜头同时段被重复渲染两次的重影隐患（`文字重叠`，支持 `--strict-alignment` 批产前置硬拦截；上下分行的双语字幕与跨时段复现文案零误报）。
- **片头片尾与播放器静止预览帧 960px 高清联系表（`scripts/qa_delivery.py --preview-sec`、`references/delivery-and-qa.md`）**：每次运行自动生成 `bookends_sheet.jpg`（写入 `sheets.bookends`），固定覆盖 `0.0s` 首帧、`0.6s` 显式标识窗、`--preview-sec`（默认 `2.2s`，对应网页 `<video>` 常见 `#t=` 静止预览帧）、正片首拍与片尾署名帧，杜绝仅按正片节拍抽帧或 `360px` 小缩略图漏检片头重影。

## [4.8.0] -- 2026-12-25

补齐路线 B 浏览器几何预检对 HTML/KaTeX 公式层叠与转曲轮廓 SVG 的检测盲区，在渲染出片前左移拦住 DOM 公式互压、舞台越界与不可审计轮廓字；默认 CLI 参数保持 100% 向后兼容。

**新增**
- **HTML 与 KaTeX 原子块碰撞及舞台越界检测（`scripts/audit_svg_dom_layout.mjs --check-html-text`、`references/stem-animation.md`、`references/explainer-motion.md`）**：将 `.katex` / `[data-text-atomic]` 视为单一可见包围盒（自动跳过隐藏的 `.katex-mathml` 无障碍副本，并将同行内联上下标 `<sub>`/`<sup>` 归并至父文本块防自身误报），在采样时间点逐帧检测舞台内 HTML 文字与公式块的成对重叠、`.stage` 边界裁切及 `--explainer-gates` 下 `86%` 字幕安全区侵入，沿用 `data-ovl-ok` 共享豁免标记。
- **转曲无 `<text>` SVG 盲区守卫（`scripts/audit_svg_dom_layout.mjs --forbid-outlined-svg`）**：当非图标 `<svg>` 仅含 `<use>` 字形引用或高密轮廓路径而无原生 `<text>` 节点（例如外部排版工具导出的轮廓字 SVG）时显式报 `OUTLINED_TEXT_UNAUDITABLE`，防止文字碰撞检查静默假绿；纯装饰插画可通过 `data-svg-role="illustration"` 显式豁免，并扩充 `--self-test` 覆盖空舞台、紧凑上下标合法放行与两类反例拦截。

## [4.7.0] -- 2026-12-25

补齐中心 ROI 四象限画面流畅度硬门禁与路线 B 长片局部帧窗口无损重渲工法，在剥离字幕条干扰的前提下一次拦住硬复制跳帧、`mi_mode=blend` 双影顿挫、`<3s` 尾段定格与 `zoompan` 整数像素阶梯抖动；全部现有 CLI 与测试接口完全向后兼容。

**新增**
- **中心 ROI 四象限画面流畅度检测器（`scripts/qa_motion.py`、`scripts/svideo.py verify --check-motion`、`tests/test_qa_motion.py`）**：自动剥离顶栏与底部动态字幕条，支持无时间线全片重叠滑窗及 `production_plan.json` / `EDL JSON v2` / `timeline.json` 三种时间线逐镜检测，精准识别四类运动缺陷 -- ① `HARD_DUP_STUTTER`（24->30fps 硬复制或内嵌重复帧跳帧）、② `BLEND_GHOST_JUDDER`（利用二阶运动导数比 `||d2F|| / ||d1F||` 检出欺骗一阶重复帧指标的 `minterpolate=mi_mode=blend` 线性混叠重影）、③ `TAIL_OR_MID_FREEZE`（`>=0.4s` 素材提前播完或 `tpad` 造成的短尾/中段克隆定格，填补传统 `3.0s` 冻结阈值盲区）、④ `ZOOMPAN_STAIRCASE_JITTER`（按相对台阶速度 `min(dup_thresh, 0.40 * mean_mad)` 拦截 FFmpeg `zoompan` 整数像素阶梯抽搐，同时对 `>12s` 的 `720p` 超慢浮点亚像素缓推与有意静止的信息卡保持零误报）。

**改进**
- **交付质检全片流畅度联动（`scripts/qa_delivery.py`、`references/standards.md`、`references/delivery-and-qa.md`）**：`measure_cadence_stutter()` 与 `--fail-on-stutter` 由原先仅抽样 4x2s 全幅片段升级为复用 `qa_motion` 全时长中心 ROI 四象限引擎（传入 `--timeline` 时自动按镜头边界跳过转场叠化区与纯静图解卡），保留原有 JSON 字段并在 `summary.json` / `summary.md` 新增 `issues` 与 `issue_codes` 明细。
- **长片局部帧窗口无损修订与静图浮点缓推规范（`references/code-animation.md`）**：沉淀 HyperFrames + GSAP 局部窗口 `[f_a, f_b)` 手术重渲三项确定性工法 -- 用代理对象 `__winTl.seek(lt) -> __origTl.seek(t_a + lt, false)` 替代有负数相对尾端歧义的 `tl.add(orig, -t_a)`、将窗外 `<video>` 替换为同 ID 隐藏 `<div>` 避免 `waitForVideosReady()` 死锁、采用纯视频保帧拼接后再 `-c:v copy -c:a copy` 无损复刻原母版音轨（长片局部改镜可省约 85% 渲染帧）；明确静图缓推走浏览器 CSS 浮点矩阵亚像素推进，禁用 FFmpeg `zoompan`。

## [4.6.0] -- 2026-12-23

**新增**
- **逐镜指定 Muse 请求时长与声音**。在镜头表中用 `muse.requested_seconds` 选择 4 至 30 的整数秒，`seconds` 留给剪辑。可按时间段安排动作和现场声，或请求全程静音。首帧与外观参考分开标记，旧表继续沿用原模板。
- **下载后核对实际片长和音轨**。`scripts/muse_review.py` 解码全片，核对文件摘要、实收时长和声音覆盖，标出可能的跳切、停顿与重复。联系表覆盖片尾及 10、20 秒附近，方便复核动作和声音。网页请求的时长以下载结果为准。分镜与验片示例见 `references/muse.md`。

## [4.5.0] -- 2026-12-23

**改进**
- **素材取用统一为一套次序（`SKILL.md`、`references/audio-and-media.md`、`references/transitions.md`）**：系列锁定件 → 镜头原声与匹配剪辑 → 素材库 → 在线开源 → 生成，配乐、音效、环境声、转场、品牌件同一张表；补充声音清单字段与回执读法。
- **自动出片改由 profile 素材库选声音（`scripts/svideo.py`、`setup.py`）**：profile 的 `media_library` 声明 `cue_protocol: 1` 后，`resolve` 把整份声音清单交给该库，新增 `--audio-brief`；没把握时返回 `needs_menu_review` 且不放行外寻或生成，库工具出错即停。未声明协议或显式传 `--audio-catalog` 时行为不变。
- **能力快照提示先读什么（`setup.py`）**：新增 `read_before_sourcing` 与 `audio_library.library_first`，只含相对路径。

**修复**
- **没有配乐时旁白与音效被静默丢弃（`scripts/svideo.py`）**：`build --assemble --narration` 原先在没有选中配乐时直接输出无声画面并报告成功；现改为正常混入旁白与音效。声音清单里有未落实、缺文件、点音效没写时间或多条配乐时，出片前停下并逐条列出；有意留白写 `skip: true`。
- **旁白比画面短时出片报错（`scripts/svideo.py`）**：未传 `--speech-intervals` 时默认人声区间取旁白实际时长，不再误用整片时长。

## [4.4.3] -- 2026-12-23

**修复**
- **修复音频检索命令在 Python 3.14 上无法启动（`scripts/audio_resolver.py`、`tests/test_audio_resolver.py`）**：帮助文本中的百分号未转义，导致 `resolve` 与 `coverage` 一运行就报 `badly formed help string`；现已转义，并补充命令行启动回归测试。`svideo.py resolve` 不受影响，接口与检索结果均无变化。

## [4.4.2] -- 2026-12-22

补充图文混编长片盲审验真与多集系列批产卫生护栏，降低抽检漏错字、假阳性误返工及多集缓存膨胀风险；全部脚本与接口完全向后兼容。

**改进**
- **图文混编长片抽检与假阳性交叉验真（`references/delivery-and-qa.md`）**：明确含信息卡/图解卡的长片除均匀抽帧外须按时间线定点抽齐全部信息卡帧；收到视觉盲审关于小字形近字或单帧模糊涂抹告警时，返工前先核对文本源码 UTF-8 码位或抽前后 `±0.7s` 邻居帧排查转场中点，避免误重录或误删正常素材。
- **系列批产共享空镜预审与中间分段滚动回收（`references/series.md`）**：明确跨集复用的共享空镜或垫片池入白名单前须先做全源视觉复核，防止单条瑕疵扩散至多集；多集批产每完成单集终审与盘外归档后，滚动清理中间预编码分段（仅保留轻量时间线与台账），避免磁盘空间线性膨胀。

## [4.4.1] -- 2026-12-17

- **字幕高亮对齐卫生检查（`scripts/check_readability.py`、`tests/test_check_readability.py`）**：扩展 `check_script_alignment()`，在保留原有零拦截提示风格的前提下，新增中文 AABB 叠词半词切分检测（`高亮半词`，如高亮词切中叠词中段）与多句时间线高频重复高亮提示（`高亮复现`，同词重复 `> 3` 次），不触碰无 `spans`/`highlights` 的普通字幕；同步补齐空输入、合法放行与反例单元测试。

**修复与加固**
- **恢复稳定性审计默认 9.0s 尾段保护并新增开源长镜切镜检测（`scripts/audit_clip_stability.py`）**：`--cap` 默认改为 `auto`（常规/Muse/Flow 通道恢复向后兼容的 `9.0s` 硬上限保护尾段暗塌；仅 `--family openweights*` 或显式 `--cap 0` 跟随完整实测时长），并新增 `detect_scene_cuts()` 与 `--detect-cuts` 检出 10–15s 开源长镜中的自发硬切。
- **恢复 `openweights-i2v` 单图 I2V 护栏（`scripts/lint_video_prompt.py`）**：将 `openweights-i2v` 词数预算恢复至 `120` 词并重新纳入 9b 规则（环绕/甩镜/易变形手持道具检查），`openweights-h3` 保持 `260` 词预算。
- **修正 `openweights-h3` 编译器路径泄露与参考图编号对齐（`scripts/assemble_shot_requests.py`、`references/ai-adapters.md`）**：不再把 `depth_video` 本地文件路径拼入模型提示词正文（保留在 manifest 元数据）；FL2V 对齐头秒数按 H3 `17k+5` 帧格贴齐输出；Ref2VA 统一 `<Picture 1>` 为首帧、`<Picture 2..N>` 为参考图并输出 `ref_roles`；同步修正 `ai-adapters.md` 区分模型底层能力与现役脚本已接入能力。
- **4.3.0 勘误**：撤回 `4.3.0` 变更说明中「所有公开接口与 `4.2.0` 完全向后兼容」的表述：`4.3.0` 曾将 `audit_clip_stability.py --cap` 默认值由 `9.0` 改为 `0`（影响既有 10s 片段尾段截断行为），现已于本版本恢复默认兼容。

## [4.4.0] -- 2026-12-17

- **同化期帧率硬复制护栏（`scripts/conform.py`、`references/standards.md`）**：新增 `check_fps_cadence_safe(src_fps, target_fps)` 与可选 `--strict-cadence`（默认 `strict_cadence=False` 保持向后兼容），在将 `24fps` 等低帧率视频通过裸 `fps=30` 拉高帧率时输出 `cadence_safe: false` 与重复帧占比告警，严格模式直接阻断 `NAIVE_FPS_DUPLICATION`；同步在 `standards.md` 固化 24fps 原生时钟 / 光流补帧与静态长卷亚像素平移标准。
- **交付质检运动重复帧卡顿检测（`scripts/qa_delivery.py`、`tests/test_cadence_guard.py`）**：新增 `measure_cadence_stutter()` 测量多窗口帧间像素差，自动区分有意静止的标题卡/幻灯片（运动帧 `< 30%` 零误报）与 24→30fps 硬复制造成的周期性重复帧卡顿，写入 `summary.json`/`summary.md` 的 `cadence` 字段并支持 `--fail-on-stutter` / `--max-dup-ratio` 硬拦截，附四象限回归测试。

## [4.3.0] -- 2026-12-17

围绕双独立代码审查暴露的端到端接缝完成系统性加固与闭环修复，同时新增免费可商用 Pixabay Video API 可选寻源插件与 `.env` 自动加载能力；所有公开接口与 `4.2.0` 完全向后兼容。

**新增**
- **Pixabay Video API 可选寻源插件与 `.env` 自动加载（`scripts/providers/pixabay.py`、`scripts/providers/base.py`、`setup.py`）**：接入免费商用 `https://pixabay.com/api/videos/`（R1 Pixabay License），默认遵循官方 24 小时本地缓存且缓存键与错误日志严格剥离密钥；环境变量缺失时自动回退读取 gitignored `.env` 中的可选 Key 与 `SANSHENG_AUDIO_CATALOG` 路径。
- **双语导演提示词与视觉验片闭环门禁（`schemas/production-plan.schema.json`、`scripts/source_triage.py`、`scripts/query_planner.py`、`scripts/source_review.py`、`scripts/source_fulfill.py`）**：计划 IR 新增 `automation` 全局策略块与镜头级 `entity_type / action / search_queries:{en,zh} / preferred_modality / speech_quote / evidence_note`；分流新增第 4 模态 `still_image_kenburns`（公元前/1880 年前古史与静态概念直出，永不盲搜视频）与 `archival_photo_first` 车道，且确立 `truth_mode="exact"` 硬优先级（不被 `episode_pure_ai` 或 `character_locked` 压制）；寻源未收到结构化视觉裁决时绝不静默放行，自动输出 `sourcing_montage.png` + `review_packet.json` 并标记 `PENDING_VISUAL_REVIEW`（黄区 `exact` 输出 `PENDING_EXCEPTION_CONFIRM`）。
- **物理批处理精修、真成片装配与跨件互绑验收（`scripts/conform.py`、`scripts/source_ledger.py`、`scripts/svideo.py`、`scripts/mix_production_audio.py`）**：新增 `conform_plan()` 逐镜独立输出 CFR/BT.709 中间件并实测去音/角标/AI 声明元数据；`svideo build` 支持 `--conform --assemble --apply-overlays --narration --out-mp4` 端到端产出带多轨定时音效的可播放 MP4；`svideo verify` 新增 `verify_edl_ledger_binding()` 跨件互绑校验（工程名、全镜覆盖、版权级别、片段时长与磁盘真 SHA-256）及 `--video --plan` 音频存在性核验。
- **双审计反例回归套件（`tests/test_audit_p0_closure.py`）**：固化 14 项 P0 级反例与空输入校验（含伪造 SHA-256、未审误配、FFmpeg 扫描异常、跨项目篡改、时间码零漂移、未注册租约拦截与模板校验）。
- **原生 4--15s 开源视频编译档与神经超分路线（`scripts/assemble_shot_requests.py`、`scripts/lint_video_prompt.py`、`scripts/audit_clip_stability.py`、`references/{ai-adapters,ai-video,production-ops}.md`）**：新增 `openweights-h3` 编译 profile，输出官方三段式结构（`integrated_multimodal_description` / `overall_soundscape` / `non_diegetic_music: N/A`）并向 `--manifest-json` 透传 `end_frame`、`refs`、`depth_video` 与 `multi_shot` 字段；`lint_video_prompt.py` 扩展 `openweights-h3`（260 词）与 `openweights-i2v`（220 词）预算并允许显式 `multi_shot: true` 跳过单镜切镜误报；`audit_clip_stability.py` 取消 9.0s 强制截断，默认跟随 `actual_duration_s` 支持 10--15s 长镜全段采样与动态尾段救活（`TAIL_TRIM_RESCUE`），同步补充开源高显存 768p 原生 + 神经 VSR 超分 1080p 与 FL2V/Ref2VA 能力说明。

**修复与加固**
- **消灭版权与视觉验收「纸面放行」**：`rights.py` 彻底移除自动伪造 `audio_stripped / on_screen_verified / ai_disclosure_embedded / 0000...` 哈希逻辑，改为实测磁盘 SHA-256 与 `ffprobe` 音轨并汇总上报全部违规；统一全链路 R3 单段上限口径（国内 `5.5s` / 海外 `6.5s`）；`source_ledger.py` 拦截全零占位哈希、占位署名及未经显式授权的 `CC-BY-SA`。
- **修复双语寻源与多渠道盲区**：`query_planner.py` 修正纯年份数字误杀中文实体词缺陷（`1989 柏林墙倒塌` 完整保留中文实体与任务编号如 `Apollo 11`），补齐 `pixabay / pexels` 独立纯净视觉槽与 `ytdlp_bilibili` 中文槽；`source_fulfill.py` 解除 3 渠道硬截断并按时间线单调递增分配簇内窗口，接入 `ytdlp_editorial.inspect_anchors()` 章节/字幕/heatmap 定段与 24 小时检索缓存，`archive_org.py` 优先识别 `not public domain` 否定句式降级为 R3，`wikimedia.py` 默认拦截 `CC-BY-SA` 与非照片图标/地图，`segment_locator.py` 对 FFmpeg 扫描非零退出直接报错不再返回假干净窗口。
- **修复音频语义塌缩、尾奏截断与双趟响度**：`audio_resolver.py` 补齐物理动作中英同义词与标题直配权重（消除 113 个中文别名塌缩至字母序前 22 条素材的问题），透传真实 `creator / source_page`；`bgm_stitcher.py` 循环拼接前预留并交叉淡化保留原曲尾奏；`mix_production_audio.py` 新增多轨定时 `sfx_cues` 混音并修正多音效输入流索引；`normalize_loudness.py` 升级真双趟 EBU R128 响度归一化；`openverse_audio.py` 支持 `--gap-receipt` 门禁校验。
- **修复时钟累积漂移、画幅挤压、租约与质检缺口**：`production_plan.py` 改为有理数累积边界取整（`100×1.01s @ 30fps = 3030 帧` 零漂移）并严拒 `fps_den=0`；`assemble_edl.py` 自动继承 EDL v2 `metadata.width / height / fps`（不再把 `16:9 @ 24fps` 误压成 `1080×1920 @ 30fps`）；`unitctl.py` 修正 `verify_token` 接线并在 `check_unit()` 中复验 `request_hash`；`fleet_lease.py` 拦截未注册资源防绕过 `metered` 计费门禁；`qa_delivery.py` 原生解析 `production-plan/v1`、补齐无 profile 平台默认响度且在真峰值缺失时明确判失败；同步修正 `references/{standards,production-ops,delivery-and-qa,sourcing,rights-and-credits}.md` 模板与命令示例。
- **修复 `explainer_kit.callout_mark(..., kind="highlight_sweep")` 预露空白高亮条缺陷（`scripts/explainer_kit.py`、`tests/test_explainer_kit.py`）**：因 GSAP `fromTo` 启用 `immediateRender: false`，原 SVG 默认 `opacity="0.34"` 会在触发时刻 `at` 之前提前悬空露出一整条空白荧光条（及预显文字）；现改为初始 `opacity="0"`、触发时同步淡入并左至右扫刷至 `opacity: 0.34`，并新增单元回归测试覆盖无标签与带标签两种调用。
- **补齐混音 BGM 预归一/隐性失声回执与字幕残缺成对标点检查（`scripts/mix_production_audio.py`、`scripts/check_readability.py`、`tests/test_mix_production_audio.py`、`tests/test_check_readability.py`）**：`mix_production_audio.py` 新增可选 `--pre-normalize-music-lufs` 在套用增益前预拉齐偏轻配乐，并在 `.mix.json` 回执记录 `audio_balance`（预估压低后 BGM 相对人声压差 `< -28 dB` 时给出提示，显式静音压低 `duck_gain=0` 自动豁免）；`check_readability.py` 新增不限标点风格的 `配对标点` 检查，拦截断行残留的孤立书名号/引号/括号，并补齐正反例与空输入单元测试。

## [4.2.0] -- 2026-12-14

面向「高价值实证网络寻源 + 精简耐用本地音频库 + 混合媒介统一时间线」的兼容能力全面升级：在 100% 向后兼容既有 `4.1.0` 三线引擎与全部 356 项旧单测（全仓扩展至 371 项单测）的前提下，新增统一整数帧生产计划 IR、反向聚焦型零 Key 寻源与长片自动定段引擎、全自动中性五级版权总账、公开仓 UCS-Lite 音频引擎与节拍循环拼接器、稀疏 Alpha 叠加渲染器及统一 `svideo` CLI 门面。

**新增**
- **双层统一整数帧 IR 与 EDL v2 编译链（`scripts/production_plan.py`、`scripts/compile_edl.py`、`schemas/production-plan.schema.json`、`scripts/validate_edl.py --grammar`）**：引入有理数整数帧时钟（`FrameClock`）、旁白前置定时、四档真实性等级 `truth_mode`（`exact / representative / illustrative / fictional`）与 `continuity_group` 连续组；扩展 `validate_edl.py --grammar` 拦截 AI↔实拍边界叠化、未标示意的 `exact` AI 替代与未静音 R3 片段。
- **反向聚焦型零 Key 视频/史料/真照片寻源网关（`scripts/source_triage.py`、`scripts/query_planner.py`、`scripts/providers/{archive_org,wikimedia,nasa_dvids,ytdlp_editorial,pexels}.py`、`scripts/segment_locator.py`、`scripts/source_review.py`、`scripts/source_fulfill.py`、`references/sourcing.md`）**：自然风光/氛围空镜/抽象画面 0 毫秒直走 AI，网络寻源 100% 聚焦时事新闻、历史纪录片/新闻片、真实历史照片、科技发布会与极短评论引用；整片先离线簇化再检索（同源间隔 ≥10s、单源占簇 ≤40%），支持零全片下载的章节/字幕/heatmap 定段 + 原生单趟 FFmpeg 扫切（首尾内缩 0.4s）+ VLM 双证据验片 + 真实历史照片 Ken Burns 缓推回退。
- **全自动中性版权总账与视觉同化（`scripts/rights.py`、`scripts/source_ledger.py`、`schemas/source-ledger.schema.json`、`scripts/conform.py`、`references/rights-and-credits.md`）**：确立 R0–R4 五级中性版权模型，`auto_neutral` 默认模式下对 R3 片段自动施加静音、≤3.8s(CN)/≤5.0s(Global) 截控、≤12% 单源封顶与 Pillow 透明来源微标直接放行（R4 水印与搬运硬拒，零指纹规避）；`conform.py` 强制 CFR + BT.709 `tv` + 禁 `minterpolate` + 4:3 档案毛玻璃框 + 30→24fps 无声空镜 0.8× 缓放；`export_publish.py` 新增可选 `--source-ledger` 联动门禁。
- **公开仓本地优先音频引擎与节拍循环拼接（`schemas/audio-catalog.schema.json`、`scripts/audio_dsp_ingest.py`、`scripts/audio_resolver.py`、`scripts/bgm_stitcher.py`、`references/audio-and-media.md`）**：10 BGM 功能类 + 12 SFX 主类封闭正交 Schema，纯本机 FFmpeg+NumPy DSP 自动填平 `energy / dialogue_fit / bpm / loop_window` 与 15ms SFX 瞬态锚点；支持 10%–20% 软偏好凑合容差、防疲劳衰减与正式 `gap_receipt`；`bgm_stitcher.py` 实现短曲节拍无缝循环拼接。
- **稀疏 Alpha 叠加渲染器、人声口袋微调与统一 CLI 门面（`scripts/render_overlay.py`、`scripts/mix_production_audio.py --vocal-eq-nudge`、`scripts/svideo.py`）**：支持在实拍/AI 底片上按需局部叠合透明角标/章节卡/HyperFrames Alpha 图层，并将高频操作收敛为 `svideo capabilities / plan / resolve / build / verify`。

**修复与加固**
- **补齐 `unitctl` 与 `assemble_shot_requests` 确定性门禁**：`unitctl.check_unit()` 支持 `--dispatch-manifest` / `expected_shots` 全集完整性检查防漏镜；`admit_clip()` 支持 `--dispatch-manifest` 核验 `request_hash` 及 `--fleet-ledger` 强制租约验证；`request_hash` 纳入 `aspect`、`seconds` 与参考图内容 SHA256；修复未知家族指纹静默放行提示。
- **修复版本与文档命令漂移**：`setup.py --capabilities` 改为动态读取 `SKILL.md` 版本并实时输出零 Key 渠道/硬编/音频库布尔状态（消灭硬编码 `4.0.0` 漂移）；修正 `references/audio-and-media.md` 中 `openverse_audio.py` 与 `stock_media.py` 示例参数。

## [4.1.0] -- 2026-12-14

引入「明亮通透 + 宽景优先」中性摄影策略门禁、「段落级单舞台科普图解」确定性动效原语引擎、多节拍时间采样 DOM 审计、生成期 12 种转场选型与穿插编排指南，以及中立构建溯源戳记（支持看板新旧 Skill A/B 评估），对既有 `4.0.0` 工程与已确认通用系列模板保持 100% 向后兼容。

**新增**
- **段落级科普图解导演手册与零依赖原语引擎（`references/explainer-motion.md`、`scripts/explainer_kit.py`）**：确立「段落五问 + Reads Sheet + 持续单舞台 + 五步因果披露 + 四大知识拓扑语法路由」；发射零外部依赖的 `explainer-kit.js`（仅依赖本地 GSAP core），提供 JS 属性 `setter` 时钟驱动（`EX.bindClock` + `lazy: false`，兼容 HyperFrames 与静默 `tl.seek`）、`StageCamera2D`（禁 `will-change: transform` 防缩放糊字）、延迟 `marker-end` 描边、因果/阻断粒子流与到达响应环、基于 WCAG 相对亮度反解的两级 Focus+Context（`min_text_alpha`）、先描轮廓后填色、动态圈注/荧光扫刷/取景框、幽灵原位轮廓、30° 画家序纯 2D 等距块、新月球体与局部 3-seed 手绘微沸，以及支持双向句覆盖、阻断因果不变量与反占位词校验的 `stage-plan/1` 校验器 `lint-plan`。
- **AI 视频默认明亮通透与宽景优先策略（`references/ai-video.md`、`scripts/assemble_shot_requests.py`、`scripts/lint_video_prompt.py`、`scripts/audit_clip_stability.py`）**：新增可选 `locks.visual_policy`（`bright_clear` + `wide_first`）及显式夜景/微观特写豁免字段；新增序列级宽景配比、连续特写连击与暗调占比门禁 `lint_shot_sequence()`；新增首帧像素曝光统计 `audit_clip_stability.py --keyframe` 与成片中位亮度下限 `--min-median-luma`。
- **生成期 12 种转场工具箱、分题材选型与穿插编排门禁（`references/transitions.md`、`scripts/lint_video_prompt.py`、`scripts/assemble_shot_requests.py`）**：系统沉淀匹配类（形状/动作/视线/方向）、遮挡类（前景遮挡/推到全黑/甩镜/过曝闪白）与一镜类（穿窗/走进画里/首尾帧变形/时间流逝）12 种生成前成对设计转法、分题材主配比矩阵与四条防眩晕穿插铁律；新增可选 `transition_intent` 机检门禁（放行显式 `push_to_black`、拦截 `time_lapse` 运镜与 `whip_pan` 固定机位冲突、预警相邻双强动感转场堆叠与缺 `end_frame` 的首尾帧转场）。
- **多节拍时间采样 DOM/SVG 审计（`scripts/audit_svg_dom_layout.mjs`）**：新增隐藏字体预热、同页面复用多时刻 `tl.seek(t, false)` 采样（`--sample-times auto|<csv>`）、完整祖先可见性判定、`data-ovl-ok` 合法重叠白名单，以及可选 `--explainer-gates` 字幕安全区（`y <= 0.86H`）与 `> 3.8s` 死水窗口审计。
- **中性构建溯源戳记与公开卫生增强（`scripts/provenance.py`、`scripts/package_delivery.py`、`tests/test_public_hygiene.py`、`THIRD_PARTY_NOTICES.md`）**：新增 `sansheng-video/build-meta/v1` 溯源戳与新旧代际分类器支持看板零返工 A/B 评估；扩展公开仓库卫生扫描至 `.html/.css/.svg` 并增加哈希私有名拦截；增补方法论致谢清单。

**修复**
- **修复 `lint_video_prompt.py` 光线冲突假阳性/假阴性及整表 CLI 识别**：统一在检测前剥离否定从句并合并首帧与光线作用域（`no night, bright daylight` 不再误报，`first_frame="night"` 配 `light="bright daylight"` 精准拦截）；CLI 自动识别 `{"locks": ..., "shots": [...]}` 整表结构并执行序列检查。

## [4.0.0] -- 2026-12-14

面向多渠道并行出片与多窗口防冲突的架构级重构：确立「默认整单元同源锁定 + 零常驻 SQLite WAL 租约账本 + 三道确定性来源门禁」，在不启动任何后台常驻守护进程的前提下，同时拉满多类 AI 视频后端吞吐并阻断跨窗抢占与同集暗混画风。

**⚠ 破坏性变更与迁移说明**
- **路线 A 默认策略由「同集多后端混换」收紧为「整单元同源锁定（Unit-Level Backend Pinning）」**：多渠道并行加速改由整单元横向分流实现，同一生产单元（通常为一集）默认通过 `unit.json`（`mode: "exclusive"`）锁死单一后端家族；确需同集按视觉语法分流（如对白镜 vs 空镜）的工程，显式将 `unit.json` 设为 `mode: "role-partitioned"` 并注册 `roles` 映射即可迁移。未创建 `unit.json` 的旧工程与 `--legacy` 路径继续保持向后兼容，旧成片无需重渲染。

**新增**
- **零常驻多窗口并发租约账本（`scripts/fleet_lease.py`、`schemas/fleet.schema.json`、`profile.example/fleet.example.json`）**：纯 Python 标准库 + 本机 SQLite WAL（`BEGIN IMMEDIATE` 原子事务），提供单调递增 fencing token 防僵尸进程回写、本地 PID 与远端 `stale-unknown` 区分探活、全局频控门（出口冷却 / 抢卡最小间隔）、`SUBMIT_INTENT` 写前幂等防断网重复扣费、单窗满载自动吃满全部可用渠道 + 多窗按权重在安全边界礼让（Work-Conserving Fair Share），以及 `billing=metered` 按量付费默认硬拒机制。
- **单元级三道来源门禁（`scripts/unitctl.py`、`schemas/{unit,video-request,clip-receipt,backend-capability}.schema.json`）**：提供派发前全表校验（`check-dispatch` 与 `assemble_shot_requests.py --unit`，即使 `--shots` 只编译单镜仍校全表）、不可变入库门禁（`admit`，校验真实解码、SHA-256、`ffprobe` 采样率/帧率物理指纹与租约令牌，违规原片自动进 `raw/_quarantine/` 绝不覆盖既有版本）、装配前复核（`check` 与 `qa_delivery.py --unit-dir`）以及带审批与旧片归档的 `repin --restart` 协议。
- **开源云 GPU 视频编译模式（`openweights-i2v`）与多渠道运维指南（`references/production-ops.md`）**：在 `assemble_shot_requests.py` 与 `lint_video_prompt.py` 中原生接入自托管/云 GPU 开源 I2V 家族，显式标注 `verified_lip_dialogue: false` 拦截对白误派并支持原生动作拟音提示词。
- **安全能力白名单与并发池自检（`setup.py --capabilities`、`setup.py --check-fleet`）**：只向代理输出不含私有机位路径、端口与凭证的能力摘要，并自动拦截 `fleet.json` 中的明文密钥键名。
- **开源仓库脱敏与卫生门禁（`tests/test_public_hygiene.py`、`tests/test_fleet_lease.py`、`tests/test_unitctl.py`）**：随全套单测固化反例验证与空输入校验（全仓 344 项测试全绿）。

**修复**
- **收紧 `audit_clip_stability.py` 空样本判定**：未采集到亮度样本时不再静默返回 `PASS_UNMEASURED / usable: true`，改为明确返回 `UNMEASURED / usable: false / needs_review: true`，防止异常解码原片漏检放行。

## [3.4.0] -- 2026-12-14

围绕 Google Flow 能力路由升级与四层混合声音架构完成 AI 视频指南的减法重构，净精简文档约 28% 并移除单案补丁堆砌，全部脚本接口与旧工程完全向后兼容。

**新增**
- **Google Flow 选模与模式路由表（`references/ai-adapters.md`）**：按任务形态收口 `omni-1.2-flash 720p` 主产、`veo-lite-lp` 零积分档、`omni 360p` 低成本预演、`Frames` 首尾帧双锁、`Ingredients` 多参考实体与 `video edit` 局改/横转竖的实测边界与计费特征。
- **四层混合声音分工架构（`references/ai-video.md`）**：将镜头内 48kHz 原生动作拟音（经声学门控按镜放行）、跨镜连续环境底库、去前导静音的审定卡点音效与独立连续背景音乐分层解耦，配合提示词正向 `Sound Layer` 消除拟音贴片感与切镜断调。

**改进**
- **AI 视频指引减法去约束重构（`references/ai-video.md`、`references/ai-adapters.md`）**：将冗长的单案补丁故事与词级禁令清单精简为 3 条通用电影物理与返修原则（所见即所动、改因不叠加、最多返修 2 次即换模式），把确定性拦阻下沉到 `lint_video_prompt.py`，保留大模型的正向创作表达空间。
- **校准 Flow 实测运维细节（`references/ai-adapters.md`）**：明确 Veo 系列不可传生成分辨率参数、服务端 1080p 超分偶发超时时保底本地升采样策略，以及本地视频上传的一次性授权边界。

## [3.3.5] -- 2026-12-13

明确「一集一次成型」与「审片后自动晋升」两档交付节奏边界，避免审片草稿期重复压制流媒体，原有命令与工作流完全向后兼容。

**改进**
- **两档交付节奏与首帧嵌封面分工（`references/delivery-and-qa.md`）**：模板锁死、终版即发布输入的系列保持「一集一次成型」（同轮产出归档母版 + 在线播放版 + WebP 封面 + 回执）；需人工审片后再嵌封面或候选期可能返工的连续剧/高成本短片在候选期只出归档母版，签收上线时经同一条自动晋升流以正文无损直拷嵌封面并同步产出合规流媒体版与 WebP 封面。

## [3.3.4] -- 2026-12-13

补充 AI 视频提示词“结构清晰、表达开放”的写作边界、四类高频物理交互返修规律，以及 Google Flow 同出口双号单队列串行接力策略，完全向后兼容。

**改进**
- **I2V 结构化开放边界与物理显式动作返修律（`references/ai-video.md`）**：明确以轻量四槽结构保连续性而不过度堆砌禁用清单，保留模型主观表现力；在正向重写返修律中补齐四类高频物理防幻觉要点（避开诱发贴图幻觉的特征词、倾倒显式写容器侧倾、车辆前行用整车滚动防前轮原地转向、纯色微距平面定机位不跨边跟拍防伪边/重线）。
- **Google Flow 同出口多账号单流串行接力策略（`references/ai-adapters.md`）**：明确共用单一住宅出口时严禁多进程并发提交，改用单队列优先级串行接力配合 180–235 秒宽间隔，在避免 IP 级连坐风控的同时连续跑满单小时软上限。

## [3.3.3] -- 2026-12-13

强化 Google Flow 短镜对白与字面标牌前置预警并减少独立看图评审误报，全部新增预检均为非阻断提示且完全向后兼容。

**改进**
- **Flow 提示词预检新增两项非阻断提醒（`scripts/lint_video_prompt.py`）**：① 4 秒短镜对白含 3 处以上句末停顿标点时提示 `flow_short_dialogue_pause_risk`（防长停顿吞尾词，自动豁免 `Ms./Mr.` 等敬称缩写）；② 非对白动作描述出现字面站名编号或日历日期（如 `Station 5` / `September 1`）时提示 `flow_literal_sign_or_date_risk`（对白段豁免，支持 `allow_text=true` 显式放行）；同时将 `new student / freshman` 搭配校服词纳入 `flow_minor_false_positive_risk` 预警。
- **独立看图评审区分“叙事盲审”与“客观事实表”（`references/delivery-and-qa.md`、`references/ai-video.md`）**：明确单镜/成片抽帧核验附外貌-人名对照、联系表角标与特设道具说明，疑似边缘裁切先抽 1 张原片帧核实再重渲；整集单镜可按 2–3 镜成组并行复核以控 token 开销。

## [3.3.2] -- 2026-12-12

校准 Google Flow 批量运行的浏览器模式默认建议，避免长时间连续任务在纯无头模式下触发风控，原有命令与参数完全向后兼容。

**修复**
- **校正批量默认模式建议（`references/ai-adapters.md`）**：基于连续多波次实测，明确 `omni-1.2` 720p I2V 批量任务默认使用屏外有头模式（`headed` + Windows `WS_EX_TOOLWINDOW` 任务栏与切换器隐身）以维持高 reCAPTCHA 信任分；纯 `headless` 在连续约 10 镜后易触发 `PUBLIC_ERROR_UNUSUAL_ACTIVITY`，仅保留为短测可选模式。

## [3.3.1] -- 2026-12-12

补充 Google Flow 批量生产的静默后台运行与上传稳定性规范，原有命令与工作流完全向后兼容。

**改进**
- **无头与任务栏隐身双模实操（`references/ai-adapters.md`）**：明确 `omni-1.2` 720p I2V 批量任务可优先尝试纯 `headless` 持久会话实现零窗口与零任务栏占用，遇风控时平滑回退屏外有头模式并配合 `WS_EX_TOOLWINDOW` 隐藏任务栏入口。
- **Windows 后台防闪框与防休眠规范（`references/ai-adapters.md`）**：补全 `pythonw.exe` 入口、子进程 `ffprobe`/`ffmpeg` 附加 `CREATE_NO_WINDOW` 消除每镜命令行黑框闪烁，以及长波次 `SetThreadExecutionState` 防休眠断流约定。
- **高分辨率首帧暂存压缩防超时（`references/ai-adapters.md`）**：明确对超过 500 KB 的无损 PNG 在上传暂存层按目标分辨率转为高质量 JPEG（不修改原锚点图），避免代理链路上传触发 60 秒接口超时。

## [3.3.0] -- 2026-12-12

系列视频可以先看成片、用自然语言反馈，再按确认的模板批量出片。

**新增**
- 按内容选择动效，字幕独立排时。图表直接使用带出处的数据，支持自动检查读速、留白和版面。
- 支持按镜头或事件改稿、撤销与重做。样片确认后锁定模板，批量执行前逐集预检，失败可单独重试。

**修复**
- 统一剪辑单示例、校验与装配字段，拦截空清单、非有限时间和残缺区间。

## [3.2.2] -- 2026-12-12

- 允许在同一主时间线上混用录屏与动画。局部修改按需读配置，按声音计划核验交付。

## [3.2.1] -- 2026-12-11

修复短片稳态筛查越界与文档示例参数错误，并放宽原生对白提示词词数预警与沉淀批量实操避坑规则；全部既有命令与参数完全向后兼容。

**修复**
- **短片稳态窗口按真实时长钳位（`scripts/audit_clip_stability.py`）**：分析 4--8 秒短片时先用 `ffprobe` 读取真实时长并以 `min(cap, actual_duration)` 钳位，避免默认 9 秒上限导致 `recommended_end` 超过视频实际长度或误放行不足最低可用时长的短片；同步自适应短片采样时间点，补齐正例、反例与零时长边界单测。
- **稳态筛查文档示例参数修正（`references/ai-video.md`）**：将示例命令误写的 `--need 5.0` 修正为脚本真实参数 `--min-duration 5.0`。

**改进**
- **原生对白提示词词数阈值校准（`scripts/lint_video_prompt.py`）**：将 `r2v-dialogue` 档位词数预警上限从 `150` 词调整为 `190` 词，减少含角色锁、动作、对白与音频指令的紧凑正向提示词触发误报。
- **AI 视频抽帧验收与多图上行实战要点（`references/ai-video.md`、`references/ai-adapters.md`）**：沉淀已审定终版首帧对照、200ms 分段 RMS 静音/口型核对与零成本头尾裁剪救片、正向重写防负词泄漏、背影行进禁回身锁，以及 Grok 多参考图大附件避免与批量上传并发抢上行的避坑规范。

## [3.2.0] -- 2026-12-10

强化同集多后端无缝切换能力与 Google Flow 批量实战防坑门禁：同一份镜头表支持逐镜切换 Flow / Muse / Grok 并输出后端中立分发清单，新增对白错路由硬拦截与两项 Flow 提示词风险预警，同时沉淀 24fps 容器尾差、长会话上传漂移自愈、独立出口 IP 隔离与五条高频返修实操律；全部既有命令完全向后兼容。

**新增**
- **同集逐镜多后端切换与中性分发清单（`scripts/assemble_shot_requests.py`）**：单个镜头支持通过 `profile` 或 `backend`（`flow` / `muse` / `grok` / `omni`）覆盖默认编译档位，实现同一集内跨后端混合编译与中途无缝接力；新增 `--manifest-json` 输出后端中立的标准化分发清单（含 `profile`、`backend_family`、`has_dialogue`、`expected_output`）。
- **对白后端能力边界硬拦截（`assemble_shot_requests.py --lint`）**：新增 `check_backend_capability()`，若含原生对白的镜头被路由到无声后端（如 `muse-i2v-*`、`omni-ref`），在编译预检阶段直接以 `backend_dialogue_unsupported` 阻断，避免静默丢弃对白。
- **两项 Flow 提示词实战预警（`scripts/lint_video_prompt.py`）**：新增 `flow_minor_false_positive_risk`（预警 `bare + 肢体词` 与校服/运动服语境下重复 `girl`/`boy` 触发次级误拦）与 `flow_literal_fx_metaphor_risk`（预警 `rainbow arc`、`glowing trail` 等比喻词被模型字面渲染为特效拖尾，可设 `allow_vfx: true` 豁免），附完整正反例、空输入与变异单测。

**改进**
- **多后端无缝切换契约与五条返修实操律（`references/ai-video.md`）**：明确单一上游 `shots.json` + 中性落盘 `raw/<shot>/<ver>/{video.mp4, receipt.json, request.json}` 架构及「无声镜三向互换、对白镜 Flow ↔ Grok 双向互换」的能力边界；沉淀覆盖不追加、原地踏步双解法、多人屏幕方位锁、道具锚位不变与净空几何红线。
- **Google Flow 批量工程护栏（`references/ai-adapters.md`）**：固化 24fps 视频流与 AAC 音频容器 `0.03--0.04s` 尾差截帧边界（`edit_out_s <= video_duration - 0.12`）、静镜 Whisper 低置信度幻觉甄别、单 Chrome 会话 ~10--12 镜上传漂移自愈、滚动小时额会话内等释、首次上传版权确认与多账号独立住宅出口 IP 隔离规范。

## [3.1.0] -- 2026-12-10

升级数理混血双引擎工具链与紧凑思维推演规范：支持多层嵌套括号幂次公式自动转离线 KaTeX、新增分角色无损 `atempo` 语速微调与 `moov` 紧凑重封装工具，并沉淀大批量数理推导视频的六幕无剧透节奏与配音前零历史盲审实践；所有既有命令完全向后兼容。

**新增**
- **分角色无损语速微调（`stem_hybrid_kit.py tune-tempo`）**：通过 `build_atempo_chain()` 与 `tune_voice_tempo()` 对双人/多角色配音分别执行 `0.5--4.0×` 保持原音高的 `atempo` 节奏收紧（超 `2.0×` 自动串接多级滤镜，附正反例与越界拒收单测）。
- **元数据后 `moov` 紧凑重封装（`stem_hybrid_kit.py compact-moov`）**：针对 5--9 分钟 30fps 长推导视频在写入容器元数据后 `moov` 原子易超 512 KB 的流媒体首帧瓶颈，提供无损 `-c copy -map_metadata 0 -movflags +faststart+use_metadata_tags -chunk_duration 500000` 封装与安全原地替换；`composite` 命令同步默认启用 `-chunk_duration 500000`。

**改进**
- **嵌套括号幂次公式识别（`stem_hybrid_kit.py`）**：扩展 `MATH_TOKEN_RE` 与 `unicode_math_to_latex()`，正确识别并转换 `((a+b)/2)²`、`(0-(-3))²`、`(x²+1)³` 等含一层嵌套括号与内部上下标的复合表达式，避免渲染前裸 Unicode 闸门误漏。
- **紧凑思维推演手册沉淀（`references/stem-animation.md`）**：新增「紧凑思维推演节奏与双人配音实战要点」，汇总六幕无剧透推演弧、去捧哏聪明同伴人设、几何单愿望辅助线构造、配音前零历史独立盲审与后期 `moov` 膨胀避坑经验。

## [3.0.0] -- 2026-12-10

⚠ **破坏性架构重构（v3.0.0）**：从上到下重塑整个 Skill 架构，将历史堆叠的 35 份参考文档（299 KB）精简重构为 **9 份严格正交、单真源、零矛盾的核心手册（~40 KB）**，彻底移除 ~1.3 MB 零调用的第三方目录与失败实验包袱，释放前沿大模型的导演与创作能动性；全部 14 个对外核心确定性工具脚本（`lint_video_prompt.py`、`qa_delivery.py`、`export_web_delivery.py`、`export_covers.py`、`compile_remake_plan.py`、`audit_svg_dom_layout.mjs`、`validate_edl.py`、`assemble_edl.py`、`stem_hybrid_kit.py` 等）保持接口向后兼容。

**⚠ 破坏性变更与迁移说明**
- **参考文档体系重构（35 份 → 9 份）**：外部文档引用旧 `references/*.md` 路径者按以下映射迁移 --
  - AI 视频（原 `generated-shots` / `generated-audiovisual` / `shot-request-template` / `cinematic-generated-film`）→ `references/ai-video.md`
  - 入口适配卡（原 `flow-handoff` / `muse-handoff` / `remake-swap` 内嵌适配卡）→ `references/ai-adapters.md`（`references/remake-swap.md` 保留）
  - 代码动画与宣传片（原 `hyperframes` / `events-and-tools` / `visual-craft` / `promotion-*` / `web-walkthrough` / `knowledge-explainers` / `multi-aspect-revisions`）→ `references/code-animation.md`
  - 数理动画（原 `stem-explainers.md`）→ `references/stem-animation.md`
  - 真实媒体与 EDL（原 `media-editing` / `edl-schema`）→ `references/media-edl.md`
  - 共享标准、声音素材与交付评审（原 `brief-template` / `craft-defaults` / `production` / `assets-and-profile` / `tts` / `openverse-sfx` / `stock-footage` / `delivery` / `video-covers` / `independent-review`）→ `references/standards.md`、`references/audio-and-media.md`、`references/delivery-and-qa.md`；来源与验证归入仓根 `THIRD_PARTY_NOTICES.md` 与 `README.md`。
- **移除零调用的第三方目录与过时实验资产**：删除 `scripts/vendor/lemo-opuscar/`、`scripts/lemo_*.py`、`scripts/vendor/opus-video-cases/`、`scripts/video_case_reference.py`、`scripts/vendor/motion-prompt/`、`scripts/motion_prompt.mjs`、`scripts/geometry_strokes.py`（已由 `stem_kit.py` 取代）、实测未通过的 `hand-drawn-fantasy-style.md` 及大体积示例二进制（`examples/motion-sfx/`、`examples/openverse-click/`、`examples/video-case-ab/`）。如需旧目录脚本，可固定使用 `v2.14.0` tag。
- **`assemble_shot_requests.py` CLI 默认档位切换**：新增 `--profile i2v-continuous` 并将 CLI 默认档位从旧 15 段 `legacy` 切换为现代 `i2v-continuous`（避免默认输出正文已弃用的整段世界观墙）；需旧格式请显式传 `--profile legacy`（Python API `load()`/`compile_request()` 保持兼容）。

**改进与修复**
- **清零 6 处跨文档真源矛盾与公开仓脱敏加固**：统一配乐与环境声电平层级、在 `lint_video_prompt.py` 中区分光学焦段（`35mm lens` 放行）与胶片齿孔词（`35mm film`/`film grain` 警告）、修正 Flow 24fps 关键帧 `-g 24` 与 30fps HyperFrames `-r 30 -g 30` 参数、统一服务端 1080p 超分与重试上限（1+2 次），清理历史死链并彻底剥离非通用专有词。
- **`audit_svg_dom_layout.mjs` 通用化**：新增 `--stage-selector`、`--max-stage-height`、`--header-left-selector`、`--header-right-selector` CLI 参数（默认行为向后兼容），摆脱对特定项目顶栏类名的硬编码。
- **重写中英双语 `README.md` 与 `SKILL.md`**：顶层入口缩减至 ~65 行，覆盖全部三条主线（含 AI 生成视频与 Google Flow），任意常见任务上下文载荷从 85–135 KB（3–4 跳）压缩至 18–28 KB（最多 2 跳）。

## [2.14.0] -- 2026-12-09

新增 Google Flow（Gemini Omni 1.2 Flash / Veo 3.1 Lite）视频生成通道适配、3 档编译器配置与 6 项确定性提示词机检闸门，同时沉淀单会话常驻驱动、零积分超时回捞、首帧同名冲突防范与原生英文对白实测经验；所有既有模型通道与命令完全向后兼容。

**新增**
- **Google Flow 入口适配与实操手册（`references/flow-handoff.md`）**：系统梳理 `Frames`（I2V）与 `Ingredients`（R2V）两种入口的能力边界、单人脸参考上限、角色实体锁脸不锁衣对策、3 积分/秒 720p 省额与本地 `lanczos + unsharp`＋1 秒关键帧（`-g 30`）升采样方案、Blender 3D 空间骨架＋Omni 质感升华协作路线，以及单会话常驻后台 Chrome、唯一首帧文件名、提交超时零积分回捞与单账号频控冷静边界。
- **Flow 编译器档位与 6 项提示词硬拦截（`scripts/assemble_shot_requests.py`、`scripts/lint_video_prompt.py`）**：新增 `flow-i2v` / `flow-r2v` / `flow-t2v` 三个编译与检查模式，在发送前确定性拦截年龄/未成年人高频触发词（`flow_age_or_minor_term`）、I2V 误传 `@Character` 实体（`flow_i2v_entity_forbidden`）、单镜超 1 张含人脸参考（`flow_multi_face_ref`）、超模型参考图上限（`flow_ref_cap_exceeded`）、易画胶片齿孔黑边的格式词（`flow_film_stock_border_risk`）与易触发画面硬印乱码字幕的双引号对白（`flow_dialogue_quotes_risk`），附完整正反例、空输入与变异单测。

**改进**
- **路由与通用契约衔接（`SKILL.md`、`references/generated-shots.md`、`references/shot-request-template.md`、`references/sources.md`）**：在生成视频总表与入口路由中接入 Google Flow 通道、可选开源自动化工具声明（`gflow-cli` / `flow-mcp`，MIT，未启用时主线零感知）与来源致谢。

## [2.13.0] -- 2026-12-09

新增可选的「HyperFrames 品牌外壳 × ManimGX 中央数学舞台」数理化混血双引擎工作流与离线 KaTeX 公式字幕工具链，兼顾出版级矢量公式变形、3D 立体几何、自有品牌与无边框高亮字幕及自动防碰撞门禁；既有纯 HyperFrames 路线与全部命令完全向后兼容。

**新增**
- **数理混血双引擎工具与门禁（`scripts/stem_hybrid_kit.py`）**：纯 Python 标准库提供五项可复用能力 -- `lint-unicode` 拦截 HTML/SVG/字幕中易触发中文字体缺字回退错乱的裸写 Unicode 上下标（如 `2²⁰²⁷`、`H₂O`、`v₀`）并给出 LaTeX 替换建议；`tokenize-math` 将中英数混排文本拆分为离线 KaTeX token；`check-inspect` 解析 `manimgx inspect` 日志并在出现真实 2D 重叠或越界时阻断放行；`concat-acts` 将 ManimGX 分幕 VFR 成片按精确目标时长转为恒定帧率 CFR 并无损拼接；`composite` 校验视口边界与偶数尺寸后，把中央教学舞台无损叠轨进 HyperFrames 品牌外壳与音轨（附正反例与空输入单测 `tests/test_stem_hybrid_kit.py`）。

**改进**
- **数理推导手册升级（`references/stem-explainers.md`、`SKILL.md`）**：拆分轻量纯前端（子路线 B1）与混血双引擎（子路线 B2），固化裸 Unicode 上下标红线、中学数理正斜体符号规范、6 条去 PPT 化教学动效纪律、分幕 `TimedScene` 绝对时钟对齐与 ManimGX 0.1.x 实测避坑要点。
- **可选依赖声明与来源致谢（`README.md`、`THIRD_PARTY_NOTICES.md`、`references/sources.md`）**：补充 ManimGX 与 KaTeX 可选运行时说明与许可边界（不捆绑、未启用时主线零感知），并登记参考的开源教学动画方法论来源。

## [2.12.0] -- 2026-12-05

交付链重构：封面与在线播放版并入成片制作，一集在全片制作阶段一次产出「母版＋在线播放版＋横竖封面图＋回执」，不再留到发布前整季补转码、补封面；交付规范合并为一份，并新增封面导出工具。既有命令向后兼容。

**新增**
- `scripts/export_covers.py`：封面母版 PNG/JPG → 网页与 App 用 WebP 封面＋缩略图（横版 1200×675/640×360、竖版 720×1280/360×640，体积上限 350/120 KB，质量逐级下调仍超限即失败）；宽高比偏差超过 2% 拒绝而不擅自裁人脸；文件名带内容 SHA-256 前 8 位、不覆盖不同内容；`--check-only` 校验格式、尺寸、体积与哈希命名；profile `delivery.covers` 可覆盖规格（附 7 项正反例与空输入测试）。
- `references/delivery.md`：合并原「网页与移动端流媒体交付」与「发布交接」，新增母版／在线播放版／封面图分工、上云与缓存规则（只传在线播放版与封面、内容哈希长缓存、母版格式不进公网、经 profile 受管入口上传并先估算容量）及 profile `delivery.covers`／`streaming`／`storage` 字段说明。

**改进**
- `SKILL.md`：阶段 1 定封面样式与是否嵌首帧；阶段 5 交付物改为母版、在线播放版、横竖封面图与回执；交付清单第 3、3a 条成为硬要求；铁律明确上传须作者授权并走受管入口。
- `references/video-covers.md`：新增「封面是成片的一部分，不留到发布前补」；补嵌只重编封面段或首个 GOP、正文流拷贝，整片重编须多集并行。
- `references/production.md`：封面小节改为指向封面与交付两份手册；系列与批量条目去掉本机运维细节，新增「每集一次交付、后续只消费回执」；工程清理段精简。
- `references/craft-defaults.md`：统一竖版安全区（标题区 y 250–1500，字幕与知识卡硬上限 y ≤ 1600，与 `check_readability.py --strict-alignment` 一致），消除与制作流程的数值冲突。
- `references/verification.md`：改为不随测试数量过期的验证说明。

**移除**
- `references/web-delivery.md`、`references/publish-handoff.md`（内容并入 `references/delivery.md`）。

## [2.11.0] -- 2026-12-03

新增面向网页与移动端秒开播放的流媒体交付导出工具与红线自检规范，将高质量归档母版与在线分发版彻底分离；既有渲染与交付命令完全向后兼容。

**新增**
- **流媒体秒开导出与红线自检（`scripts/export_web_delivery.py`、`references/web-delivery.md`）**：纯标准库封装 FFmpeg/ffprobe，内置 `drama` / `documentary` / `speech` / `splash` 四档流媒体预设，统一采用 H.264 High + `yuv420p`、VBV 峰值限流（`-maxrate` / `-bufsize`）、2--3 秒短 GOP、按题材分档的 AAC 64--96k 音轨与 `+faststart+use_metadata_tags`；保留源分辨率与容器元数据，内置体积防膨胀降级保护，并支持 `--check-only` 在上云前拦截未开启 faststart、长 GOP、高码率或缺失音轨的成片（附完整正反例与空输入单测）。

**改进**
- `SKILL.md` 阶段 6--7 共享底座接入流媒体交付手册与导出工具路由，帮助在线播放场景在视觉无损前提下显著压缩存储与首帧缓冲时间。

## [2.10.0] -- 2026-12-02

沉淀 300 集长系列全链路视频批产经验：新增原片切镜与曝光稳态定量预筛器、锁机位静物凹槽/五金反光与单图 I2V 高危运镜提示词机检、字幕高亮词与竖版安全区前置对齐闸门，并补齐多车道浏览器调度对账、固定片头片尾双轨钉死与 1x 零丢帧实播验收规范；既有命令与配置完全向后兼容。

**新增**
- **生成原片稳态与裁剪窗口定量预筛（`scripts/audit_clip_stability.py`）**：根据切镜时间戳、分段亮度均值（`lums`）与邻帧像素误差（`maes`）自动判定原片可用性 -- 最长无切镜区间不足需求时长直接判 `AUTO_REJECT_CUT` 免人工看片，后半段持续压暗判 `EXPOSURE_DRIFT`，对仅在 `0--1.5s` 存在首帧落位微调而中后段锁死的镜头自动推荐 `0.25s` 网格对齐的 `EARLY_SETTLE_RESCUE` 裁剪窗口，大幅降低无效重抽。
- **锁机位静物几何/高光拦截与单图 I2V 变形预警（`scripts/lint_video_prompt.py`）**：`locked_still` / `architectural_lock` 模式新增 `locked_still_cavity_hardware_risk`，拦截易诱发 I2V 尾部亮度塌陷与细件蠕动的凹槽容器（砚台/托盘/碗盒）、链条搭扣卡尺及镜面高光（支持否定句豁免）；单图 I2V 模式新增 `i2v_orbit_or_morph_prop` 预警 `360 orbit`、`whip pan` 及开合折扇等高变形动作。
- **字幕高亮词、句引用与竖版全面屏安全区前置对齐（`scripts/check_readability.py`）**：自动核查双语/教学时间线中高亮词 `spans` 与宿主句子的精确匹配（拉丁词做整词边界匹配以捕获词根与变形词失配，中文做精确子串匹配）、知识卡 `sentence_ref` 完整性、单卡释义字数溢出及 9:16 竖版 20:9 全面屏安全区（`x 120--940`, `y <= 1600`），并新增 `--strict-alignment` 批产硬闸门。

**改进**
- **Muse 多车道调度、空 DOM 对账与纯平暗室配方（`references/muse-handoff.md`、`references/shot-request-template.md`）**：补充主力快道与爬坡道分层、尾盘单车道单镜零等待并发、对话代理仅回「已生成」文本却无 `<video>` 节点的 DOM 三步对账、状态码禁裸子串匹配，以及高危镜头 90 度纯平无侧壁哑光静物替代首帧配方。
- **系列片头片尾、音效克制与归档看板规范（`references/production.md`、`references/generated-shots.md`、`SKILL.md`）**：明确固定片头片尾「静音母版 + 独立烘焙 WAV 混音一次」防尾音越界、禁止同镜首帧放大垫头叠回视频防画幅回跳、独享 1x 实播前等待系统负载回落，以及本地归档看板 `file://` 自动桥接与 macOS 15+ 本地网络 TCC 非孤儿守护约束；同步精简 `SKILL.md` 顶层描述降低多 Agent 初始上下文占用。

## [2.9.2] -- 2026-11-30

修复 Linux 平台 FFmpeg 6.x 下 `normalize_loudness.py` 经 `loudnorm` 重采样至 192 kHz 引发的 AAC 时长偏移问题，确保跨平台音画时长一致与主流播放端兼容。

**修复**
- **跨平台响度归一化采样率与时长锁（`scripts/normalize_loudness.py`、`scripts/mix_production_audio.py`）**：`loudnorm` 输出显式回采至 `48 kHz` 并加 `-shortest`，消除 Linux FFmpeg 6.x 产 192 kHz AAC 尾部填充导致的时长漂移（`mixed output duration changed`），GitHub Actions Linux CI 全量测试通过。

## [2.9.1] -- 2026-11-30

补齐开源分发与首体验闭环：新增 GitHub Actions 自动测试与脱敏 CI、30 秒离线可跑通的参考片复刻换品最小示例工程，以及跨宿主 `npx skills add` 安装说明与同步后的插件清单描述；原有功能与脚本契约无破坏性变化。

**新增**
- **GitHub Actions 自动验证（`.github/workflows/ci.yml`）**：每次 push 与 PR 自动执行全仓脱敏护栏（`redact_guard.py --all`）、`SKILL.md` 与 `.claude-plugin/*.json` 版本一致性检查以及完整 `pytest` 测试套件，并在 README 顶栏展示构建状态徽章。
- **30 秒离线复刻最小示例（`examples/remake-minimal/`）**：提供脱敏 4 镜 9:16 样板、两轮增量槽位替换示例与可运行命令，零外部 API 密钥即可体验双版提示词编译、机检与单文件离线对照工作台，并纳入自动化回归测试防示例过时。

**改进**
- **跨工具分发入口与元数据对齐**：README 中英文安装区新增 `npx skills add sanshengai/sansheng-video` 一键安装方式；更新 `.claude-plugin/plugin.json` 与 `marketplace.json` 英文描述，同步体现 AI 生成视频、参考片复刻换品、代码动画与实拍剪辑能力。

## [2.9.0] -- 2026-11-30

新增参考片复刻与局部元素替换工作流（含深度参考视频＋多图全能参考编译、增量槽位替换、三项复刻机检闸门与可选离线 HTML 工作台），让已有的 AI 生成视频路线可直接承接“借鉴优秀短片结构并替换部分主体／场景／人物”的生产任务；所有既有路线与默认参数完全向后兼容。

**新增**
- **参考片复刻与局部元素替换编译链（`scripts/compile_remake_plan.py`、`references/remake-swap.md`）**：纯标准库实现，读取结构化逐镜清单后按目标平台时长上限（Seedance / Kling / MiniMax H3 / MAGI-2 / 单图 I2V）在真实切点处自动打包为 `P01..Pn`；支持 `product / scene / lighting / talent / wardrobe` 等槽位「未传默认沿用原片」与 `--cumulative` 多轮累加替换，同时产出「原版高保真复刻」与「元素替换版」双套提示词、按段重排的 `@image1..@imageM` 上传清单与 SHA-256 防错绑定；可选 `--workbench-html` 导出零外部依赖的单文件离线对照工作台（原片／深度视频／复刻片拉幕对比＋一键复制＋平台操作指引），并默认开启商用音频剥离合规提示。
- **全能参考编译档位（`assemble_shot_requests.py --profile omni-ref`）**：支持在通用镜头表直接编译带深度／动作参考视频与 `@image1..@imageN` 编号的多参考镜头请求，并接入 `--lint` 自动校验。
- **复刻与多参考三项硬拦截机检（`lint_video_prompt.py` 新增 `omni-ref` 模式）**：拦截原片禁用品牌词／卖点泄露（`source_brand_leak`）、正文 `@imageN`/`@图片N` 与上传数量错位或遗漏（`ref_index_mismatch`）以及分段时长超出目标平台上限（`segment_duration_exceeded`），支持 CLI `--forbidden-terms` 与 `--ref-count`，附正反例与变异单测。

**改进**
- `SKILL.md`、`references/shot-request-template.md`、`references/sources.md` 与 `README.md` 补充参考片复刻双路径（首帧重绘＋I2V 与深度视频＋多图全能参考）与 8 项全能参考入口适配卡。

## [2.8.0] -- 2026-11-27

为锁机位静物/空景视频提示词新增防漂移静态拦截，在送入 I2V 生成前提前挡住易诱发溢水、扫光与亮度跳变的微动措辞。

**新增**
- **锁机位静物防漂移检查（`locked_still_drift_trigger`）**：`lint_video_prompt.py` 支持对标注 `architectural_lock` / `locked_still` 或传入 `--architectural-lock` 的镜头检查正向提示词中的水面涟漪、光线呼吸、光束移动、阴影推移、日落/日出变色与灯笼闪烁等高风险漂移诱因并报 error，同时保留否定从句豁免（如 `zero water ripples`、`zero sunbeams`）与微尘漂浮白名单；既有默认调用与非锁机位镜头完全向后兼容，附正反例与变异单测。

## [2.7.0] -- 2026-11-25

- 三线路由重组与电影感摄影提示词升级（`SKILL.md`、`references/generated-audiovisual.md`、`references/shot-request-template.md`、`references/generated-shots.md`、`references/cinematic-generated-film.md`、`references/muse-handoff.md`、`scripts/lint_video_prompt.py`、`scripts/assemble_shot_requests.py`）：① `SKILL.md` 顶层改为「AI 生成视频 / 代码与图解动画 / 真实媒体剪辑」三条主线硬分流，去除“默认 HyperFrames”偏置，隔离低频专项上下文；② 生成视频 5 份核心文档保留原文件名实现跨仓零破坏，按职责正交去重，整合五个导演决定（光/色/质/构/动）、光学与焦段速查、6 套可复用风格模块与光色绑定混搭规则、按删层塌陷序排布的审美出片诊断表，以及跨模型（Muse / Seedance / Kling / Veo / Sora 等）首帧 4 决定 vs 视频 Delta 分工、前置权重、物理/声画因果与情绪克制写法，并回流连续 7 秒平稳运动实测；③ `assemble_shot_requests.py` 支持结构化 5 层 `locks.style`、新增 `--profile keyframe` 与 `--profile muse-i2v-continuous`（视频档自动剥离静止构图锁）；`lint_video_prompt.py` 新增 `i2v-continuous` / `keyframe` 模式、`lint_keyframe_prompt` 与 3 项摄影级预警（空泛风格词缺光学要素、近景/特写配超广角、运动镜混入静止构图锁）及对应反例与变异单测。（MINOR：新增兼容路由、摄影编译档与预警检查，既有旧路径与 `legacy` 用法保持兼容）

- 批量系列归档与工程空间治理补齐三项规范（`references/production.md`）：① 多子系列合编进同一成品目录或看板须按全局连续集号编排，并在看板聚合时对 `(系列, 季, 集)` 键重复覆盖与标题冲突直接抛错、校验集数守恒；② 跨系列复用的渲染器依赖与通用音画资产须独立放 `_shared/` 或通过环境变量/CLI 注入，禁硬编码绑定前序单集临时目录，且公开脚本禁用个人主目录绝对路径；③ macOS APFS 上成片搬运统一 `/bin/cp -c -p` 并定期用 `clone_dedupe.py` 原地转克隆，定版验收后优先回收分段渲染，分句原始 `WAV` 经裸 PCM SHA-256 校验一致后无损压缩为 `FLAC` 再回收可重拼的整集 `narration-body.wav`。（PATCH：补充批量系列工程与清理规范，原有单条契约不变）

- 新增 HyperFrames 开渲前真实浏览器 DOM/SVG 几何预检脚本与横转竖防漂移规则（`scripts/audit_svg_dom_layout.mjs`、`references/hyperframes.md`、`references/multi-aspect-revisions.md`）：① 基于 Playwright headless Chromium 在 `document.fonts.ready` + `tl.progress(1)` 后用 SVG `getBBox()` 与 DOM `getBoundingClientRect()` 实测顶栏碰撞、`.stage` 高度溢出、`viewBox` 裁字、圆角框溢字、`<text>` 重叠与未遮罩线段穿字，内置 4 类变异负样本 `--self-test`；② `multi-aspect-revisions.md` 补充横转竖禁用 `trim=start_frame=`（改秒级 `trim=start=:end=` + 首帧 MAD 门与尾帧防白闪校验）及竖版字幕卡片底座常驻壳层约定。（MINOR：新增兼容独立预检工具与规范，不破坏既有渲染调用）

- 生成镜头请求升级为「台账 IR + 按入口/镜型编译 + 跨字段矛盾机检」双层架构（`scripts/lint_video_prompt.py`、`scripts/assemble_shot_requests.py`、`references/shot-request-template.md`、`references/muse-handoff.md`、`SKILL.md`）：① 新增零外部依赖纯标准库 `lint_video_prompt.py` 拦截 8 类真实翻车冲突（昼夜光线矛盾、静止机位配运镜/出画位移、室内镜混户外/村舍词、禁声镜混人声诱因、无字锁配读卷写字、`choose from:` 菜单音效、`CUTS TO` 泄漏与超长注意力稀释），附完整正反例与正则变异单测；② `assemble_shot_requests.py` 保留 `legacy` 默认输出不变，新增 `--profile`（`muse-i2v-still` / `muse-i2v-action` / `muse-t2v` / `grok-r2v`）与 `--lint` 闸门，支持 I2V 剥离长篇户外设定、`0–4s` 主动作提前收口与 `4–10s` 终态保持、环境微动白名单、`grok-r2v` 禁用 `slow` 校验，以及四类镜头（含本地确定性动效）分流边界。（MINOR：新增兼容可选工具、编译参数与文档规范，旧 `legacy` 用法保持不变）

- 局部返修、首帧嵌封面与生成片段声音衔接补充三条实测工艺（`references/multi-aspect-revisions.md`、`references/video-covers.md`、`references/generated-audiovisual.md`）：① 局部画面层返修须做整段目标时间窗的真实浏览器连续覆盖检查（防首卡前或卡间留白）、母片结构切点预埋关键帧配合未变尾段流拷贝、以及复用压缩 AAC 音轨时先编无声视频再合流原音轨（防 `-frames:v` 截断超出数毫秒的最后一个音频包）；② 短封面替换固定片头时预埋片头边界关键帧，并用 `duration_change_seconds` 回执强绑定学习条／章节等下游时间消费者；③ 多镜切点采用护词尾的 30 ms 原声短正弦淡变与自适应等功率环境交叉淡化，并给出非对白原生动作声按镜放开降噪门的信噪比、高频嘶声占比与静音后 ASR 机筛基线。（PATCH：补充工艺判据，原有契约不变）

- 新增「数理推导与图解动画」`references/stem-explainers.md` 与 `scripts/stem_kit.py`（纯标准库，零额外依赖）：提供带 `data-term` 项级锚点的离线确定性公式编译（分式、根号、上下标与数学符号，拒绝未知命令和重复锚点）、保持几何等比例与横竖安全区约束的 `Plane2D` 坐标系及 SVG 原语（坐标轴、函数／轨迹曲线、多边形、正交校验直角框、平行度量线、比例物理矢量箭头）、基于 `Fraction` 精确有理算术的数理事实与安全区闸门 `verify`（检验一元一次方程变形链等价性、直角三角形正交与面积守恒、参数恒等式及安全区边界），以及规避 HyperFrames `tl.seek(t)` 跳过根回调问题的 `StemRuntime.bindClock` 纯时间驱动辅助器；`SKILL.md` 仅增加一处按需路由。（MINOR：新增兼容可选工具与参考）

- 生成镜头资料按职责重组，不再按入口堆规则：`references/shot-request-template.md` 改为与入口无关的「镜头请求契约」-- 请求由全片锁、段落锁、单镜三层数据拼成，加一张 8 项入口适配卡（投递方式、锁怎么传、参考图、取用时长、运镜与用词、声音、批量与额度、失败信号）；新增写法规则（避开状态切换、多主体只让一组动、参考图按用途声明）和返修分型（随机缺陷原样重抽、拒绝或不按首帧改一个变量、结构性故障回源头）。字段顺序不变，`assemble_shot_requests.py` 不受影响。`references/muse-handoff.md` 只留 Muse 适配卡、网页执行与回收、来源三节（19 KB → 12.7 KB），其中通用内容移入契约或生成镜头。`references/generated-shots.md` 新增「生成流水线：文件就是记忆」，验收节并入跨镜审片与声音，返修反查并入失败归因，新增「按类别统计，规则回写到对应层」。（MINOR：结构重组，原有用法不变）
- Muse 交接（`references/muse-handoff.md`）：有的账号只有一个主对话，多开标签页不能并行，要提速只能多账号，每个账号单独一个 user-data-dir 和端口；10 秒视频后半段易漂移，剪辑默认只用前 6–7 秒；可逆动作改写成单向、可停在中间状态；收片按首帧相似度配对，按首帧指纹去重。生成镜头（`references/generated-shots.md`）：有旁白的片子，出首帧前先对齐镜头描述与旁白，场景条件按段写，群众造型按集写。
- 生成镜头验收（`references/generated-shots.md`）：最后台词以逐词时间和片尾电平实测，建议留出至少 0.6 秒余量；多人宽景按每句时间段放大脸部核对口型，可重试次数有限时一镜只安排一个说话人；核对动作的抽帧间隔不超过 0.5 秒。场景参考图的季节会压过文字设定，首帧审阅单列季节一项。（PATCH：补充判据，原用法不变）

## [2.6.0] -- 2026-10-30

- 新增「制作单模板」`references/brief-template.md`：一句话主张、观看情境、开头 3 秒、术语、已认可组合、结构候选、视觉母题、段落表、系列范围、事实来源、自主决定等固定标题，按新作、续作、系列三种模式标明必填项。`scripts/check_brief.py` 只查标题齐不齐、是否为空；竖屏信息流平台缺「开头 3 秒」或豁免没写理由时报缺。
- 新增「数字默认值与套路清单」`references/craft-defaults.md`：文字停留公式、字幕行数字数与读速（成人 9、学生少儿 7 字/秒）、字号与对比度下限、竖版安全区、响度、帧率规则；偏离写一句理由。运动、节奏、音效类数字只作提醒。另列默认不用的套路和防雷同的六项对照。
- 新增 `scripts/check_readability.py`：按默认值提示字幕太快或太短、文字停留不够读完、声明字号低于下限、术语没出现在字幕或画面文字里。全部为提示，读速上限可由 profile 的 `delivery.caption_cps` 覆盖。
- 新增 `scripts/qa_delivery.py` 成片测量：按 profile 的平台目标判定整合响度与真峰值，时间线声明有声而成片无音轨也判不达标；冻结段按时间线分为设计停留、待查和短停顿；连续帧切点合并后与计划切点比对；输出中文 `summary.md` 和 0–3 秒、手机尺寸、节拍三张联系表。底层调用原样引入的 video-director `qa_video.py`（锁定提交 4747e5c，MIT），需要 numpy 与 Pillow。
- 新增 `scripts/compare_frames.py` 与修订卡：局部修改时证明范围外的画面逐像素未变；EDL 工程比对范围外片段的源文件（同名重渲染按内容哈希识别）、出入点，以及顶层 `audio_mode`／`audio_file` 与音频内容。
- 新增「独立评审」`references/independent-review.md`：干净上下文的一次性评审只看三张联系表、制作单和测量摘要，先复述这片讲什么，再按 P0／P1／P2 列缺陷，不打分；宿主不支持子 Agent 时按同一清单自查并标「非独立」。
- `SKILL.md` 改为阶段骨架：每次先做的三件事、任务类型入口、七个阶段的产物与进入条件、12 条交付清单、集中的铁律，以及按阶段分组的按需资料；原长段政策移入制作流程。description 写明何时使用和交给其他技能的边界。
- 制作流程每节开头加「输入／产物／进入下一步的条件／不满足时」表；新增封面与首帧、系列与批量扩展、修订卡、独立评审、交付报告、工程保留与清理、新规则准入；作者确认节点按任务分档，高成本逐镜生成短片沿用电影感短片的关卡。
- 时间线的阅读停留统一用已有的 `shots[].reads`，并写入文档；新增可选的 `text`、`text_px`、`role`，填写时校验格式。样例中从未被任何工具读取的空 `reading_windows` 已删除。
- `profile.example` 新增 `delivery.loudness`、`feed_platforms`、`caption_cps` 示例。
- `production_timeline.py validate`：计划阶段只校验时间线，不写文件、不要求依赖，判据与 export 完全相同。
- 按计划阶段评测（sonnet 3/3、haiku 2/3）回改说明：profile 相对路径以返回的 `root` 为根；制作单「受众：」单独一行，检查器识别「非学生」等否定；系列术语按 `第 N 条：` 逐条写，`check_readability.py --film N` 只核对那一条；补音素材未取定时停在素材阶段、不写空的 supplement；整片配乐两种接法（随渲染入轨或渲染后混入）分别怎么写；指定素材找不到时不换近似品；修订卡在渲染前先写比对方法；停留公式附算例；时间线必填字段与 `visual` 的写法。
- 统一冲突口径：Openverse 每轮最多看 3 个候选、最多两轮；HyperFrames 与 24 fps 生成片混用时按帧率规则统一交付帧率。
- 修正 EDL 说明里与实际目标不符的两处链接文字；来源说明链入验证说明；视觉机制补 `geometry_strokes.py` 的输入契约（本包不附带白板模板）。
- 发版前独立评审后的修正：`qa_delivery.py` 识别中文平台名，`--out` 改为必填，声明无声且只有静音轨的成片不判失败，摘要带顶层结论与提示；`check_brief.py` 识别「不发抖音」等否定写法，豁免不带冒号也要求写理由；`check_readability.py` 输入格式错误返回 2 而不是抛异常。交付清单第 4 条限定竖屏信息流、第 3 条要求面向发布的片子有封面，并写明局部修改必做的项；作者确认几档并存时取高档；帧率转换高转低用整帧抽取。`profile.example` 删除没有消费者的 `delivery.root` 与 `normalize_true_peak`；`requirements-dev.txt` 补 numpy、Pillow。
- 移除 `scripts/zh_caption_tokens.py`：未入文档、无测试，本包内没有调用方，不属于使用契约。

## [2.5.0] -- 2026-10-30

- 新增「镜头请求模板」：发给视频生成器的逐镜请求统一为固定字段与顺序，依次是人数锁、参考图用途、风格、角色、场景、首帧、三拍动作、带停止点的运镜、末态与人数复述，以及声音。同时写明发送前的因果自查与返修纪律，依据是开源长片生成档案和各家官方指南。`assemble_shot_requests.py` 按此模板输出：自动生成人数锁，默认写 `Music: none`，`locks.native_music` 为 true 时才写入原生配乐。
- 电影感短片新增生成前三道关卡：剧情因果审查、静图版硬关卡、动态画风小样；验收增加人数与因果检查。风格包补充 2026-10 实测「整体不像」的状态。
- Muse 交接新增「Agent 编排：流水线就是记忆」：固定目录、先锁资产、生产日志、子 Agent 抽帧验收、关卡不跳。原「结构化镜头请求」一节精简为 Muse 特有要点。
- 风格包自查新增：雪景、夜景和发光物的写法，以及参考图和首帧图投入生成前先测平均亮度。
- Muse 交接新增两条写法：同一角色在所有时间段只用一个称呼，并写明画面人数；首帧构图图只画 0 秒时已经在场的人物。
- 新增「电影感生成短片」指引：一条原片约等于一个剪辑镜头的镜数估算、绘本/童话蓝本的选择与分阶段改编、视觉圣经与静图动态分镜先行、大景与揭示镜头、有动机的运镜、匹配转场与声音桥、色彩脚本及特写画风一致性检查。可选读取，兼容现有项目。
- 生成片段视听设计新增「原生声音与后期分工」：没有项目规定时，环境声与拟音默认原生生成；多镜头成片的配乐不随镜头生成，整片单独做一条连续音轨（精选库、授权曲或作者用外部工具生成），按音乐剪画面；不把合成单轨当可分离分轨。逐镜原生配乐在 4 分钟实测中接缝处反复换曲，作者判定不可用。
- 新增「日式手绘奇幻电影」风格包：把整体气质拆成画面、人物动作、运镜剪辑与配乐的可描述特征，附风格句、配乐描述示例和自查方法；默认属性描述，点名与否由试片对照决定。补充镜头内停顿「間」、背景定色、有色阴影、食物与器物、奇幻物理自洽、画风随场景漂移的排除句，并列出出处。
- Muse 交接新增网页执行实测：同账号串行、每个对话少量镜头、打包回传与哈希导入、失败不自动循环、收片先量实际画幅、返修上限；写明 Muse 指 Meta 的产品及官方承认的音画同步与快速运动短板，区分同名产品。
- 新增 `scripts/assemble_shot_requests.py`：从一张 JSON 镜头表（全片锁 + 段落映射 + 逐镜内容）按批次拼出结构化镜头请求，支持只拼试片镜头和风格对照版，每批列出要附的参考图及用途，并校验缺字段、重复编号与未定义的锁或参考图引用。Muse 网页实测补充：视频规格与音轨、参考图画幅会带偏输出画幅、参考图决定画风与场景、运镜幅度过头的写法。

## [2.4.0] -- 2026-10-30

- Add an optional Muse handoff template connecting film intent, reference roles, shot start/action/end states and adjacent edits. Distinguish planning text from actual generator requests, preserve native audio evidence and scope revisions to observed defects without promising provider capabilities.

## [2.3.1] -- 2026-10-30

- 修正解说覆盖的连续性要求：跨配音块不得重置镜头入点造成短回播，按实际源区间和最终切点复核；原生声按场景连续保留与避让，不能教学默认静音或全片统一极低增益。产品专属标题和知识区规则仍由内容 Skill 管理。

## [2.3.0] -- 2026-10-26

- 新增封面与首帧指引：从实际画面选材，分别组织横竖构图，使用可调整的磨砂标题条；批量替换时核对来源、音画偏移与同版发布交接。兼容现有项目。

- 发布交接说明明确对接`sansheng-distribute`；合同和默认行为不变，兼容现有项目。

- 新增可选 `export_publish.py`：从已接受的交付回执导出成片、封面、显式选择的字幕和逐平台文案清单，核对原文件哈希及解码证据，不经 Write、不重渲、不上传。兼容现有交付；平台实际验收另行记录。

- 补充视频首帧直接用作发布封面的实际编码验证、系列旧片纳入范围，以及授权清理后的可恢复工程收敛；不固定封面时长或要求永久保留所有过程稿。

- 补齐系列宣传片的品牌一致性检查：共用完整品牌标识、产品名、片尾与收尾声音，逐条核对实际成片；专属资产与精确规格留在项目配置，保留已认可主体和声音试听边界。

- 补充宣传片的视觉基准与短样延展方法：把样板落实到实际素材、字体和构图，沿认可短样扩充有推进作用的段落，并对照检查成片是否发生视觉与音画质量退化。保留作者认可的版本范围，不将短样接受或单次效果归因为全局审美和模型结论。

## [2.2.2] -- 2026-10-23

- 明确配乐试听与整体音画样片的用途：评估节奏、冲击力的样片应包含必要的动作声音与混音关系；只比较音乐时提前说明未完成部分，选曲后继续完成声音设计。保留原声充分与有意留白的场景，不强制每个动效配声。

## [2.2.1] -- 2026-10-23

- 修正工具宣传片被案例内容盖住的叙事偏差：开头明确产品身份与输入到成果的价值，逐段检查卖点证据；核对实际字数、独立成图与自动化边界，并按作者已定节奏安排音画推进。保留不同题材的节奏选择，不把强节奏设为全局默认。

- 补齐新作前期的作者协作：先研究内容与真实卖点，再用核心表达、段落结构和真实候选画面对齐方向；Agent 承担筛选，作者参与审美与受众取舍。沿用原制作说明、已有认可与局部修订边界，不强制三案、看板或逐项审批。

## [2.2.0] -- 2026-10-22

- 将固定 Lemo 引用库扩至59种，保留98条电影语法，迁移旧来源行号并补8张机制卡；新增候选更新器，核验上游git blob、完整覆盖和引用边界，保留旧项目版本和原研究的视听证据范围。原版制作实验可项目级临时加载，不改变日常引擎默认。

- 补齐原声保留决定到降噪／门控及最终复核的衔接，避免按字幕或讲话范围误压环境声和动作声；核对处理前源区间、实际保留窗及编码后贡献。沿用原时间线、回执与真实听审边界，不新增通用衰减默认值。

## [2.1.0] -- 2026-10-22

- Unify the creative handoffs across direction, shot-led asset selection, audio timing, reference adoption, playable trials and scoped revisions. Reuse the existing project brief and timeline rather than adding another director, approval flow or metadata schema.
- Distinguish music-driven timing from narration and scene-led work, verify useful reference mechanisms with actual assets, and separate whole-concept comparisons from engine or music attribution. Existing projects and local edits retain their selected engine and unaffected decisions.

- 补充多画幅原生重排和局部修订方法，提供作品接力、画风展开与色系事件的可选接口示例，区分项目参数、设计留白、真实试听及新版采用范围。

- 新增可选目录选材、有限缩略图总览、素材锁和真实选图短预览，按原图比例或明确焦点裁切；已选文件与目录来源进入制作时间线指纹，缺失或变化会使实际预览／导出失败。

- Capture real webpage states through an existing authorized browser page and bind screenshots, viewport, controls, copied text and task feedback to promotion evidence. Label synthetic camera presentation accurately and reject stale capture contexts.

- Bind optional promotion briefs to the existing production timeline: connect audience benefits, captured source evidence and visual events, and invalidate builds when that evidence changes. Keep old timelines readable.
- Resolve original brand variants by background and role, with optional alpha-bound layout previews for landscape and portrait canvases. Preserve legacy logo fields and keep private branding outside the package.
- Package final MP4 copies, posters, a concise handoff and local preview in a shallow directory. Verify full decoding and copy hashes, reject conflicting deliveries and keep upload and editorial approval separate.

## [2.0.0] -- 2026-10-21

- **⚠ Breaking change for final audio review:** new renders require cue role/prominence declarations and a source-derived listening plan. Re-export the existing timeline, render or assemble the actual movie, then use `render_production.py prepare-review` to prepare the audio section of the existing final review. Formal audio approval needs explicit, version-bound scene/action listening coverage; technical results never fill approval. Silent films do not require fabricated listening.
- Allow selected actions to smoothly duck added music using explicit per-event settings on the same timeline. Preserve dialogue/source lanes and bind the applied envelope to the existing mix receipt; no event gain or duck amount becomes a universal default.
- Review short effects against simultaneous background and speech in the actual final movie. Provide context-window playback and reject pending, incomplete or transplanted listening records. This is a coverage/binding check, not automatic perceptual scoring; quiet/distant intentions remain scene-specific.

- Distinguish a library miss from a timing or other suitability mismatch. Finding an existing file does not justify clipping its tail or bypassing the shot's constraints.
- Refine project-to-result demonstration and knowledge-explainer checks using rendered trials: distinguish reconstructed task notes from recorded prompts, identify the subject separately from the photo viewpoint, preserve captions through later overlays, and allow both response and answer-reading time in practice segments. These are conditional design methods, not fixed shot templates or listening approval.

- Add optional knowledge and series-explainer direction: semantic relationships, continuous objects, host/diagram handoffs, readable titles and three storyboard examples. Reuse the existing production chain rather than requiring a new scene template or engine.
- Distinguish factual evidence, schematic reconstruction and atmosphere in source selection; retain project provenance and state the generic stock downloader's limits. Clarify narration-change dependencies and the separate responsibility for lip-sync verification.
- **Breaking change for the HTML renderer:** audio productions must declare scene sound decisions in their existing timeline before re-rendering. Preserve valid source audio, supplement it or deliberately leave room for speech; an absent/empty plan is no longer accepted as designed sound. Legacy event export and silent films remain readable; see the migration example in `references/events-and-tools.md`.
- Check planned cues against the actual HTML audio tracks, current asset lock, project media hashes, timings and gains before encoding. Bind retained source media to real unmuted project dependencies. Reject unwired/zero-volume cues and incomplete scene decisions; report wiring separately from listening or mix approval.
- Clarify that whole-mix similarity can miss quiet source audio removed under louder music. Adapters claiming source preservation need component-sensitive evidence and removal counterexamples; keep thresholds local and unverified listening claims explicit.

- Add an optional product-launch method that connects real product evidence, information structure, a visible central action, music and version-bound feedback without imposing another engine or approval stage.
- Add source-backed creative summaries for all 51 Lemo styles, bounded bilingual intent search and detailed inspection. Keep existing pinned retrieval and verify research revisions, source fingerprints and reference line ranges; exclude negative guidance from recommendation ranking.
- Scope reusable production lessons by evidence and context, and distinguish frame inspection, technical verification, listening and user approval.
- Verify retained source audio through the actual processing and encoding stages; distinguish picture/audio tails and independently encoded references without weakening missing-word, stale-source or empty-window rejection.
- Reject unsupported SFX cue fields instead of silently ignoring trim, playback-rate or misspelled timing requests; document source-marker alignment through explicitly staged derived audio.

- Integrate action feasibility into storyboard and first-frame review, with checks derived from the existing review rather than another approval stage.
- Separate observed defects and verified workflow gaps from causal hypotheses, and reuse project diagnostics when improving the relevant production step.

## [1.2.0] -- 2026-10-20

- Review each generated action against its actual starting frame and final submitted prompt, including visible actor roles, object support and the intended end state. Coordinate actions around one story beat rather than restricting every shot to one person's gesture.
- Diagnose every revision before another paid call, distinguish media defects from recognition or execution faults, and apply reusable lessons to remaining shots and the real preparation workflow.

- Distinguish native framing from shot continuity; diagnose repeated wide/close alternation at generation time and select transitions or camera movement only when motivated by the scene.

- Correct crop-based dialogue coverage guidance: retain useful native compositions, assess real detail and adjacent shot scale before reframing, and withdraw edits that create abrupt enlargement or viewing discomfort.

- Preserve exact frame clocks through MOV/PCM assembly intermediates; add a real 24 fps fractional-cut regression without loosening final frame/audio checks.

- Add conditional dialogue-performance guidance: verify audio-driving support before choosing fixed-audio coverage or native audiovisual generation; preserve speaker/listener roles, spatial continuity and the existing timeline without requiring a fixed camera count or provider.

- Add optional offline discovery of eight curated, pinned video-case summaries with Chinese intent tags, suitability boundaries and separate source/viewing/listening/reproduction states. Retrieve selected reference text only, verify SHA256/Git blobs and project receipts, support offline caches, and reject corrupt sources or existing output folders.
- Route case reference through the existing production entry after independent shot design; retain creative choice, project engines, sound-source precedence and the existing timeline/asset/render consumers. Editorial reference updates are not runtime dependencies.
- Align README sound-source precedence with explicit curated-library profiles; preserve retired full-library boundaries.
- Add original A/B scene drawings for object continuity and selected-card expansion, with intermediate-frame fixes, explicit caller contracts and separate technical/listening boundaries.

- Read explicit resource profiles in every new production session, including edits to existing projects; respect a user-enabled curated library before online sound search while keeping retired library services disabled.
- Align sound-source guidance across production, asset, motion and Openverse references; keep adopted audio and source receipts on the project's existing asset lock and timeline.

## [1.1.0] -- 2026-10-18

- Add generated-scene audiovisual direction: shape character lighting in scene keyframes, tie camera and action to intent, preserve useful native sound, and mix dialogue, ambience, foley and music on the existing timeline.
- Add targeted diagnosis and bounded comparisons for generated clips, with separate evidence for technical checks, viewing, listening and approval.

- Retire local/cloud library profile pointers and central-library fallback instructions while preserving current-project assets and independent document retrieval.
- Add optional pinned VoxCPM2/Kokoro local narration adapters with real chunk evidence; add bounded Pexels search, same-source browser fallback and selected-media receipts.
- Integrate Lemo-Opuscar style/film grammar discovery and hash-verified selected-source retrieval without its installer, second director or bundled demo media.

- Integrate pinned Motion Prompt search/spec/kit retrieval with the existing shot-design workflow, with a cached upstream MIT CLI and no second production skill.
- Add bounded cached Openverse search and selected-audio download, including browser-exported JSON input, media probing and source receipts; provenance review and listening remain explicit.
- Add a reproducible time-driven ripple/click composition example with seek checks and real MP4 assembly.

- Add an Openverse-first workflow for new sound effects, from scene intent and source/license checks to project-local assets, explicit cues and final listening review. Existing project audio remains reusable; retired local/cloud libraries are no longer fallbacks.
- Document bounded API searches, unavailable-service handling and integration with the existing SFX consumer. No new account, paid service or library migration is required.
- Verify one real CC0 click sample through browser API search, source verification, download, exported cues and a decoded FFmpeg demo; document the browser API fallback for terminal Cloudflare rejection. Subjective listening remains separate.

## [1.0.0] -- 2026-10-16

- Consolidate video direction, visual mechanisms and audio/media editing into one production entry.
- Add portable, explicit HyperFrames execution, shared production events and source-bound rendering/review evidence.
- Preserve source audio, reject stale artifacts, support explicit narration/music ducking and editable project delivery.
- Separate private brand/resource configuration; provide neutral setup and installation instructions.
- Credit method references and retain licenses for adapted tools. Technical checks do not imply audiovisual quality approval.

The initial development manifests used a local 0.1.0 baseline before the first formal release; it was not a published tag.
