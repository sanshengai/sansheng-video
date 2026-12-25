#!/usr/bin/env node
/**
 * Browser Chromium DOM & SVG geometry preflight gate for HyperFrames 1920x1080 plates.
 *
 * Detects visual collisions & overflows BEFORE spending minutes rendering video:
 *   1. Missing `.stage` root or overflowing `.stage` scrollHeight
 *   2. `.topbar` `.hdr-lockup` colliding with `.era-pill` (< 20px gap or multi-line wrap)
 *   3. SVG `<text>` extending beyond `<svg viewBox>` bounds
 *   4. SVG `<text>` overflowing an enclosing card/pill `<rect>` border
 *   5. Pairwise SVG `<text>` bounding-box overlaps & unmasked `<line>`/`<polygon>`/`<circle>`/`<ellipse>` collisions
 *   6. Optional `--check-html-text`: HTML / `.katex` text block pairwise collisions & `.stage` clipping
 *   7. Optional `--forbid-outlined-svg`: flags curve/outline-only SVGs (e.g. Typst `<use>` glyphs with `0` `<text>`) whose text cannot be DOM-audited
 *
 * Usage:
 *   node audit_svg_dom_layout.mjs --html <file-or-dir> [--timeout-ms 15000] [--json]
 *       [--stage-selector .stage] [--max-stage-height 810]
 *       [--header-left-selector ".topbar .hdr-lockup"] [--header-right-selector ".topbar .era-pill"]
 *       [--sample-times auto|end|t1,t2] [--explainer-gates] [--check-html-text] [--forbid-outlined-svg]
 *   node audit_svg_dom_layout.mjs --self-test
 */
import fs from "node:fs";
import path from "node:path";
import os from "node:os";
import { pathToFileURL } from "node:url";
import { createRequire } from "node:module";

function loadPlaywright(playwrightFrom) {
  const candidates = [];
  if (playwrightFrom) {
    const p = path.resolve(playwrightFrom);
    candidates.push(p.endsWith(".json") ? p : path.join(p, "package.json"));
  }
  if (process.env.SANSHENG_PLAYWRIGHT_FROM) {
    const p = path.resolve(process.env.SANSHENG_PLAYWRIGHT_FROM);
    candidates.push(p.endsWith(".json") ? p : path.join(p, "package.json"));
  }
  for (const base of [process.cwd(), path.dirname(new URL(import.meta.url).pathname)]) {
    let cur = path.resolve(base);
    while (true) {
      candidates.push(path.join(cur, "package.json"));
      const parent = path.dirname(cur);
      if (parent === cur) break;
      cur = parent;
    }
  }
  for (const pkg of candidates) {
    if (fs.existsSync(pkg)) {
      try {
        return createRequire(pkg)("playwright");
      } catch {
        // try next candidate
      }
    }
  }
  return createRequire(import.meta.url)("playwright");
}

function findChromiumExecutable(chromium) {
  try {
    const pwExec = chromium.executablePath();
    if (pwExec && fs.existsSync(pwExec)) return pwExec;
  } catch {
    // ignore missing default binary
  }
  const hfBase = path.join(os.homedir(), ".cache/hyperframes/chrome/chrome-headless-shell");
  if (fs.existsSync(hfBase)) {
    for (const ver of fs.readdirSync(hfBase).sort().reverse()) {
      const bin = path.join(hfBase, ver, "chrome-headless-shell-mac-arm64", "chrome-headless-shell");
      if (fs.existsSync(bin)) return bin;
    }
  }
  return undefined;
}

