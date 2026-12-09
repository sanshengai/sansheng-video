# Google Flow（Omni 1.2 Flash / Veo 3.1 Lite）：入口适配卡与实操契约

本页只写 **Google Flow**（`flow.google.com` / `labs.google/fx/tools/flow`）及其现役视频模型（`Gemini Omni 1.2 Flash`、`Veo 3.1 Lite`）与通用镜头契约不一样的地方。通用字段与三层结构见 [镜头请求契约](shot-request-template.md)；资产锁定、首帧闭环与抽帧验收见 [生成镜头](generated-shots.md)；电影感摄影语法与审美诊断见 [电影感与视听设计](generated-audiovisual.md)。

> **边界说明**：Google Flow 是面向订阅用户的网页创作台，**没有官方公共 API**。下文整合自 Google 官方文档及开源社区截至 2026-12 的公开实测观察（主要参考 `ffroliva/gflow-cli` 与 `ByteLandTechnology/flow-mcp` 的公开实证文档），具体能力、配额与模型退役日期以当次账号实测为准；自动化驱动个人 Flow 会话须由账号所有者自行评估平台条款与账号风控风险。

## 一、适配卡（8 项核心事实）

| 项 | Google Flow 网页端的实际情况 | 依据与边界 |
|---|---|---|
| **投递方式** | 无官方公共 API；通过用户已登录的真实 Chrome 会话在 Flow 网页端操作，或经本机开源 CLI / MCP 工具在**可见 Chrome UI 模式**下按人类节奏驱动（不隐身、不做 CAPTCHA 绕过）。若要走正规开发者 API，改走 Google AI Studio / Vertex AI 的 `gemini-omni-1.2-flash` Interactions API（独立按秒计费，不花 Flow 积分） | 2026-12 调研 |
| **现役模型** | **主力推荐 `omni-1.2`（Gemini Omni 1.2 Flash）**：原生 3–15 秒、最多 7 张参考、支持首尾帧与视频局部编辑；**轻量备选 `veo-lite`（Veo 3.1 Lite）**：最长 8 秒、最多 3 张参考。Flow 已于 2026-12-07 陆续退役 `omni-flash (1.1)`、`veo-fast` 与 `veo-quality`（其中 `veo-quality` 本就不接受任何参考图） | 2026-12 公开实测 |
| **参考与锁机制（Frames vs Ingredients）** | 两种入口不可混用：① **`Frames`（`i2v`）**：传首帧（可选尾帧，3–10 秒插值），**不支持 `@Character` 角色实体**，人物外貌必须提前画进首帧；② **`Ingredients`（`r2v`）**：可挂项目内保存的 `@Character` 实体（含脸＋三视图＋音色）与场景板/道具板（`omni-1.2` 合计最多 7 个、`veo-lite` 最多 3 个）。**硬限制**：每次生成最多 **1 张含人脸参考**（双实体或实体＋人像同传会报 HTTP 400）；且**先选模型再挂参考**（后切换模型会清空附件） | 社区实测 `[CONSTRAINT]` |
| **锁怎么传** | Flow 只有 `CHARACTER` 一种持久化实体（限本项目、本账号），场景和道具无持久化记忆，**每镜必须重新附场景板并逐字重复固定空间几何段落**；且**角色实体只锁脸不锁衣**（实测 9/11 对脸、仅 4/11 对衣），每镜仍须逐字写死纯色无印花服装锚点词 | 社区实测 `[CALIBRATED]` |
| **时长与画质省额策略** | **360p 试跑（1 积分/秒）→ 720p 标准出片（实测 `1280×720` 24fps H.264 + 48kHz 立体声，前 10 秒 3 积分/秒，11–15 秒 6 积分/秒，单镜端到端约 90–160 秒）**；UI 自动化下服务端 `1080p` 超分偶发长时间卡滞无返回，批量产线推荐直取 `720p` 并在本地以 FFmpeg `lanczos + unsharp` 升 1080p，同时加 `-g 30 -keyint_min 30` 对齐 1 秒关键帧（避免 HyperFrames 渲染期报稀疏关键帧卡顿告警）。静图生成（`nano2` / `nano3`）消耗每日图额、**0 视频积分**，宜「先出并审定静图首帧，再做图生视频」 | 官方计费＋本机实测 |
| **运镜与硬禁用词** | ① **严禁年龄词与未成年人表述**（`13-year-old`、`middle school`、`junior high`、`teenager`、`child`、`minor` 等会触发安全策略连拒，需改为去龄化角色或关系词）；② **禁写胶片格式词**（`35mm`、`16mm`、`IMAX`、`film grain` 易在画面边缘画出带齿孔的黑边，改写 `full-frame 16:9 edge to edge, shallow depth of field`）；③ **对白禁用双引号**（改用冒号 `A woman says: ...` 防画面硬印乱码字幕）；④ 首尾帧插值时，首尾构图与光线落差不宜过大，否则前 90% 僵持、最后半秒突跳 | 社区实测 `[CONSTRAINT]` / `[CALIBRATED]` |
| **声音** | 默认原生生成 48 kHz 立体声环境音、拟音与口型对白（无静音开关，需纯画面时后期 `ffmpeg -an` 剥离）。实测采用无引号冒号对白语法＋说话人声线锚定＋显式口型隔离后，多镜连续英文对白首遍逐词召回率可达 95%+ 且静镜零误出人声；对白语速控制在 **≤ 2.5 英文词/秒**（防尾词截断）；长片拼接务必统一帧率并用 concat 滤镜而非裸 demuxer（防音画累计漂移） | 本机＋社区实测 `[CALIBRATED]` |
| **批量节奏与失败信号** | ① **节奏防风控**：单账号按 35–55 秒随机间隔连续生成超过 ~25–30 镜/小时仍可能触发 `PUBLIC_ERROR_UNUSUAL_ACTIVITY`（gRPC 7 / HTTP 403，不扣积分，进入 30–60 分钟冷静期）；批量提交务必复用同一 `--project`、拉大单镜随机间隔至 **45–120 秒**、先跑 1–3 镜小样验通再放量；② **零积分回捞防重复扣费**：提交后若遇 `TransportTimeoutError`（超时但网络日志已见 `eb1hJf`/`jwpduf`），服务端往往已完成生成；**严禁盲目重提**，应先读取项目 `Zzl0ze` 列表按已上传首帧 `media_id` 匹配完成记录并直接拉回（0 额外积分）；触发 WAF 立即硬中止（`exit 10`）并冷静 30–60 分钟，不自动重试 | 本机＋社区实测 |

