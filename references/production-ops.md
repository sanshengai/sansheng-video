# 多渠道并行生产与多窗口隔离契约

> 适用场景：同时驱动多类视频后端（网页订阅台、多车道浏览器池、云 GPU 开源模型等）或多窗口并发执行不同视频任务。所有脚本均为零常驻进程（SQLite WAL 原子账本 + 文件门禁），开箱即用、不依赖后台守护服务。

## 一、默认整单元同源锁定（Unit-Level Backend Pinning）

不同视频模型家族在色彩、锐度、运动学与原生音频采样率上存在显著差异。**同一生产单元（通常为一集）默认锁死单一后端家族，绝不静默混拼**：

- **`exclusive`（默认）**：整个单元锁定单一 `family`（如 `flow-omni`、`muse`、`openweights-h3`、`grok`）。多渠道并行加速靠**整单元横向分流**（如 A 集走 Flow、B 集走 Muse、C 集走云 GPU 开源模型），既拉满全通道吞吐又保每集画风统一。
- **`role-partitioned`（显式特例）**：仅当制作单明确按视觉语法分区（如 `dialogue → flow-omni`、`broll → muse`、`montage → openweights-h3`）时允许启用；每个镜头必须显式声明已注册 `role`，未声明角色即硬拒。
- **三道确定性门禁（`scripts/unitctl.py`）**：
  1. **派发门禁（`check-dispatch` / `assemble_shot_requests.py --unit`）**：投产前按全表校验所有镜头的角色、家族与能力边界（例如对白镜禁派给 `verified_lip_dialogue: false` 的家族），即使 `--shots` 只编单镜也不放过全表违规。
  2. **不可变入库门禁（`admit`）**：落盘 `raw/<shot>/<aspect>/<attempt_id>/` 前核对真实解码、`sha256`、家族匹配、`ffprobe` 物理指纹（如拒绝 32 kHz 开源片冒充 48 kHz 后端）及租约 fencing token；违规原片隔离至 `raw/_quarantine/`，绝不静默覆盖既有版本。
  3. **装配前门禁（`check` / `qa_delivery.py --unit-dir`）**：成片装配与交付验收前逐条复核 `selections/selection.json` 的回执哈希与媒体指纹，防手动替换或跨窗误拷贝。
- **重锁协议（`repin`）**：已入库 0 条原片时允许自动改锁；已入库 ≥1 条原片后，改锁必须显式记录审批人与理由并带 `--restart` 将旧原片移入 `raw/_superseded/`，禁止新旧混装。

```sh
# 1. 锁定单元并按全表门禁编译分发清单
python3 scripts/unitctl.py pin <unit_dir> --unit-id ep101 --family flow-omni
python3 scripts/assemble_shot_requests.py shots.json --unit <unit_dir> --profile flow-i2v --lint --manifest-json <unit_dir>/dispatch.json --out <unit_dir>/prompts

# 2. 原片入库（位置参数：unit_dir video_mp4 receipt_json）、选片与装配前门禁
python3 scripts/unitctl.py admit <unit_dir> tmp.mp4 receipt.json [--dispatch-manifest <unit_dir>/dispatch.json] [--fleet-ledger ~/.sansheng/fleet/fleet.db]
python3 scripts/unitctl.py select <unit_dir> --shot S01 --aspect 16:9 --attempt a01
python3 scripts/unitctl.py check <unit_dir> [--dispatch-manifest <unit_dir>/dispatch.json]
```

## 二、零常驻多窗口防打架（`scripts/fleet_lease.py`）

多窗口、多项目并发时，通过统一 SQLite WAL 账本（默认 `~/.sansheng/fleet/fleet.db`）的 `BEGIN IMMEDIATE` 原子事务协调资源，无需常驻进程：

1. **原子占位与单调 Fencing Token**：每次借用账号/车道/出口/GPU 时，账本一次性锁定目标资源集并返回单调递增 `generation` 令牌；远端执行端与入库门禁校验该令牌，彻底杜绝过期进程覆盖新任务结果。
2. **本地与远端区分探活**：`liveness_kind=local` 校验本机 PID 存活，进程异常退出后过期租约自动回收；`liveness_kind=remote`（远端主机或云 GPU 任务）绝不因心跳短延迟盲抢，而是标为 `stale-unknown` 并等待远端对账或显式回收，防双跑烧额度。
3. **全局频控门与 `SUBMIT_INTENT` 幂等**：同一出口代理的冷却期、云算力抢卡间隔（如 30s）由账本 `rate_gates` 全局强制；远端点击/提交前先登记 `SUBMIT_INTENT`，断网超时后优先按项目列表零成本回捞，避免重复提交。
4. **单窗满载，多窗礼让（Work-Conserving Fair Share）**：只有一个窗口在跑时，允许 `claim --max all` 吃满全部可用健康渠道；第二窗口加入等待队列后，账本按权重/类型（短音频任务优先于长视频分块）对超额持仓置 `yield_requested=true`，持有方在当前镜头或时间块边界平稳释放，绝不硬杀在跑镜头。
5. **硬安全边界**：
   - `billing=metered`（按量付费接口）默认硬拒，必须提供显式授权凭证与预算上限方可借用。
   - 不同鉴权与计费体系（例如网页订阅额度与云端 GPU 计算节点）默认独立计量（`enforce_principal_mutex: false`），仅在同体系易冲突时按策略开启主身份互斥。
   - 公共仓库与配置模板严禁写入真实账号、密码、代理端口或私有机位信息；私有实例清单由独立 profile 目录的 `fleet.json` 注入，并通过 `python3 setup.py --check-fleet` 验通。
