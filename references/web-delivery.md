# 网页与移动端流媒体交付规范

面向网站、App 或 CDN 公开播放的成片，采用**母版归档 + 流媒体交付版**双轨分离，不把高码率归档母版直接推上公网播放源。

## 为什么不能把高码率母版直接上云播放

1. **开场码率尖峰拖慢首帧**：未设 VBV 上限的 CRF 编码在复杂片头或高动态画面处可能瞬时飙到 8--15 Mbps，移动网络下载首 2 秒视频就需要 4--7 秒，直接导致黑屏转圈。
2. **默认长 GOP 拖慢起播与拖动**：x264 默认关键帧间隔为 250 帧（24 fps 下超过 10 秒），播放器起播与拖动进度条时必须下载并解码更长的首段 GOP。
3. **冗余音轨占用带宽**：人声讲解或轻量短剧保留 192--256 kbps 立体声 AAC，对低动态视频会额外增加 20--35% 体积。
4. **保分辨率、控码率优于盲降分辨率**：带字幕或图解文字的 1080p 成片不要粗暴降成 720p（容易发虚），应保留原分辨率并用合理 CRF + VBV 限峰控制体积。

## 分档流媒体交付规格

全部档位均输出 **H.264 (`High@4.2`) + `yuv420p` + AAC 48 kHz**，开启 `-map_metadata 0 -movflags +faststart+use_metadata_tags`（确保 `moov` 位于 `mdat` 之前且完整保留源容器元数据）：

| 档位 (`--profile`) | 适用题材 | 视频参数 | 音频参数 | 校验红线 |
|---|---|---|---|---|
| `drama` | 剧情短片、动漫短剧、宣传片、文章插播 | `crf 24`, `maxrate 2200k`, `bufsize 4400k`, `GOP 2.5s` | AAC 96k Stereo | 总码率 <= 2800 kbps，GOP <= 3.5s，音频 <= 136 kbps |
| `documentary` | 纪录片、绘本长片、AI 生成长片 | `crf 26`, `maxrate 2400k`, `bufsize 4800k`, `GOP 3.0s` | AAC 96k Stereo | 总码率 <= 3200 kbps，GOP <= 4.0s，音频 <= 136 kbps |
| `speech` | 知识口播、词卡、代码/图解讲解 | `crf 24`, `maxrate 1400k`, `bufsize 2800k`, `GOP 2.5s` | AAC 64k Mono | 总码率 <= 1800 kbps，GOP <= 4.0s，音频 <= 104 kbps |
| `splash` | 开屏动画、2--5 秒静音背景循环 | `crf 24`, `maxrate 1800k`, `bufsize 3600k`, `GOP 2.0s` | 去音轨 (`-an`) | 总码率 <= 2400 kbps，GOP <= 3.5s，moov <= 128 KB |

## 一键导出与上云前自检

```bash
# 从归档母版导出流媒体交付版（保留源分辨率与容器元数据，内置防越压越大保护）
python3 scripts/export_web_delivery.py master.mp4 -o web-delivery.mp4 --profile drama

# 只读校验任意 MP4 是否满足流媒体交付红线（退出码 0 通过，1 拒绝）
python3 scripts/export_web_delivery.py --check-only web-delivery.mp4 --profile drama
```

## 播放端配套建议

- 带内容哈希的不可变文件使用长缓存（`Cache-Control: public, max-age=31536000, immutable`）；固定文件名覆盖更新后及时刷新 CDN 缓存。
- 网页入口为媒体域名声明 `<link rel="preconnect" ... crossorigin />`，列表页使用 `preload="metadata"`，切勿打开列表就全量拉流。
- 原生 App 或轮播流预加载下一条时，预加载缓存键必须与实际播放请求的规范化路径键保持一致，并预读至少首 1 MiB 数据。
