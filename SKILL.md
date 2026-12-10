---
name: sansheng-video
description: 制作或修改视频：宣传片、知识/数理/代码动画、AI 生成短片与参考片复刻换品、真人口播与录屏剪辑、配音配乐字幕、封面与流媒体成片交付。仅拆解研究他人成片交分析类 Skill，纯静图交图像类 Skill。
metadata:
  author: sanshengai
  version: "2.14.0"
  compatibility: Python >=3.10, Node >=22, FFmpeg and HyperFrames 0.8.72; optional Playwright for browser checks, NumPy/Pillow for delivery QA, ManimGX/KaTeX for hybrid STEM
---

# Video · 单入口视频制作内核

> **总哲学：铁血卡终态，松绑中间过程。** 本 Skill 只规定清晰的分流路由、模型猜不到的真实平台/工程深坑，以及人眼盯不住的确定性代码门禁；不替前沿大模型微操构图、文风或常识性创意。**每条任务只进 1 条主线，只读对应手册（最多 2 跳），绝不把代码动画与 AI 视频的规则混用。**

## 第一步：配置与三线路由

1. **读可选 Profile**：每次新会话或接手旧工程，先在 Skill 根目录执行 `python3 setup.py --show-profile`。返回配置时，按其 `root` 读取 `context_file`（涉及素材库时再读 `media_library.usage`）；未配置时使用项目自选中性视觉。
2. **三选一进主线**（只读对应行文件，其余不要加载）：

| 主线 | 适用场景 | 必读手册（最多 2 份） | 按需专项 |
|---|---|---|---|
| **路线 A · AI 生成视频** | 逐镜短片、动漫短剧、绘本/历史动画、参考片复刻与换品换人（Google Flow / Muse / Grok / Seedance / 可灵 / Veo / Sora 等） | [ai-video.md](references/ai-video.md)、[ai-adapters.md](references/ai-adapters.md) | 复刻与局部元素替换加读 [remake-swap.md](references/remake-swap.md) |
| **路线 B · 代码与数理动画** | 文章/课程转视频、产品宣传片、真实网页演示、数理化公式与几何动画 | [code-animation.md](references/code-animation.md) | 数理推导与 ManimGX 混血双引擎加读 [stem-animation.md](references/stem-animation.md) |
| **路线 C · 真实媒体剪辑** | 真人口播、录屏演示、实拍 B-roll 剪辑、补音、调色与多画幅改版 | [media-edl.md](references/media-edl.md) | — |

3. **共享正交底座（仅在对应阶段按需读取，单真源零重复）**：
   - 制作单模板与全包唯一数字标准（帧率 / 响度 / 安全区 / 读速 / 转场）→ [standards.md](references/standards.md)
   - 声音分工、Profile 素材库、在线 CC 音效/素材与便携 TTS CLI → [audio-and-media.md](references/audio-and-media.md)
   - 封面、在线流媒体导出、浅层打包与干净上下文独立评审 → [delivery-and-qa.md](references/delivery-and-qa.md)

4. **入口裁剪**：局部修改只动受影响阶段与交付核验，沿用原引擎和约定不重选风格；单做素材/首帧/字幕不启动全链；执行相对路径脚本时显式以 Skill 根为工作目录。内容事实裁决与课程/栏目设定由调用方提供。

## 五条全局铁律（全包只写这一次）

1. **事实与诚实边界**：不编造事实、数据或界面状态；AI 生成画面不冒充实拍证据，模拟界面标明示意。机器检查只证明技术项，绝不替代真实视听与作者认可；未试听如实标「待验」，不代填人工批准。
2. **授权与零偷换**：不自动安装 latest、不未经授权调用付费接口或对外上传/发布；外部生图、配音、搜索工具按宿主与 profile 路由，缺件明说不静默降级或用静态卡片冒充动态成片。
3. **单一时间源**：路线 B 以 `timeline.json` 为唯一真源，路线 C 以 EDL JSON 为唯一真源；改动时间数据必须重建下游派生产物，严禁手改衍生文件；修订产出新文件名并保留旧版。
4. **声音有明确决定**：每镜/每段必须明确「保留原声 / 补素材 / 有意留白」，空计划不算决定；禁无授权 NC/ND/SA 音效，CC BY 必须记入 `ATTRIBUTION.md`；录屏交付前必检脱敏。
5. **跨 Skill 清晰分工**：纯静图与视频首帧静图交图像生成 Skill（本 Skill 只约定中性画面契约，不另开生图通道）；仅拉片拆解他人视频交视频分析 Skill；社媒分发交分发 Skill（经中性 `publish-manifest.json` 交接）。

## 分路线终态门禁（交付前逐项有证据）

| 终态检查 | 适用路线 | 确定性证据 / 工具 |
|---|---|---|
| 完整解码，画幅、帧率、时长、音轨与制作单一致 | 全部 | `ffprobe` / 渲染回执 |
| 成片响度在平台目标 ±1 LU 内，真峰值 ≤ −1.0 dBTP | 全部 | `qa_delivery.py` |
| 首帧完整构图；需发布成片随本集一次产出在线播放版与横竖 WebP 封面 | 全部（发布片） | `export_web_delivery.py --check-only`、`export_covers.py --check-only` |
| 路线 A 提示词零硬错、单镜无切镜/塌陷、跨镜视觉连续 | 路线 A | `lint_video_prompt.py`、`audit_clip_stability.py`、抽帧联系表 |
| 路线 B 唯一时间源合法、可读性与 DOM/SVG 几何无碰撞、声音全部入轨 | 路线 B | `production_timeline.py validate`、`check_readability.py`、`audit_svg_dom_layout.mjs`、`render_production.py` |
| 路线 C EDL 合法、拼接流兼容、局部修订未污染非修改区间 | 路线 C | `validate_edl.py`、`check_merge_compat.py`、`compare_frames.py` |
| 干净上下文独立评审（先看联系表复述再对制作单）与如实交付报告 | 全部（成片） | [delivery-and-qa.md](references/delivery-and-qa.md) |
