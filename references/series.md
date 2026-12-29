# Agent 负责改稿与系列出片

栏目音色和标志音按[共用声音清单](audio-and-media.md)锁定完整编号。用栏目名和集号作项目名，轮换仅用于同样贴合的未锁定素材。已有混音走原时间线，单独重混后更新锁和回执。

给作者看完整成片，接收一句话反馈。Agent 负责组织信息、执行修订、核对成片与保存批准依据。所有命令均由 Agent 执行。只改这一集的内容，沿用已确认模板。改变全系列样式、叙事顺序或声音策略，另存模板并重新出样片。已有定制工程继续使用原引擎，可单独用下方修订命令。

## 1. 编排

先遵守[制作单和系列标准](standards.md)。路线 B 的通用系列适配器使用[模板](../examples/series-style.json)与每集一份[时间线](../examples/series-episode.json)。同一栏目每个画幅单独定样，沿用统一的声音、封面和输出规则。先用内容最密、数字或专名最长的一集检验模板。

- Agent 从稿件判断每段的叙事目的。提问后给答案，对比要有相同口径，引用要能追溯。普通知识句可以在已有画面上只换字幕。语义转折、信息焦点或证据改变时才换画面。连续讲述可共用一个逻辑镜头。
- timeline 继续拥有全部时间。每个 visual 是一段完整画面，相邻区间首尾相接。字幕独立成事件，可跨画面切点。事件仍须位于所属 shot 内。跨镜字幕可把视效切点放在同一个逻辑 shot 里。精确旁白用原生 narration 证据和 verified_audio 事件，有意编排用 authored，估时只用于筹划。
- 模板由 id 和 version 标识。paper、ink、accent 是六位十六进制颜色，scale 控制文字倍率。bookends 锁首尾意图。固定结构可再用 sequence 列出全片意图顺序，允许变长时省略。layout 取下表的同类替换项，例如 `{"rank":"table"}`。gap 控制两次强调动作的最短秒数，quiet_intents 可列出始终静止的意图。单次留白在 visual 里设 still 为 true。读速和停留遵守共用标准，caption_cps 取制作单对应上限。
- 先锁真实混音，再出有声片。声明模板 audio 为 true、target_lufs 为平台目标，时间线 requires_audio 为 true，mix 指向等长本地音轨，sound_design 按镜头用 source 和 source_elements 数组 `["mix"]`。声音来源与授权沿用[声音规范](audio-and-media.md)。单独需要原生分轨、逐事件音效或特殊数理引擎时，使用[定制管线](code-animation.md)。静音样例明确选 quiet。禁止擅自用静音替代缺音。

每个 visual 都有 intent、title。下表的额外字段直接决定可展示的内容。

| 意图 | 默认组件 | 额外字段 | 可替换为 |
|---|---|---|---|
| open / emphasize | headline / focus | 无 | 互换 |
| ask | question | 无 | headline |
| answer / explain | reveal / definition | body | 互换 |
| cite | quote | source | — |
| compare | comparison | items 两项 | — |
| process / cause | steps / flow | items 两到五项 | 互换 |
| sequence | chronology | items 两到五项 | steps |
| verify / conclude | checklist / summary | items 两到五项 | 互换 |
| measure | metric | fact 引用单点 | — |
| rank | bars | fact 引用多点 | table |
| trend | line | fact 引用有序等间距数据 | table |
| lookup | table | fact 引用多点 | bars |
| show | evidence | image 本地图片、source 出处 | — |

facts 以引用名为键，每条写 source、unit、points。points 是按原始口径给出的 `[[标签, 数值], ...]`，多点取二到六项。图形、显示数值与出处来自同一条记录。柱图使用零基线，负数或不等间距趋势改用表格。脚本能检查引用、数值和格式，事实与出处是否相符仍由 Agent 对照原始材料。素材中的数字、步骤序号不自动成为统计值。图片使用本地 PNG、WebP 或 JPEG。

## 2. 样片和对话改稿

