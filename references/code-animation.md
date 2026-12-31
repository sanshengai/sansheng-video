# 路线 B · 代码动画、宣传片与 HyperFrames 执行契约

用[共用声音清单](audio-and-media.md)的 `resolve --audio-only` 查库。原生时间线使用选定文件和哈希，按实际落点验证。已有画面需补声时用 `svideo.py mix --parent-receipt`，同一声音只走一次混音。

> 适用场景：文章/课程转视频、产品宣传片、真实网页演示、数据与结构图解动画。非公式类段落级科普图解与单舞台原语加读 [explainer-motion.md](explainer-motion.md)；数理化公式与 ManimGX 混血双引擎加读 [stem-animation.md](stem-animation.md)；数字标准（帧率/响度/安全区/读速）见 [standards.md](standards.md)。

## 一、运行环境与单一时间源管线

固定 HTML 渲染器为 **HyperFrames 0.8.72** + GSAP（需 Node >= 22；本 Skill 不自动下载运行时，首次检查运行 `python3 setup.py --check --runtime <hyperframes目录> --browser <chromium路径>`）。

本页 HTML 渲染入口（`scripts/render_production.py`）只收 **30fps**；进入 `24fps` 叙事片的外部 3D 镜头在外部按 `24fps` 渲成成品片段后，再作为素材进入时间线（帧率口径见 [standards.md](standards.md)）。

通用图解与系列出片用[系列制作](series.md)。以下为定制工程的原生入口。在 Skill 根调用脚本并将工程路径指向实际文件。时间线为唯一时间源。旁白、音效与混音命令只在用到时执行。

```sh
# 先导入真实旁白分段证据，再在时间线引用
python3 scripts/production_narration.py import --record record.json --audio narration.wav --out evidence.json
python3 scripts/production_timeline.py validate timeline.json
python3 scripts/check_readability.py timeline.json --brief brief.md --strict-alignment

# 把 HTML、所有本地脚本、声音文件与素材锁逐一列为依赖
python3 scripts/production_timeline.py export timeline.json derived/ --dependency index.html
# 有音效时用实际素材锁注入，随后带完整依赖重导出并加 --refresh
python3 scripts/generate_sfx_tags.py index.html --manifest "$SFX_LOCK" --cues derived/sound-cues.json --apply
node scripts/audit_svg_dom_layout.mjs --html index.html --stage-selector .stage
python3 scripts/render_production.py render --project . --source timeline.json --runtime "$HF" --browser "$CHROME" --output render.mp4 --quality high
# 需要后期混音时指定真实输入和人声区间
python3 scripts/mix_production_audio.py --video render.mp4 --narration narration.wav --music music.wav --intervals intervals.json --output final.mp4
```

局部修订支持两种粒度：
- **短片整片抽帧核验**：分别对新旧工程运行 `python3 scripts/check_timeline_seek.py index.html --out new_dir --browser "$CHROME" --times 0,1,3,5 --root main --size 1280x720`，再用 `python3 scripts/compare_frames.py old_dir new_dir --scope 1-3` 核验范围外帧一致。
- **长片局部帧窗口无损重渲（省 ~85% 渲染帧，免重混音轨）**：当 3--6 分钟混编长片仅修改局部几个背景镜头或卡片（总时长与旁白混音未变）时，只渲染受影响区间 `[f_a, f_b)`（对应 `[t_a, t_b]`）并回拼原母版：
  1. **代理根时钟（禁 `outer.add(origTl, -t_a)`）**：GSAP `Timeline.add(child, -t_a)` 会把负数解释为相对父时间轴尾端回退 `"-=t_a"` 导致时序错乱；须注入轻量代理对象 `__winTl`（`duration: () => t_b - t_a`，并在 `seek(lt)` 内直接调用 `__origTl.seek(t_a + lt, false)`）。
  2. **卸载窗外 `<video>` 节点（禁仅删 `src`）**：HyperFrames 首帧前 `waitForVideosReady()` 会枚举全部 `<video>` 等待 `readyState >= 2`；仅剥离 `src` 留空 `<video>` 会永久挂死，须将 `[t_a - 0.5, t_b + 0.5]` 窗外的 `<video>` 替换为同 `id` 的 `<div id="..." style="display:none"></div>`。
  3. **两步保帧无损回拼**：第一步用 `-vf select='between(n,...)',setpts=PTS-STARTPTS` 拼接原母版未改帧段与新渲染窗口为纯视频轨，校验总帧数与原母版严格相等且接缝帧差 `< 0.5/255`；第二步以 `-map 0:v:0 -map 1:a:0 -c:v copy -c:a copy` 无损复刻原母版音轨。

