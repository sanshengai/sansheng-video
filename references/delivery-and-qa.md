# 共享底座 · 交付、封面、流媒体导出与独立评审

> **交付节奏分两档**（数字阈值统一以 [standards.md](standards.md) 为准）：
> - **模板锁死、无审后嵌封面的系列/单集**（终版即发布输入）：**一集一次成型** -- 终版渲染同轮顺手出**归档母版 + 在线播放版 + 横竖封面 WebP + 验收回执**，不把转码和补封面留到发布前返工。
> - **需人工审片签收后再嵌封面、或候选期可能返工的连续剧/高成本短片**：**候选审片期只出归档母版**（避免草稿阶段白压 `slow` 流媒体浪费算力与磁盘），签收发布时走同一条自动晋升流一次性产出**嵌封面终版母版 + 在线播放版 + WebP 封面 + 验收回执**。

## 一、三件套产物分工

| 产物 | 用途与定位 | 工具与硬门禁 |
|---|---|---|
| **1. 归档母版（Master）** | 高码率留存、二次剪辑与高规格发布源（不直接挂公网播放） | 路线渲染器 / `assemble_edl.py` → `qa_delivery.py` |
| **2. 在线播放版（Web Streaming）** | 网页、App 与移动端秒开播放（H.264 High `yuv420p`、VBV 峰值限流、2–3s 短 GOP、AAC 64–96k、`+faststart`、防体积膨胀降级） | `export_web_delivery.py` + `--check-only` |
| **3. 横竖封面图（Covers）** | 网页卡片、App 列表与社媒封面（横 `1200×675`/`640×360`、竖 `720×1280`/`360×640` WebP，体积上限 350/120 KB，宽高比偏差 >2% 拒绝，内容 SHA-8 命名） | `export_covers.py` + `--check-only` |

```sh
# 1. 导出并核验在线流媒体版（预设：drama | documentary | speech | splash）
python3 scripts/export_web_delivery.py master.mp4 -o web.mp4 --profile documentary
python3 scripts/export_web_delivery.py --check-only web.mp4 --profile documentary

# 2. 导出并核验横竖 WebP 封面 + 缩略图（可传 --profile-dir 覆写尺寸预算）
python3 scripts/export_covers.py cover_master.png --out-dir covers/ --stem ep01-16x9 [--profile-dir <dir>]
python3 scripts/export_covers.py --check-only covers/

# 3. 完整技术 QA（响度/真峰值、黑帧/冻结帧、四象限中心 ROI 流畅度、切点与三张联系表）
python3 scripts/qa_delivery.py master.mp4 [--timeline timeline.json] --out qa/ [--fail-on-stutter] [--profile-dir <dir>]
python3 scripts/qa_motion.py master.mp4 [--timeline timeline.json] --fail-on-issues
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
   - **P0（必须修）**：解码/音画错位、严重穿模/人物变脸、错别字/公式错、遮挡裁字、响度超标、漏音或未经脱敏的隐私信息。
   - **P1（明显减分，修好或在交付报告写明取舍）**：前 3 秒抓不住主题、节奏偏拖、局部构图/转场生硬。
   - **P2（锦上添花）**：留待下集或系列迭代。
4. **返修闭环**：P0 全部修完后最多再做一轮定向复查；最终在交付报告中如实记录技术证据、独立评审结论、听审状态（未亲耳听完标「待验」）与授权清单（`ATTRIBUTION.md`）。
