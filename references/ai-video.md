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
3. **严禁反模式**：不要把旧式 15 段世界观圣经、`STYLE:`、`WORLD:`、`CUTS TO:` 或静止构图锁灌进 I2V 提示词；单镜提示词宜紧凑（I2V 推荐 ≤ 100–130 英文词，避免模型注意力稀释）。

## 二、目录即记忆与标准推进节奏

```text
<project>/
├── brief.md          # 制作单（风格模块、角色/场景资产清单、画幅、音画策略）
├── shots.json        # 结构化镜头表（IR 真源，含 locks / segments / shots）
├── frames/           # 审定首帧图（全局唯一命名：S01-v1.png、S01-v2.png）
├── raw/              # 原始生成视频与回执（保留失败候选便于复盘，不直接覆盖）
├── strips/           # 0.5s–1s 抽帧联系表（看图验收用）
└── qa/               # 稳定性报告、最终成片 QA 与交付报告
```

- **先小样后放量**：新画风或新后端先跑 2–3 镜高风险样本（含双人同框/对白/复杂手部动作），验通首帧锁合、音画与过审率后再整集放量。
- **双人同框一致性**：显式按画面左/右标注各自发色、衣着与说话人身份；对白镜加 `Only active speaker moves lips; listeners stay silent.`；静镜加 `silent, mouths closed; no speech, no music.`。
- **长片无对白节奏**：1–10 分钟叙事短片依靠「大景尺度建立 → 中景关系推进 → 特写物理细节揭示」交替呼吸，每镜留足视觉停留，不用快切掩盖空洞。

## 三、声音分工铁律

- **多镜头成片禁逐镜原生配乐**：每镜原生生成的背景音乐会在切点处调性断裂、无法混音。默认仅保留原生环境音、拟音与人物对白，提示词统一写明 `no music`；整片配乐在后期单独铺设连续音轨。
- **单镜即成片例外**：仅当一条原片本身就是完整作品时，可在 `shots.json` 设 `locks.native_music: true` 保留原生配乐并实听验收。
- **切点电平平滑**：原生环境声在剪辑切点易出现底噪台阶，后期拼接加 0.05–0.15s 音频短交叉淡化，并按 [standards.md](standards.md) 做统一响度归一。

## 四、确定性编译、机检与原片稳态筛查

```sh
# 1. 结构化镜头表编译（默认现代 i2v-continuous；支持 flow-i2v / flow-r2v / flow-t2v /
#    muse-i2v-still / muse-i2v-action / muse-t2v / grok-r2v / omni-ref / keyframe / legacy）
python3 scripts/assemble_shot_requests.py shots.json --profile flow-i2v --lint --out out/

# 2. 独立校验单条或批量提示词（零 error 才送生成）
python3 scripts/lint_video_prompt.py shots.json --mode flow-i2v

# 3. 锁机位/关键帧静态提示词预检（拦空泛风格词、近景配超广角、凹槽反光等高漂移诱因）
python3 scripts/lint_video_prompt.py shots.json --mode keyframe

# 4. 生成原片稳态与裁剪窗口定量预筛（判 AUTO_REJECT_CUT / EXPOSURE_DRIFT / EARLY_SETTLE_RESCUE）
python3 scripts/audit_clip_stability.py raw/S01.mp4 --need 5.0
```

> `assemble_shot_requests.py` 支持结构化 5 层 `locks.style`（`anchor / light / color / texture / composition / motion / mood`）：编译关键帧自动保留 `composition`，编译视频自动剥离静态构图锁，防止镜头想动而文字锁死构图。

## 五、抽帧验收、按层诊断与返修上限

1. **逐镜抽帧必看**：用 `ffmpeg` 按 0.5–1 fps 生成 `4×2` 联系表，对照首帧核查：首帧是否锁合（帧 1 像素 MAE 通常 ≤ 8）、人物发色/五官/服装是否漂移、手部与道具是否增删穿模、有无硬切或画面文字乱码；有对白镜跑离线 Whisper 核对逐词准确度与静镜零误声。
2. **按层诊断（删层塌陷序）**：出废片时按「① 首帧本身矛盾 → ② 动作/物理过于复杂 → ③ 运镜与静态词冲突 → ④ 光色/风格漂移 → ⑤ 音频口型」逐层定位，只改真因，不盲目重抽。
3. **返修硬上限**：每镜**首次 + 最多 2 次**有诊断修改的返工；若仍不收敛，立刻换路径（改简首帧构图、拆短镜头、改切特写/反打、或换后端），绝不无止境抽卡烧额度。
