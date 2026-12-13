# 路线 A · AI 视频入口适配卡（单表收口全后端）

> 每条生成后端的真实能力、计费档位与高频坑都在本页，通用流水线与机检见 [ai-video.md](ai-video.md)。参数与模型退役状态以各平台当期实测为准，新业务线放量前必跑 2–3 镜小样校准。

## 一、主流后端速选矩阵

| 后端 / 模型 | 强项场景 | 原生规格与时长 | 核心参考能力 | 最大短板与红线 |
|---|---|---|---|---|
| **Google Flow (`omni-1.2` / `veo-lite`)** | 写实纪录片、自然光景、动漫/英文原生对白主力扩容 | 720p 24fps + 48kHz 立体声；`omni-1.2` 3–15s，`veo-lite` ≤8s | `Frames` 首/尾帧；`Ingredients` 最多 7 参考（`veo-lite` ≤3） | **无官方 API**；单镜最多 1 张含人脸参考；单号连续 ~25–30 镜/h 易触频控 |
| **Muse AI** | 写实/古风/绘本连续 7–10s 无声镜头 | ~704p 10s 跟随首帧比例，无原生对白 | 单首帧 I2V / T2V | 主对话串行队列；空 DOM 假阳性需三步对账；复杂对称/凹槽静物尾段易暗塌 |
| **Grok (`reference_to_video`)** | 动漫角色一致性、强情绪英文原生对白 | 720p 24fps + 原生对白 | 首帧 + 音色参考 | 严禁 `slow*` 运动词（触发慢动作失真）；单账号周额度偏紧 |
| **全能参考系（Seedance / 可灵 / MiniMax H3 / MAGI-2）** | 参考片复刻换品换人、多图绑定物体与动作迁移 | 5–15s（视平台） | 深度/动作参考视频 + `@image1..@imageN` 多图 | 需严格对齐 `@imageN` 编号与上传顺序；商用默认剥离参考片原音轨 |
| **Veo / Sora 开发者 API** | 正规按秒计费、高并发服务端自动化 | 720p/1080p，4–12s | I2V / T2V / 首尾帧 | 按量付费成本较高，须显式授权预算上限 |

---

## 二、Google Flow（Gemini Omni 1.2 Flash / Veo 3.1 Lite）实操卡

> 边界：Google Flow 为订阅制网页创作台，无官方公共 API；正规开发者 API 请走 Vertex AI / AI Studio（独立按秒计费）。若经用户授权使用本机开源工具（如 `ffroliva/gflow-cli`、`ByteLandTechnology/flow-mcp`，MIT，用户自装）驱动个人会话，须遵守下述安全与工程约束。

1. **两种入口严禁混用**：
   - `Frames`（`--profile flow-i2v`）：传审定首帧（可选尾帧 3–10s 插值），**不支持 `@Character` 实体**；外貌与场景必须提前画进首帧。
   - `Ingredients`（`--profile flow-r2v`）：可挂项目内 `@Character`（最多 7 参考，`veo-lite` ≤3）；**硬限制：单镜最多 1 张含人脸参考**（多实体或实体+人像同传报 HTTP 400），且**先选模型再挂参考**（后切模型会清空附件）。角色实体**只锁脸不锁衣**，每镜须逐字重复纯色无印花服装锚点。
2. **计费、升采样与 24fps 容器尾差**：
   - `omni-1.2` 720p 前 10 秒 **3 积分/秒**，11–15 秒跳至 **6 积分/秒**（优先控制在 ≤10s）。
   - UI 自动化模式下服务端 `1080p` 超分偶发长时间卡滞无返回；批量产线推荐直出 `720p`，在本地用 FFmpeg `scale=1920:1080:flags=lanczos,unsharp=5:5:0.55` 升采样。关键帧参数：**保持原生 24fps 交付时加 `-g 24 -keyint_min 24`；转为 30fps 进 HyperFrames 合成时加 `-r 30 -g 30 -keyint_min 30`**（对齐 1 秒关键帧，避免 seek 卡顿）。
   - **音视频容器尾差防越界**：Flow 导出 MP4 的视频流为精确整秒（如 `5.000s`），而 AAC 音轨容器常多出 `0.03–0.04s`；尾帧提取与裁剪出点须锁定 `edit_out_s <= video_duration - 0.12`（4/5/6/7s 片取 `3.88 / 4.88 / 5.88 / 6.88s`），避免 FFmpeg 按容器时长 seek 越过最后一帧视频导致截帧失败。