## 二、渲染与合成确定性准则（模型难以自行猜中）

1. **HyperFrames `tl.seek(ts)` 跳过根时间轴 `onUpdate`**：渲染器逐帧定位只精确求值 GSAP 子补间，且静默 `tl.seek(ts)` 默认抑制事件回调。任何随时间连续演算的 Canvas/SVG 动画（波形、粒子、计数器、弹簧相机），使用 JS 对象属性 `setter` 驱动的线性子补间（`EX.bindClock()`：`tl.to(driver, { t: total, duration: total, ease: "none", lazy: false }, 0)`），在渲染与版式审计下均 100% 同步求值。
2. **缩放容器禁写 `will-change: transform`，静图缓推走 CSS 浮点矩阵**：被虚拟摄像机放大的 SVG/DOM 容器切勿挂 `will-change: transform`（否则无头 Chromium 按 1× 位图缓存再拉伸导致矢量发糊）；多拍复用元素后续 `fromTo` 必设 `immediateRender: false`。静态照片/插画的 Ken Burns 缓推直接输出高分洁净 PNG，在浏览器合成层用 CSS 浮点 `transform: scale()` / `translate3d()` 亚像素推进，**禁用 FFmpeg `zoompan`**（整数像素步进会产生肉眼可见的阶梯抖动，被 `qa_motion.py` `ZOOMPAN_STAIRCASE_JITTER` 硬拦截）。
3. **FFmpeg 裁切禁 `trim=start_frame=`**：多画幅改版或二次裁切时，时间基（timebase）变化会让 `trim=start_frame=` 静默失效或错帧；一律改用秒级 `trim=start=<s1>:end=<s2>,setpts=PTS-STARTPTS` 并核对首帧偏差。
4. **FFmpeg 禁 `-frames:v` 与 `-c:a copy` 同用**：视频按帧数硬截断时流拷贝音频会截断尾 AAC 包引发播放爆音或时长漂移；改用 `-t <seconds>` 或明确重新编码对齐音画（`-shortest`）。
5. **跨画幅改版保结构**：横转竖不是硬裁切左右，而是把舞台重排进 [standards.md](standards.md) 的竖屏安全区（`x 120–940`, `y 250–1500`, 字幕 `y ≤ 1600`）；字幕卡片底座保持常驻壳层，仅换内部文字避免卡片闪烁跳动。
6. **内联 GSAP 语法前置校验**：生成 HTML 后顺手抽提内联 `<script>` 跑 `node --check`，防止语法错静默导致全片动画停在第 0 帧。
7. **高帧率防 Seek 冻结**：嵌进 HyperFrames 的本地背景 `<video>` 资产务必重编码为 1 秒关键帧（30fps 下 `-r 30 -g 30 -keyint_min 30 -movflags +faststart`），消除渲染期稀疏关键帧告警与画面卡死。
8. **Python / Canvas 命令式逐帧图版前置钩子**：不用浏览器 DOM、改由 Python（Pillow/OpenCV/NumPy）按进度 `u` 逐帧绘入帧缓冲时，编码前调用 `render_overlay.audit_frame_renderer(fn)` 采样 `u=(0.25,0.60,0.90)`，硬拦截同帧文字包围盒重叠、循环缩进重复叠绘、`@lru_cache` 底图原地写脏与距边 `<16px` 贴边。

## 三、产品宣传片与真实网页演示工具链

做产品宣传片或真实网页功能演示时，坚持**先真实画面与证据、后提炼口播**，不靠空洞概念词撑时长：

- **宣传片入口**：`python3 scripts/promotion.py` 解析制作单并串联 `production_timeline.py` 与 `web_walkthrough.py`。
- **真实网页采证**：用 `node scripts/capture_web_state.mjs` 抓取真实状态截图，经 `python3 scripts/web_walkthrough.py` 核验状态覆盖与操作路径；录屏/截图必须先脱敏账号、令牌与通知，模拟 UI 明确标注「示意」。
- **品牌与素材锁**：用 `python3 scripts/brand_assets.py` 解析 `profile.json` 的深/浅底原版 Logo 变体（禁重绘或私裁标识）；多候选图/片先用 `scripts/select_assets.py` + `scripts/selection_preview.py` 出联系表定稿并写锁，再入片。
