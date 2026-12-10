# 路线 B · 代码动画、宣传片与 HyperFrames 执行契约

> 适用场景：文章/课程转视频、产品宣传片、真实网页演示、数据与结构图解动画。数理化公式与 ManimGX 混血双引擎加读 [stem-animation.md](stem-animation.md)；数字标准（帧率/响度/安全区/读速）见 [standards.md](standards.md)。

## 一、运行环境与单一时间源管线

固定 HTML 渲染器为 **HyperFrames 0.8.72** + GSAP（需 Node >= 22；本 Skill 不自动下载运行时，首次检查运行 `python3 setup.py --check --runtime <hyperframes目录> --browser <chromium路径>`）。

标准数据流以 `timeline.json` 为唯一真源（最小示例见 `examples/timeline.json`）：

```sh
# 1. 校验唯一时间源并导出派生事件 / 字幕 SRT / 音效触发清单
python3 scripts/production_timeline.py validate timeline.json
python3 scripts/production_timeline.py export timeline.json --out derived/

# 2. 按真实旁白音轨回写分段时长与锚点
python3 scripts/production_narration.py timeline.json --audio narration/

# 3. 场景声音决策、听审页与自动注入 <audio data-sfx-auto="1">
python3 scripts/production_sound.py timeline.json --out derived/sound-plan.json
python3 scripts/generate_sfx_tags.py index.html --manifest derived/production-build.json --cues derived/sound-cues.json --apply

# 4. 可读性与浏览器 DOM/SVG 几何碰撞预检（开渲前必过）
python3 scripts/check_readability.py timeline.json --brief brief.md [--strict-alignment]
node scripts/audit_svg_dom_layout.mjs --html index.html [--stage-selector .stage] [--max-stage-height 810]

# 5. 受管渲染（含陈旧输入拦阻与 sound_wiring 核验）与双轨混音
python3 scripts/render_production.py <project_dir> --out render.mp4
python3 scripts/mix_production_audio.py render.mp4 --timeline timeline.json --out final.mp4
```

可选确定性检验：
- 渲染回放稳定性（前向/反向/冷跳转帧哈希一致）：`python3 scripts/check_timeline_seek.py index.html`
- 局部改版无污染证明（非修改区间像素一致）：`python3 scripts/compare_frames.py old_dir/ new_dir/`

## 二、高杠杆工程深坑（模型难以自行猜中）

1. **HyperFrames `tl.seek(ts)` 跳过根时间轴 `onUpdate`**：渲染器逐帧定位只精确求值 GSAP 子补间，不会可靠触发根 timeline 的 `onUpdate` 回调。任何需要随时间连续演算的 Canvas/SVG 动画（波形、粒子、计数器），务必挂在一条覆盖全长的线性子补间（`tl.to(state, { p: 1, duration: total, ease: "none", onUpdate: draw }, 0)`）上。
2. **FFmpeg 裁切禁 `trim=start_frame=`**：多画幅改版或二次裁切时，时间基（timebase）变化会让 `trim=start_frame=` 静默失效或错帧；一律改用秒级 `trim=start=<s1>:end=<s2>,setpts=PTS-STARTPTS` 并核对首帧偏差。
3. **FFmpeg 禁 `-frames:v` 与 `-c:a copy` 同用**：视频按帧数硬截断时流拷贝音频会截断尾 AAC 包引发播放爆音或时长漂移；改用 `-t <seconds>` 或明确重新编码对齐音画（`-shortest`）。
4. **跨画幅改版保结构**：横转竖不是硬裁切左右，而是把舞台重排进 [standards.md](standards.md) 的竖屏安全区（`x 120–940`, `y 250–1500`, 字幕 `y ≤ 1600`）；字幕卡片底座保持常驻壳层，仅换内部文字避免卡片闪烁跳动。
5. **内联 GSAP 语法前置校验**：生成 HTML 后顺手抽提内联 `<script>` 跑 `node --check`，防止语法错静默导致全片动画停在第 0 帧。
6. **高帧率防 Seek 冻结**：嵌进 HyperFrames 的本地背景 `<video>` 资产务必重编码为 1 秒关键帧（30fps 下 `-r 30 -g 30 -keyint_min 30 -movflags +faststart`），消除渲染期稀疏关键帧告警与画面卡死。

## 三、产品宣传片与真实网页演示工具链

做产品宣传片或真实网页功能演示时，坚持**先真实画面与证据、后提炼口播**，不靠空洞概念词撑时长：

- **宣传片入口**：`python3 scripts/promotion.py` 解析制作单并串联 `production_timeline.py` 与 `web_walkthrough.py`。
- **真实网页采证**：用 `node scripts/capture_web_state.mjs` 抓取真实状态截图，经 `python3 scripts/web_walkthrough.py` 核验状态覆盖与操作路径；录屏/截图必须先脱敏账号、令牌与通知，模拟 UI 明确标注「示意」。
- **品牌与素材锁**：用 `python3 scripts/brand_assets.py` 解析 `profile.json` 的深/浅底原版 Logo 变体（禁重绘或私裁标识）；多候选图/片先用 `scripts/select_assets.py` + `scripts/selection_preview.py` 出联系表定稿并写锁，再入片。
