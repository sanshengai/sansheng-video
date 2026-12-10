# 路线 C · 真实媒体剪辑与 EDL JSON 协议

> 适用场景：真人口播、软件录屏、实拍 B-roll 剪辑、补音降噪、调色与多画幅改版。唯一数字标准（响度/帧率/安全区）见 [standards.md](standards.md)；声音素材见 [audio-and-media.md](audio-and-media.md)；交付与独立评审见 [delivery-and-qa.md](delivery-and-qa.md)。

## 一、核心原则与操作流

1. **先脱敏，再剪辑**：软件录屏与桌面实拍在入剪前逐帧检查账号名、通知弹窗、邮箱、密钥令牌与无关标签页，命中即裁切/打码或重录。
2. **保留好原声，不画蛇添足**：实拍/口播原声清晰可用时直接保留并按 [standards.md](standards.md) 做两遍响度归一；不强给每个切点加音效。
3. **局部改版防漂移**：修订已定成片时，用 `python3 scripts/compare_frames.py` 验证修改窗口之外的画面与帧序完全未变。
4. **两条路径**：简单单轨/少轨剪辑可直接由 FFmpeg 命令完成；多段精确剪辑、双轨混音、词级切点或需要可复现审计时，统一走 **EDL JSON** 唯一时间源。

> **重要命名警示**：本 Skill 的 **EDL JSON** 是面向 FFmpeg 的结构化声明文件，**不是**传统非编软件（Premiere / DaVinci）的文本格式 **CMX 3600 `.edl`**，两者不可混用。

## 二、EDL JSON 协议与执行链

最小可运行示例见 `examples/edl.json`。完整三步命令：

```sh
# 1. 九项确定性结构、时长、源文件与词级时间戳校验
python3 scripts/validate_edl.py edl.json

# 2. 拼接前流兼容性核查（编码、帧率、分辨率、像素格式）
python3 scripts/check_merge_compat.py clip1.mp4 clip2.mp4

# 3. 三阶段装配（CFR 抽段 → 无缝拼接 → 混音封装）+ 响度归一
python3 scripts/assemble_edl.py edl.json --out rough.mp4
python3 scripts/normalize_loudness.py rough.mp4 --platform shipinhao --out final.mp4
```

### EDL JSON 核心字段契约

```json
{
  "schema": "video-edl/1",
  "fps": 30,
  "width": 1920,
  "height": 1080,
  "clips": [
    {
      "id": "c01",
      "source": "footage/intro.mp4",
      "in_s": 1.25,
      "out_s": 6.80,
      "transition_in": { "kind": "fade", "duration_s": 0.4 },
      "audio_mode": "keep",
      "gain_db": 0.0
    }
  ],
  "audio_tracks": [
    {
      "id": "bgm",
      "role": "music",
      "source": "audio/bed.m4a",
      "start_s": 0.0,
      "end_s": 45.0,
      "lufs": -26.0,
      "fade_in_s": 0.8,
      "fade_out_s": 1.2
    }
  ]
}
```

关键校验规则（`validate_edl.py` 强制执行）：
- 所有 `source` 文件必须真实存在且经 `ffprobe` 解码有效；`0 <= in_s < out_s <= source_duration`。
- `clips` 不可为空，`id` 全局唯一；所有时间统一使用秒（浮点），**绝不混用帧号 `start_frame`**。
- 含词级字幕/切点对齐时，切点不得劈断单词内部；转场重叠时长不得超过相邻片段自身净时长。
- `audio_mode` 须显式声明 `keep`（留原声）/ `mute`（静音由外部轨替代）/ `duck`（降电平），避免默认漏音或双声叠加。
