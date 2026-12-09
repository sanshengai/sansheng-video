# 数理推导与图解动画（STEM 教学双子路线）

适用于数学、物理、化学等需要精确几何比例、函数坐标系、公式分步矢量变形、物理矢量联动或 3D 立体几何旋转截面的讲解视频。支持**两条按需选用的执行子路线**，共用同一套 `timeline.json` 时间源、混音与成片交付规范：

| 子路线 | 适用场景 | 渲染栈 | 特点 |
|---|---|---|---|
| **子路线 B1 · 纯前端轻量版**（默认，零新增依赖） | 单屏平面推导、简短知识卡、需与网页交互组件直连的场景 | HyperFrames 0.8.72 + GSAP 3.14.2 + `stem_kit.py`（可选工程内本地离线 KaTeX） | 零 Python 额外依赖；适合轻中度平面图解与单屏公式动画 |
| **子路线 B2 · 混血双引擎版**（可选增强，强烈推荐用于数理化系统课／竞赛题／立体几何） | 多步高密度公式逐项变形、动态表盘/受力/实验过程主角、3D 立体几何截面、几十集长系列批产 | **外层品牌与字幕壳**（HyperFrames + 本地离线 KaTeX）× **中层教学舞台**（独立 Python 3.13+ venv 中的 **ManimGX**，Rust+wgpu GPU 渲染）→ `stem_hybrid_kit.py` 无损叠轨 | 兼具「自由定制品牌外壳、无边框主题色 KaTeX 字幕、双角色头像、片头尾」与「ManimGX 出版级 Typst/LaTeX 公式、矢量逐项形变、10 秒内渲染整集、自带 2D 碰撞红框巡检、真 3D 旋转运镜」 |

---

## 一、数理化排版与去 PPT 化硬红线（B1 / B2 通用）

1. **严禁裸写 Unicode 上下标（硬闸门）**：禁止在 HTML、SVG、字幕或片头尾里直接写 `2²⁰²⁷`、`xⁿ`、`H₂O`、`v₀` 等 Unicode 上下标字符。`²/³` 位于 Latin-1 区而 `⁰/⁵/⁶/⁷/₀` 位于扩展区，在中文字体（如思源黑体）中缺字回退会导致同一指数内粗细高低错乱。
   - **正道**：字幕与外壳文字用 `stem_hybrid_kit.py tokenize-math` 拆出公式 token 后交**本地离线 KaTeX**（`npm install katex`）或 `stem_kit.py` 渲染；ManimGX 舞台全部用 `m.MathTex(...)` / `m.Typst(...)`。
   - **机检**：渲染前必跑 `python3 "$SKILL/scripts/stem_hybrid_kit.py" lint-unicode <html/json...>`，命中裸 Unicode 上下标直接返回 1 阻断。
2. **教材符号正斜体规范**：几何点、线段与平面名称用**正体**（如 `AD_1`、`\triangle ABC`、`\text{平面 }PAB`），代数标量与变量用**斜体**（如 `a, x, k, t`），物理单位与化学元素符号用**正体**（如 `\text{m/s}`、`\text{H}_2\text{O}`），避免 `AD_1` 被读成标量乘积 `a \cdot d_1`。
3. **6 条「去 PPT 化」教学动效纪律**：
   - **前 5 秒必动**：开篇抛题现场演出来，禁止静态大字标题干挂；
   - **拒绝整卡堆砌与空占位框**：只展示当前正在讲的这一步，讲完缩退让位或清场，绝不提前在屏幕留大片空框；
   - **每幕至少 1 个活的「过程动画主角」**：数论有可步进的同余表盘/数轴、几何有逐笔生长的辅助圆与角弧迁移、物理有实时随参滑块变化的受力/光路/轨迹、化学有可步进的粒子/装置，旁白说到哪图形动到哪；
   - **公式逐项演进**：用 `TransformFromCopy` / `ReplacementTransform` 或项级锚点逐项变形，并配连接箭头/贴框高亮交代「这一项怎么来的」；
   - **快慢节奏对比 + 高潮定格**：禁止全程匀速淡入——快节拍连步（`0.45–0.60 s`/步）与关键转折/结论爆发定格（涟漪/闪光 + 停留 `≥ 1.5–2.0 s`）交替；
   - **自动零碰撞巡检**：B1 走 `audit_svg_dom_layout.mjs`（HTML 贴框用 KaTeX `\htmlId` + `getBoundingClientRect()`，禁手写死像素坐标）；B2 走 `manimgx inspect` + `stem_hybrid_kit.py check-inspect`。

---

## 二、子路线 B2：HyperFrames 品牌外壳 × ManimGX 混血双引擎工作流