3. **提示词硬禁用、防误拦与防脑补**：
   - **严禁年龄与未成年人词**（`13-year-old`、`middle school`、`junior high`、`teenager`、`child`、`minor` 等，由 `lint_video_prompt.py` 阻断）。次级误拦诱因：`bare` 搭配肢体词（如 `bare wrist`）及校园/运动服语境下重复写 `girl`/`boy` 同样易触发 `PUBLIC_ERROR_MINOR`（不扣积分但打断波次），改写 `empty wrist`、`classmate`、`runner`、`young adult`，必要时在首句标 `2D cel-shaded anime animation of young adult ...`。
   - **禁写胶片画幅/颗粒词与字面比喻特效词**：`35mm film`、`16mm`、`IMAX`、`film grain`、`sprocket` 易画出齿孔黑边（光学焦段如 `35mm lens`、`full-frame 16:9 edge to edge` 可用）；`rainbow arc`、`glowing trail`、`sparkling aura` 等比喻词会让模型在写实/日常画面里画出真实彩虹拖尾，应改写纯几何轨迹；**禁写缺席道具的“空气表演词”**（如 `mimes kneading dough` 会让模型凭空变出真实面团）。
   - **对白禁双引号与静镜 Whisper 幻觉甄别**：用冒号 `Speaker (voice timbre) says: ...` 防硬印乱码字幕；语速控在 **≤ 2.5 英文词/秒**（实测逐词召回 95%+）。Flow 静镜带轻度 `-28..-45 dB` 环境底噪，离线 Whisper 偶发低置信度静音幻觉（如 `"Thanks for watching!"`，`no_speech_prob > 0.6` 且首词概率 `< 0.02`），自动化核查应结合置信度区分真误声与静音幻觉。
4. **本机自动化、长会话与多账号风控铁律**：
   - **单会话常驻 + 屏外有头默认（任务栏隐身）+ 上传漂移自愈**：严禁在循环里逐镜开关浏览器（既抢焦点又增风控）；必须复用单次 `async with FlowApiClient(...)` 持久会话，不做反检测魔改，不自动求解 CAPTCHA。**批量生产默认使用屏外有头模式（`headed` + 屏外坐标 `-30000,-30000`，Windows 下对自身子进程窗口施加 `WS_EX_TOOLWINDOW` 并移除 `WS_EX_APPWINDOW`，可同时做到任务栏/Alt+Tab 零图标与高 reCAPTCHA 信任分）**；纯 `headless` 虽可跑通零星单镜，但实测在 `omni-1.2` 720p I2V 网页连续提交约 10 镜后极易触发 `PUBLIC_ERROR_UNUSUAL_ACTIVITY` 风控冷却，不作为默认批量模式。单 Chrome 会话连续上传 **~10–12 镜**后偶发 `UiSelectorDriftError: upload entry opened no file chooser within 8s`（0 积分），批跑器应在单会话达软上限或命中该漂移时**干净重启一次会话并继续剩余队列**。
   - **Windows 后台彻底静默与防休眠**：在 Windows 后台批跑时，外层入口应使用无窗口 `pythonw.exe`，批跑器内部调用 `ffprobe` / `ffmpeg` 等控制台子进程须显式附加 `CREATE_NO_WINDOW` 避免每镜弹出命令行黑框闪烁；长波次运行期间通过 `SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)` 防止系统空闲休眠断流，并在 `finally` 中释放。
   - **首次上传确认、首帧体积压缩与 macOS 钥匙串**：每个新 profile 首次上传图片前需由用户本人点击一次版权确认弹窗（一次性写入 profile，0 积分）。多 MB 的高分辨率无损 PNG 经代理上传易撞 60s 上传接口超时，建议在临时暂存副本中将超过 500 KB 的 PNG 自动按目标清晰度（如 720p 压至 1280px）转码为高质量 JPEG 上传（不改动原无损锚点图）。Playwright 以 `--password-store=basic`（`--use-mock-keychain`）封存 Cookie；macOS 人工打开同一 profile 目录排障须附带 `--use-mock-keychain`，否则误显未登录。
   - **全局唯一首帧文件名与零积分回捞**：同项目重名上传（如多次 `frame-v1.png`）易致 `Start chip did not bind`，每镜与每次返工必使用全局唯一文件名；遇 `TransportTimeoutError` 且日志已见提交 RPC（`eb1hJf` / `jwpduf`）严禁盲重提，先查项目 `Zzl0ze` 列表按首帧 `media_id` 免积分回捞。
   - **频控与独立住宅出口隔离**：保持 60–105s 随机间隔与 `--max-credits` 硬上限；单号连续逼近 **~20–25 镜/小时** 软上限时可在同一常驻会话内静默等到最早槽位滑出；一旦触发 `PUBLIC_ERROR_UNUSUAL_ACTIVITY`（gRPC 7 / HTTP 403，不扣积分），须**立刻硬中止**冷静 45–60 分钟或切备用号。**多账号严禁在同一出口 IP 上双进程并发提交**（交错突发会压缩 IP 级间隔并触发连坐冷却）；若共用同一住宅出口，应改走**单队列优先级串行接力**（配合约 180–235s 宽间隔，单号触冷却或满小时上限后再顺切备号，可连续零风控跑满软上限）；首选仍是为不同账号绑定各自独立住宅代理端口，勿走数据中心机房 IP。
