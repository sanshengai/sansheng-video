# 路线 B 专项 · 数理推导与 ManimGX 混血双引擎

> 适用场景：中学/大学数学、物理、化学推导讲解、几何作图、函数图像、3D 立体与矢量公式变形。通用 HyperFrames 壳层与音频管线见 [code-animation.md](code-animation.md)；交付与独立评审见 [delivery-and-qa.md](delivery-and-qa.md)。

## 一、双子路线选型

| 子路线 | 技术组合 | 适用场景 |
|---|---|---|
| **B1 · 纯前端轻量动画** | HyperFrames + SVG + `scripts/stem_kit.py` | 2D 平面几何、坐标系（`Plane2D`）、带 `data-term` 锚点的公式高亮与轻量数值验证 |
| **B2 · 混血双引擎（推荐复杂推导）** | **HyperFrames 外壳**（品牌/页眉/无边框高亮字幕/音轨）× **ManimGX 中央数学舞台**（矢量公式形变/3D 几何）+ 离线 KaTeX | 需要出版级 TeX 公式变换、复杂几何轨迹或 3D 旋转，同时保留自有品牌排版与精准音画同步 |

> 可选运行时依赖：ManimGX（Python 3.13+ 独立 venv，用户自装）与本地离线 KaTeX 均不捆绑，未启用时对主线完全静默。

## 二、学科排版规范

1. **上下标写 LaTeX，不写 Unicode 字符**：HTML、SVG、字幕与脚本中不直接写 `2²⁰²⁷`、`H₂O`、`v₀`、`x³` 等裸 Unicode 上下标（跨平台中文字体缺字回退会导致高低错位或方框），一律改写 LaTeX 并交 KaTeX / TeX 渲染。
2. **数理符号正斜体规范**：变量斜体（$x, t, v$），数学常量/单位/函数名/化学元素正体（$\mathrm{e}, \mathrm{d}x, \mathrm{sin}, \mathrm{m/s}, \mathrm{H_2O}$）。
3. **HTML/KaTeX 与转曲 SVG 版式预检**：外壳使用 HTML 或离线 KaTeX 排公式时，运行 `node scripts/audit_svg_dom_layout.mjs --html index.html --check-html-text --forbid-outlined-svg` 拦截 HTML 公式块互压、舞台越界与转曲无 `<text>` SVG（如 Typst 导出的轮廓字形无法做 DOM 碰撞检测，纯插画加 `data-svg-role="illustration"` 豁免）。
4. **去 PPT 化动效纪律**：画面随推理步骤生长（擦除旧中间量、形变保留同源项、几何辅助线与方程同步高亮），不堆砌整屏静态列表或与口播脱节的装饰旋转。

## 三、确定性工具链（`scripts/stem_hybrid_kit.py`）

```sh
# 1. 拦截 HTML/SVG/字幕中的裸 Unicode 上下标并给出 LaTeX 替换建议
python3 scripts/stem_hybrid_kit.py lint-unicode page.html subtitles.json

# 2. 将中英数混排文本拆分为离线 KaTeX token 供前端外壳渲染
python3 scripts/stem_hybrid_kit.py tokenize-math "当 x^2 + 1 = 0 时无实根"

# 3. 解析 manimgx inspect 几何日志，发现真实 2D 重叠或越界即非零退出阻断
python3 scripts/stem_hybrid_kit.py check-inspect inspect.log

# 4. 将 ManimGX 分幕 VFR 成片按目标时长转为恒定帧率 CFR 并无损拼接（超 0.35s 时长缺口直接报错，禁克隆尾帧凑秒）
python3 scripts/stem_hybrid_kit.py concat-acts acts.json --fps 30 --out stage_cfr.mp4

# 5. 校验偶数尺寸与视口边界后，把中央舞台叠轨进 HyperFrames 外壳并按交付档位一步直出（.wav 自动编 48kHz AAC）
python3 scripts/stem_hybrid_kit.py composite \
  --shell shell.mp4 --stage stage_cfr.mp4 --x 120 --y 160 --start 3.8 --end 282.8 \
  --audio mix.wav --profile speech --out final.mp4

# 6. 按角色无损微提速配音（保持原音高，消除偏慢拖沓感）
python3 scripts/stem_hybrid_kit.py tune-tempo host_line.wav -o host_tuned.wav --speed 1.10

# 7. 外部补写元数据后如需无损紧缩 faststart moov 索引，确保长成片 moov <= 512 KB
python3 scripts/stem_hybrid_kit.py compact-moov final.mp4 -o final.mp4 --chunk-us 500000
```

纯前端 B1 校验与组件生成直接调用 `scripts/stem_kit.py`。

## 四、ManimGX 0.1.x 实测深坑

1. **VFR 输出必转 CFR**：ManimGX 渲染出的分幕视频偶发可变帧率（VFR），直接拼接会造成后半段音画累计漂移；必须经 `stem_hybrid_kit.py concat-acts` 统一转恒定 30fps 后再叠轨。
2. **`TransformMatchingTex` 崩溃规避**：部分带复杂上下标或分组的公式在 0.1.x 下触发 `ghost_to` 空引用异常；遇到时改用显式 `TransformFromCopy` 或拆分前后两式局部变换。
3. **绝对时钟对齐**：每个分幕场景（`TimedScene`）按配音词级时间戳的绝对起点/终点编排，不累加相对 `wait()` 误差。
4. **交付接回主链**：`composite` 直接调用 `export_web_delivery` 参数一步产出合规成片 `final.mp4`，随后照常执行 [delivery-and-qa.md](delivery-and-qa.md) 的 `export_web_delivery.py --check-only`、`qa_delivery.py`、封面导出与干净上下文独立评审。
5. **后期写元数据后 `moov` 膨胀坑**：对 5--9 分钟 30fps 成片执行 `ffmpeg -c copy -movflags +faststart` 补写元数据标签时，若不指定 `-chunk_duration`，样本表碎片化易把 `moov` 撑过 512 KB 拖慢首帧秒开；`composite` 与 `compact-moov` 默认开启 `-chunk_duration 500000` 并保留 `-map_metadata 0`。

## 五、紧凑思维推演节奏与双人配音实战要点

面向中高阶数理推导与竞赛讲解，推荐采用**紧凑思维 SPA** 叙事结构，避免夸张口号或拖沓捧哏：

1. **六幕无剧透推演弧**：`① 静看条件 → ② 直觉试探 → ③ 破局落点 → ④ 深度推演 → ⑤ 变式迁移 → ⑥ 习惯沉淀`。第一幕只拆结构特征不剧透结论，第二幕展示自然试探而非故意造错或夸张红字惊叹，第五幕聚焦“怎么认出同构题”而非照搬步骤。
2. **聪明同伴人设与分角色微提速**：双人对话中的提问方定位为“基础扎实、只卡在关键跃迁”的思考者，删去简单算术问答与空洞附和；配音合成后可用 `stem_hybrid_kit.py tune-tempo` 对主讲与同伴分别做 `1.08--1.18×` 无损 `atempo` 节奏收紧，保持原音高与自然换气。
3. **几何单愿望构造**：画每条辅助线前先说出当前缺什么（例如“缺一个与已知角互补的等腰顶角”），再落下对应作图，杜绝“神秘天降辅助线”。
4. **配音前零历史独立盲审**：大批量合成配音与渲染动画前，用零上下文独立评审模型站在目标学习者视角盲读全稿，清零跳步、超纲符号或结论剧透等 P0 问题后再进入算力生产。
