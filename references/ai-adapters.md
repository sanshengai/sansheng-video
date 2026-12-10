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
2. **计费与 1080p 升采样实测**：
   - `omni-1.2` 720p 前 10 秒 **3 积分/秒**，11–15 秒跳至 **6 积分/秒**（优先控制在 ≤10s）。
   - UI 自动化模式下服务端 `1080p` 超分偶发长时间卡滞无返回；批量产线推荐直出 `720p`，在本地用 FFmpeg `scale=1920:1080:flags=lanczos,unsharp=5:5:0.55` 升采样。关键帧参数：**保持原生 24fps 交付时加 `-g 24 -keyint_min 24`；转为 30fps 进 HyperFrames 合成时加 `-r 30 -g 30 -keyint_min 30`**（对齐 1 秒关键帧，避免 seek 卡顿）。
3. **提示词硬禁用与防误拦**：
   - **严禁年龄与未成年人词**（`13-year-old`、`middle school`、`junior high`、`teenager`、`child`、`minor` 等，由 `lint_video_prompt.py` 阻断）。风格化/二次元运动服角色若仍偶发 `PUBLIC_ERROR_MINOR` 误拦，在首句显式标注 `2D cel-shaded anime animation of young adult ...`。
   - **禁写胶片画幅/颗粒词**（`35mm film`、`16mm`、`IMAX`、`film grain`、`sprocket` 易在画面边缘画出带齿孔黑边）；光学焦段（如 `35mm lens`、`shallow depth of field, full-frame 16:9 edge to edge`）可正常使用。
   - **对白禁双引号**：用冒号 `Speaker (voice timbre) says: ...` 防画面硬印乱码字幕；语速控在 **≤ 2.5 英文词/秒**，实测逐词召回可达 95%+ 且静镜零误声。
4. **本机自动化铁律（macOS / Playwright 实测）**：
   - **单会话常驻**：严禁在循环里反复启停子进程（反复开关 Chrome 既抢焦点又增风控）；必须复用单次 `async with FlowApiClient(...)` 持久会话，在可见浏览器 UI 模式（`ui_automation` + `headed`，可移至屏幕外）下整批跑完统一关一次。不做无头反检测补丁，不自动求解 CAPTCHA；遇验证立即停下交用户本人操作。
   - **macOS 钥匙串注意**：Playwright 以 `--password-store=basic`（`--use-mock-keychain`）封存 Cookie；人工打开同一 profile 目录排障时须附带 `--use-mock-keychain`，否则会误显未登录。
   - **全局唯一首帧文件名**：同项目内多次上传重名文件（如 `frame-v1.png`）易触发 `UiSelectorDriftError: Start chip did not bind`；每镜及每次返工前必复制为唯一文件名（`S04-v1.png` / `S04-v2.png`）。
   - **提交超时零积分回捞**：遇 `TransportTimeoutError` 但日志已见提交 RPC（如 `eb1hJf` / `jwpduf`）时，**严禁盲目重提**（会双倍扣费）；先拉项目 `Zzl0ze` 列表按上传首帧 `media_id` 定位已完成记录并免积分直接下载。
   - **单账号频控上限**：保持 45–120s 随机间隔并设 `--max-credits` 硬上限；单号连续超 **~25–30 镜/小时** 易触发 `PUBLIC_ERROR_UNUSUAL_ACTIVITY`（gRPC 7 / HTTP 403，不扣积分），须**立刻硬中止**冷静 30–60 分钟或切换备用独立 profile。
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
- **全能参考系（`--profile omni-ref` 或 `compile_remake_plan.py`）**：
  - 典型单段上限：Seedance 2.0 约 15s（多图+参考视频）、可灵 Omni 约 10s、MiniMax H3 / MAGI-2 约 6–10s。
  - 上传顺序必须与正文 `@image1..@imageN` 严格一一对应；主体/服装/灯光替换只写差量槽位，未替换槽位显式锁定沿用参考视频运动与光影（详见 [remake-swap.md](remake-swap.md)）。
