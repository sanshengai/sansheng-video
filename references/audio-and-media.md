# 共享底座 · 声音、素材与 Profile 接入

> 管理声音来源优先级、可选本地 `profile` 配置、开源在线音效/素材 CLI 与便携本地 TTS 入口。响度、真峰值与声音层级标准见 [standards.md](standards.md)。

## 一、资源与 Profile 接入机制

每次会话先在 Skill 根目录运行 `python3 setup.py --show-profile`：
- **未配置 Profile（纯开源中性模式）**：不依赖任何私有路径或密钥；按「项目已有素材 → 镜头原声 → 在线 CC 素材 → 本地/宿主配音」顺序推进。
- **已配置 Profile**（经 `SANSHENG_VIDEO_PROFILE_DIR` 环境变量或仓根 gitignored `profile/` 软链指向目录内的 `profile.json`）：
  - 读取返回的 `context_file`（以返回的 `root` 为根解析相对路径）；
  - `brand`：品牌色板与深/浅底原版 Logo 变体；
  - `media_library`：优先使用的本地精选素材库工具与用法说明；
  - `delivery`：覆写默认响度、信息流平台名单、字幕读速、封面尺寸与受管上云工具。

## 二、声音来源优先级与许可红线

1. **取用顺序**：保留合格的镜头/实拍原声 → 查询项目已有或 `profile` 声明的共享素材库 → 确实缺件时再在线检索开源素材或生成。
2. **许可硬底线**：
   - **CC0 / Public Domain**：可直接商用并自由剪辑；
   - **CC BY**：可商用，但必须在项目交付目录写入 `ATTRIBUTION.md` 标明作者、作品名、链接与许可版本；
   - **CC BY-NC / ND / SA 或来源不明**：**禁止直接进入对外发布成片**（须更换素材或取得明确书面授权）。
3. **混音与响度命令**：
   - 双轨/多轨混音（旁白 + 配乐闪避 + 音效）：`python3 scripts/mix_production_audio.py`
   - 独立两遍 EBU R128 响度归一：`python3 scripts/normalize_loudness.py input.mp4 --platform shipinhao --out output.mp4`（支持 `--lufs` 显式覆盖目标值，自动保持 48 kHz 采样率防时长漂移）。

## 三、便携开源素材与配音 CLI（无外部服务时可用）

### 1. Openverse 开源音效（`scripts/openverse_audio.py`）
- 仅检索可商用许可（CC0 / CC BY），每轮最多浏览 3 条候选并保存来源回执：
  ```sh
  python3 scripts/openverse_audio.py search "soft page turn" --limit 3
  python3 scripts/openverse_audio.py fetch <result.json> --out assets/page_turn.mp3
  ```

### 2. Pexels 实拍素材（`scripts/stock_media.py`）
- 配置 `PEXELS_API_KEY` 时直接 API 检索并写来源回执；未配 key 时输出同源浏览器检索链接，由用户或授权会话手动选取并登记授权：
  ```sh
  python3 scripts/stock_media.py search "forest sunlight" --orientation landscape --out stock/
  ```

### 3. 便携本地配音接口与对话表演（`scripts/synthesize_narration.py`）
- 若宿主或 `profile` 已指定专用配音服务（如云端批处理或统一旁白脚本），优先走宿主/profile 指定入口；纯离线便携环境可使用 `scripts/synthesize_narration.py`（支持用户自装的 Kokoro / VoxCPM2，配置示例见 `examples/tts/`，未安装时不自动下载）。
- **角色对话表演要点**：切分自然句间气口，按情绪而非固定机械倍率控速；多角色对白每句切点保留 0.1–0.2s 呼吸，避免字头字尾互咬。
