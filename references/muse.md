# Muse 分镜与验片

若已配置私有 profile，先检查其目录下的 `references/muse.md`。文件存在时先读其中的环境绑定和操作步骤。下列命令只在本地编译和验片。提交前确认授权，按量付费另核预算。

## 先定镜头，再定时长

[Muse Video 2 API](https://dev.meta.ai/docs/muse-video) 的单段 `duration` 接受 4–30 的整数秒，默认 10 秒。网页端按可见选项和提示词提出请求，下载后核实实际结果。选够动作展开的长度即可，无需凑满 30 秒。

| 需要什么 | 如何安排 |
|---|---|
| 一个连续镜头 | 一次请求保持同一场景和机位逻辑，用少量动作节点描述变化。需要逐镜重做时拆开请求。 |
| 多场景自动组合 | [Muse 可把多个片段组合成一条视频](https://about.fb.com/news/2026/12/introducing-muse-image-2-muse-video-2-new-ai-features/)。按多段成片记录，不能凭一次提交或一个文件认定为单镜。 |
| 从上一段继续 | 使用入口提供的续写功能，API 通过 `previous_video` 指定前片。只写接下来的动作，分别留存前片、续段和衔接位置，复核接缝处的运动、光线和声音。 |

## 从分镜编译清单

示例在 Skill 根目录运行。纸船镜头计划剪入 14 秒，请求 18 秒供选取。实收时长等原片解码后记入报告的 `video.seconds`。

```sh
mkdir -p work
d=$(mktemp -d work/muse.XXXXXXXX)
cat > "$d/shots.json" <<'JSON'
{
  "locks": {
    "style": {"default": "Watercolor on textured paper"},
    "worlds": {"pond": "A shallow pond in soft morning light"}
  },
  "shots": [{
    "id": "S01", "segment": "pond", "profile": "muse-t2v",
    "aspect": "16:9", "seconds": 14,
    "first_frame": "A white paper boat floats beside a green reed",
    "camera": "Locked wide view from water level",
    "ambient": "Reeds sway in the wind",
    "ambience": "Light breeze",
    "muse": {
      "requested_seconds": 18, "audio": "ambient",
      "beats": [
        {"start": 0, "end": 4.5, "action": "The boat drifts clear of the reed", "sound": "Leaves rustle"},
        {"start": 4.5, "end": 13, "action": "The bow turns toward a pebble", "sound": "Water laps softly"},
        {"start": 13, "end": 18, "action": "The bow touches the pebble and settles", "sound": "A single soft tap"}
      ]
    }
  }]
}
JSON
python3 scripts/unitctl.py pin "$d" --unit-id pond --family muse
python3 scripts/assemble_shot_requests.py "$d/shots.json" --unit "$d" --lint \
  --manifest-json "$d/dispatch.json" --out "$d/prompts"
cat "$d/dispatch.json"
```

- **时长**　`seconds` 是剪辑需求，可省或填不超过请求时长的正数。显式启用 `muse` 后，`requested_seconds` 和 `audio` 必填。省略整个对象时沿用旧模板，时间段按 `seconds` 等比缩放。
- **动作**　`beats` 可省。填写时从 0 连续覆盖到请求末秒，允许小数边界，每段写 `action`，按需补 `sound`。分段取代顶层 `action` 和 `end_state`，检查运镜文案里是否还留着旧时间。无分段时，文生视频和动作镜用顶层 `action` 写动作顺序。
- **声音**　顶层 `ambient` 写画面里的环境运动，`ambience` 写环境底声。`audio` 选 `ambient` 请求现场声与拟音，选 `mute` 请求全程静音并省去分段声音。此编译路径不接原生对白。多镜混音时按[声音分层](ai-video.md)处理连续环境底。

## 首帧与参考图

图生视频选 `muse-i2v-still`、`muse-i2v-action` 或 `muse-i2v-continuous`。用 `frame_image` 指定审定首帧文件，相对路径从镜头表所在目录解析。发送前核对实际首帧和画幅。`first_frame` 是画面描述，`refs` 中的 ID 只记外观参考，不能代替首帧文件或证明已上传。文生视频 `muse-t2v` 省略 `frame_image`。

若入口支持多参考，按实际附件逐项确认角色。依照[官方提示指南](https://dev.meta.ai/docs/skills/muse-video-2-guide.md)，图片、视频和音频各自按上传顺序从 1 编号，标签区分大小写。若第一张锁开场、第二张只借纸船纹理，可写 `Use @Image1 as the first frame. Match only the boat’s paper texture to @Image2.` 未附的媒体不写标签。

- **节奏建议**：慢节奏连续动作可先试 10–15 秒，够动作自然展开即可。
- **手绘质感与近景试拍**：2D 手绘风格的首帧保留细微纸纹与笔触更易保住手绘质感；正面近景投产前先拍单镜样片确认锁脸。
- **720p 升 1080p**：原生输出为 720p（见 [model-facts.json](model-facts.json)），无平台放大时在后期用独立视频超分拉齐 1080p。

## 提交、恢复与验片

1. 从清单取单镜 `prompt` 和 `muse` 参数。按[生产记录](production-ops.md)绑定单元、镜号、画幅、尝试编号和 `request_hash`。提交前登记 `SUBMIT_INTENT`，每次尝试只发一次，保存任务或会话标识。
2. 超时、断线或页面空白时，先按原标识查任务状态、对应视频和已下载文件。进行中继续等待，已完成优先取回。状态不明保留断点，确认失败并决定重试后另开尝试编号。
3. 将示例对应的原片放到 `$d/S01.mp4`，沿用上面的终端变量。按请求时长和声音意图检查原片，再按剪辑需求找可用窗口。旧稳定性脚本对 Muse 默认限制到第 9 秒，长镜显式加 `--cap 0` 检查全长。

```sh
python3 scripts/muse_review.py --video "$d/S01.mp4" --requested-seconds 18 \
  --audio ambient --out "$d/review.json" --sheet "$d/frames.jpg"
python3 scripts/audit_clip_stability.py "$d/S01.mp4" --family muse \
  --cap 0 --min-duration 14 --detect-cuts
```

`rejected` 时按 `errors` 查时长、解码或音轨问题，保留实测值。`needs_review` 表示待看待听。按 `sample_times_s` 对照联系表与原片，检查首尾、动作落点、停顿、循环和意外切镜，跨过 10 秒或 20 秒时重点查看边界前后。复听动作声是否同步、静音镜有无残声。文件检测无法证明模型身份或排除拼接。
