# 路线 A · AI 生成视频流水线与提示词契约

> 适用场景：逐镜 AI 短片、漫剧、绘本/历史动画、角色表演。各模型/平台的专属限制与防坑见 [ai-adapters.md](ai-adapters.md)；参考片复刻与换品换人见 [remake-swap.md](remake-swap.md)。

## 一、核心心智模型：首帧管静态，视频只写 Delta

AI 视频质量 70% 决定于「静态锁」与「动态指令」不互相打架：

1. **首帧静图承担全部静态决定（4 决定）**：光（方向/质感/色温）、色（主色/辅色/对比）、质（材质肌理，注意若后续走 Google Flow 勿写 `film grain`）、构（景别/视角/角色外貌与服装/场景布局）。首帧交给图像生成能力先出并人工/看图审定，不把外貌和场景重押给视频模型盲抽。
2. **I2V 视频提示词只写 Delta（4 要素）**：
   - **锁首帧**：`Start frame locked as frame 1;` + 首帧中所有可见人物/核心道具的位置、左右手持物与发色锚点（漏写首帧已有人物极易触发人物凭空消失或跳切）。
   - **单一清晰运镜**：单镜头只给 1 个主运动方向（禁在锁机位镜里混写推拉摇移）。
   - **单一连续主动作 + 轻环境微动**：动作必须从第 1 帧真实姿态自然衔接，**严禁与首帧左右手、朝向或景别矛盾**。
   - **声音指令**：见下节分工。
3. **结构清晰、表达开放（严禁反模式）**：用轻量四槽（首帧锚点 / 单一运镜 / 物理可见变化 / 声音边界）稳住连续性，不堆砌旧式 15 段世界观圣经、`STYLE:`、`WORLD:`、`CUTS TO:` 或冗长机械禁用清单，把镜头张力、自然细节与画面质感留给模型主观发挥；单镜提示词宜紧凑（I2V 推荐 ≤ 100–130 英文词，避免注意力稀释）。

## 二、目录即记忆与标准推进节奏

```text
<project>/
├── brief.md          # 制作单（风格模块、角色/场景资产清单、画幅、音画策略）
├── shots.json        # 结构化镜头表（IR 真源，含 locks / segments / shots）
├── frames/           # 审定首帧图（全局唯一命名：S01-v1.png、S01-v2.png）
├── raw/              # 后端中立原片与回执：raw/<shot_id>/<v1>/{video.mp4, receipt.json, request.json}
├── selections/       # 选片指针（仅记 shot_id -> version + sha256，下游与后端彻底解耦）
├── strips/           # 0.5s–1s 抽帧联系表（看图验收用）
└── qa/               # 稳定性报告、最终成片 QA 与交付报告
```

- **先小样后放量**：新画风或新后端先跑 2–3 镜高风险样本（含双人同框/对白/复杂手部动作），验通首帧锁合、音画与过审率后再整集放量。
- **多人同框与屏幕方位锁**：单写角色名易张冠李戴；须按**画面最左/中/右 + 发型/服装/手持物**锁定唯一说话人，对白镜加 `Only active speaker moves lips; listeners stay silent.`；静镜加 `silent, mouths closed; no speech, no music.`。
- **长片无对白节奏**：1–10 分钟叙事短片依靠「大景尺度建立 → 中景关系推进 → 特写物理细节揭示」交替呼吸，每镜留足视觉停留，不用快切掩盖空洞。

## 二点五、同集多后端无缝切换（中性工件契约与能力边界）

当同一集视频需要跨后端分流、撞额度接力或按镜头强项混用（例如 Google Flow / Muse AI / Grok 轮换）时，坚持「上游单一真源 + 落盘中性契约」即可做到下游零改码无缝切换：

1. **同表逐镜路由**：一集只维护一份 `shots.json`，单个镜头可写 `"profile"`（或简写 `"backend": "flow" | "muse" | "grok"`）覆盖默认 `--profile`；`assemble_shot_requests.py --lint --manifest-json dispatch.json` 一次编译混合队列并校验每镜与目标后端的能力匹配。
2. **中性落盘解耦**：任何后端出片都统一写入 `raw/<shot_id>/<version>/{video.mp4, receipt.json, request.json}`（`receipt.json` 记录 `backend`、`media_sha256`、`probe`），下游选片、调色、字幕、混音与渲染只读中性路径，不关心该镜产自哪条后端；后期按统一帧率/分辨率/色彩标尺与响度归一即可无缝混剪。
3. **诚实的能力切换边界**：
   - **无声镜 / 旁白压画 / 纪录片 B-roll**：**Flow ↔ Muse ↔ Grok 三向完全互换**。
   - **原生口型对白镜**：**Flow ↔ Grok 双向互换**；Muse AI 无原生口型对白能力，同集切换时仅可接管其中的无声过渡镜，`--lint` 会自动拦截误把对白镜派给无声后端的配置。

## 三、声音分工铁律