> **可选运行时声明**：ManimGX（代码 MIT，原生 wheel 含 x264 为 GPL-3.0-or-later，**产出的 MP4 视频无任何分发限制、可自由商用**）与 KaTeX（MIT）均为**按需由用户在工程/独立 venv 中自装的开源运行时**，本 Skill 不捆绑其二进制或源码；不使用混血路线时，主线流程完全零感知、不报错。

### 1. 环境准备（一次性，约 40 秒，不污染系统 Python / 无需安装 LaTeX）

```sh
# 独立 Python 3.13+ venv 安装 ManimGX（内置 Typst 公式排版 + Noto CJK 中文字体，零 LaTeX 安装）
uv venv --python 3.13 "$PROJECT/.venv-manimgx"
uv pip install --python "$PROJECT/.venv-manimgx/bin/python" manimgx

# 若外壳字幕/片头尾需要离线 KaTeX（推荐，零 CDN 依赖）
cd "$PROJECT" && npm install --save-exact katex
```

### 2. 两层无缝画布分工（以 1920×1080 横版为例）

- **外层 · 品牌与字幕壳（HyperFrames 渲染 `1920×1080`）**：
  - 承接片头、片尾、左上角品牌 Logo 与栏目标签、右上角分幕进度条、底部主持/追问双角色渐隐头像、**底部无边框悬浮主题色高亮字幕（内嵌离线 KaTeX 真公式）**、合规落款；
  - 正文区间将外层背景网格渐隐至 `opacity: 0`，露出与中央舞台**完全一致的纯色底（如暖纸 `#F9F8F2`）**，确保叠轨后视觉 100% 无框无缝；
  - 动态状态（字幕切换、说话人头像、步进条）统一挂在线性子补间的 `onUpdate` 纯函数上，保证冷启动 seek 零漏帧。
- **中层 · 纯数理教学舞台（ManimGX 渲染中央视口，例如 `1776×748`，居中偏移 `x=72, y=112`）**：
  - **按幕拆独立 `Scene` 类**（如 `Act1Hook`、`Act2Traps`……），单幕改错重渲仅需 1–3 秒；
  - 内置绝对时钟封装（`TimedScene` 累计每步 `run_time` 并 `wait_to(cue_t)`），保证每幕与真实配音块零累计漂移；
  - **实测避坑（ManimGX 0.1.x）**：
    1. `MathTex` 每个字符串参数必须是闭合合法的 TeX 片段（可用双花括号 `r"{{2}}^{ {{2027}} }"` 隔离可上色子项）；
    2. `TransformMatchingTex(..., key_map=...)` 在替换前后字形数量不等时可能触发底层 `ghost_to` `zip()` 长度异常，跨字形数公式变形统一改用显式逐项 **`TransformFromCopy` / `ReplacementTransform`**，稳定且可控性更高；
    3. 速率函数直接位于顶层包名（`m.ease_out_cubic`），无 `m.rate_functions` 子模块；
    4. ManimGX 为极致提速默认输出 **VFR 变帧率 MP4**（静态停留段跳帧），叠轨前**必须**经 `stem_hybrid_kit.py concat-acts` 统一转为精确时长 30fps CFR。

### 3. 四步命令行闭环（纯标准库脚本 `scripts/stem_hybrid_kit.py`）

```sh
# 1) 渲染各幕并过 ManimGX 2D 自动红框碰撞门禁（放行单笔画汉字高度提示，拦下一切真实重叠/越界）
"$PROJECT/.venv-manimgx/bin/manimgx" render "$PROJECT/acts.py" Act1Hook -r 1776x748 --fps 30 -o "$PROJECT/acts/Act1Hook.mp4" | tee "$PROJECT/acts/Act1Hook.log"
python3 "$SKILL/scripts/stem_hybrid_kit.py" check-inspect "$PROJECT/acts/Act1Hook.log"

# 2) 将各幕 VFR 片段按 timeline 精确时长转 30fps CFR 并无损拼成中央舞台视频
python3 "$SKILL/scripts/stem_hybrid_kit.py" concat-acts "$PROJECT/acts_manifest.json" \
  --work-dir "$PROJECT/acts_cfr" -o "$PROJECT/stage_body.mp4" --fps 30

# 3) 检查外层 HyperFrames HTML/字幕零裸 Unicode 上下标
python3 "$SKILL/scripts/stem_hybrid_kit.py" lint-unicode "$PROJECT/shell/index.html"

# 4) 将中央舞台无损叠轨到 HyperFrames 品牌外壳 + 混入已归一化的广播音轨
python3 "$SKILL/scripts/stem_hybrid_kit.py" composite \
  --shell "$PROJECT/shell.mp4" --stage "$PROJECT/stage_body.mp4" --audio "$PROJECT/audio.m4a" \
  --shell-size 1920x1080 --stage-size 1776x748 --offset 72,112 \
  --start 3.8 --end 282.8 -o "$PROJECT/final.mp4"
```

