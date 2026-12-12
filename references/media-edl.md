# 路线 C · 真实媒体剪辑与 EDL JSON 协议

> 适用场景：真人口播、软件录屏、实拍 B-roll 剪辑、补音降噪、调色与多画幅改版。唯一数字标准（响度/帧率/安全区）见 [standards.md](standards.md)；声音素材见 [audio-and-media.md](audio-and-media.md)；交付与独立评审见 [delivery-and-qa.md](delivery-and-qa.md)。

## 一、核心原则与操作流

1. **先脱敏，再剪辑**：软件录屏与桌面实拍在入剪前逐帧检查账号名、通知弹窗、邮箱、密钥令牌与无关标签页，命中即裁切/打码或重录。
2. **保留好原声，不画蛇添足**：实拍/口播原声清晰可用时直接保留并按 [standards.md](standards.md) 做两遍响度归一；不强给每个切点加音效。
3. **局部改版防漂移**：修订已定成片时，用 `python3 scripts/compare_frames.py` 验证修改窗口之外的画面与帧序完全未变。
4. **两条路径**：简单单轨/少轨剪辑可直接由 FFmpeg 命令完成；多段精确剪辑、双轨混音、词级切点或需要可复现审计时，统一走 **EDL JSON** 唯一时间源。

> **重要命名警示**：本 Skill 的 **EDL JSON** 是面向 FFmpeg 的结构化声明文件，**不是**传统非编软件（Premiere / DaVinci）的文本格式 **CMX 3600 `.edl`**，两者不可混用。

## 二、EDL JSON 协议与执行链

以 [示例](../examples/edl.json) 为准。放入足够长的本地素材后执行以下命令。

```sh
python3 scripts/validate_edl.py examples/edl.json --assemble
python3 scripts/check_merge_compat.py --from-edl examples/edl.json
python3 scripts/assemble_edl.py examples/edl.json --out rough.mp4
```

- 在 metadata 写 fps 和 total_duration。装配时用 --fps 指定相同帧率。顶层 scenes 非空，每项提供 source、source_in、source_out、timeline_start、timeline_end，统一用秒。相对路径从剪辑单所在目录解析。兼容 cuts 与 source_file。素材头预留缓冲，按原速顺序剪，时间线从零连续覆盖。词级锚点可另给 word_ts 数组。
- 顶层 audio_mode 选 source 保留原声、silent 有意静音或 external 配合 audio_file 提供整条替换音轨。混音在上游完成。混合尺寸需显式给 --width、--height。有声片按平台执行 normalize_loudness.py 和交付复核。
- 校验器检查结构、时序与文件存在性，装配器再核实媒体流、帧数和完整解码。局部反馈按[系列修订](series.md)写出新版剪辑单，再验收改动范围。
