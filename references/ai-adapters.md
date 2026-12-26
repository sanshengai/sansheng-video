# 路线 A · AI 视频入口适配卡（单表收口全后端）

> 各后端的真实能力、选模档位与高频硬边界都在本页，通用流水线与双层提示词契约见 [ai-video.md](ai-video.md)。参数与模型退役状态以当期实测为准，新业务线放量前必跑 2–3 镜小样校准。

## 一、主流后端速选矩阵

| 后端 / 模型 | 强项场景 | 原生规格与时长 | 核心参考能力 | 最大短板与红线 |
|---|---|---|---|---|
| **Google Flow (`omni-1.2` / `veo-lite*`)** | 写实纪录片、微距物理、动漫/英文原生对白与 48kHz 同步拟音 | 720p 24fps + 48kHz 立体声；`omni-1.2` 3–15s，`veo-lite*` 4/6/8s | `Frames` 首/尾帧双锁；`Ingredients` ≤7 参；`video edit` 局改 | **无官方 API**；单镜最多 1 张含人脸参考；单号连续 ~20–25 镜/h 易触频控 |
| **[Muse Video 2](muse.md)** | 连续动作、氛围空镜、绘本短片 | API 单段 4–30 秒，网页以实收为准 | T2V / I2V，区分首帧与外观参考 | 当前编译器可请求环境声或静音，口型对白另选已验证的路径 |
| **Grok (`reference_to_video`)** | 动漫角色一致性、强情绪英文原生对白 | 720p 24fps + 原生对白 | 首帧 + 音色参考 | 严禁 `slow*` 运动词（触发慢动作失真）；单账号周额度偏紧 |
| **开源自托管 / 云 GPU（`openweights-h3` / `openweights-i2v`：MiniMax H3 / LTX-2.5 / Wan 2.2）** | 无对白旁白科普、人物/古风故事片、微距物理与自控并发批量出片 | 原生 ~1 MP（H3 `1344×768` 24fps + 32kHz / LTX 48kHz / Wan 16fps 无声），可同机接神经超分（如 `RelayVSR x2` / `SeedVR2`）直出 1080p；H3 支持 **4–15s**（`17k+5` 帧格） | 首帧 I2V + 首尾帧 FL2V（`--last-frame`）+ 多图参考 `Ref2VA`（ComfyUI 支持至多 9 张参考图；视频/音频参考与 ControlNet 属模型底层能力，现役批产脚本尚未接入） | `verified_lip_dialogue: false`（禁派原生口型对白）；自由散文写 `"no music"` 易触发粉红大象偷配 BGM，推荐结构化三段式 `non_diegetic_music: N/A`；高显存卡优先批跑，有外部等待者时于镜头边界礼让 |
| **全能参考系（Seedance / 可灵 / MAGI-2）** | 参考片复刻换品换人、多图绑定物体与动作迁移 | 5–15s（视平台） | 深度/动作参考视频 + `@image1..@imageN` 多图 | 需严格对齐 `@imageN` 编号与上传顺序；商用默认剥离参考片原音轨 |
| **Veo / Sora 开发者 API** | 正规按秒计费、高并发服务端自动化 | 720p/1080p，4–12s | I2V / T2V / 首尾帧 | 按量付费成本较高，须显式授权预算上限 |

## 二、Google Flow 选模路由与实操边界

> 边界：Google Flow 为订阅制网页创作台，无官方公共 API；正规开发者 API 请走 Vertex AI / AI Studio。经用户授权使用本机开源工具（如 `ffroliva/gflow-cli`、MIT，用户自装）驱动个人会话时，按以下路由与边界执行。

| 任务形态 | 推荐模型 / 模式 | 档位与实测边界 |
|---|---|---|
| **写实复杂物理/互动主镜** | `omni-1.2-flash` `720p`（`Frames` 首帧，≤10s） | 3 积分/秒（11–15s 为 6 积分/秒）；画质与物理连续性最稳，批量默认主选 |
| **简单空镜/静态光影微动** | `veo-lite-lp` `720p`（`Frames`，4/6/8s，**勿传 `--resolution`**） | 高阶订阅实测 **0 积分**；非复杂物理镜头省额度首选（复杂流体/手部互动回 `omni`） |
| **低成本动态探路草稿** | `omni-1.2-flash` `360p`（≤10s） | **1 积分/秒**（720p 的 1/3）；仅作构图/节奏预演，正片不直出 360p |
| **确定性几何/机位过渡** | `Frames` 首尾帧双锁（`-i` + `-e`；`omni` ≤10s / `veo-lite` 5 积分） | 适合开合、推拉、光影渐变等有单一物理路径的镜头；勿跨过大段流体消失落差 |
| **连续角色多参考与声线** | `Ingredients`（`r2v`，`@Character` / `@Voice`，`omni` ≤7 参 / `veo` ≤3 参） | **硬边界**：单镜最多 1 张含人脸参考，先选模型再挂参考，角色实体只锁脸不锁衣 |
| **已过审母片局改 / 横转竖** | `video edit`（`omni`，0–5 张 `--ref`） | 改画幅仅支持本地视频文件且每账号首次传视频需人工授权；项目 UUID 局改免重传 |

