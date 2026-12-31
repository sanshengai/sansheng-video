# 路线 A · AI 生成视频流水线与提示词契约

先保留干净原声。需要补拟音或连续配乐时，按[共用声音清单](audio-and-media.md)选音，给已有画面用 `svideo.py mix`，避免把原生动作声叠加两次。

> 适用场景：逐镜 AI 短片、漫剧、绘本/历史动画、参考片复刻与换品换人。各后端选模与硬边界见 [ai-adapters.md](ai-adapters.md)；多渠道并行与多窗隔离见 [production-ops.md](production-ops.md)；生成期转场设计与穿插编排见 [transitions.md](transitions.md)；复刻换品见 [remake-swap.md](remake-swap.md)。

## 一、核心心智模型：首帧锁静态，视频写「画面 + 声音」正向双层简报

1. **首帧静图承担全部静态决定**：光（方向/色温）、色（主色/对比）、质（材质肌理）、构（景别/视角/外貌服装/场景布局）先由生图产出并看图审定，不把外貌和布局押给视频模型盲抽。
2. **视频提示词只写变化，分画面和声音两层**（多数镜头 100–130 个英文词以内够用）：
   - **画面层（Subject & Action / Scene & Light / Camera）**：锁定首帧可见主体与方位（多人镜按画面左/中/右 + 服装锁唯一说话人，对白镜标 `Only active speaker moves lips`），给 1 个清楚的运镜和 1 个从首帧姿态自然延续的动作。世界观介绍、`CUTS TO:` 和长串禁词会分散模型注意力，省掉。
   - **声音层（Sound Layer）**：按需写正向 `SFX:`（具体材质动作拟音）、`Ambient noise:`（空间氛围）或冒号对白，Flow 编译时统一放在 `Audio:` 行；多镜成片每镜都不要背景音乐，否则切点处配乐会断——闭源通用模板写 `No music`，支持结构化音画字段的开源模型（如 `openweights-h3`）优先使用 `overall_soundscape` + `non_diegetic_music: N/A`，避免负面词触发“粉红大象”偷配 BGM。

## 二、目录即记忆与单元级后端同源锁定

```text
<project>/
├── brief.md          # 制作单（风格模块、资产清单、画幅、音画策略）
├── unit.json         # 单元后端家族锁（默认 exclusive 单家族；显式按角色分区才用 role-partitioned）
├── shots.json        # 结构化镜头表（IR 真源，与具体后端解耦）
├── frames/           # 审定首/尾帧图（全局唯一命名：S01-v1.png、S01-end.png）
├── raw/              # 不可变原片与回执：raw/<shot>/<aspect>/<attempt>/{video.mp4, receipt.json}（违规进 _quarantine/）
├── selections/       # 选片指针（selection.json：shot_id -> attempt + sha256 + binding_hash）
└── strips/ · qa/     # 0.5–1s 抽帧联系表、稳定性与最终交付报告
```

- **先小样后放量**：新画风或新后端先跑 2–3 镜高风险样本验通首帧锁合、音画与过审率再整集放量；长片无对白靠「大景尺度 → 中景关系 → 特写物理」交替呼吸。
- **默认整单元同源，并行靠整单元分流**：同一单元只维护一份 `shots.json`，默认由 `unit.json` 锁定单一后端家族（多渠道并行按整单元分流；要混用后端，在制作单写明并用 `role-partitioned`）。完整三道门禁与多窗租约见 [production-ops.md](production-ops.md)。
- **3D/CG 与视频模型选型**：需要精确路线、大纵深穿行或高速贴近构图时优先外部 3D/CG；人物表演与情绪近景优先视频模型。
- **高密度多角色镜头**：多人同框或密集场景易出现结构与脸部走样，优先先用审定首帧锁定主体造型，或按前后景分层合成。
- **跨源统一质感仅在终合做一次**：跨源成片如需统一画面质感，只在最终单代合成做一次轻度光学收口，并先用最难片段按目标交付档位试编核对暗部与细线码率。
- **生成提示词禁写胶片与颗粒词**：严禁在视频生成提示词中写胶片型号或颗粒词，防止触发检查器拦截、带出边框伪影或破坏细线。

## 二（续）、画面默认：明亮通透与宽景优先（可显式豁免）

科普、课程、机制演示与日常纪实类项目推荐启用 `locks.visual_policy`（`{"exposure": "bright_clear", "framing": "wide_first", "max_close_ratio": 0.30}`），把「明亮通透 + 宽景建立空间」前移到首帧、编译与像素质检：

