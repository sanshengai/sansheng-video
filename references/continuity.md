# 连续性：前后镜对得上，改稿不多花钱

> 适用于有人物、道具或故事的多镜 AI 视频。提示词写法见 [镜头卡](shot-card.md)，生成流程见 [AI 视频](ai-video.md)。

原则只有一条：**成片里实际发生的，比计划更算数。** 看完一镜，先记下画面里真实的样子，再写下一镜。

## 一、记状态

在 `shots.json` 里给有连续性要求的镜头写 `state`。只写会被看见、会影响前后镜的东西：

```json
{"id": "S03", "gap": "两小时后",
 "state": {
   "start": {"time": "夜", "place": "巷口",
             "people": {"wang": {"wears": "深蓝棉袄", "look": "短发", "left": "空手", "right": "红伞", "place": "门边"}},
             "props": {"灯笼": {"is": "圆形，亮着", "at": "屋檐下"}}},
   "end": {"people": {"wang": {"right": "空手"}}}}}
```

- `end` 只写这一镜里变了的。空手写“空手”或 `empty`，不写就是没记录，不参与比对。
- 有意跳时间、换场合、插回忆时写 `gap`。没有 `gap` 的变化会被当成穿帮。
- `people` 可写 `wears`、`look`、`left`、`right`、`place`；道具可写一句话，或分成 `is`（样子）和 `at`（在哪）。

## 二、每出一镜，更新一次

```sh
# 看片后记下实际状态，马上知道后面哪些镜头要跟着改
python3 scripts/continuity.py observe shots.json S03 --actual actual.json --clip raw/S03.mp4 --state '{"end": {"people": {"wang": {"right": "空手"}}}}'
# 写下一镜前，看它该从什么状态开始
python3 scripts/continuity.py next shots.json S04 --actual actual.json
# 整段检查
python3 scripts/continuity.py check shots.json --actual actual.json
```

实际状态存在单独的 `actual.json`，不改镜头表，所以不影响已提交请求的核对。

检查结果分两种。**冲突**：东西变了样，或紧挨着的两镜里位置、左右手对不上，要改。**提示**：写了 `gap`，或中间隔了别的镜头、可能在画面外动过，看一眼即可。它只比较你记下的文字，没记的看不出来；“藏青外套”和“深蓝外套”这类同义说法会被当成不同，记录时用同一个叫法。

## 三、提示词写眼前，不写“同上”

每条视频单独生成，模型看不到上一镜。把“same woman as before”“接上一镜”换成这一镜里看得见的样子：穿什么、手里有什么、站在哪。检查器会提示这类写法。

过肩镜只写前景人物的后脑勺和肩膀，少让模型多造一张脸。最后一拍只收住动作，不加新动作。

### 角色资产分级与原创描述边界

- **分级判据**：按角色是否跨镜重复、是否露正脸与是否有情绪戏划分，不写死出场秒数（短促但多次复现的角色仍须升级）。
- **A 级（核心复现 / 正脸情绪戏）**：先出完整三视图锁定服装与特征，再铺各镜首帧。
- **B 级（单场配角）与 C 级（远景群像）**：B 级备单面概念卡锁进首帧即可；C 级用剪影、背影或循环动作表达。
- **公开或商用原创 IP**：提示词优先纯媒介、纸张、笔触与光影描述，规避在世导演、工作室及作品名，并目检成图防撞现成角色（私人练习、评论与获授权改编为例外）。

## 四、生成前先看整段

```sh
python3 scripts/continuity.py board shots.json --out board.jpg --frames frames/ --takes 2 --looks looks.json
```

一张图看完整段首帧，换脸、换衣、场景错位比逐张看更容易发现。命令同时给出预计积分；价格取自 [model-facts.json](model-facts.json)，没有单价的镜头会单独列出，以提交页报价为准。

新画风的第一集，把拼图和额度给作者看一次。认可后记下原话，后续集数画风不变就不再问：

```sh
python3 scripts/continuity.py approve shots.json --looks looks.json --board board.jpg --words "作者的原话"
```

## 五、改稿后只重做该重做的

```sh
python3 scripts/continuity.py impact 旧shots.json 新shots.json --changed-file frames/S02.png
```

分三组并写理由：`redo` 要重做，`review` 先看一眼再定，`keep` 不动。只改声音的镜头归 `review`，画面留着，后期换声音。图片换了内容但没换文件名时，用 `--changed-file` 告诉它。倒影、袖口、背影这类没登记人物却可能露出来的镜头，它按文字猜，仍要亲眼看。

## 六、审片：一项不行就不收

每条片逐项回答有没有问题，不打分。人脸走样的片子，画面再美也不能靠平均分通过。

```sh
python3 scripts/continuity.py judge verdicts.json
```

`verdicts.json` 形如 `{"S03-a01": {"face_or_hand": false, "action_failed": true, …}}`，要回答的项：`face_or_hand` 人脸或手变形、`extra_or_missing` 多出或少了东西、`action_failed` 主动作没做完、`physics` 物理不通、`unwanted_cut` 中途切镜、`text_on_screen` 乱字、`continuity` 前后对不上、`ending` 接不上下一镜、`sound` 声音出错。没回答的算“未判”，不算通过。

## 七、返修先分类，一次改一处

| 类型 | 什么时候选 |
|---|---|
| `keep` 保留 | 毛病观众看不出来 |
| `post` 后期修 | 裁头尾、换声音、调色能解决 |
| `edit` 局部编辑 | 只有一小块不对，平台支持视频编辑 |
| `reroll` 原词重抽 | 提示词没问题，这次运气不好 |
| `rewrite` 改写 | 每次都错在同一处 |

```sh
python3 scripts/continuity.py rework rework.jsonl --shot S03 --kind rewrite --factor camera \
  --why "推近时背景变形" --old shots-v1.json --new shots-v2.json
```

改写只动一个因素，脚本会比对前后镜头表；同时改了两处会拒绝登记，因为那样分不清是哪处起了作用。重拍两次仍不过就换路：改首尾帧、拆短镜、局部编辑或换模型。
