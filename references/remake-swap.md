# 路线 A · 参考片复刻与局部元素替换

> 适用场景：借鉴一条优秀参考短片的剪辑节奏、构图与运镜，高保真复刻或增量替换其中的产品、人物、场景、服装、灯光等局部元素。
> 边界：**拉片拆镜归上游视频分析工具**（产出 `remake-manifest/1.0` JSON 中间表示）；本 Skill 只消费该 IR 编译双套提示词并做确定性机检。

## 一、两条执行路径选型

| 路径 | 适用前提 | 推荐场景 |
|---|---|---|
| **路径 1 · 首帧重绘 + 单图 I2V** | 目标平台不支持深度/动作参考视频，或替换幅度极大（换整体画风/主体形态） | 静图工具逐镜重绘首帧 → 走 [ai-video.md](ai-video.md) `i2v-continuous` / `flow-i2v` |
| **路径 2 · 深度/动作参考视频 + 多图全能参考（推荐）** | 目标平台支持参考视频 + `@image1..@imageN`（Seedance / 可灵 Omni / MiniMax H3 / MAGI-2 等） | 保留原片复杂运镜与节奏，仅替换产品、模特、场景或光影 |

## 二、编译、增量替换与机检命令

```sh
# 1. 原版高保真复刻 + 替换版双套提示词编译（自动按切点分包 P01..Pn、生成上传清单与 SHA-256）
python3 scripts/compile_remake_plan.py remake_plan.json \
  --platform seedance --swap swap_round1.json --lint --out out/

# 2. 多轮累加替换（保留前几轮已锁槽位，本轮只覆盖新增改动）
python3 scripts/compile_remake_plan.py remake_plan.json \
  --platform kling --swap swap_round1.json --swap swap_round2.json --cumulative \
  --lint --workbench-html out/workbench.html --out out/

# 3. 单独运行 omni-ref 提示词三项硬拦截
python3 scripts/lint_video_prompt.py out/prompts.json --mode omni-ref \
  --forbidden-terms "OldBrand,OldTagline" --ref-count 3
```

仓内最小离线示例见 `examples/remake-minimal/`（零外部 API 密钥，30 秒可验证完整编译与对照工作台）。

## 三、三项硬拦截与商用合规底线

1. **原片品牌词防泄露（`source_brand_leak`）**：替换版提示词严禁残留原片品牌名、水印文字或专属卖点，须在清单 `forbidden_source_terms` 显式登记并经 `--lint` 拦截。
2. **参考图编号强对齐（`ref_index_mismatch`）**：正文引用的 `@image1..@imageN` 必须与本段实际上传图数量和顺序 100% 匹配，避免模型把人物图错当产品图。
3. **切点分段时长守恒（`segment_duration_exceeded`）**：分包仅允许落在真实镜头切点，单段总时长不得超出目标平台上限。
4. **商用音频默认剥离**：参考视频仅借结构与运动，**严禁把原片受版权保护的配乐或人声带入商用成片**；交付前默认剥离参考音轨并替换为自有/授权配乐与旁白。
