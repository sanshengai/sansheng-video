# 参考片复刻与局部元素替换（Remake & Slot Swap）

当用户看到一条现成的参考视频（产品展示、快切广告、强视觉开场或叙事短片），希望**沿用其镜头语言、节奏与空间调度，仅替换其中部分元素（如产品、人物、场景、光影或服装）**做成自己的内容时，按本页执行。

本页与 [生成镜头](generated-shots.md)、[镜头请求契约](shot-request-template.md) 配合使用：先分清复刻路径，再用结构化槽位 IR 编译出原版与替换版双套请求并过机检，最后回到既有装配、混音与 `qa_delivery.py` 交付链。

---

## 一、两条执行路径（按参考片类型选）

| 路径 | 适用片型 | 怎么做 | 推荐入口 |
|---|---|---|---|
| **路径 1 · 首帧重绘 + 单图 I2V** | 剧情、知识讲解、中慢节奏镜头，或仅有单图 I2V 入口 | 沿用参考片逐镜构图与光影关系，先用生图工具把替换元素融进每镜首帧，再走 `assemble_shot_requests.py --profile muse-i2v-continuous`（或 `still` / `action`） | Muse 或任意单图 I2V |
| **路径 2 · 深度参考视频 + 多图全能参考** | 快切广告、产品微距、强运动轨迹、换品/换人需保空间一致 | 先将参考片转为时间一致性灰阶深度视频（如开源 `Video-Depth-Anything` Small / Apache 2.0），再配合按序编号的替换图 `@image1..@imageN` 与打包后的分段提示词提交 | Seedance 2.0/2.5、可灵、MiniMax H3、MAGI-2 |

> 不论哪条路径，**都不承诺一次直出完整成片**：高风险镜头（微距材质、手物接触、人物近景）先以 720P 试跑 1 段确认无漂移，再切 1080P 跑其余段落。

---

## 二、逐镜拉片与四条防翻车检查

在进入编译前，把参考片整理为结构化 `remake-manifest/1.0` JSON（可由参考研究流程的逐镜切点预处理产出，也可手工填写）：

1. **扫光/反光 vs 物理运镜分离**：先看固定空间锚点（台面边缘、柱框、物体轮廓）是否位移；锚点不动仅高光带滑过时，只写光源/反光移动，禁写推拉摇移。
2. **局部人体、手物接触链与开合机构**：明确是否出现半脸、指尖或手部入画，写清握持方式与旋盖／翻盖／按压等真实机构。
3. **原片文字与品牌卖点硬隔离**：将原片品牌名、商标文字与口播卖点全部记入 `forbidden_source_terms`，由 `lint_video_prompt.py` 的 `source_brand_leak` 规则硬拦截，绝不混进复刻提示词。
4. **忠实复刻骨架 vs 可选升级建议分开**：`shots[]` 忠实记录原片调度；想改节奏或镜头时另写进 `upgrade_suggestions[]`。

---

## 三、局部元素替换原则（默认沿用原片 + 增量累加）

将可变元素拆为 5 个标准槽位（按需可扩展）：`product`（产品/主体）、`scene`（场景/台面）、`lighting`（光影/空气介质）、`talent`（人物/手部）、`wardrobe`（服装/道具）。

- **未传默认沿用原片**：未提供的槽位保持 `status: "keep_source"`，编译时显式声明沿用参考视频原样，不改动无关镜头。
- **结构化 IR 重编译（不做脆弱正则硬替）**：受影响的镜头在槽位 `shot_overrides[shot_id]` 中按新材质重写光学与接触关系（如透明玻璃瓶换成哑光纸盒时，同步改折射描写为漫反射）；未写 `shot_overrides` 时自动注入结构化槽位绑定与 `@imageN` 标签。
- **多轮累加不丢前改**：加 `--cumulative` 在既有 `remake_state.json` 上叠加下一轮换材（如第一轮换产品，第二轮再换人物，不覆盖第一轮结果）。
- **双版交付 + 按段重排编号**：同时产出「原版高保真复刻（`original_*.txt`）」与「元素替换版（`swapped_*.txt`）」，并按目标平台单段时长上限在真实切点处自动打包为 `P01..Pn`；每段自动重排该段实际用到的 `@image1..@imageM` 上传顺序，并在 `upload_manifest.json` 用 **SHA-256** 绑定文本与素材顺序。

