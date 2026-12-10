# 路线 B 专项 · 数理推导与 ManimGX 混血双引擎

> 适用场景：中学/大学数学、物理、化学推导讲解、几何作图、函数图像、3D 立体与矢量公式变形。通用 HyperFrames 壳层与音频管线见 [code-animation.md](code-animation.md)；交付与独立评审见 [delivery-and-qa.md](delivery-and-qa.md)。

## 一、双子路线选型

| 子路线 | 技术组合 | 适用场景 |
|---|---|---|
| **B1 · 纯前端轻量动画** | HyperFrames + SVG + `scripts/stem_kit.py` | 2D 平面几何、坐标系（`Plane2D`）、带 `data-term` 锚点的公式高亮与轻量数值验证 |
| **B2 · 混血双引擎（推荐复杂推导）** | **HyperFrames 外壳**（品牌/页眉/无边框高亮字幕/音轨）× **ManimGX 中央数学舞台**（矢量公式形变/3D 几何）+ 离线 KaTeX | 需要出版级 TeX 公式变换、复杂几何轨迹或 3D 旋转，同时保留自有品牌排版与精准音画同步 |

> 可选运行时依赖：ManimGX（Python 3.13+ 独立 venv，用户自装）与本地离线 KaTeX 均不捆绑，未启用时对主线完全静默。

## 二、硬红线与学科排版规范

1. **严禁裸写 Unicode 上下标**：HTML、SVG、字幕与脚本中禁止直接写 `2²⁰²⁷`、`H₂O`、`v₀`、`x³` 等裸 Unicode 上下标（跨平台中文字体缺字回退会导致高低错位或方框），一律改写 LaTeX 并交 KaTeX / TeX 渲染。
2. **数理符号正斜体规范**：变量斜体（$x, t, v$），数学常量/单位/函数名/化学元素正体（$\mathrm{e}, \mathrm{d}x, \mathrm{sin}, \mathrm{m/s}, \mathrm{H_2O}$）。
3. **去 PPT 化动效纪律**：画面随推理步骤生长（擦除旧中间量、形变保留同源项、几何辅助线与方程同步高亮），不堆砌整屏静态列表或与口播脱节的装饰旋转。

## 三、确定性工具链（`scripts/stem_hybrid_kit.py`）

```sh
# 1. 拦截 HTML/SVG/字幕中的裸 Unicode 上下标并给出 LaTeX 替换建议
python3 scripts/stem_hybrid_kit.py lint-unicode page.html subtitles.json

# 2. 将中英数混排文本拆分为离线 KaTeX token 供前端外壳渲染
python3 scripts/stem_hybrid_kit.py tokenize-math "当 x^2 + 1 = 0 时无实根"

# 3. 解析 manimgx inspect 几何日志，发现真实 2D 重叠或越界即非零退出阻断
python3 scripts/stem_hybrid_kit.py check-inspect inspect.log

# 4. 将 ManimGX 分幕 VFR 成片按目标时长转为恒定帧率 CFR 并无损拼接
python3 scripts/stem_hybrid_kit.py concat-acts acts.json --fps 30 --out stage_cfr.mp4

# 5. 校验偶数尺寸与视口边界后，把中央舞台无损叠轨进 HyperFrames 外壳与最终音轨
python3 scripts/stem_hybrid_kit.py composite \
  --shell shell.mp4 --stage stage_cfr.mp4 --x 120 --y 160 --audio mix.wav --out master.mp4
```

纯前端 B1 校验与组件生成直接调用 `scripts/stem_kit.py`。

## 四、ManimGX 0.1.x 实测深坑

1. **VFR 输出必转 CFR**：ManimGX 渲染出的分幕视频偶发可变帧率（VFR），直接拼接会造成后半段音画累计漂移；必须经 `stem_hybrid_kit.py concat-acts` 统一转恒定 30fps 后再叠轨。
2. **`TransformMatchingTex` 崩溃规避**：部分带复杂上下标或分组的公式在 0.1.x 下触发 `ghost_to` 空引用异常；遇到时改用显式 `TransformFromCopy` 或拆分前后两式局部变换。
3. **绝对时钟对齐**：每个分幕场景（`TimedScene`）按配音词级时间戳的绝对起点/终点编排，不累加相对 `wait()` 误差。
4. **交付接回主链**：`composite` 产出 `master.mp4` 后，照常执行 [delivery-and-qa.md](delivery-and-qa.md) 的 `qa_delivery.py`、流媒体导出、封面导出与干净上下文独立评审。
