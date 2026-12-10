# Third-party notices & inspirations

Original project code and instructions are MIT. Adapted portions below retain their upstream terms; the MIT root license does not replace Apache-2.0 terms on those portions.

## Adapted & vendored code

| File | Upstream | Locked commit | Terms |
|---|---|---|---|
| `scripts/validate_edl.py` and `tests/test_edl_validation.py` | `guigulaoshi/music-video-director-skill` (`mvd/validate.py`) | `06abf674e936eefd69f053759f673e3c72f71e2e` | MIT, full notice in `LICENSES/music-video-director-MIT.txt` |
| `scripts/vendor/video-director/qa_video.py` | `win4r/video-director` (`video-director/scripts/qa_video.py`) | `4747e5c153509ef7f8f7fd1a0aad6acfda36280d` | MIT, full notice in `scripts/vendor/video-director/LICENSE` (file unchanged; sha256 in `UPSTREAM.json`). Timeline translation, platform loudness targets and Chinese summary live in `scripts/qa_delivery.py` |
| `scripts/normalize_loudness.py` | `KyaniteLabs/mcp-video` (`mcp_video/engine_audio_normalize.py`) | `ba9d64048f936e88ee3d3b18aa1d3f1fa7a0cd7e` | Apache-2.0, full notice in `LICENSES/mcp-video-Apache-2.0.txt` |
| `scripts/check_merge_compat.py` | `KyaniteLabs/mcp-video` (`mcp_video/merge_guardrails.py`) | `ba9d64048f936e88ee3d3b18aa1d3f1fa7a0cd7e` | Apache-2.0, same license |

## Separately installed runtime dependencies (not bundled)

- [HyperFrames](https://github.com/heygen-com/hyperframes), Apache-2.0; adapter tested against 0.8.72.
- [GSAP](https://gsap.com/standard-license), standard license; used by project-authored animations.
- [Playwright](https://github.com/microsoft/playwright), Apache-2.0; optional browser DOM/seek verification.
- [FFmpeg](https://ffmpeg.org/legal.html), license depends on installed build.
- [NumPy](https://numpy.org/) (BSD-3-Clause) and [Pillow](https://python-pillow.org/) (MIT-CMU); optional delivery QA and cover export.
- [ManimGX](https://github.com/academa-labs/manimgx), optional STEM hybrid stage runtime (source MIT; prebuilt wheels include x264 under GPL-3.0-or-later; rendered MP4 outputs carry no copyleft restriction).
- [KaTeX](https://github.com/KaTeX/KaTeX), MIT; optional project-local offline formula renderer.
- [gflow-cli](https://github.com/ffroliva/gflow-cli) and [flow-mcp](https://github.com/ByteLandTechnology/flow-mcp), MIT; optional user-installed local automation tools for personal Google Flow web sessions (`references/ai-adapters.md`).

## Method-only credits

Workflow design also drew conceptual inspiration from open community write-ups on structured video direction, clean-context film review, STEM visualization, and Blender-to-Omni 3D spatial guidance (including Xilo, Openverse/Pexels public APIs, and public creator notes). No third-party media, prompts, music, or fonts are bundled.
