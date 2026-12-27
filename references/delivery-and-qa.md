# 共享底座 · 交付、封面、流媒体导出与独立评审

## 一、从第一集直接交付

- 开工时在制作单写明 [交付档位](standards.md#视频交付档位)、画幅、帧率、声音、封面及标识要求。首集验收后沿用参数，换模板、时间线或编码参数需重验。单集输出成片、封面与验收记录。记录档位、实测数据和最终文件摘要，网页、App、归档和冷备按同一摘要取件。
- `svideo.py build --assemble --delivery-profile drama` 或 `assemble_edl.py --profile drama [--apply-overlays]` 默认一步单代直接交付（含 `overlay_tracks` 时仅在命中的镜头片段上单次合成编码，不产生全片多代重压）。自定义渲染器在最后一次产生像素的 FFmpeg 命令接入 `video_args(profile, fps, duration=seconds)`（必传真实片长 `duration`，以便 `>420s` / `>600s` 超长片自动开启 `b-pyramid=none` 与 `-bf 6/8` 控制 `ctts/moov ≤ 512 KiB`）、`audio_args(profile, silent=..., channels=...)` 和 `mux_args(duration, fps)`（含 `-chunk_duration 500000/1000000`）。沿用元数据，混音直拷视频，合格文件只读核验。用 `require_delivery` 绑定尺寸、帧率、静音意图和必要标签，再写回执。逐集失败即停，修复后从失败集继续。
- 仅二次剪辑或另有规格时用 `assemble_edl.py --profile master`。审后嵌封面在最终合成时完成，临时中间片验收后按项目约定清理。外部渲染器无法控制编码时，在该集签收前检查输出，只有不合规时从原始输出适配一次。高质量 HyperFrames 路线会在签署摘要前执行此步骤。
- 横竖 WebP 封面（横 `1200×675`/`640×360`、竖 `720×1280`/`360×640` WebP，体积上限 350/120 KB，宽高比偏差 >2% 拒绝，内容 SHA-8 命名）。

```sh
# 1. 正常交付只检查。需要隐式标识时加 --require-aigc，计划无声时加 --silent
python3 scripts/export_web_delivery.py --check-only final.mp4 --profile drama --size 1920 1080 --fps 30

# 仅存量不合规文件或受限的外部渲染器使用。合规输入复用原字节
# python3 scripts/export_web_delivery.py legacy.mp4 -o final.mp4 --profile drama

# 2. 导出并核验横竖 WebP 封面 + 缩略图（可传 --profile-dir 覆写尺寸预算）
python3 scripts/export_covers.py cover_master.png --out-dir covers/ --stem ep01-16x9 [--profile-dir <dir>]
python3 scripts/export_covers.py --check-only covers/

# 3. 完整技术 QA（自动探测挂载 profile/；支持 --strict-2pct 强制运动窗重复帧 <= 2%）
python3 scripts/qa_delivery.py final.mp4 [--timeline timeline.json] --out qa/ [--fail-on-stutter] [--strict-2pct] [--profile-dir <dir>]
python3 scripts/qa_motion.py final.mp4 [--timeline timeline.json] [--strict-2pct] --fail-on-issues
```

### 封面与首帧约定
- 核对首帧、片头片尾与网页播放器默认静止预览帧（如 `<video src="...#t=2.2">`）：`qa_delivery.py` 默认额外输出 `960px` 高清 `bookends_sheet.jpg`（覆盖 `0.0s` 首帧、`0.6s` 显式标识窗、`--preview-sec` 预览停留帧、正片首拍与片尾署名帧），防止均匀节拍抽帧漏掉片头片尾或 `360px` 缩略图掩盖二次叠字重影；严禁把已烧录标题/角标的中间成片（`sansheng_overlays_baked=1`）当作无字底片再次喂入叠加层。未设计的黑屏、半透明或错位过渡要修正。有意留黑或淡入按制作单验收。计划有声须核轨道和响度，计划无声可无轨，意图不明先核实。
- 若项目约定将封面嵌入成片首帧（如 4–12 帧静停后进入正片）：模板锁死栏目在同一次渲染中嵌好；审片晋升栏目在签收晋升流中以正文无损直拷嵌好。变更已约定的封面方案须同步 `brief.md`。若后期替换片头改变了成片总时长，必须输出 `duration_change_seconds` 回执供下游字幕/时间轴平移。
- 上云分发只传「在线播放版 + WebP 封面」，经 `profile.json` 指定的受管工具上传（严禁裸传母版/WAV/超大 PNG），且须先获作者发布授权。

## 二、浅层打包与中性发布交接

```sh
# 1. 将成片、封面、说明与 SHA-256 校验打包至浅层交付目录（位置参数：spec.json delivery_dir）
python3 scripts/package_delivery.py delivery/spec.json delivery/

# 2. 导出中性发布交接清单（publish-manifest.json），联动核验 source-ledger.json
python3 scripts/export_publish.py delivery/delivery.json --targets targets.json --output delivery/publish-manifest.json [--source-ledger work/source-ledger.json --region cn]
```

多集或阶段验收建议附可直接点击播放的本地 HTML 看板，便于作者快速逐条核对；若看板需跨版本 A/B 评估新旧 Skill 产出效果，使用 `scripts/provenance.py stamp` 为新出片写入中性 `build_meta.json`（记录实际启用的技法计数与 Skill 版本），历史旧片保持零改动、只读标为「旧版」。

## 三、干净上下文独立评审协议（防作者盲区）

机器检查只证明检测过的技术项。重要成片在具备授权和独立评审条件时，按下列步骤盲审。未做的独审、观看或试听分别标明，不代签。

1. **先盲看三张联系表与静音复述（叙事盲审 vs 客观事实表分离）**：只给评审看 `qa/` 产出的 0–3 秒联系表、全片均匀联系表与关键节点联系表，**不先给 `brief.md` 叙事意图**，让其独立完成**静音复述**：前 3 秒讲了什么、全片主线、谁先动/沿何路径/什么结果、画面/文字是否明亮清晰、有无突兀跳切或手机端过小字。**但单镜抽帧与成片排版核验须随图附客观事实表**：多角色镜头列清「外貌/站位 → 人名 → 唯一说话人」防互换人名；明确联系表拼图脚本自带角标（如每格 `(0,0)` 黑底时间戳）与特设剧情道具（如刻意留白的地图方块）不作伪影；**凡联系表疑似边缘裁切或文字溢出，重渲前先抽 1 张原片帧核实**，避免因拼图角标误判触发整集重渲。图文或信息卡混编长片除均匀抽帧外，应按时间线定点抽齐全部信息卡帧以防漏检错字；盲审报小字形近字错字或单帧模糊涂抹时，返工前先做源码 UTF-8 核对或抽前后 ±0.7s 邻居帧排查转场中点，避免误重录或误删正常素材。
2. **再对照 `brief.md` 找落差**：将评审复述与制作单目标逐项比对，确认核心信息有没有真的传达出去。
3. **分级记账（P0 / P1 / P2）**：
   - **P0（修好才能交）**：解码/音画错位、严重穿模/人物变脸、错别字/公式错、遮挡裁字、响度超标、漏音或未经脱敏的隐私信息。
   - **P1（明显减分，修好或在交付报告写明取舍）**：前 3 秒抓不住主题、节奏偏拖、局部构图/转场生硬。
   - **P2（锦上添花）**：留待下集或系列迭代。
4. **返修闭环**：P0 全部修完后最多再做一轮定向复查；最终在交付报告中如实记录技术证据、独立评审结论、听审状态（未亲耳听完标「待验」）与授权清单（`ATTRIBUTION.md`）。