---

## 三、子路线 B1：纯 HyperFrames + `stem_kit.py` 四个核心机制

当项目选择纯前端轻量版（不启用 ManimGX）时，沿用以下标准机制：

| 教学表达问题 | 机制 | 实现方式 |
|---|---|---|
| 图动了但读数忘改、直角变歪 | **单变量同源求值** | 几何顶点、度量标注和公式实时读数由同一个纯函数 `renderAtTime(t)` 计算，禁止图形和数字各写一套独立补间 |
| 公式硬切难看清来龙去脉 | **项级锚点变形** | 用 `stem_kit.py formula` 给关键项打 `{term_id#role:expr}` 锚点（或本地离线 KaTeX `\htmlId`），移项跨等号时沿弧线平移并切换正负号，不整行闪烁替换 |
| 代数符号和图形对不上号 | **色彩代数绑定** | 同一变量或面积块在公式、图形和标注中锁死同一语义色（如 `role="a"` 青绿、`b` 琥珀、`c` 深靛），底色保持干净克制 |
| 动点轨迹在离线 seek 时错乱 | **预采样弧长路径** | 轨迹预先用 `svg_curve(..., traced=True)` 生成带 `pathLength="1000"` 的 `<path>`，用 `strokeDashoffset` 从 `1000 → 0` 揭示，不在回调里累积数组 |

### `stem_kit.py` 工具与出片前验算（纯 Python 标准库）

```sh
# 1. 导出离线公式样式与确定性时钟辅助脚本（纳入构建依赖）
python3 "$SKILL/scripts/stem_kit.py" emit-assets "$PROJECT/assets/stem"

# 2. 编译带项级锚点的离线公式 HTML（支持 \frac、\sqrt、上下标与常用符号，未知命令直接报错）
python3 "$SKILL/scripts/stem_kit.py" formula '{lhs:3x} {move#b:+ 5} = {rhs:17}' --id eq-step1

# 3. 出片前必跑数理事实与安全区闸门（有理数精确检验，不等价变形或越界直接返回 1）
python3 "$SKILL/scripts/stem_kit.py" verify "$PROJECT/stem-spec.json"
```

在生成脚本中也可直接 `import stem_kit` 调用 `Plane2D.create(..., equal_aspect=True)` 及 `svg_axes` / `svg_curve` / `svg_polygon` / `svg_right_angle` / `svg_dimension_segment` / `svg_vector_arrow`。手写白板草图笔画仍可用 `scripts/geometry_strokes.py`。

### HyperFrames 离线求值防坑

- **严禁把动态状态挂在根时间线的 `gsap.timeline({ onUpdate })` 上**：HyperFrames 渲染时调用单参数 `tl.seek(ts)`，GSAP 默认 `suppressEvents=true` 会跳过根时间线回调，导致数字读数与动态图形在成片里全程冻结。动态求值一律使用 `StemRuntime.bindClock(tl, duration, renderAtTime)`（内部以全片线性子补间的 `onUpdate` 驱动，`tl.seek(ts)` 正向、逆向、冷启动均必触发）。
- **`renderAtTime(t)` 必须是 `t` 的纯函数**：不读取上一帧 DOM 文本累加，不使用 `Math.random()` 或 `Date.now()`；修改后必须通过 `check_timeline_seek.py` 的正向／逆向／冷启动同帧哈希核验。
- **把生成的 `stem-math.css`、`stem-runtime.js`、`stem-spec.json`（及工程内 KaTeX 资产）纳入工程记录**：一并传给 `production_timeline.py export --dependency`，避免改了公式样式却复用旧构建回执。

---

## 四、横竖双画幅与认知节奏

- **横竖同源、分别构图**：同一份 `stem-spec.json` 与 `timeline.json` 事件可同时驱动竖版与横版，但几何舞台按画幅分别给 `viewport`（竖版常采用上图形舞台 + 下公式推导区；横版常采用左公式推导 + 右动态模型或双栏分置），绝不把竖版画面整体拉伸或硬裁成横版。
- **每步变形留够认知停留**：代数移项、合并同类项、系数化为 1 或几何割补落定后，在时间线 `reads` 中声明公式与关键结论的稳定停留窗口（完整显现后至少停留 `1.5–2.2 s`，长式按[数字默认值](craft-defaults.md)公式顺延），不连续快切式子让观众追赶。
- **主持角色服务推导焦点**：复杂几何辅助线生长或多步公式变形期间，主持角色退为画外音或角落静帧渐隐头像，不在图形与公式正上方做大幅肢体动作；抛出问题与收束结论时再回主画面（衔接规则见[知识解释与系列表达](knowledge-explainers.md)）。
