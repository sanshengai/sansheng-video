# 镜头卡：先写清这一镜，再翻译给模型

镜头卡只描述一镜要发生什么，不带任何模型的语法。编译器按目标模型和模式把它翻译成对应的提示词。旧 `shots.json` 不写镜头卡也能照常编译。

## 什么时候用

- 默认写法仍是 `classic`。镜头卡写法是可选项：命令加 `--prompt-style card`，或在单个镜头写 `"prompt_style": "card"`（镜头级优先）。
- 只写了 `card`、没写旧字段的镜头，用默认写法也能编译；两者都写时旧字段优先。
- 没有 `card` 的旧镜头加 `--prompt-style card`，会从旧字段自动推出镜头卡。

## 字段

| 字段 | 写什么 |
|---|---|
| `purpose` | 这一镜为什么存在。只给人看，不进提示词 |
| `start` / `end` | 开始和结束时画面是什么样。有首帧图时 `start` 不进图生提示词 |
| `action` | 一个主动作：`who` 谁、`part` 哪个部位、`move` 怎么动、`amount` 动多少、`result` 带来什么结果 |
| `steps` | 首尾帧之间按先后发生的变化。有 `steps` 时以它为准 |
| `camera` | `move` 怎么运镜，`from` / `to` 从哪到哪 |
| `sound` | `sfx` 动作声、`ambience` 环境声 |
| `refs` | 每张参考图一项：`id`、`take` 只取什么，可选 `shows` 图里是什么、`ignore` 不要什么。顺序就是上传顺序 |
| `keep` / `change` | 必须不变的、允许变化的。同一项不能两边都写 |
| `ending` | `settle` 动作收住；`cut_in_motion` 动到一半就切；`continue` 结束时还在动；`land_on_end_frame` 落到尾帧 |

一份能直接编译的 `shots.json`。`style` 和 `worlds` 都要写成“名字: 描述”，默认画风的名字是 `default`：

```json
{
  "locks": {
    "style": {"default": "Live-action, soft natural light"},
    "worlds": {"house": "An old timber house with a dim front room"},
    "characters": {}
  },
  "segments": {"house": {"world": "house"}},
  "shots": [
    {
      "id": "S07", "segment": "house", "seconds": 6, "profile": "flow-i2v", "frame_image": "door-first.png",
      "card": {
        "purpose": "推门时切到门外",
        "action": {"who": "the woman", "move": "leans her weight into the door and pushes the panel under her palm outward",
                   "amount": "until it is about half open", "result": "a band of daylight widens across the floor"},
        "camera": {"move": "static shot"},
        "sound": {"sfx": "old wood creaks", "ambience": "quiet room tone"},
        "keep": ["her clothes", "the room"],
        "ending": "cut_in_motion"
      }
    }
  ]
}
```

编译并检查：`python3 scripts/assemble_shot_requests.py shots.json --out out/ --lint`。

写的时候问三个问题：观众看得出谁在动、动了多少、最后怎样吗？图里已经有的东西是不是又说了一遍？结尾和下一镜接得上吗？

## 把动作写得看得见

写部位、方向、幅度和结果，少写形容词。下面是起点，按画面改：

| 东西 | 可以这样写 |
|---|---|
| 布料 | the hem lifts with the wind and falls back; the sleeve creases at the elbow as the arm bends |
| 头发 | loose strands lift across the cheek, then settle |
| 手 | the fingers close around the handle one by one; the thumb presses the lid shut |
| 液体 | a thin steady stream; the surface rises to two-thirds and ripples die out |
| 烟与蒸汽 | steam rises, thins and drifts to the left |
| 车辆 | the body leans outward in the turn; dust trails behind the rear wheels |
| 重物 | the knees bend first, then the box leaves the floor; the rope goes taut before the cart moves |
| 走路 | the heel lands first, weight shifts forward, the coat swings half a beat late |

先有原因，再有结果：门开了光才进来，绳子绷紧车才动。

## 竖屏短片：静音看前 3 秒

关掉声音只看前 3 秒，答得出这三个问题再生成后面：谁或什么是主角？正在发生什么？为什么要看下去？答不出就改首帧或第一个动作，不靠加快剪辑补救。一条片只留一个悬念、一次转折。这是经验做法，没有数据证明对所有题材都有效。

## 各模型怎么翻译

| 目标 | 写法 | 依据（核验日期 2026-12-26） |
|---|---|---|
| Flow Omni 图生、首尾帧 | 只写变化顺序、运镜起止和不变项；不加控制标签；不要的东西写成短句 | Google Omni 提示指南 |
| Flow Omni 参考图 | 用平实的话说明第几张图是什么、只取什么 | 同上 |
| Veo 文生 | 画风、场景、人物、动作、运镜、声音依次写全 | Google Veo 3.1 提示指南 |
| Muse | `@Image1` 从 1 计数，区分大小写；首帧与尾帧分别指明 | Muse 参数页。官方提示指南当时无法打开，未核对 |
| Grok 参考图 | `<IMAGE_0>` 从 0 计数；固定首帧时首帧占 `<IMAGE_0>` | xAI 视频文档 |
| 全能参考系 | `@image1` 从 1 计数，与上传顺序一致 | 各平台参数页，沿用现有编译规则 |
| MiniMax H3 | `[Shot 1]` 开头，结构化三段，声音单独成段 | MiniMax H3 官方提示指南 |
| LTX / Wan | 从首帧接着写动作的连贯段落 | 通用写法，未逐条核对官方指南 |

H3 同时使用参考图和尾帧时，先确认执行端会上传尾帧；有的执行端只附参考图。

## 验证到哪一步

结构按官方资料改写，编译和检查已通过。画面效果要靠实拍：同一镜头新旧各拍几条，打乱后盲评。没有做过实拍对比的模型，不要把镜头卡写法当成默认。