## 二、典型镜头模式选型

| 需求 | 推荐模式与 `--profile` | 要点 |
|---|---|---|
| **已有审定首帧图（单镜稳态/动作/物理演示）** | `Frames`（`--profile flow-i2v`） | 把光/色/质/构与角色外观锁进首帧静图（`sansheng-image` `board` 或 Flow `nano2` 免费出图），提示词只写 Delta（运镜 + 单主动作 + 环境微动 + 声音）；不要附 `@Character` |
| **精确起止构图过渡（3–10 秒）** | `Frames` 首尾帧（`--profile flow-i2v` + `end_frame`） | 首尾帧色温、光向与主体比例接近；适合产品揭示、位置移动、前后对比 |
| **固定主角跨场景连续表演 / 对话** | `Ingredients`（`--profile flow-r2v`） | 挂 1 个 `@Character`（主讲/特写角色）+ 1 张对应机位的无人物环境板 + 必要道具板；第二角色写原字不变的文字描述并置侧身/背影，切镜再轮换实体 |
| **复杂 3D 空间运镜防漂移（可选进阶）** | **Blender 3D 骨架 + Omni V2V/I2V** | 纯文字无法锁死复杂建筑/地形穿行路径时，先用 Blender（本地或云端）渲染准确空间比例与运镜轨迹的粗模/关键帧序列，再喂给 `omni-1.2` 做实拍质感与环境音升华（骨归 3D、肉归视频模型） |
| **无首帧快速概念或空镜** | `T2V`（`--profile flow-t2v`） | 保留去构图的光学/光影/色调描述 + 明确物理蓝图（主体/动作 → 环境 → 光学 → 运镜 → 声音） |

## 三、双人对手戏与场景一致性守则