- **多镜头成片禁逐镜原生配乐**：每镜原生生成的背景音乐会在切点处调性断裂、无法混音。默认仅保留原生环境音、拟音与人物对白，提示词统一写明 `no music`；整片配乐在后期单独铺设连续音轨。
- **单镜即成片例外**：仅当一条原片本身就是完整作品时，可在 `shots.json` 设 `locks.native_music: true` 保留原生配乐并实听验收。
- **切点电平平滑**：原生环境声在剪辑切点易出现底噪台阶，后期拼接加 0.05–0.15s 音频短交叉淡化，并按 [standards.md](standards.md) 做统一响度归一。

## 四、确定性编译、机检与原片稳态筛查

```sh
# 1. 结构化镜头表编译（支持同表逐镜 profile/backend 覆盖与 --manifest-json 中性分发清单；
#    可选 flow-i2v / flow-r2v / flow-t2v / muse-i2v-still / muse-i2v-action / i2v-continuous /
#    muse-t2v / grok-r2v / omni-ref / keyframe / legacy）
python3 scripts/assemble_shot_requests.py shots.json --profile flow-i2v --lint --manifest-json out/dispatch.json --out out/

# 2. 独立校验单条或批量提示词（零 error 才送生成）
python3 scripts/lint_video_prompt.py shots.json --mode flow-i2v

# 3. 锁机位/关键帧静态提示词预检（拦空泛风格词、近景配超广角、凹槽反光等高漂移诱因）
python3 scripts/lint_video_prompt.py shots.json --mode keyframe

# 4. 生成原片稳态与裁剪窗口定量预筛（判 AUTO_REJECT_CUT / EXPOSURE_DRIFT / EARLY_SETTLE_RESCUE）
python3 scripts/audit_clip_stability.py raw/S01.mp4 --min-duration 5.0
```

> `assemble_shot_requests.py` 支持结构化 5 层 `locks.style`（`anchor / light / color / texture / composition / motion / mood`）：编译关键帧自动保留 `composition`，编译视频自动剥离静态构图锁，防止镜头想动而文字锁死构图。

## 五、抽帧验收、按层诊断与返修实操律

1. **逐镜抽帧必看**：用 `ffmpeg` 按 0.5–1 fps 生成 `4×2` 联系表，对照**已审定的最终版首帧（如 `frame-v2.png`）**核查（整集批量验收可按 2–3 镜成组派给干净上下文独立看图复核并附角色外貌对照，避免单镜高频开会话空耗 token）：首帧是否锁合（帧 1 像素 MAE 通常 ≤ 8）、人物发色/五官/服装是否漂移、手部与道具是否增删穿模、有无硬切或画面文字乱码；有对白镜跑离线 Whisper 核对逐词准确度；**静镜或口型疑点先测 200ms 分段 RMS 电平**（Whisper 遇环境风声/脚步易幻听 `"Thanks for watching!"`，先用 RMS 判真静默再裁决；起音晚或尾段已静音的原片可先靠无损头/尾裁剪救活，零额外算力成本）。
2. **按层诊断（删层塌陷序）**：出废片时按「① 首帧本身矛盾 → ② 动作/物理过于复杂 → ③ 运镜与静态词冲突 → ④ 光色/风格漂移 → ⑤ 音频口型」逐层定位，只改真因，不盲目重抽。
3. **返修六条高频实操律**：
   - **覆盖不追加（Override, Never Append）**：返修必整条重写覆盖（≤115 词），绝不在失败旧词后打补丁追加，避免残留的错词或比喻词继续污染生成。
   - **正向重写与物理显式动作（Positive Framing）**：修复首帧或动作错漏时只正向描写目标形态（如写 `plain white crew socks`），绝不反复复述错项或易诱发贴图幻觉的特征词（如清玻璃镜里写 `fingerprint`/`oily` 易凭空贴出手印或黄斑，改写自然光移与环境微动）。物理交互须显式写全施力源与运动边界：倒粉/倾液写明容器侧倾（防流体穿模直出）、车轮前行写 `car rolls forward` 而非 `tire rotates`（防前轮原地转向）、纯色微距平面移小件保持定机位不跨边跟拍（防画框外凭空捏造纸边或重线）、单手动作明确由同一只手起落撤出。
   - **背影行进禁回身锁（Rear-View Walk Lock）**：背影远行镜若写「回头看/转身望向镜头」极易诱发人物原地 180° 翻转并穿换服装；改为保持背影连续前走，仅微偏侧头看向街侧。
   - **原地踏步（Treadmill Walk）双解法**：正面排立或大腿以上紧景易锁死平坦背景导致走跑原地踏步；画面够宽则改「定机位固定背景、人物走近镜头」；否则直接重排首帧为 **3/4 侧面跟拍 + 前景柱/树/栏杆视差锚点**再生成。
   - **道具锚位不变**：挂在胸口/腰间或放在膝上的道具若被指令大幅举高挥舞，极易克隆出第二件；改为原地扶稳或只递交单件小道具（如本子留膝上、只递笔）。
   - **净空几何红线与返修上限**：首帧蹲姿若头顶已贴近画框上沿（y < 10%），指令起身/跳跃必然切头；应保持低姿微动或先外扩首帧顶部留白。每镜**首次 + 最多 2 次**有诊断修改的返工；若仍不收敛，立刻换路径（重排首帧、拆短镜头、改切特写/反打、或同表切另一后端），绝不无止境抽卡烧额度。