在 Skill 根执行。HF 指向本地锁定的 HyperFrames 包，CHROME 为已核验的 Chromium 可执行文件，GSAP 为本地 3.14.2 脚本。另需 Python Playwright、Pillow、FFmpeg 与 ffprobe。使用可信本地依赖，过程目录放在工程内，保留源文件及路径。每次输出到独立目录。

```sh
python3 scripts/series.py sample examples/series-style.json examples/series-episode.json work \
  --runtime "$HF" --browser "$CHROME" --gsap "$GSAP"
```

取报告中的 movie 做终态验收，向作者交付成片。反馈如“开头再短一点，后面都不动”，先定位 hook 事件。基于 `python3 scripts/series.py hash episode.json` 返回的摘要，Agent 准备 change.json。

```json
{
  "route": "B", "base": "<hash>", "reason": "只精简开头",
  "changes": [
    {"path": ["events", "@hook", "visual", "title"],
     "before": "时间花在哪儿了？", "after": "等多久？"}
  ]
}
```

```sh
python3 scripts/series.py edit episode.json change.json episode-v2.json > history-v2.json
python3 scripts/series.py undo episode-v2.json history-v2.json episode-v3.json
python3 scripts/series.py redo episode-v3.json history-v2.json episode-v4.json
```

- 路线 A 对 shots 源表用 route A，可另传 profile。路线 C 对 EDL 用 C。B 用原时间线。模板用 style，改规则的同时改 version。path 是对象键、列表下标字符串或 @ 加稳定 id。替换、增删或移动多项可整体替换父数组。每组改动核对旧值并在发布新文件前校验可逆性与原生结构。输出是同目录的新 JSON。保留每次返回的历史记录，撤销与重做均校验整个版本。
- 原生结构合法后，继续按项目验证。B 改完重出样片或按已确认版本重跑该集，模板语义与排版在出片前检查。A 继续原镜头请求、候选选版与稳定性验证，C 继续流校验与装配。对局部修改，按[画面核验](code-animation.md)用 compare_frames 检查影响范围。改字幕不自动伪造相应旁白锚点。
- 栏目反馈如“以后这类数据都用表格”，改模板的 layout 和 version，旧模板、旧确认记录和成片保留。横竖版分别出样。作者明确同意当前样片用于后续集数后才可执行 confirm，记录真实原话或可追溯依据。不可把开发授权、技术通过或无人回复当作模板确认。

## 3. 批量执行与恢复

```sh
python3 scripts/series.py confirm "$TAKE" approved.json --confirmation "$CONFIRMATION"
python3 scripts/series.py batch style.json episodes.json work --lock approved.json \
  --runtime "$HF" --browser "$CHROME" --gsap "$GSAP"
```

TAKE 指向样片报告里的 take.json。清单 episodes.json 形如 `[{"id":"ep01","source":"01/timeline.json"},{"id":"ep02","source":"02/timeline.json"}]`。按清单目录解析。单独预检时把 batch 改成 preflight，去掉 --lock。批次内先检查全部待制集，再逐集渲染。已确认样片的源文件、成片、运行时和回执须保持可核验。确认记录防误用与过期，不承担身份认证。

检查 run-*.json。清单或确认失败整批停止。单集错误写入 failures，其他通过预检的集继续运行。修复后在相同目录重跑同一清单，内容与依赖一致且成片验证通过的集才会复用。过期集写入新路径。退出码 0 为全部完成，1 为有单集失败，2 为命令或整批前提有误。

每集按实际字体检查布局、字幕行数、阅读时长、画面覆盖和跳转，再核对完整解码、首帧与代表帧、声音布线和有声片响度。抽帧比对仅用于发现导出错画面。渲染回执标记 rendered_not_reviewed。Agent 继续完成[终态验收与交付](delivery-and-qa.md)，保留视听待验项。模板确认不授予对外发布权限。

跨集复用的共享空镜或垫片池在进入白名单前，应先做一次全源视觉复核，防止单条瑕疵素材扩散至多集；多集批产每完成单集终审并确认盘外归档后，应滚动清理该集 `build/` 等中间预编码分段（仅保留轻量时间线与台账），避免磁盘线性膨胀。