async function auditOnePage(page, htmlPath, timeoutMs, opts = {}) {
  const stageSel = opts.stageSelector || ".stage";
  const maxStageHeight = opts.maxStageHeight ?? 810;
  const headerLeftSel = opts.headerLeftSelector || ".topbar .hdr-lockup";
  const headerRightSel = opts.headerRightSelector || ".topbar .era-pill";
  const sampleTimesOpt = opts.sampleTimes || "end";
  const explainerGates = Boolean(opts.explainerGates);
  const checkHtmlText = Boolean(opts.checkHtmlText);
  const forbidOutlinedSvg = Boolean(opts.forbidOutlinedSvg);

  await page.goto(pathToFileURL(path.resolve(htmlPath)).href, { waitUntil: "load", timeout: timeoutMs });
  // Preload hidden/deferred fonts before seeking so glyph widths never shift mid-timeline
  const meta = await page.evaluate(async () => {
    if (document.fonts) {
      const loads = [];
      for (const f of document.fonts) {
        if (typeof f.load === "function") loads.push(f.load().catch(() => {}));
      }
      if (loads.length) await Promise.all(loads);
      if (document.fonts.ready) await document.fonts.ready;
    }
    let duration = 0;
    if (window.__timelines && typeof window.__timelines === "object") {
      for (const tl of Object.values(window.__timelines)) {
        if (tl && typeof tl.duration === "function") {
          const d = Number(tl.duration() || 0);
          if (Number.isFinite(d) && d > duration) duration = d;
        }
      }
    }
    const beats = Array.isArray(window.__stageBeats) ? window.__stageBeats : [];
    return { duration, beats };
  });

  // Resolve list of {label, time} checkpoints to audit on the same page instance
  const checkpoints = [];
  if (sampleTimesOpt === "end") {
    checkpoints.push({ label: "", time: null });
  } else if (sampleTimesOpt === "auto") {
    const dur = meta.duration || 0;
    const rawTimes = new Set();
    for (const b of meta.beats) {
      if (b && Number.isFinite(Number(b.at))) {
        rawTimes.add(Math.min(dur || Number(b.at) + 0.5, Number(b.at) + Math.min(0.6, Number(b.dur || 0) * 0.8 + 0.15)));
      }
    }
    if (dur > 0.2) {
      const steps = Math.min(8, Math.max(3, Math.ceil(dur / 1.8)));
      for (let i = 1; i < steps; i++) rawTimes.add(Number(((dur * i) / steps).toFixed(3)));
      rawTimes.add(Number(Math.max(0, dur - 0.05).toFixed(3)));
    }
    const sorted = [...rawTimes].filter((t) => Number.isFinite(t) && t >= 0).sort((a, b) => a - b);
    if (sorted.length === 0) {
      checkpoints.push({ label: "", time: null });
    } else {
      for (const t of sorted) checkpoints.push({ label: `@t=${t.toFixed(2)}s `, time: t });
    }
  } else {
    const parsed = String(sampleTimesOpt)
      .split(",")
      .map((s) => parseFloat(s.trim()))
      .filter((t) => Number.isFinite(t) && t >= 0);
    if (parsed.length === 0) checkpoints.push({ label: "", time: null });
    else for (const t of parsed) checkpoints.push({ label: `@t=${t.toFixed(2)}s `, time: t });
  }

  const allIssues = [];
  const seenIssues = new Set();
  const pushUnique = (msg) => {
    if (!seenIssues.has(msg)) {
      seenIssues.add(msg);
      allIssues.push(msg);
    }
  };

  for (const cp of checkpoints) {
    await page.evaluate((seekTime) => {
      if (window.__timelines && typeof window.__timelines === "object") {
        for (const tl of Object.values(window.__timelines)) {
          if (!tl) continue;
          if (seekTime === null) {
            if (typeof tl.progress === "function") tl.progress(1);
          } else if (typeof tl.seek === "function") {
            tl.seek(seekTime, false);
          }
        }
      }
    }, cp.time);
    await page.waitForTimeout(20);

    const frameIssues = await page.evaluate(({ stageSel, maxStageHeight, headerLeftSel, headerRightSel, explainerGates, checkHtmlText, forbidOutlinedSvg }) => {
      const issues = [];
      const stage = document.querySelector(stageSel);
      if (!stage) {
        issues.push(`missing required ${stageSel} container`);
        return issues;
      }

      const lockup = headerLeftSel ? document.querySelector(headerLeftSel) : null;
      const pill = headerRightSel ? document.querySelector(headerRightSel) : null;
      if (lockup && pill) {
        const lr = lockup.getBoundingClientRect();
        const pr = pill.getBoundingClientRect();
        if (lr.height > 88) {
          issues.push(`${headerLeftSel} wrapped taller than 88px (${lr.height.toFixed(1)}px)`);
        }
        if (pr.left - lr.right < 20) {
          issues.push(`header gap between ${headerLeftSel} and ${headerRightSel} is ${(pr.left - lr.right).toFixed(1)}px (< 20px)`);
        }
      }

      const sr = stage.getBoundingClientRect();
      if (stage.scrollHeight > stage.clientHeight + 4 && stage.clientHeight > 0) {
        issues.push(`${stageSel} vertical overflow: scrollHeight=${stage.scrollHeight} > clientHeight=${stage.clientHeight}`);
      }
      if (maxStageHeight > 0 && sr.height > maxStageHeight) {
        issues.push(`${stageSel} height ${sr.height.toFixed(1)}px exceeds ${maxStageHeight}px safe zone`);
      }

      function segIntersectsRect(x1, y1, x2, y2, rx0, ry0, rx1, ry1) {
        if (Math.max(x1, x2) < rx0 || Math.min(x1, x2) > rx1 || Math.max(y1, y2) < ry0 || Math.min(y1, y2) > ry1) {
          return false;
        }
        const steps = 12;
        for (let i = 0; i <= steps; i++) {
          const t = i / steps;
          const px = x1 + (x2 - x1) * t;
          const py = y1 + (y2 - y1) * t;
          if (px >= rx0 && px <= rx1 && py >= ry0 && py <= ry1) return true;
        }
        return false;
      }

      function isOpaqueFill(fill) {
        if (!fill || fill === "none" || fill === "transparent") return false;
        if (fill.startsWith("rgba(")) {
          const m = fill.match(/rgba\([^,]+,[^,]+,[^,]+,\s*([0-9.]+)\s*\)/);
          return !m || parseFloat(m[1]) >= 0.88;
        }
        return true;
      }

      // Check full ancestor opacity/visibility chain so hidden parent groups never false-flag
      function isEffectivelyVisible(el, root) {
        let cur = el;
        while (cur && cur !== root && cur.nodeType === 1) {
          const cs = getComputedStyle(cur);
          if (cs.display === "none" || cs.visibility === "hidden" || parseFloat(cs.opacity || "1") <= 0.08) {
            return false;
          }
          cur = cur.parentElement;
        }
        return true;
      }

      function overlapToken(el) {
        let cur = el;
        while (cur && cur.nodeType === 1) {
          const tok = cur.getAttribute("data-ovl-ok");
          if (tok) return tok;
          cur = cur.parentElement;
        }
        return null;
      }

      const svgs = [...document.querySelectorAll("svg")];
      for (let si = 0; si < svgs.length; si++) {
        const svg = svgs[si];
        if (!isEffectivelyVisible(svg, document.body)) continue;
        const svgRect = svg.getBoundingClientRect();
        if (svgRect.width <= 48 && svgRect.height <= 48) continue;
        const vb = svg.viewBox?.baseVal;
        if (!vb || vb.width <= 0 || vb.height <= 0) continue;

        const allNodes = [...svg.querySelectorAll("*")];
        const domOrder = new Map(allNodes.map((n, idx) => [n, idx]));
        const visible = (el) => isEffectivelyVisible(el, svg);

        const rects = [...svg.querySelectorAll("rect")]
          .filter(visible)
          .map((r) => ({
            el: r,
            idx: domOrder.get(r) ?? 0,
            x: r.x.baseVal.value,
            y: r.y.baseVal.value,
            w: r.width.baseVal.value,
            h: r.height.baseVal.value,
            fill: r.getAttribute("fill") || getComputedStyle(r).fill,
          }));

        const texts = [...svg.querySelectorAll("text")]
          .filter((t) => visible(t) && (t.textContent || "").trim().length > 0)
          .map((t) => {
            const b = t.getBBox();
            return {
              el: t,
              idx: domOrder.get(t) ?? 0,
              label: (t.textContent || "").trim().slice(0, 32),
              ovlTok: overlapToken(t),
              isCaption: t.getAttribute("data-role") === "caption",
              x: b.x,
              y: b.y,
              w: b.width,
              h: b.height,
              cx: b.x + b.width / 2,
              cy: b.y + b.height / 2,
            };
          });

        const lines = [...svg.querySelectorAll("line")]
          .filter(visible)
          .map((l) => ({
            el: l,
            idx: domOrder.get(l) ?? 0,
            x1: l.x1.baseVal.value,
            y1: l.y1.baseVal.value,
            x2: l.x2.baseVal.value,
            y2: l.y2.baseVal.value,
          }));

        const polys = [...svg.querySelectorAll("polygon")]
          .filter(visible)
          .map((p) => {
            const pts = [...p.points].map((pt) => ({ x: pt.x, y: pt.y }));
            return { el: p, idx: domOrder.get(p) ?? 0, b: p.getBBox(), pts };
          });

        const circles = [...svg.querySelectorAll("circle")]
          .filter(visible)
          .map((c) => ({
            el: c,
            idx: domOrder.get(c) ?? 0,
            cx: c.cx.baseVal.value,
            cy: c.cy.baseVal.value,
            r: c.r.baseVal.value,
            fill: c.getAttribute("fill") || getComputedStyle(c).fill,
          }));

        const maskAfter = (obstacleIdx, cx, cy, textIdx) =>
          rects.some(
            (r) =>
              r.idx > obstacleIdx &&
              r.idx < textIdx &&
              isOpaqueFill(r.fill) &&
              cx >= r.x &&
              cx <= r.x + r.w &&
              cy >= r.y &&
              cy <= r.y + r.h
          ) ||
          circles.some(
            (c) =>
              c.idx > obstacleIdx &&
              c.idx < textIdx &&
              isOpaqueFill(c.fill) &&
              (cx - c.cx) ** 2 + (cy - c.cy) ** 2 <= c.r ** 2
          );

        for (const t of texts) {
          if (
            t.x < vb.x - 2 ||
            t.y < vb.y - 2 ||
            t.x + t.w > vb.x + vb.width + 2 ||
            t.y + t.h > vb.y + vb.height + 2
          ) {
            issues.push(
              `SVG#${si} text "${t.label}" [${t.x.toFixed(1)},${t.y.toFixed(1)}..${(t.x + t.w).toFixed(1)},${(t.y + t.h).toFixed(1)}] clips viewBox [0,0..${vb.width},${vb.height}]`
            );
          }
          if (explainerGates && !t.isCaption && vb.height >= 400 && (t.y + t.h) > vb.y + vb.height * 0.86) {
            issues.push(
              `CAPTION_SAFEZONE_INTRUSION: SVG#${si} text "${t.label}" bottom ${(t.y + t.h).toFixed(1)} exceeds 86% safe floor ${(vb.y + vb.height * 0.86).toFixed(1)}`
            );
          }

          const enclosing = rects
            .filter(
              (r) =>
                r.w >= 40 &&
                r.h >= 24 &&
                r.w < vb.width * 0.94 &&
                t.cx >= r.x - 8 &&
                t.cx <= r.x + r.w + 8 &&
                t.cy >= r.y &&
                t.cy <= r.y + r.h
            )
            .sort((a, b) => a.w * a.h - b.w * b.h)[0];

          if (enclosing) {
            if (
              t.x < enclosing.x - 2.5 ||
              t.x + t.w > enclosing.x + enclosing.w + 2.5 ||
              t.y < enclosing.y - 2.5 ||
              t.y + t.h > enclosing.y + enclosing.h + 2.5
            ) {
              issues.push(
                `SVG#${si} text "${t.label}" [${t.x.toFixed(1)}..${(t.x + t.w).toFixed(1)}] overflows enclosing rect [${enclosing.x.toFixed(1)}..${(enclosing.x + enclosing.w).toFixed(1)}, y=${enclosing.y.toFixed(1)}..${(enclosing.y + enclosing.h).toFixed(1)}]`
              );
            }
          }

          const ix0 = t.x + 3;
          const iy0 = t.y + 3;
          const ix1 = t.x + t.w - 3;
          const iy1 = t.y + t.h - 3;
          if (ix1 > ix0 && iy1 > iy0) {
            for (const ln of lines) {
              const isStrikeAfterText = ln.idx > t.idx && Math.abs(ln.y2 - ln.y1) <= 2;
              if (!isStrikeAfterText && !maskAfter(ln.idx, t.cx, t.cy, t.idx) && segIntersectsRect(ln.x1, ln.y1, ln.x2, ln.y2, ix0, iy0, ix1, iy1)) {
                issues.push(
                  `SVG#${si} line (${ln.x1},${ln.y1})->(${ln.x2},${ln.y2}) crosses text "${t.label}"`
                );
              }
            }
            for (const pg of polys) {
              if (maskAfter(pg.idx, t.cx, t.cy, t.idx)) continue;
              const pb = pg.b;
              const ow = Math.min(ix1, pb.x + pb.width) - Math.max(ix0, pb.x);
              const oh = Math.min(iy1, pb.y + pb.height) - Math.max(iy0, pb.y);
              if (ow > 4 && oh > 4) {
                issues.push(`SVG#${si} polygon overlaps text "${t.label}" by ${ow.toFixed(1)}x${oh.toFixed(1)}`);
              }
            }
          }
        }

        for (let i = 0; i < texts.length; i++) {
          for (let j = i + 1; j < texts.length; j++) {
            const a = texts[i];
            const b = texts[j];
            if (a.ovlTok && a.ovlTok === b.ovlTok) continue;
            const ow = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x);
            const oh = Math.min(a.y + a.h - 3, b.y + b.h - 3) - Math.max(a.y + 3, b.y + 3);
            if (ow > 3 && oh > 2) {
              issues.push(`SVG#${si} texts overlap (${ow.toFixed(1)}x${oh.toFixed(1)}): "${a.label}" vs "${b.label}"`);
            }
          }
        }

        if (
          forbidOutlinedSvg &&
          texts.length === 0 &&
          svg.getAttribute("data-svg-role") !== "illustration" &&
          !overlapToken(svg)
        ) {
          const useNodes = [...svg.querySelectorAll("use")].filter(visible);
          const hasGlyphDefs = Boolean(
            svg.querySelector('defs [id^="glyph"], defs symbol[id^="glyph"], g[class*="typst"], [aria-label]')
          );
          const densePaths = [...svg.querySelectorAll("path")].filter(visible).length >= 16;
          if ((useNodes.length >= 2 && (hasGlyphDefs || useNodes.some((u) => /glyph/i.test(u.getAttribute("href") || u.getAttribute("xlink:href") || "")))) || (hasGlyphDefs && densePaths)) {
            issues.push(
              `OUTLINED_TEXT_UNAUDITABLE: SVG#${si} contains outlined glyph shapes (${useNodes.length} <use>, 0 <text>); use native <text>/HTML KaTeX or mark pure artwork with data-svg-role="illustration"`
            );
          }
        }
      }

      if (checkHtmlText) {
        const INLINE_TAGS = new Set(["SPAN", "SUB", "SUP", "B", "STRONG", "I", "EM", "CODE", "SMALL", "MARK", "U", "ABBR"]);
        const isHiddenMathTwin = (el) => {
          let cur = el;
          while (cur && cur !== stage && cur.nodeType === 1) {
            if (cur.classList?.contains("katex-mathml")) return true;
            const cs = getComputedStyle(cur);
            if (
              (cs.clip === "rect(1px, 1px, 1px, 1px)" || cs.clipPath === "inset(50%)") &&
              parseFloat(cs.width || "0") <= 2 &&
              parseFloat(cs.height || "0") <= 2
            ) {
              return true;
            }
            cur = cur.parentElement;
          }
          return false;
        };

        const getCleanVisibleLabel = (root) => {
          const clone = root.cloneNode(true);
          for (const hidden of clone.querySelectorAll(".katex-mathml")) hidden.remove();
          return (clone.textContent || "").replace(/\s+/g, " ").trim().slice(0, 40);
        };

        const measureVisibleContentRect = (root) => {
          let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
          const addRect = (rc) => {
            if (!rc || rc.width <= 0.5 || rc.height <= 0.5) return;
            if (rc.left < minX) minX = rc.left;
            if (rc.top < minY) minY = rc.top;
            if (rc.right > maxX) maxX = rc.right;
            if (rc.bottom > maxY) maxY = rc.bottom;
          };
          const walk = (node) => {
            if (node.nodeType === 3) {
              if ((node.nodeValue || "").trim().length > 0) {
                const rg = document.createRange();
                rg.selectNode(node);
                addRect(rg.getBoundingClientRect());
              }
              return;
            }
            if (node.nodeType !== 1) return;
            if (node.closest("svg") || isHiddenMathTwin(node) || !isEffectivelyVisible(node, document.body)) return;
            if (node.classList?.contains("katex")) {
              const face = node.querySelector(".katex-html") || node;
              addRect(face.getBoundingClientRect());
              return;
            }
            for (const ch of node.childNodes) walk(ch);
          };
          walk(root);
          if (!Number.isFinite(minX)) return null;
          return { left: minX, top: minY, right: maxX, bottom: maxY, width: maxX - minX, height: maxY - minY };
        };

        const atomicBlocks = [];
        const claimedRoots = new Set();
        const markClaimed = (root) => {
          claimedRoots.add(root);
          for (const d of root.querySelectorAll("*")) claimedRoots.add(d);
        };

        const hasDirectText = (el) => {
          for (const ch of el.childNodes) {
            if (ch.nodeType === 3 && (ch.nodeValue || "").trim().length > 0) return true;
          }
          return false;
        };

        const isInlineFlowChild = (c) => {
          if (c.closest("svg")) return false;
          const cs = getComputedStyle(c);
          if (cs.position === "absolute" || cs.position === "fixed") return false;
          return INLINE_TAGS.has(c.tagName) || c.classList?.contains("katex") || cs.display.startsWith("inline");
        };

        // Pass 1: Paragraph / mixed-inline containers (e.g. a row mixing Chinese text + inline .katex + <sub>/<sup>)
        for (const el of stage.querySelectorAll("*")) {
          if (claimedRoots.has(el) || el.closest("svg") || isHiddenMathTwin(el)) continue;
          if (!isEffectivelyVisible(el, document.body)) continue;
          if (el.classList?.contains("katex") || INLINE_TAGS.has(el.tagName)) {
            const cs = getComputedStyle(el);
            if (cs.position !== "absolute" && cs.position !== "fixed" && el.parentElement !== stage) continue;
          }
          const nonSvgChildren = [...el.children].filter((c) => !c.closest("svg") && !isHiddenMathTwin(c));
          const hasSubBlocks = nonSvgChildren.some((c) => !isInlineFlowChild(c) && (c.textContent || "").trim().length > 0);
          if (hasSubBlocks) continue;

          const label = getCleanVisibleLabel(el);
          if (!label) continue;
          if (!hasDirectText(el) && !nonSvgChildren.some((c) => isInlineFlowChild(c))) continue;

          const r = measureVisibleContentRect(el);
          if (!r || r.width <= 1 || r.height <= 1) continue;
          atomicBlocks.push({
            el,
            label,
            ovlTok: overlapToken(el),
            isCaption: Boolean(el.closest('[data-role="caption"]')),
            x: r.left,
            y: r.top,
            w: r.width,
            h: r.height,
          });
          markClaimed(el);
        }

        // Pass 2: Any remaining standalone .katex or [data-text-atomic] blocks
        for (const kt of stage.querySelectorAll(".katex, [data-text-atomic]")) {
          if (claimedRoots.has(kt) || kt.closest("svg")) continue;
          if (!isEffectivelyVisible(kt, document.body) || isHiddenMathTwin(kt)) continue;
          const r = measureVisibleContentRect(kt);
          const label = getCleanVisibleLabel(kt);
          if (r && r.width > 1 && r.height > 1 && label.length > 0) {
            atomicBlocks.push({
              el: kt,
              label,
              ovlTok: overlapToken(kt),
              isCaption: Boolean(kt.closest('[data-role="caption"]')),
              x: r.left,
              y: r.top,
              w: r.width,
              h: r.height,
            });
          }
          markClaimed(kt);
        }

        if (sr.width > 0 && sr.height > 0) {
          for (const b of atomicBlocks) {
            if (
              b.x < sr.left - 3 ||
              b.y < sr.top - 3 ||
              b.x + b.w > sr.right + 3 ||
              b.y + b.h > sr.bottom + 3
            ) {
              issues.push(
                `HTML text "${b.label}" [${(b.x - sr.left).toFixed(1)},${(b.y - sr.top).toFixed(1)}..${(b.x + b.w - sr.left).toFixed(1)},${(b.y + b.h - sr.top).toFixed(1)}] clips ${stageSel} [0,0..${sr.width.toFixed(1)},${sr.height.toFixed(1)}]`
              );
            }
            if (explainerGates && !b.isCaption && sr.height >= 400 && (b.y + b.h - sr.top) > sr.height * 0.86) {
              issues.push(
                `CAPTION_SAFEZONE_INTRUSION: HTML text "${b.label}" bottom ${(b.y + b.h - sr.top).toFixed(1)} exceeds 86% safe floor ${(sr.height * 0.86).toFixed(1)}`
              );
            }
          }
        }

        for (let i = 0; i < atomicBlocks.length; i++) {
          for (let j = i + 1; j < atomicBlocks.length; j++) {
            const a = atomicBlocks[i];
            const b = atomicBlocks[j];
            if (a.el.contains(b.el) || b.el.contains(a.el)) continue;
            if (a.ovlTok && a.ovlTok === b.ovlTok) continue;
            const ow = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x);
            const oh = Math.min(a.y + a.h - 2, b.y + b.h - 2) - Math.max(a.y + 2, b.y + 2);
            if (ow > 3 && oh > 2) {
              issues.push(
                `HTML text blocks overlap (${ow.toFixed(1)}x${oh.toFixed(1)}): "${a.label}" vs "${b.label}"`
              );
            }
          }
        }
      }

      return issues;
    }, { stageSel, maxStageHeight, headerLeftSel, headerRightSel, explainerGates, checkHtmlText, forbidOutlinedSvg });

    for (const iss of frameIssues) {
      pushUnique(`${cp.label}${iss}`);
    }
  }

  // Timeline event-density dead-air gate (explainer mode)
  if (explainerGates && meta.duration > 4.5 && meta.beats.length > 0) {
    const sortedBeats = meta.beats
      .filter((b) => b && Number.isFinite(Number(b.at)))
      .sort((a, b) => Number(a.at) - Number(b.at));
    let cursor = 0;
    for (const b of sortedBeats) {
      const start = Number(b.at);
      const gap = start - cursor;
      if (gap > 3.8 && b.kind !== "hold") {
        pushUnique(`DEAD_BEAT_WINDOW: ${gap.toFixed(2)}s gap (${cursor.toFixed(2)}s..${start.toFixed(2)}s) exceeds 3.80s without semantic event or explicit hold`);
      }
      cursor = Math.max(cursor, start + Number(b.dur || 0));
    }
    const tailGap = meta.duration - cursor;
    if (tailGap > 3.8) {
      pushUnique(`DEAD_BEAT_WINDOW: ${tailGap.toFixed(2)}s tail gap (${cursor.toFixed(2)}s..${meta.duration.toFixed(2)}s) exceeds 3.80s`);
    }
  }

  return allIssues;
}