1. **双人同框不撞“单人脸上限”**：Flow 限制单次生成只收 1 张含人脸参考。两人同框时，把 `@Character` 给**本镜长台词或正脸特写者**，另一人用逐字不变的外貌＋纯色服装锚点词配侧脸/背影，下一镜正反打再换实体。
2. **场景板链式锚定（Anchor Chain）**：同一房间的多机位切忌各跑一次独立文生图。先生成 1 张无人物广角主场景板，再以该主图作参考衍生反打板、桌边近景板；文件名带作品前缀（防 Flow 资产选择器按同名去重误选）。
3. **道具与动作防粘连**：
   - 道具单独出图须带尺度参照物（手或桌沿），否则容易放大失真。
   - 即将被拿起的物体不要在首帧紧贴玻璃/桌面表面（易粘连或复制出第二个），留出分离空隙。
   - 不要写“物体消失”，改为“放进抽屉并合上抽屉”等物理遮挡动作。
   - 不要让光线/目光“扫过/沿物体移动”（易诱发物体缩放或凭空组装），改写稳态光照并注明主体从第 1 帧起即完整可见。

## 四、工具链与安全执行约束（本机自动化参考）

当使用者明确授权以网页自动化方式驱动个人 Flow 账号时，优先选用成熟开源项目而非手写脆弱脚本：

- **`ffroliva/gflow-cli`**（Python CLI + MCP Server，MIT，支持 `omni-1.2` / `veo-lite` / `nano2` / `nano3`）：
  - **推荐安全配置**：显式强制可见浏览器 UI 模式（`GFLOW_CLI_TRANSPORT=ui_automation`、`GFLOW_CLI_BROWSER_VISIBILITY=headed`），避免无头直连 token 抓取或任何反检测补丁；设置 `--jitter 45-90` 与 `--max-credits` 硬上限；多账号用独立 `--profile` 隔离。
  - **首次登录与 macOS 钥匙串说明**：由使用者本人在可见 Chrome 窗口完成一次 `gflow auth login --browser chrome` 及视频上传条款确认；如遇 Google 安全验证或 CAPTCHA，立刻停止并交由使用者亲自处理，严禁尝试自动求解或绕过。macOS 上 Playwright 以 `--password-store=basic`（`--use-mock-keychain`）封存 Cookie，若需人工手动打开同一 profile 目录排障，启动 Chrome 时须附带 `--use-mock-keychain`，否则会误显未登录。
  - **多步保护与单会话常驻（macOS 必守）**：多镜头批量任务**严禁在循环里反复启停 `gflow video i2v` 子进程**（每条命令会反复拉起与关闭 Chrome，既干扰桌面焦点又浪费 6s 冷启）；必须经 `gflow movie run` 或直接复用单次 `async with FlowApiClient(...)` 持久会话 -- **只开一次移出屏幕外的后台浏览器跑完一整批，结束后统一关一次**。
  - **唯一首帧文件名防选择器冲突**：同一项目内多次上传若复用同名文件（如 `frame-v1.png`），Flow 资产选择器易撞名并报 `UiSelectorDriftError: Start chip did not bind`；每镜及每次返工前先复制为全局唯一文件名（如 `S04-v1.png`、`S04-v2.png`）。
  - **首帧一致与零积分回捞**：提示词必须逐项对照首帧实际构图、左右手持道具与已出现人物（含双人同框时的各自发色锚点），任何与首帧矛盾的动作都会诱发人物消失、突跳切镜或远景漂移；遇到提交后超时（`TransportTimeoutError` 但已发 `eb1hJf`/`jwpduf`）先通过项目 `Zzl0ze` 列表按上传首帧 `media_id` 零积分回捞已生成成片，未落盘再单镜补跑。
  - **风格化画面防误拦**：去除年龄/校园词后，部分二次元或运动服画面仍偶发 `PUBLIC_ERROR_MINOR` 误拦；在提示词首句显式标注 `2D cel-shaded anime animation of young adult ...` 可显著降低误判。
- **`ByteLandTechnology/flow-mcp`**（Rust 单二进制 + TypeScript MCP Server，MIT）：
  - 原生串行 `JobQueue` + 随机停顿（`FLOW_MCP_PAUSE=25,70`）+ 支持 Flow Agent 会话与自定义音色角色，适合按项目串行协作；使用前先用 `flow_status` 核对当前版本是否已开放目标模型（如 `omni-1.2`）。

