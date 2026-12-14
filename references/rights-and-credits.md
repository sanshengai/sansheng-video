# 共享底座 · 中性版权分级、物理核验与跨文件来源总账

> 立场：**中性务实且零虚假绿灯**——既不偏严到禁用一切新闻/史料引用，也不允许用未执行的布尔值或全零哈希骗过门禁。策略计算（`rights.py::plan_shot_rights_requirements`）与物理执行（`conform.py`）严格分离，先落地物理处理、再签发与校验 `source-ledger.json`。

## 一、五级权利模型（R0–R4）

| 等级 | 覆盖素材 | 默认 `auto_neutral` 行为 | 强制物理核验算子 |
|---|---|---|---|
| **R0** | 自有实拍、代码动画、AI 生成、本地自有音频 | 直接放行 | AI 镜头须由 `conform.py` 真实写入 MP4 元数据标识（及必要显式角标）后才置 `ai_disclosure_embedded=true` |
| **R1** | 公有领域（NASA / Prelinger / Wikimedia PD & CC0）、免版税商用视频（Pixabay / Pexels） | 直接放行 | 核验真实文件 SHA-256 与真实来源 `source_kind`（绝不统一写成 `archive_org`） |
| **R2** | CC BY、官方 Newsroom / Press Kit、需片内署名音乐（如 SoundImage） | 直接放行 | 强制真实 `creator` 与 `source_page`（拒收 `LocalLibrary`/`Unknown` 占位符），自动派生 `ATTRIBUTION.md`；`CC-BY-SA` / `NC` / `ND` 默认拦截（除非显式开启 `allow_share_alike`） |
| **R3** | **中性合理引用核心区**：时事新闻、公开演讲、科技发布会、历史纪录片与评论性极短影视引用 | **物理执行四道算子后自动放行**（`strict_cleared` 模式禁用） | ① 默认**物理静音**并经 `ffprobe` 核验零音轨（仅显式 `speech_quote=true` 且 ≤4.0s 原话例外）；<br>② 单段连续硬控 **≤5.5s（国内 `cn`）/ ≤6.5s（海外 `global`）**（EDL 实际时长与账本强绑定，超限即拦截）；<br>③ 同源累计占比 **≤12%**；<br>④ 经 `conform.py` 真实烧入 Pillow 来源微标（如 `资料画面：官方发布会`）后才置 `on_screen_verified=true` |
| **R4** | 付费图库带水印预览（Getty / Shutterstock / 视觉中国等）、影视搬运切条、许可不明且无评论依据 | **硬拦截并换源或回退** | 域名黑名单 + 水印/大字检出直接淘汰；**严禁镜像、变速、强裁遮水印规避指纹** |

## 二、统一来源总账与跨文件终验

```sh
# 1. 先物理同化（静音 + 烧标 + AI 元数据 + 真哈希），再校验总账并原子编译 EDL v2
python3 scripts/svideo.py build work/fulfilled_plan.json --conform --out-edl work/edl.json

# 2. 独立核验总账（含真实 SHA-256、R4 零漏网、R3 时长与 12% 单源占比、R2 真署名与 AI 标识）
python3 scripts/source_ledger.py validate work/source-ledger.json --total-duration 60 --region cn

# 3. 跨文件绑定终验（EDL <-> Ledger <-> 磁盘真实文件 <-> 成片）
python3 scripts/svideo.py verify --edl work/edl.json --grammar --ledger work/source-ledger.json --video work/final.mp4 --plan work/fulfilled_plan.json

# 4. 导出发布交接包时联动核验总账
python3 scripts/export_publish.py delivery/delivery.json --targets targets.json --output delivery/publish-manifest.json --source-ledger work/source-ledger.json --region cn
```