1. **分辨率、升采样与 24fps 容器尾差**：仅 `omni` 模型接受生成分辨率参数（`360p`/`720p`），向 Veo 系列传 `--resolution` 会前置报错；服务端 `1080p` 超分（0 积分）实测偶发 240s 超时，批产推荐直出 `720p` 后经神经视频超分（如 `RelayVSR x2` / `SeedVR2` 缩回 1080p，更保清晰度）或本地 FFmpeg `lanczos` 升采样（保持 24fps 加 `-g 24 -keyint_min 24`，转 30fps 进合成加 `-r 30 -g 30 -keyint_min 30`；已获原生 1080p 原片则免二次锐化）。AAC 容器常比视频流多 `0.03–0.04s`，裁剪出点锁定 `edit_out_s <= video_duration - 0.12`。
2. **硬边界校验与声音提示**：年龄/未成年人词、胶片齿孔词、字面标牌与引号字幕等硬拒/误拦诱因统一交 `lint_video_prompt.py` 前置拦截，不在正文堆砌词表。对白用冒号 `Speaker (timbre) says: ...`（≤2.5 英文词/秒）；动作拟音在提示词末尾写 `Audio: SFX: ... Ambient noise: ... No music`，编译器按此输出（实测可显著压低高频嘶声、稳定通过声学门控），静镜结合 RMS 区分真静音与 Whisper 幻觉。
3. **长会话、上传与风控铁律**：复用单次持久化屏外有头会话（`headed` + 屏外坐标，纯 `headless` 连续约 10 镜易触风控），每 6–12 镜主动换新会话防上传选择器漂移；不做反检测魔改、不求解 CAPTCHA。超 500 KB 无损 PNG 在暂存层压 JPEG 并全局唯一命名；新 profile 首次传图/传视频各需人工点一次版权确认。提交前经租约账本记 `SUBMIT_INTENT`，撞超时先按项目列表零积分回捞；单号控在 ~20 镜/小时并绑定独立出口，遇 403/gRPC 7 立刻停跑冷却。
4. **进阶空间控制（可选）**：复杂 3D 建筑或穿行运镜可先用 Blender 出准确比例与轨迹粗模/关键帧，再交 `omni-1.2` 做光影与环境音升华。

## 三、Muse AI、Grok 与全能参考系

- **Muse** 按[分镜与验片指南](muse.md)显式填写 `shot.muse`，用 `requested_seconds` 规划单段，按动作写声音。定机位静物留意尾段高光和曝光变化。按原片实测时长核对全程，旧镜头表省略 `muse` 时，时间模板按 `seconds` 等比缩放，没写 `seconds` 仍按 10 秒。
- **Grok (`--profile grok-r2v`)**：强于动漫角色一致与自然英语对白；禁用 `slow*` 运动词防慢放失真，对白后留 ~1s 表情收尾；多参考图体积较大，批跑时避开与大文件上传并发抢上行带宽。
- **开源云 GPU（`--profile openweights-h3` / `openweights-i2v`）**：MiniMax H3 批产脚本现已接入首尾帧（FL2V）、4–15s 长镜与多图参考 `Ref2VA`（`ControlNet-Union` 与视频/音频参考为模型原生能力、待后续接入），并建议经原生 `1344×768` + 神经超分（如 `RelayVSR x2`）输出 1080p（避免单步硬拉 1080p 掉出训练分布）；提示词优先走 `openweights-h3` 结构化三段式（`integrated_multimodal_description` / `overall_soundscape` / `non_diegetic_music: N/A`）防偷配 BGM；`verified_lip_dialogue: false`；批跑仅当共享账本存在外部等待者（`yield_requested > 0`）时于镜头边界礼让，下载后必核真实解码时长与指纹。
- **全能参考系（`--profile omni-ref` / `compile_remake_plan.py`）**：Seedance 2.0 约 15s、可灵 Omni 约 10s、MAGI-2 约 6–10s；上传顺序与 `@image1..@imageN` 严格一致，只写差量替换槽位并显式锁定未替换要素（详见 [remake-swap.md](remake-swap.md)）。