async function runAudit(files, timeoutMs, playwrightFrom, opts = {}) {
  const { chromium } = loadPlaywright(playwrightFrom);
  const executablePath = findChromiumExecutable(chromium);
  const browser = await chromium.launch({
    headless: true,
    ...(executablePath ? { executablePath } : {}),
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  const results = [];
  try {
    const context = await browser.newContext({ viewport: { width: 1920, height: 1080 } });
    const page = await context.newPage();
    for (const file of files) {
      const issues = await auditOnePage(page, file, timeoutMs, opts);
      results.push({ file, ok: issues.length === 0, issues });
    }
    await context.close();
  } finally {
    await browser.close();
  }
  return results;
}

async function runSelfTest(playwrightFrom) {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "hf-dom-audit-test-"));
  const baseCss = `
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body { width: 1920px; height: 1080px; background: #0D1015; font-family: "PingFang SC", sans-serif; }
    .topbar { display: flex; justify-content: space-between; align-items: center; padding: 24px 72px; }
    .hdr-lockup { display: flex; align-items: center; gap: 16px; white-space: nowrap; }
    .era-pill { padding: 8px 18px; border-radius: 99px; white-space: nowrap; }
    .stage { width: 1776px; height: 784px; margin: 0 auto; }
  `;
  const wrap = (topbar, body) => `<!doctype html><html><head><meta charset="utf-8"><style>${baseCss}</style></head><body>${topbar}<div class="stage">${body}</div></body></html>`;

  const cleanFile = path.join(tmpDir, "clean.html");
  fs.writeFileSync(
    cleanFile,
    wrap(
      `<div class="topbar"><div class="hdr-lockup"><span>Series · L01 Short Title</span></div><div class="era-pill">第一幕</div></div>`,
      `<svg viewBox="0 0 800 200" style="width:800px;height:200px;"><rect x="20" y="20" width="260" height="80" rx="8" fill="#102922"/><text x="150" y="68" text-anchor="middle" fill="#fff" font-size="24">short label</text></svg>`
    )
  );

  const missingStageFile = path.join(tmpDir, "missing-stage.html");
  fs.writeFileSync(missingStageFile, `<!doctype html><html><body><div>No stage</div></body></html>`);

  const topbarCollideFile = path.join(tmpDir, "topbar-collide.html");
  fs.writeFileSync(
    topbarCollideFile,
    `<!doctype html><html><head><meta charset="utf-8"><style>${baseCss}</style></head><body><div class="topbar"><div class="hdr-lockup" style="width:1700px;overflow:visible;"><span>Very wide title colliding into pill</span></div><div class="era-pill">第一幕</div></div><div class="stage"></div></body></html>`
  );

  const svgOverflowFile = path.join(tmpDir, "svg-text-overflow.html");
  fs.writeFileSync(
    svgOverflowFile,
    wrap(
      `<div class="topbar"><div class="hdr-lockup"><span>L01</span></div><div class="era-pill">第一幕</div></div>`,
      `<svg viewBox="0 0 800 200" style="width:800px;height:200px;"><rect x="40" y="40" width="160" height="70" rx="8" fill="#102922"/><text x="120" y="82" text-anchor="middle" fill="#fff" font-size="28">make / let / have + us · see / hear</text></svg>`
    )
  );

  const lineCrossTextFile = path.join(tmpDir, "line-cross-text.html");
  fs.writeFileSync(
    lineCrossTextFile,
    wrap(
      `<div class="topbar"><div class="hdr-lockup"><span>L01</span></div><div class="era-pill">第一幕</div></div>`,
      `<svg viewBox="0 0 800 200" style="width:800px;height:200px;"><line x1="20" y1="80" x2="600" y2="80" stroke="#F2D492" stroke-width="5"/><text x="300" y="88" text-anchor="middle" fill="#3AEAB6" font-size="26">跨过去状态跃迁</text></svg>`
    )
  );

  try {
    const res = await runAudit([cleanFile, missingStageFile, topbarCollideFile, svgOverflowFile, lineCrossTextFile], 15000, playwrightFrom);
    const byName = Object.fromEntries(res.map((r) => [path.basename(r.file), r]));
    if (!byName["clean.html"].ok) {
      console.error("SELF-TEST FAIL: clean.html failed:", byName["clean.html"].issues);
      return 1;
    }
    for (const neg of ["missing-stage.html", "topbar-collide.html", "svg-text-overflow.html", "line-cross-text.html"]) {
      if (byName[neg].ok) {
        console.error(`SELF-TEST FAIL: ${neg} was NOT rejected!`);
        return 1;
      }
      console.log(`  [PASS rejected ${neg}]: ${byName[neg].issues[0]}`);
    }

    // Extended 4-quadrant tests for --check-html-text & --forbid-outlined-svg
    const emptyStageFile = path.join(tmpDir, "empty-stage.html");
    fs.writeFileSync(
      emptyStageFile,
      wrap(`<div class="topbar"><div class="hdr-lockup"><span>L01</span></div><div class="era-pill">第一幕</div></div>`, ``)
    );

    const katexCleanFile = path.join(tmpDir, "katex-clean-supsub.html");
    fs.writeFileSync(
      katexCleanFile,
      wrap(
        `<div class="topbar"><div class="hdr-lockup"><span>L01</span></div><div class="era-pill">第一幕</div></div>`,
        `<div style="padding:24px;color:#fff;font-size:28px;display:flex;flex-direction:column;gap:18px;">
          <div class="formula-row">当 <span class="katex" style="position:relative;display:inline-block;">
            <span class="katex-mathml" style="position:absolute;clip:rect(1px, 1px, 1px, 1px);padding:0;border:0;height:1px;width:1px;overflow:hidden;">x_0^2 + 1 = 0</span>
            <span class="katex-html" aria-hidden="true"><span>x</span><span style="font-size:18px;vertical-align:-0.25em;">0</span><span style="font-size:18px;vertical-align:0.45em;margin-left:-4px;">2</span><span> + 1 = 0</span></span>
          </span> 时无实数解</div>
          <div class="chem-row">电解反应：2H<sub>2</sub>O → 2H<sub>2</sub>↑ + O<sub>2</sub>↑</div>
          <svg data-svg-role="illustration" viewBox="0 0 200 80" style="width:200px;height:80px;"><defs><path id="glyph-0-1" d="M0,0 L10,10"/></defs><use href="#glyph-0-1" x="10" y="10"/><use href="#glyph-0-1" x="30" y="10"/></svg>
        </div>`
      )
    );

    const htmlCollideFile = path.join(tmpDir, "html-katex-collide.html");
    fs.writeFileSync(
      htmlCollideFile,
      wrap(
        `<div class="topbar"><div class="hdr-lockup"><span>L01</span></div><div class="era-pill">第一幕</div></div>`,
        `<div style="position:relative;width:800px;height:300px;color:#fff;font-size:32px;">
          <div class="katex" style="position:absolute;left:80px;top:60px;"><span class="katex-html">f(x) = a(x - h)² + k</span></div>
          <div style="position:absolute;left:110px;top:68px;">顶点坐标 (h, k) 判别式 Δ = 0</div>
        </div>`
      )
    );

    const outlinedSvgFile = path.join(tmpDir, "outlined-typst-svg.html");
    fs.writeFileSync(
      outlinedSvgFile,
      wrap(
        `<div class="topbar"><div class="hdr-lockup"><span>L01</span></div><div class="era-pill">第一幕</div></div>`,
        `<svg viewBox="0 0 600 180" style="width:600px;height:180px;">
          <defs><path id="glyph-0-1" d="M0,0 L14,0 L14,20 L0,20 Z"/></defs>
          <g class="typst-text"><use href="#glyph-0-1" x="40" y="50"/><use href="#glyph-0-1" x="58" y="50"/><use href="#glyph-0-1" x="76" y="50"/></g>
        </svg>`
      )
    );

    const extRes = await runAudit(
      [emptyStageFile, katexCleanFile, htmlCollideFile, outlinedSvgFile],
      15000,
      playwrightFrom,
      { checkHtmlText: true, forbidOutlinedSvg: true }
    );
    const extByName = Object.fromEntries(extRes.map((r) => [path.basename(r.file), r]));
    for (const pos of ["empty-stage.html", "katex-clean-supsub.html"]) {
      if (!extByName[pos].ok) {
        console.error(`SELF-TEST FAIL: ${pos} failed unexpectedly:`, extByName[pos].issues);
        return 1;
      }
      console.log(`  [PASS accepted ${pos}]`);
    }
    for (const neg of ["html-katex-collide.html", "outlined-typst-svg.html"]) {
      if (extByName[neg].ok) {
        console.error(`SELF-TEST FAIL: ${neg} was NOT rejected!`);
        return 1;
      }
      console.log(`  [PASS rejected ${neg}]: ${extByName[neg].issues[0]}`);
    }
    console.log("audit_svg_dom_layout --self-test PASSED (3/3 positive & empty cases passed; 6/6 negative mutations rejected).");
    return 0;
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
}

function parseArgs(argv) {
  const out = {
    html: null,
    selfTest: false,
    timeoutMs: 15000,
    json: false,
    playwrightFrom: null,
    stageSelector: ".stage",
    maxStageHeight: 810,
    headerLeftSelector: ".topbar .hdr-lockup",
    headerRightSelector: ".topbar .era-pill",
    sampleTimes: "end",
    explainerGates: false,
    checkHtmlText: false,
    forbidOutlinedSvg: false,
  };
  for (let i = 2; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--self-test") out.selfTest = true;
    else if (a === "--json") out.json = true;
    else if (a === "--html") out.html = argv[++i];
    else if (a === "--playwright-from") out.playwrightFrom = argv[++i];
    else if (a === "--timeout-ms") out.timeoutMs = parseInt(argv[++i], 10) || 15000;
    else if (a === "--stage-selector") out.stageSelector = argv[++i];
    else if (a === "--max-stage-height") out.maxStageHeight = parseInt(argv[++i], 10);
    else if (a === "--header-left-selector") out.headerLeftSelector = argv[++i];
    else if (a === "--header-right-selector") out.headerRightSelector = argv[++i];
    else if (a === "--sample-times") out.sampleTimes = argv[++i];
    else if (a === "--explainer-gates") out.explainerGates = true;
    else if (a === "--check-html-text") out.checkHtmlText = true;
    else if (a === "--forbid-outlined-svg") out.forbidOutlinedSvg = true;
    else throw new Error(`Unknown argument: ${a}`);
  }
  return out;
}

const args = parseArgs(process.argv);
if (args.selfTest) {
  process.exit(await runSelfTest(args.playwrightFrom));
}
if (!args.html) {
  console.error("Usage: audit_svg_dom_layout.mjs --html <file-or-dir> | --self-test");
  process.exit(2);
}

const target = path.resolve(args.html);
const st = fs.statSync(target);
const files = st.isDirectory()
  ? fs
      .readdirSync(target)
      .filter((f) => f.endsWith(".html"))
      .sort()
      .map((f) => path.join(target, f))
  : [target];

if (files.length === 0) {
  console.error(`No .html files found in ${target}`);
  process.exit(2);
}

const results = await runAudit(files, args.timeoutMs, args.playwrightFrom, {
  stageSelector: args.stageSelector,
  maxStageHeight: args.maxStageHeight,
  headerLeftSelector: args.headerLeftSelector,
  headerRightSelector: args.headerRightSelector,
  sampleTimes: args.sampleTimes,
  explainerGates: args.explainerGates,
  checkHtmlText: args.checkHtmlText,
  forbidOutlinedSvg: args.forbidOutlinedSvg,
});
const failed = results.filter((r) => !r.ok);
if (args.json) {
  console.log(JSON.stringify({ total: results.length, failed: failed.length, results }, null, 2));
} else {
  for (const r of failed) {
    console.error(`FAIL ${path.basename(r.file)}:`);
    for (const iss of r.issues) console.error(`  - ${iss}`);
  }
  console.log(`DOM_SVG_AUDIT: ${results.length - failed.length}/${results.length} passed`);
}
process.exit(failed.length ? 1 : 0);