---

## 四、全能参考入口适配卡（8 项实测口径）

下表按 [镜头请求契约 §四](shot-request-template.md#四入口适配卡与主流模型范式) 的 8 项框架整理；各平台网页端/API 能力随版本变化，发任务前以当次实际界面契约为准，未核实项保留未知。

| 项 | 多参考 / 全能参考入口（Seedance 2.0/2.5、可灵、MiniMax H3、MAGI-2） |
|---|---|
| 投递方式 | 网页工作区或用户自备已授权 API；本包不内置付费算力、不代发外部生成 |
| 锁怎么传 | 每段 `P01..Pn` 独立携带画幅、视频参考用途、未替换槽位锁定与本段逐镜描述，不依赖跨段记忆 |
| 参考图与视频 | 视频参考槽放灰阶深度视频（锁运镜与空间）；图片参考槽严格按 `upload_manifest.json` 顺序传 `@image1..@imageM`，正文 `@imageN` 必须与上传数量一一对应 |
| 取用时长与分段 | 按目标平台单次上限（常见 5s / 10s / 15s）在真实切点边界自动打包 `P01..Pn`，绝不在镜头中间截断；单镜超上限由 `segment_duration_exceeded` 拦截提醒拆镜 |
| 运镜与用词 | 单段内多镜必须显式写明切点（`Hard cut` / `硬切` + 景别/动势），禁写“转到/来到”防模型做成连镜摇移；扫光反光与物理运镜分开写 |
| 声音 | 试跑对节拍时深度视频可暂带原声；**对外发布必须剥离原片音轨/BGM**，替换为原创或合法授权配音、拟音与配乐，再走 `qa_delivery.py` 与真实听审 |
| 批量与额度 | 先挑 1 段高风险镜头（手物接触/微距/近景）以 720P 试跑核对无漂移，再切 1080P 跑其余段落 |
| 失败信号 | 换品后材质仍像原物（补 `shot_overrides` 改材质光影描写）、手物穿模（降动作负荷或拆镜）、切点漂移 >0.3s（缩短单段时长或在后期按切点微裁） |

---

## 五、命令行编译、机检与离线工作台

```sh
# 1. 编译原版 + 元素替换版（自动按切点分段 + 机检源品牌词泄露与 @imageN 对齐）
python3 scripts/compile_remake_plan.py remake_plan.json \
  --swap-file swap_round1.json \
  --platform seedance --segment-max-s 10 \
  --depth-video depth_ref.mp4 \
  --out build/remake_r1 --lint

# 2. 第二轮累加换人物（保留第一轮已换的产品，不覆盖）
python3 scripts/compile_remake_plan.py remake_plan.json \
  --cumulative --state build/remake_r1/remake_state.json \
  --set-slot "talent=young presenter holding the bottle naturally" \
  --slot-image "talent=assets/presenter.png" \
  --platform seedance --out build/remake_r2 --lint \
  --workbench-html build/remake_r2/workbench.html

# 3. 单镜头表直接编译全能参考格式
python3 scripts/assemble_shot_requests.py shots.json --profile omni-ref --lint --out build/omni_prompts
```

`--workbench-html` 为可选输出：生成零外部依赖的单文件离线 HTML 工作台，支持原片／深度视频／复刻片拉幕对照、原版与替换版一键复制（整片与 `P01..Pn`）、槽位状态表、平台操作步骤与 SHA-256 指纹核对。

---

## 六、版权与音频合规红线

- **严禁直接商用原片音轨、配乐、商标文字或他人原创脚本卖点**。
- `compile_remake_plan.py` 默认开启商用剥离提示（`commercial_strip_audio=True`）；仅在内部测试节奏时传 `--draft-keep-audio`。
- 成片拼接后沿现有交付链重配自有／授权音轨，核对 `ATTRIBUTION.md`、`qa_delivery.py` 与真实视听验收。
