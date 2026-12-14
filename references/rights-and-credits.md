# 共享底座 · 中性版权分级、全自动风控与来源总账

> 立场：**中性务实**——既不偏严到禁用一切新闻/史料引用，也不偏激进到搬运水印片或影视整段切条。所有规则下沉至 `scripts/rights.py` 与 `scripts/source_ledger.py` 自动执行，开片前选定策略后全程零人工停机。

## 一、五级权利模型（R0–R4）

| 等级 | 覆盖素材 | 默认 `auto_neutral` 全自动行为 | 强制代码算子 |
|---|---|---|---|
| **R0** | 自有实拍、代码动画、AI 生成、本地自有音频 | 直接放行 | AI 镜头自动写入隐式+显式生成标识（对齐《人工智能生成合成内容标识办法》） |
| **R1** | 公有领域（NASA / DVIDS / Prelinger / Wikimedia PD & CC0）、免版税免费图库 | 直接放行 | 写 `source-ledger.json`（URL、许可、SHA256） |
| **R2** | CC BY、官方 Newsroom / Press Kit、需片内署名音乐（如 SoundImage） | 直接放行 | 自动派生 `ATTRIBUTION.md`；`attribution_placement="on_screen"` 须核验已渲染进成片画面 |
| **R3** | **中性合理引用核心区**：时事新闻报道、公开演讲、科技发布会、历史纪录片与评论性极短影视引用 | **套用四道中性算子后直接放行执行，零中途打断**（仅甲方严审 `strict_cleared` 模式禁用） | ① 默认**强制物理静音（`-an`）**（仅显式 `speech_quote` 且 ≤4s 原话例外）；<br>② 单段连续自动截控 **≤3.8s（国内 `cn`）/ ≤5.0s（海外 `global`）**；<br>③ 同源累计占比 **≤12%**；<br>④ 自动叠加克制来源微标（如 `资料画面：官方发布会`） |
| **R4** | 付费图库带水印预览（Getty / Shutterstock / 视觉中国等）、影视/综艺/MV 搬运切条、许可不明且无评论依据 | **硬拦截并自动换源或回退，不中断流水线** | 域名黑名单 + 水印/大字检出直接淘汰；**严禁镜像、变速、强裁遮水印规避指纹** |

## 二、统一来源总账与交付门禁

```sh
# 1. 自动执行中性版权检查并产出总账与署名表
python3 scripts/rights.py work/fulfilled_plan.json --out-ledger work/source-ledger.json --out-attribution work/ATTRIBUTION.md

# 2. 独立核验总账（含 R4 零漏网、R3 静音/时长/来源标、片内署名与 AI 标识）
python3 scripts/source_ledger.py validate work/source-ledger.json --region cn

# 3. 导出发布交接包时联动核验总账
python3 scripts/export_publish.py delivery/delivery.json --targets targets.json --output delivery/publish-manifest.json --source-ledger work/source-ledger.json --region cn
```
