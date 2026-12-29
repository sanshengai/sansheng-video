# 路线 B 专项 · 段落级科普图解导演法与单舞台原语

讲解停顿、箭头和数值变化先看是否需要声音。需要时把真实落点列入[共用声音清单](audio-and-media.md)，同一动作可给多个时间，先查库再决定是否补做。

> 适用场景：机制科普、系统流转、因果对比、白板推导与数据故事动画。精确公式变形、几何证明与 3D 数学舞台仍交 [stem-animation.md](stem-animation.md)（ManimGX）；静态单图交图示/图像类 Skill，本手册只管随时间演进的动态舞台；跨段落及图解↔AI 实景衔接见 [transitions.md](transitions.md)。

## 一、核心范式：以「段落舞台」取代「单句幻灯片」

1. **段落五问（动笔先落 Reads Sheet）**：① 本段要观众独立复述哪一条因果？② 哪一个核心物件贯穿全段承载状态变化？③ 先用 75%–82% 安全画幅建立全貌（Establish），再推向哪处局部？④ 每一拍（Beat）台上唯一新增或变化的是什么（每拍 1 读，`min_hold ≥ 0.8s`）？⑤ 段尾哪个携带物（Carrier）把视线交给下一段？
2. **持续单舞台（One Stage per Arc）**：连续解释同一因果链的 2–5 句口播（建议 15–40 秒）共享同一个持久舞台，底部字幕随句切换，**同段舞台内不整屏切页、不轮换 PPT 划像转场**；插播实拍/AI 镜后返回同舞台时揭开上层保留原态。
3. **五步因果披露序**：`① 空间容器/坐标锚点 → ② 核心实体节点 → ③ 有向连线（描完瞬间才挂箭头）→ ④ 数值与简洁标签（≤5 处同屏活跃）→ ⑤ 流动传递 + 到达响应 / 聚光重构图`。开场就摆出整张终态图，观众不知道先看哪；`输入 / 过程 / 输出` 这类占位词没有信息，换成具体名称。

## 二、四大知识拓扑视觉语法路由

| 知识拓扑 | 推荐母版 | 核心构图与动效手法 |
|---|---|---|
| 实体身份、证据分拣与正误对比 | **纸艺编辑剧场** (`paper_editorial`) | 浅底清晰卡片、`stepEase(12fps)` 定格律动叠 30fps 平滑相机、荧光扫刷、手绘圈注、状态芯片翻转、错项打叉划除 |
| 系统管线、信号路由与分层结构 | **空间系统剖面** (`spatial_system`) | 横截面腔室或纯 2D SVG 30° 等距立体（画家序顶亮/左中/右暗）、延迟箭头连线、因果粒子流与到达扩散环、局推全景回拉 |
| 逻辑推导与常见直觉证伪 | **手绘白板推导** (`ink_whiteboard`) | 先描轮廓后填色（`outline_then_fill`）、局部插图组 3-seed 12fps 墨线微沸（挂到全屏根 SVG 会整屏抖）、先画错误直觉再打叉擦除立正解 |
| 数量级悬殊与趋势演化 | **量级尺度与数据故事** (`scale_data_story`) | 扁平几何 + 单侧新月暗面与柔晕、真实比例尺度缩放、同值柱→折线形变（限有序自变量）、意外峰值处平滑重标定 `yMax(t)` |

## 三、运动纪律、Focus+Context 与因果反事实不变量

1. **两级 Focus+Context（顺序占位）**：仍承担空间参照的语境元素可压暗——纯图形可至 `0.28–0.35`，**含文字元素不透明度不得低于背景实算 3:1 对比度下限**（调用 `explainer_kit.min_text_alpha(ink, ground, 3.0)`）；已完成使命的死分支用 `autoAlpha: 0` 彻底退场腾空区域，不留残影垫底。
2. **因果先后与持续运动**：效果在致因抵达那一帧才启动；阻断或关闭时载体停在闸前，下游不提前动，否则因果就讲反了（`lint-plan` 会查）。没有含义的呼吸、漂浮和辉光会抢注意力，省掉；持续运动（`flow`）用 `means` 写明代表什么过程；高潮前 `0.3–0.75s` 静停用 `hold(reason)` 显式标注；持续舞台内超过 `3.5–3.8s` 无离散语义事件且无 `hold` 视为死水。
3. **物理质感**：入场 `≤0.8s`（`power3.out` / `expo.out`），知识片里 `bounce/elastic` 显得轻浮，要用弹簧全片一次就够；同位置换字错开时间（旧字 `0.12s` 退场 → `0.07s` 间隔 → 新字 `0.24s` 进场）防黑影叠字；位移或变形留 `0.18` 虚线幽灵原位轮廓（`ghost_origin`）；多阶段复合位移用内外双层 `<g>` 以 39% 速度重叠衔接。

## 四、检查工具与浏览器渲染

```sh
# 1. 导出零依赖确定性前端运行时 explainer-kit.js（仅依赖本地 GSAP core）
python3 scripts/explainer_kit.py emit --out derived/

# 2. 校验段落舞台计划（双向句覆盖、连线先 draw、未来泄露、占位词、文字对比度、阻断因果）
python3 scripts/explainer_kit.py lint-plan stage-plan.json --cues words.json

# 3. 多节拍时间采样 DOM/SVG 版式、字幕安全区（y<=0.86H）与死水窗口审计（含 HTML/KaTeX 文字时加 --check-html-text --forbid-outlined-svg）
node scripts/audit_svg_dom_layout.mjs --html index.html --sample-times auto --explainer-gates --check-html-text
```

- **浏览器确定性与防糊字**：`EX.bindClock()` 双模 Seek 时钟、`will-change: transform` 糊字与 `immediateRender: false` 的处理见 [code-animation.md](code-animation.md) 第二节（不重复维护）；隐藏态字体须先 `document.fonts.load()` 并锁 `font-optical-sizing: none`，同一 SVG `<g>` 多阶段变换用嵌套包装组防 `svgOrigin` 漂移，有向连线在描边结束瞬间才挂 `marker-end`。
