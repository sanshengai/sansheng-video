# Minimal Reference-Remake & Slot-Swap Example (Offline, 30-Second Trial)

This synthetic 4-shot 9:16 example demonstrates `scripts/compile_remake_plan.py` without needing any external video API key or source video download.

## 1. Round 1 -- Swap Product Only (Keep Scene, Lighting & Talent from Source)

Run from the repository root:

```sh
python3 scripts/compile_remake_plan.py examples/remake-minimal/remake_plan.json \
  --swap-file examples/remake-minimal/swap_round1.json \
  --platform seedance --segment-max-s 5 \
  --out /tmp/remake-demo/r1 --lint \
  --workbench-html /tmp/remake-demo/r1/workbench.html
```

Inspect the generated files in `/tmp/remake-demo/r1/`:
- `original_full.txt` & `original_P01.txt` / `original_P02.txt` -- faithful baseline prompts with zero swap drift
- `swapped_full.txt` & `swapped_P01.txt` / `swapped_P02.txt` -- element-swapped prompts with `@image1` bound only to affected shots (`S01`, `S02`, `S04`) while `S03` stays untouched
- `upload_manifest.json` -- ordered upload checklist and SHA-256 delivery digest
- `workbench.html` -- self-contained offline HTML workbench (double-click to open locally)

## 2. Round 2 -- Cumulative Swap (Add Hand Presence Without Losing Round 1 Product)

```sh
python3 scripts/compile_remake_plan.py examples/remake-minimal/remake_plan.json \
  --cumulative --state /tmp/remake-demo/r1/remake_state.json \
  --set-slot "talent=Presenter hand gently steadying the ceramic flask lid" \
  --slot-image "talent=assets/presenter_hand.png" \
  --platform seedance --segment-max-s 5 \
  --out /tmp/remake-demo/r2 --lint \
  --workbench-html /tmp/remake-demo/r2/workbench.html
```

Notice `@image1` (ceramic flask) is preserved automatically and `@image2` (presenter hand) is layered onto `S02` and `S04` only.