## 五、发送前机检与返修速查

使用本 Skill 内置编译器与跨字段机检拦截 Flow 高频坑：

```sh
# 1. 编译 Flow I2V（支持 start/end frame，拦截年龄词/双引号/胶片齿孔词/误传实体）
python3 scripts/assemble_shot_requests.py <镜头表> --profile flow-i2v --lint --out <输出目录>
# 2. 编译 Flow R2V（支持 @Character + 多图参考上限校验 + 单人脸上限校验）
python3 scripts/assemble_shot_requests.py <镜头表> --profile flow-r2v --lint --out <输出目录>
# 3. 单独校验现有 Flow 提示词
python3 scripts/lint_video_prompt.py <镜头表或文本> --mode flow-r2v
```

高频失败分诊：

| 现象 | 真实根因 | 处理方式 |
|---|---|---|
| 连续拒生成或报 `PUBLIC_ERROR_MINOR` / `WireFormatError` | 含年龄/未成年人词、同传 ≥2 张人脸参考，或二次元/运动服画面触发未成年人误判 | 删净年龄词改中性/关系称谓、降为 1 张人脸参考；二次元画面首句显式声明 `2D cel-shaded anime animation of young adult ...` |
| `UiSelectorDriftError: Start chip did not bind` | 同项目内多次上传了同名首帧（如 `frame-v1.png`）导致资产选择器撞名 | 为每镜及每次返工赋予全局唯一文件名（`S04-v1.png` / `S04-v2.png`），并在提交前 0 积分重试一次 |
| `TransportTimeoutError`（日志见 `eb1hJf`/`jwpduf`） | 提交已被服务端受理并开始生成，但回包监听超时 | **禁盲目重提**；先查项目 `Zzl0ze` 列表按上传首帧 `media_id` 零积分回捞已完成成片 |
| 画面人物突然消失、切镜或道具换手 | 提示词漏写首帧已有前景人物，或左右手/朝向与首帧矛盾 | 先读首帧图核对每个人位置与左右手持物，提示词显式锚定全员发色与已有道具 |
| 画面边缘出现带齿孔的胶片黑条 | 提示词写了 `35mm` / `IMAX` / `film grain` | 删胶片格式词，改写 `full-frame 16:9 edge to edge, shallow depth of field` |
| 画面硬印奇怪英文字幕 | 对白加了双引号 `"..."` | 去双引号改为冒号 `A speaker says: ...` |
| 挂好的参考图没生效 | 选模型晚于挂参考，或误用 `veo-quality`（0 参考上限） | 先切 `omni-1.2` / `veo-lite` 再传参考 |
| 人物对脸但换衣服 | Flow 角色实体只锁脸不锁衣 | 每镜逐字重复纯色无印花服装锚点词 |
| 服务端 `upscale --scale 1080p` 长时间卡住无返回 | UI 自动化模式下服务端超分通道不稳定 | 直接消费 `720p` 成片并在本地以 FFmpeg `lanczos + unsharp` 升 1080p ＋ `-g 30 -keyint_min 30` |
| 返回 `PUBLIC_ERROR_UNUSUAL_ACTIVITY` | 单账号连续生成超 ~25–30 镜/小时触发风控冷静期（不扣积分） | **立刻硬中止**，冷静 30–60 分钟或切备用 profile，加大请求间隔至 60–120 秒 |

## 六、来源与证据边界

- Google Flow / Gemini Omni 官方能力与计费说明（2026-11 GA）。
- 开源社区实证与自动化工程设计：[ffroliva/gflow-cli](https://github.com/ffroliva/gflow-cli)（`ACCOUNT_SAFETY.md`、`FLOW_TIPS.md`、`CAPABILITIES.md`、`plugins/gflow/skills/video-production/`）、[ByteLandTechnology/flow-mcp](https://github.com/ByteLandTechnology/flow-mcp)。
- Blender 3D 骨架 + Gemini Omni 升华的创作者实践案例（`@niramayo2096` / `@kodama_aiojisan`，2026-11）。
- 以上均为上游公开文档与社区实测归纳，不构成第三方工具背书或零风控承诺；每条新业务线接入前均须以 1–3 镜小样实测校准过审率、耗时与画质。