5. **进阶空间控制（可选）**：复杂 3D 建筑/穿行运镜易漂移时，可先用 Blender 渲染准确比例与镜头轨迹的粗模/关键帧序列，再喂给 `omni-1.2` 做实拍光影与环境音升华（骨归 3D、肉归视频模型）。

---

## 三、Muse AI 实操卡

- **编译档位**：静态稳态镜用 `--profile muse-i2v-still`，运动镜头默认用 `--profile i2v-continuous`（连续 7–10s 单一平稳运动，禁在单图 I2V 写 `360 orbit`、`whip pan` 或折扇开合等高变形道具）。
- **锁机位静物防塌陷**：俯拍/定机位静物严禁写水面涟漪、扫光、光线呼吸、阴影推移，并避开凹槽容器（碗/托盘/盒）、链条搭扣卡尺与镜面高光（易诱发后半段曝光塌陷与细件蠕动）；高风险静物改用 90° 纯平哑光无侧壁首帧。
- **队列与对账**：主对话串行执行防乱序；若返回“已生成”文本但未落盘，须核对真实 `<video>` DOM 节点与有效字节后再判成功，不靠纯文本回执放行；批号/镜号避免裸子串匹配 HTTP 状态码（如 `502`）。

---

## 四、Grok 与全能参考系（Seedance / 可灵 / MiniMax H3 / MAGI-2）

- **Grok (`--profile grok-r2v`)**：
  - 强于动漫人物跨镜一致与自然英语对白；**禁用 `slow` / `slowly` / `slower` 类运动词**（易致动作拖沓像慢放）；对白说完留 ~1s 表情收尾防剪辑削尾。
  - **大附件发送超时与上行隔离**：多角色参考图合计常达 5–10 MB（Base64 后 7–13 MB），代理上行偏慢或与大批量上传并发抢带宽时易在发送阶段超时（零成片）；批跑时严禁与大文件批上传并发，连遇发送失败先测上行带宽再续跑，避免空耗每镜尝试上限。
- **全能参考系（`--profile omni-ref` 或 `compile_remake_plan.py`）**：
  - 典型单段上限：Seedance 2.0 约 15s（多图+参考视频）、可灵 Omni 约 10s、MiniMax H3 / MAGI-2 约 6–10s。
  - 上传顺序必须与正文 `@image1..@imageN` 严格一一对应；主体/服装/灯光替换只写差量槽位，未替换槽位显式锁定沿用参考视频运动与光影（详见 [remake-swap.md](remake-swap.md)）。
