# 成片交付：母版、在线播放版、封面图与发布交接

一集交付物在全片制作阶段**一次产出**：横竖母版、要在线播放时的在线播放版、横竖封面图和回执。不留到发布前整季补转码、补封面。封面怎么设计、怎么嵌首帧见[封面与首帧](video-covers.md)；本页管规格、上云和交接。

## 1. 三类文件各司其职

| 文件 | 用途 | 去处 |
|---|---|---|
| 母版成片 | 归档、再剪辑、发社交平台（约定嵌首帧的已嵌好） | 本地或冷存；不放公网播放源 |
| 在线播放版 | 网站与 App 播放 | 对象存储＋CDN |
| 封面图（WebP 封面＋缩略图） | 网站与 App 列表、播放器海报 | 对象存储＋CDN |

在线播放版从母版导出，不从另一份在线版再压；播放器海报用单独的封面图，所以在线播放版不必嵌首帧封面。

## 2. 在线播放版：控码率、短关键帧、moov 在前

高码率母版直接上云会造成三类浪费：开场码率尖峰拖慢首帧，默认长 GOP（24 fps 下超过 10 秒）拖慢起播和拖动，冗余音轨白占带宽和存储。保留原分辨率，用 CRF＋VBV 限峰控体积，不靠降到 720p（带字的画面会发虚）。

全部档位输出 H.264 High@4.2＋`yuv420p`＋AAC 48 kHz，`-map_metadata 0 -movflags +faststart+use_metadata_tags`（moov 在 mdat 前，源元数据与 AIGC 标识保留）：

| 档位 | 适用 | 视频 | 音频 | 红线 |
|---|---|---|---|---|
| `drama` | 剧情、动漫短剧、宣传片、文章插播 | crf 24，maxrate 2200k，bufsize 4400k，GOP 2.5 s | AAC 96k 立体声 | 总码率 ≤ 2800 kbps，GOP ≤ 3.5 s |
| `documentary` | 纪录、绘本长片、AI 生成长片 | crf 26，maxrate 2400k，bufsize 4800k，GOP 3.0 s | AAC 96k 立体声 | 总码率 ≤ 3200 kbps，GOP ≤ 4.0 s |
| `speech` | 口播、词卡、图解讲解 | crf 24，maxrate 1400k，bufsize 2800k，GOP 2.5 s | AAC 64k 单声道 | 总码率 ≤ 1800 kbps，GOP ≤ 4.0 s |
| `splash` | 2–5 秒静音开屏循环 | crf 24，maxrate 1800k，bufsize 3600k，GOP 2.0 s | 去音轨 | 总码率 ≤ 2400 kbps，moov ≤ 128 KB |

项目或平台有更严的档位时以 profile 为准（见第 5 节）；档位只放宽不收紧必须写进制作单「自主决定」。

```bash
python3 scripts/export_web_delivery.py master.mp4 -o web.mp4 --profile documentary
python3 scripts/export_web_delivery.py --check-only web.mp4 --profile documentary   # 0 通过，1 拒绝
```

## 3. 封面图：固定尺寸、体积上限、内容哈希命名

```bash
python3 scripts/export_covers.py cover-16x9.png --out-dir web/covers --stem ep07
python3 scripts/export_covers.py --check-only web/covers/ep07-1a2b3c4d.webp
```

- 默认规格：横版 1200×675 封面（≤ 350 KB）＋640×360 缩略图（≤ 120 KB）；竖版 720×1280＋360×640，上限同上。
- 母版宽高比与目标相差超过 2% 直接拒绝，回到封面设计改构图，不擅自裁掉人脸或标题。
- 文件名带内容 SHA-256 前 8 位；换图必换名。母版 PNG 不上云。

## 4. 上云与缓存

- 只上传在线播放版和封面图；WAV、FLAC、MOV、MKV、未压缩大 PNG 等母版格式不进公网存储。
- 带内容哈希的文件用 `Cache-Control: public, max-age=31536000, immutable`；固定文件名覆盖后要刷新 CDN。
- 上云走项目指定的受管入口（profile 的 `delivery.storage.tool`），它负责规格复检、缓存头、主备双写和校验；不临时写一次性上传脚本绕过。
- 存储有容量上限的，上传前估算新增体积；会越过预警线时先告诉作者，不静默超额。
- 播放端：媒体域名 `preconnect`；列表页 `preload="metadata"`，不全量拉流；App 预加载的缓存键与实际播放请求一致，首块至少预读 1 MiB。

## 5. profile 里的交付配置

`delivery` 下的可选字段（未配置时用本页默认值）：

| 字段 | 作用 |
|---|---|
| `loudness`、`feed_platforms`、`caption_cps` | 响度目标、开头 3 秒平台、字幕读速（`qa_delivery.py`、`check_brief.py` 读取） |
| `covers.landscape` / `covers.portrait` | 封面规格 `[[宽, 高, 体积上限KB], …]`，`export_covers.py` 读取 |
| `streaming` | 项目的在线播放档位名与参数说明（如某系列专用档）；有机器门禁时写明门禁命令 |
| `storage` | 受管上云入口 `tool`、容量上限与预警线、禁止上传的格式；只写入口和规则，不写密钥 |

## 6. 发布交接（交给 `sansheng-distribute`）

`scripts/export_publish.py` 消费 `package_delivery.py` 产生的 `delivery.json`，核对成片与封面哈希及完整解码证据，输出中性发布清单；不制作、不上传。接受状态须绑定作者实际反馈，导出器不代填。

```sh
python3 scripts/export_publish.py delivery/delivery.json --targets targets.json --output publish-manifest.json
```

`targets.json` 含显式 `targets` 数组（`id`、`platform`、`account`、`content_type`、`endpoint`、`title`、`text`）；不自动选账号或公开发布，覆盖不同版本会拒绝。可选 `"subtitles":[{"path":"captions.srt","language":"zh-CN"}]`，打包器锁定哈希随目标交出；平台不支持独立字幕时明说，不静默丢弃、不擅自烧录。

交给分发端时注明母版是否已嵌首帧，并带上同版封面图与校验值。平台未必默认取第一帧，上传后核对预览；平台时长、尺寸、标题与审核规则由分发端查当前要求，导出成功不等于上传通过。
