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

Workflow design also drew conceptual inspiration from open community write-ups on structured video direction, clean-context film review, STEM visualization, and Blender-to-Omni 3D spatial guidance (including Xilo, Openverse/Pexels public APIs, and public creator notes).

In v4.1.0, paragraph-level explainer staging (`references/explainer-motion.md`), clean-room deterministic stage primitives (`scripts/explainer_kit.py`), and multi-beat layout/motion gates (`scripts/audit_svg_dom_layout.mjs`) were independently implemented in MIT-licensed code with conceptual inspiration from the following open-source repositories (no third-party source files, runtime libraries, fonts, media, or prompts are redistributed):

- `iart-ai/explainer-video-skills` (`9daaea469961`, MIT) — single-stage spatial continuity, 80% safe-frame sizing, 5-step progressive disclosure, outline-then-fill, and 2D painter-ordered SVG isometric shading.
- `charlie947/motion-graphics-skills` (`229022ebca76`, MIT) — shared-element transformation continuity, origin ghost outlines, bracket-snap framing, and flowing-path arrival response rings.
- `PHANTOMTONYT/motion-design-skills` (`1aba2ac2e1af`, MIT) — Reads Sheet 1-read-per-beat discipline, deferred SVG `marker-end` attachment, dynamic `yMax(t)` chart axis rescaling, and scoped 3-seed SVG line-boil.
- `wzwailr/creating-explainer-videos-skill` (`68f7a06b7bad`, MIT) — knowledge-topology visual grammar routing, cue-to-action coverage & anti-placeholder checks, and caption safe-zone enforcement.
- `juliuschun/svg-animation` (`da6187704e23`, MIT) — explicit blocked-flow causal state contrast (carrier stops before closed gate while downstream remains dormant).
- `BusyBee3333/animated-explainer-skills` (`c1dd704`, MIT) — sequential occupancy, VO-sync enum-dump/early-payoff diagnostics, and 0.5s temporal overlap auditing with explicit `data-ovl-ok` allowlists.
- `geeklee/srt-whiteboard-animation` (`696a724`, MIT) — paragraph-granularity scene grouping, narrative-role beat order, and future-element reveal mask invariants.
- `artemnovitckii/claude-animation-skills` (`MIT`) — true-to-scale flat-vector stacking, directional crescent shading, Mulberry32 deterministic PRNG, and SVG pivot-shift avoidance.
- `Barty-Bart/motion-graphics` (`MIT`) — closed-form damped harmonic spring camera math, staggered text-swap anti-ghosting, hidden-scene font preloading, and `will-change: transform` scale-blur avoidance.
- `heygen-com/hyperframes` & `heygen-com/hyperframes-community-skills` (`Apache-2.0`, methodology reference only) — quantized `stepEase` frame-stepping over smooth camera, timeline event-density dead-air gating, nested-wrapper velocity overlap, and no-idle-wobble discipline.
- `Tejashmakwana/motionmaxxing` (`8c8ec0f`, `Apache-2.0`, methodology reference only) — seam handoff devices and objective static-stretch diagnostics.

No third-party media, prompts, music, or fonts are bundled.