1. **默认明亮通透，要拍暗调就写明理由和主体光**：未声明豁免时，首帧与 I2V 锚定明亮自然日光或均匀通透室内光，暗部干净有细节；仅当剧情或物理事实硬需夜景/暗室时，单镜显式声明 `exposure_intent: "low_key"`（或 `allow_dark: true`）及 `exposure_reason`，并写清是什么光照亮主体，否则容易死黑发灰。全片暗调镜建议不超过 20%。
2. **先用全景或中远景交代空间，特写之后回到宽景**：知识阐述优先用 `wide` / `medium-wide` 把作用源、路径与环境同框，逐词切特写容易让人晕。原尺度看不清时才用 `close / extreme-close / macro`，启用该策略的项目写一句 `framing_reason`（冷开钩子镜可标 `hook_insert: true`）。
3. **机检分级不误杀**：未启用 `locks.visual_policy` 时旧镜头表保持零变动；启用后 `lint_video_prompt.py` 剥离否定从句并跳过色名/专名停用词（如 `dark matter`、`dark blue`），对未豁免暗调、超标近景比与连续无理由特写精准告警/阻断；首帧可用 `audit_clip_stability.py --keyframe` 核查曝光分布。

## 三、四层混合声音架构

不再纠结“全靠素材库 / 全靠云端现生 / 全靠视频原声”，按声音物理属性拆四层、各归最优解：

| 声音层 | 推荐来源与做法 | 核心原则 |
|---|---|---|
| **1. 镜头内动作拟音（Foley）** | 支持高质量视音联生的后端（如 Flow）随画面生成 48kHz 原生拟音，后期经**声学门控**（事件动态够强 + 高频嘶声受控 + 无误人声）按镜放行；脏声/无声镜先取素材库，库里没有再用开源 V2A（视生音） | 撞击/滑落与画面帧毫秒级咬合，彻底消除贴片感 |
| **2. 连续空间环境底（Ambience）** | 本地无缝循环库跨 3–5 镜连铺，缺新场景时离线批量补库 | 不用每镜自带的环境底，否则切点处底噪会跳 |
| **3. 转场 / 图解 / 仪式卡点** | 精简审定本地音效包，自动裁除纯数字前导静音（保护缓升渐强类音效） | 品牌听觉一致、零起音滞后 |
| **4. 整片背景音乐（BGM）** | **多镜头成片不用逐镜原生配乐**（提示词写 `No music`）；独立连续长曲库 + 相对响度闪避 + 叙事留白窗 | 切镜不断调；仅单镜即成片可设 `locks.native_music: true` |

- 保留原声的拼接切点统一加 `0.05–0.15s` 短音频交叉淡化，并按 [standards.md](standards.md) 做两遍响度归一。

## 四、确定性编译、机检与原片稳态筛查

```sh
# 1. 编译镜头表（支持 flow-i2v/r2v/t2v、muse-i2v-still/action、i2v-continuous、openweights-h3/i2v、grok-r2v、omni-ref、keyframe）
python3 scripts/assemble_shot_requests.py shots.json --unit <unit_dir> --profile flow-i2v --lint --manifest-json out/dispatch.json --out out/

# 2. 提示词与静态关键帧预检（零 error 才送生成）
python3 scripts/lint_video_prompt.py shots.json --mode flow-i2v
python3 scripts/lint_video_prompt.py shots.json --mode keyframe

# 3. 原片稳态与无损裁剪窗口定量预筛（判 AUTO_REJECT_CUT / EXPOSURE_DRIFT / EARLY_SETTLE_RESCUE）
python3 scripts/audit_clip_stability.py raw/S01.mp4 --min-duration 5.0
```

> `assemble_shot_requests.py` 支持结构化 `locks.style`：编译关键帧自动保留静态构图锁，编译视频自动剥离构图锁防止与运镜打架。

## 五、抽帧验收与三条通用返修原则

1. **每镜都抽帧看过**：按 0.5–1 fps 生成 `4×2` 联系表，对照审定首帧核查帧 1 锁合（MAE 通常 ≤ 8）、人物/道具连续性与无文字乱码；整集可 2–3 镜成组交干净上下文独立看图复核。有对白镜跑离线 Whisper 核逐词准确度；静镜先测 200ms 分段 RMS 判真静音防 Whisper 幻听；起音晚或尾段稳定偏移优先靠无损头/尾裁剪救活。
2. **三条通用返修原则（不靠堆砌单案补丁墙）**：
   - **所见即所动，正向写因果**：只正向描写目标形态、施力源与物理边界，不反复复述错项或易诱发贴图幻觉的特征词；不让动作超出首帧几何净空。
   - **改因不叠加（Override, Never Append）**：按「首帧矛盾 → 物理过复杂 → 运镜冲突 → 光色漂移 → 声音口型」逐层定位真因，改写时替换出错的那一部分，不在旧词后面接着补；一次只改一个因素，见 [连续性](continuity.md)。
   - **最多返修 2 次即换模式**：每镜「首次 + 最多 2 次」有诊断修改仍不收敛，立刻升维切换路径（改首尾帧双锁、用 `video edit` 局改、重排首帧、拆短镜，或对整单元走 `unitctl.py repin --restart` 切换后端家族），不在同一单元里悄悄混拼，也不无限重抽。
