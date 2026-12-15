#!/usr/bin/env python3
"""Deterministic explainer motion-primitives engine & Stage Plan validator for Route B (HyperFrames + GSAP core).

Zero third-party Python dependencies. Emits an offline JS runtime (`explainer-kit.js`)
that drives every continuous motion primitive through GSAP-core JS property setters
(`EX.bindClock`, `lazy: false`) so frame states are 100% deterministic under both
HyperFrames rendering and silent `tl.seek(t)` DOM audits.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from html import escape
import json
import math
from pathlib import Path
import re
import sys
from typing import Any, Literal, Sequence


# ---------------------------------------------------------------------------
# WCAG 2.1 relative luminance & minimum alpha contrast solver
# ---------------------------------------------------------------------------

def _hex_to_rgb(hex_color: str) -> tuple[float, float, float]:
    s = (hex_color or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) != 6 or not re.fullmatch(r"[0-9a-fA-F]{6}", s):
        raise ValueError(f"Invalid hex color: {hex_color!r}")
    return (int(s[0:2], 16) / 255.0, int(s[2:4], 16) / 255.0, int(s[4:6], 16) / 255.0)


def _rgb_to_hex(rgb: tuple[float, float, float]) -> str:
    vals = [max(0, min(255, int(round(c * 255.0)))) for c in rgb]
    return f"#{vals[0]:02x}{vals[1]:02x}{vals[2]:02x}"


def _rel_luminance(rgb: tuple[float, float, float]) -> float:
    def _lin(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (_lin(v) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(fg_hex: str, bg_hex: str, *, alpha: float = 1.0) -> float:
    """Return WCAG 2.1 contrast ratio of `fg_hex` blended at `alpha` over opaque `bg_hex`."""
    a = max(0.0, min(1.0, float(alpha)))
    fr, fg, fb = _hex_to_rgb(fg_hex)
    br, bg, bb = _hex_to_rgb(bg_hex)
    blended = (fr * a + br * (1.0 - a), fg * a + bg * (1.0 - a), fb * a + bb * (1.0 - a))
    l1 = _rel_luminance(blended)
    l2 = _rel_luminance((br, bg, bb))
    hi, lo = (l1, l2) if l1 >= l2 else (l2, l1)
    return round((hi + 0.05) / (lo + 0.05), 4)


def min_text_alpha(ink_hex: str, ground_hex: str, ratio: float = 3.0) -> float:
    """Return minimum opacity in [0.0, 1.0] for `ink_hex` over `ground_hex` to meet `ratio`."""
    if contrast_ratio(ink_hex, ground_hex, alpha=1.0) < ratio:
        return 1.0
    lo, hi = 0.0, 1.0
    for _ in range(24):
        mid = (lo + hi) / 2.0
        if contrast_ratio(ink_hex, ground_hex, alpha=mid) >= ratio:
            hi = mid
        else:
            lo = mid
    return round(math.ceil(hi * 100.0) / 100.0, 2)


def _shade_hex(base_hex: str, delta: float) -> str:
    r, g, b = _hex_to_rgb(base_hex)
    if delta >= 0:
        return _rgb_to_hex((r + (1.0 - r) * delta, g + (1.0 - g) * delta, b + (1.0 - b) * delta))
    k = 1.0 + delta
    return _rgb_to_hex((r * k, g * k, b * k))


# ---------------------------------------------------------------------------
# Deterministic offline JS runtime (`explainer-kit.js`, GSAP core only)
# ---------------------------------------------------------------------------

def explainer_runtime_js() -> str:
    """Return zero-dependency deterministic JS runtime for HyperFrames + GSAP core."""
    return r"""/* explainer-kit.js — deterministic GSAP-core runtime for paragraph-level stages.
 * Every frame state is a pure function f(t) driven via JS property setters (lazy:false),
 * immune to silent tl.seek(t) event suppression and out-of-order frame seeks. */
(function (g) {
  "use strict";
  if (g.EX && g.StageKit) return;

  const ledger = (g.__stageLedger = g.__stageLedger || []);
  const beats = (g.__stageBeats = g.__stageBeats || []);

  function mulberry32(seed) {
    let a = (seed >>> 0) || 1;
    return function () {
      a = (a + 0x6D2B79F5) >>> 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function stepEase(base, dur, fps) {
    const rate = fps || 12;
    const easeFn = (g.gsap && typeof g.gsap.parseEase === "function")
      ? (g.gsap.parseEase(base || "power2.out") || function (p) { return p; })
      : function (p) { return p; };
    const steps = Math.max(1, Math.round((dur || 0.5) * rate));
    return function (p) {
      if (p <= 0) return 0;
      if (p >= 1) return 1;
      return easeFn(Math.floor(p * steps) / steps);
    };
  }

  // Closed-form 2nd-order damped harmonic oscillator step response S(tau, w, z) in [0..1]
  function spring(tau, w, z) {
    if (tau <= 0) return 0;
    const wn = w || 14;
    const zeta = (z === undefined || z === null) ? 0.85 : z;
    if (zeta < 0.9999) {
      const wd = wn * Math.sqrt(1 - zeta * zeta);
      const decay = Math.exp(-zeta * wn * tau);
      return 1 - decay * (Math.cos(wd * tau) + (zeta * wn / wd) * Math.sin(wd * tau));
    }
    if (zeta > 1.0001) {
      const sq = Math.sqrt(zeta * zeta - 1);
      const r1 = -wn * (zeta - sq);
      const r2 = -wn * (zeta + sq);
      return 1 - (r2 * Math.exp(r1 * tau) - r1 * Math.exp(r2 * tau)) / (r2 - r1);
    }
    return 1 - (1 + wn * tau) * Math.exp(-wn * tau);
  }

  // Pure-time superposition of spring targets: keys = [{at, to, w?, z?}, ...]
  function track(v0, keys, t) {
    let val = v0;
    let prev = v0;
    for (let i = 0; i < keys.length; i++) {
      const k = keys[i];
      const delta = k.to - prev;
      if (t > k.at) {
        val += delta * spring(t - k.at, k.w, k.z);
      }
      prev = k.to;
    }
    return val;
  }

  // Dual-mode seek-safe clock: property setter runs during both HyperFrames render & silent tl.seek(t)
  function bindClock(tl, dur, fn, at) {
    const start = at || 0;
    const span = Math.max(0.01, dur || 1);
    const driver = {
      _t: 0,
      get t() { return this._t; },
      set t(v) { this._t = v; fn(v); },
    };
    fn(0);
    tl.fromTo(driver, { t: 0 }, { t: span, duration: span, ease: "none", lazy: false, immediateRender: false }, start);
    return driver;
  }

  function swapText(tl, oldSel, newSel, at, opts) {
    const o = opts || {};
    const tOut = o.outDur || 0.12;
    const gap = o.gap || 0.07;
    const tIn = o.inDur || 0.24;
    if (oldSel) {
      tl.to(oldSel, { autoAlpha: 0, scale: 0.96, duration: tOut, ease: "power2.in", immediateRender: false }, at);
    }
    if (newSel) {
      tl.fromTo(newSel,
        { autoAlpha: 0, y: 6, scale: 0.98 },
        { autoAlpha: 1, y: 0, scale: 1, duration: tIn, ease: "power3.out", immediateRender: false },
        at + gap);
    }
    ledger.push({ kind: "swap_text", at: at, dur: gap + tIn, targets: [oldSel, newSel].filter(Boolean) });
  }

  function _q(sel) {
    return typeof sel === "string" ? document.querySelector(sel) : sel;
  }

  function _log(kind, opts, targets) {
    const o = opts || {};
    const entry = {
      kind: kind,
      cue: o.cue || null,
      at: Number(o.at || 0),
      dur: Number(o.dur || 0),
      targets: targets || [],
      means: o.means || null,
      reason: o.reason || null,
    };
    ledger.push(entry);
    if (o.beat !== false) {
      beats.push({ name: o.beatName || kind, at: entry.at, dur: entry.dur, kind: kind, reason: entry.reason });
    }
    return entry;
  }

  function build(tl, sel, opts) {
    const o = opts || {};
    const dur = o.dur || 0.45;
    const role = o.role || "node";
    if (role === "node") {
      tl.fromTo(sel, { autoAlpha: 0, scale: 0.92 },
        { autoAlpha: 1, scale: 1, duration: dur, ease: o.ease || "power3.out", immediateRender: false }, o.at || 0);
    } else if (role === "area") {
      tl.fromTo(sel, { autoAlpha: 0, scaleY: 0.05 },
        { autoAlpha: 1, scaleY: 1, duration: dur, ease: o.ease || "power2.out", immediateRender: false }, o.at || 0);
    } else {
      tl.fromTo(sel, { autoAlpha: 0, y: 8 },
        { autoAlpha: 1, y: 0, duration: dur, ease: o.ease || "power2.out", immediateRender: false }, o.at || 0);
    }
    _log("build", o, [sel]);
  }

  // Deferred marker-end: never shows arrowhead hanging in midair before stroke finishes
  function draw(tl, pathSel, opts) {
    const o = opts || {};
    const el = _q(pathSel);
    const dur = o.dur || 0.55;
    const at = o.at || 0;
    if (el) {
      el.setAttribute("pathLength", "1");
      if (o.arrow) el.removeAttribute("marker-end");
      const driver = {
        _p: 0,
        get p() { return this._p; },
        set p(v) {
          this._p = v;
          const clamped = Math.max(0, Math.min(1, v));
          el.style.opacity = clamped <= 0.001 ? "0" : "1";
          el.style.visibility = clamped <= 0.001 ? "hidden" : "visible";
          el.setAttribute("stroke-dasharray", "1");
          el.setAttribute("stroke-dashoffset", String(1 - clamped));
          if (o.arrow) {
            if (clamped >= 0.96) el.setAttribute("marker-end", "url(" + o.arrow + ")");
            else el.removeAttribute("marker-end");
          }
        },
      };
      driver.p = 0;
      tl.fromTo(driver, { p: 0 }, { p: 1, duration: dur, ease: o.ease || "power2.inOut", lazy: false, immediateRender: false }, at);
    }
    _log("draw", { ...o, at: at, dur: dur }, [pathSel]);
  }

  // Discrete carrier traveling along SVG path; supports stop in (0, 1] for blocked-flow causal contrast
  function packet(tl, pathSel, dotSel, opts) {
    const o = opts || {};
    const p = _q(pathSel);
    const d = _q(dotSel);
    const dur = o.dur || 0.65;
    const at = o.at || 0;
    const stop = (o.stop !== undefined && o.stop !== null) ? Math.max(0.05, Math.min(1, Number(o.stop))) : 1;
    if (p && d && typeof p.getTotalLength === "function") {
      const len = p.getTotalLength();
      const driver = {
        _k: -0.01,
        get k() { return this._k; },
        set k(v) {
          this._k = v;
          if (v <= 0.001 || (stop >= 0.999 && v >= 0.999 && !o.keepAtEnd)) {
            d.style.opacity = "0";
            d.style.visibility = "hidden";
            return;
          }
          const u = Math.min(stop, Math.max(0, v) * stop);
          const pt = p.getPointAtLength(u * len);
          d.setAttribute("cx", pt.x.toFixed(2));
          d.setAttribute("cy", pt.y.toFixed(2));
          d.style.opacity = "1";
          d.style.visibility = "visible";
        },
      };
      driver.k = 0;
      tl.fromTo(driver, { k: 0 }, { k: 1, duration: dur, ease: o.ease || "none", lazy: false, immediateRender: false }, at);
    }
    _log("packet", { ...o, at: at, dur: dur }, [pathSel, dotSel]);
  }

  // Continuous semantic flow along path (requires `means` describing the physical process)
  function flow(tl, pathSel, dotSels, opts) {
    const o = opts || {};
    if (!o.means || !String(o.means).trim()) {
      throw new Error("StageKit.flow requires a non-empty `means` description (no decorative idle motion).");
    }
    const p = _q(pathSel);
    const dots = (dotSels || []).map(_q).filter(Boolean);
    const t0 = Number(o.t0 !== undefined ? o.t0 : (o.at || 0));
    const t1 = Number(o.t1 !== undefined ? o.t1 : (t0 + (o.dur || 4)));
    const span = Math.max(0.05, t1 - t0);
    const period = Math.max(0.2, Number(o.period || 1.4));
    const stop = (o.stop !== undefined && o.stop !== null) ? Math.max(0.05, Math.min(1, Number(o.stop))) : 1;
    const ring = o.ringSel ? _q(o.ringSel) : null;
    if (p && dots.length && typeof p.getTotalLength === "function") {
      const len = p.getTotalLength();
      const endPt = p.getPointAtLength(stop * len);
      bindClock(tl, span, function (localT) {
        const active = localT > 0.001 && localT < span - 0.001;
        let maxArrival = 0;
        for (let i = 0; i < dots.length; i++) {
          const d = dots[i];
          if (!active) {
            d.style.opacity = "0";
            d.style.visibility = "hidden";
            continue;
          }
          const ph = ((localT / period) + (i / dots.length)) % 1;
          const u = ph * stop;
          const pt = p.getPointAtLength(u * len);
          d.setAttribute("cx", pt.x.toFixed(2));
          d.setAttribute("cy", pt.y.toFixed(2));
          const edgeFade = Math.min(1, ph * 8, (1 - ph) * 8);
          d.style.opacity = edgeFade.toFixed(3);
          d.style.visibility = "visible";
          if (stop >= 0.99 && ph > 0.86) maxArrival = Math.max(maxArrival, (ph - 0.86) / 0.14);
        }
        if (ring) {
          if (active && maxArrival > 0) {
            ring.setAttribute("cx", endPt.x.toFixed(2));
            ring.setAttribute("cy", endPt.y.toFixed(2));
            ring.setAttribute("r", (10 + maxArrival * 22).toFixed(2));
            ring.style.opacity = (0.75 * (1 - maxArrival)).toFixed(3);
            ring.style.visibility = "visible";
          } else {
            ring.style.opacity = "0";
            ring.style.visibility = "hidden";
          }
        }
      }, t0);
    }
    _log("flow", { ...o, at: t0, dur: span }, [pathSel].concat(dotSels || []));
  }

  function react(tl, sel, opts) {
    const o = opts || {};
    const at = o.at || 0;
    const dur = o.dur || 0.32;
    tl.to(sel, { scale: o.peakScale || 1.1, duration: dur * 0.45, ease: "power2.out", immediateRender: false }, at)
      .to(sel, { scale: 1.0, duration: dur * 0.55, ease: "power2.inOut", immediateRender: false }, at + dur * 0.45);
    _log("react", { ...o, at: at, dur: dur }, [sel]);
  }

  // Two-tier Focus+Context: keep=1.0, context dimmed (respecting text contrast floor), dead exits cleanly
  function focus(tl, keepSels, opts) {
    const o = opts || {};
    const at = o.at || 0;
    const dur = o.dur || 0.35;
    const alpha = (o.dimOpacity !== undefined && o.dimOpacity !== null) ? Number(o.dimOpacity) : 0.50;
    (keepSels || []).forEach(function (s) {
      tl.to(s, { autoAlpha: 1, duration: dur, ease: "power2.out", immediateRender: false }, at);
    });
    (o.context || []).forEach(function (s) {
      tl.to(s, { autoAlpha: alpha, duration: dur, ease: "power2.out", immediateRender: false }, at);
    });
    (o.dead || []).forEach(function (s) {
      tl.to(s, { autoAlpha: 0, duration: dur, ease: "power2.in", immediateRender: false }, at);
    });
    _log("focus", { ...o, at: at, dur: dur }, (keepSels || []).concat(o.context || [], o.dead || []));
  }

  // 2D SVG/DOM camera reframe (never sets will-change: transform to prevent 1x raster text blur)
  function reframe(tl, camSel, opts) {
    const o = opts || {};
    const at = o.at || 0;
    const dur = o.dur || 0.75;
    const scale = (o.scale !== undefined && o.scale !== null) ? Number(o.scale) : 1.0;
    const tx = Number(o.tx || 0);
    const ty = Number(o.ty || 0);
    const el = _q(camSel);
    if (el) {
      const fromX = Number(el.dataset.camTx || 0);
      const fromY = Number(el.dataset.camTy || 0);
      const fromS = Number(el.dataset.camScale || 1);
      el.dataset.camTx = String(tx);
      el.dataset.camTy = String(ty);
      el.dataset.camScale = String(scale);
      const easeFn = (g.gsap && typeof g.gsap.parseEase === "function")
        ? (g.gsap.parseEase(o.ease || "power2.inOut") || function (p) { return p; })
        : function (p) { return p; };
      const driver = {
        _p: 0,
        get p() { return this._p; },
        set p(v) {
          this._p = v;
          const k = easeFn(Math.max(0, Math.min(1, v)));
          const cx = fromX + (tx - fromX) * k;
          const cy = fromY + (ty - fromY) * k;
          const cs = fromS + (scale - fromS) * k;
          el.setAttribute("transform", "translate(" + cx.toFixed(2) + " " + cy.toFixed(2) + ") scale(" + cs.toFixed(4) + ")");
        },
      };
      tl.fromTo(driver, { p: 0 }, { p: 1, duration: dur, ease: "none", lazy: false, immediateRender: false }, at);
    }
    _log("reframe", { ...o, at: at, dur: dur }, [camSel]);
  }

  function count(tl, textSel, opts) {
    const o = opts || {};
    const el = _q(textSel);
    const at = o.at || 0;
    const dur = o.dur || 0.8;
    const a = Number(o.from || 0);
    const b = Number(o.to || 0);
    const dec = Number(o.decimals || 0);
    const prefix = o.prefix || "";
    const unit = o.unit || "";
    if (el) {
      const easeFn = (g.gsap && typeof g.gsap.parseEase === "function")
        ? (g.gsap.parseEase(o.ease || "power2.out") || function (p) { return p; })
        : function (p) { return p; };
      const driver = {
        _p: 0,
        get p() { return this._p; },
        set p(v) {
          this._p = v;
          const val = a + (b - a) * easeFn(Math.max(0, Math.min(1, v)));
          el.textContent = prefix + val.toFixed(dec) + unit;
        },
      };
      driver.p = 0;
      tl.fromTo(driver, { p: 0 }, { p: 1, duration: dur, ease: "none", lazy: false, immediateRender: false }, at);
    }
    _log("count", { ...o, at: at, dur: dur }, [textSel]);
  }

  function carry(tl, sel, opts) {
    const o = opts || {};
    const at = o.at || 0;
    const dur = o.dur || 0.65;
    tl.to(sel, {
      x: Number(o.dx || 0),
      y: Number(o.dy || 0),
      scale: (o.scale !== undefined ? Number(o.scale) : 1),
      duration: dur,
      ease: o.ease || "power2.inOut",
      immediateRender: false,
    }, at);
    if (o.ghostSel) {
      tl.to(o.ghostSel, { autoAlpha: o.ghostOpacity || 0.18, duration: 0.2, immediateRender: false }, at);
    }
    _log("carry", { ...o, at: at, dur: dur }, [sel]);
  }

  function rescale(tl, state, opts) {
    const o = opts || {};
    const at = o.at || 0;
    const dur = o.dur || 1.0;
    const a = Number(o.from || 1);
    const b = Number(o.to || 1);
    const redraw = o.redraw;
    if (typeof redraw === "function") {
      const easeFn = (g.gsap && typeof g.gsap.parseEase === "function")
        ? (g.gsap.parseEase(o.ease || "power2.inOut") || function (p) { return p; })
        : function (p) { return p; };
      const driver = {
        _p: 0,
        get p() { return this._p; },
        set p(v) {
          this._p = v;
          const val = a + (b - a) * easeFn(Math.max(0, Math.min(1, v)));
          if (state && typeof state === "object") state.yMax = val;
          redraw(val);
        },
      };
      redraw(a);
      tl.fromTo(driver, { p: 0 }, { p: 1, duration: dur, ease: "none", lazy: false, immediateRender: false }, at);
    }
    _log("rescale", { ...o, at: at, dur: dur }, []);
  }

  function hold(tl, opts) {
    const o = opts || {};
    _log("hold", { ...o, at: o.at || 0, dur: o.dur || 0.5, reason: o.reason || "intentional pause" }, []);
  }

  g.EX = { mulberry32, stepEase, spring, track, bindClock, swapText };
  g.StageKit = { build, draw, packet, flow, react, focus, reframe, carry, count, rescale, hold };
})(window);
"""


def emit_assets(out_dir: str | Path) -> dict[str, str]:
    """Write `explainer-kit.js` into `out_dir` and return emitted asset paths."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    js_path = out / "explainer-kit.js"
    js_path.write_text(explainer_runtime_js(), encoding="utf-8")
    return {"explainer_kit_js": str(js_path)}


# ---------------------------------------------------------------------------
# Pure Python SVG & GSAP primitive builders (zero external deps)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class StageBeat:
    id: str
    at: float
    focus: str
    hold: float = 0.6


class StageCamera2D:
    """2D SVG virtual camera emitting transform-based zoom/pan without will-change raster blur."""

    def __init__(self, width: float = 900.0, height: float = 560.0, group_id: str = "stage-cam") -> None:
        self.width = float(width)
        self.height = float(height)
        self.group_id = group_id

    def focus_rect(
        self,
        x: float,
        y: float,
        w: float,
        h: float,
        *,
        at: float,
        dur: float = 0.75,
        pad: float = 0.14,
        ease: str = "power2.inOut",
    ) -> str:
        eff_w = max(1.0, float(w) * (1.0 + 2.0 * pad))
        eff_h = max(1.0, float(h) * (1.0 + 2.0 * pad))
        scale = min(self.width / eff_w, self.height / eff_h, 2.4)
        cx = float(x) + float(w) / 2.0
        cy = float(y) + float(h) / 2.0
        tx = self.width / 2.0 - cx * scale
        ty = self.height / 2.0 - cy * scale
        payload = json.dumps({"at": round(at, 4), "dur": round(dur, 4), "scale": round(scale, 4),
                              "tx": round(tx, 2), "ty": round(ty, 2), "ease": ease})
        return f'StageKit.reframe(tl, "#{self.group_id}", {payload});'

    def reset(self, *, at: float, dur: float = 0.75, ease: str = "expo.out") -> str:
        payload = json.dumps({"at": round(at, 4), "dur": round(dur, 4), "scale": 1.0,
                              "tx": 0.0, "ty": 0.0, "ease": ease})
        return f'StageKit.reframe(tl, "#{self.group_id}", {payload});'


def trace_connector(
    path_id: str,
    d: str,
    *,
    at: float,
    dur: float = 0.55,
    color: str = "#1E2622",
    width: float = 4.0,
    arrow_id: str | None = None,
    dashed: str = "",
    ease: str = "power2.inOut",
) -> tuple[str, str]:
    """Return `(svg_el, js_call)` for a pathLength='1' connector with deferred arrowhead attachment."""
    dash_attr = f' data-dash="{escape(dashed)}"' if dashed else ""
    svg = (
        f'<path id="{escape(path_id)}" d="{escape(d)}" fill="none" stroke="{escape(color)}" '
        f'stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round" '
        f'pathLength="1" stroke-dasharray="1" stroke-dashoffset="1" opacity="0"{dash_attr}/>'
    )
    opts: dict[str, Any] = {"at": round(at, 4), "dur": round(dur, 4), "ease": ease}
    if arrow_id:
        opts["arrow"] = arrow_id if arrow_id.startswith("#") else f"#{arrow_id}"
    js = f'StageKit.draw(tl, "#{path_id}", {json.dumps(opts)});'
    return svg, js


def outline_then_fill(
    el_id: str,
    d: str,
    *,
    at: float,
    draw_dur: float = 0.5,
    fill_dur: float = 0.25,
    stroke: str = "#1E2622",
    fill: str = "#FDE68A",
    stroke_width: float = 3.5,
) -> tuple[str, str]:
    """Whiteboard/editorial primitive: draw closed contour first, then fade internal fill in."""
    fill_id = f"{el_id}-fill"
    stroke_id = f"{el_id}-stroke"
    svg = (
        f'<g id="{escape(el_id)}">'
        f'<path id="{escape(fill_id)}" d="{escape(d)}" fill="{escape(fill)}" stroke="none" opacity="0"/>'
        f'<path id="{escape(stroke_id)}" d="{escape(d)}" fill="none" stroke="{escape(stroke)}" '
        f'stroke-width="{stroke_width}" stroke-linecap="round" stroke-linejoin="round" '
        f'pathLength="1" stroke-dasharray="1" stroke-dashoffset="1" opacity="0"/>'
        f'</g>'
    )
    js = (
        f'StageKit.draw(tl, "#{stroke_id}", {json.dumps({"at": round(at, 4), "dur": round(draw_dur, 4)})});\n'
        f'tl.fromTo("#{fill_id}", {{"autoAlpha": 0}}, {{"autoAlpha": 1, "duration": {round(fill_dur, 4)}, '
        f'"ease": "power2.out", "immediateRender": false}}, {round(at + draw_dur * 0.85, 4)});'
    )
    return svg, js


def flow_particles(
    group_id: str,
    path_id: str,
    *,
    at: float,
    until: float,
    means: str,
    count: int = 4,
    radius: float = 6.5,
    color: str = "#D97706",
    period: float = 1.4,
    stop: float = 1.0,
    arrival_ring: bool = True,
) -> tuple[str, str]:
    """Return `(svg_group, js_call)` for deterministic causal particles traveling along `path_id`."""
    if not (means or "").strip():
        raise ValueError("flow_particles requires non-empty `means` explaining the physical process.")
    n = max(1, min(12, int(count)))
    dot_ids = [f"{group_id}-p{i}" for i in range(n)]
    circles = [
        f'<circle id="{escape(did)}" cx="0" cy="0" r="{radius}" fill="{escape(color)}" opacity="0"/>'
        for did in dot_ids
    ]
    ring_id = f"{group_id}-ring" if (arrival_ring and stop >= 0.99) else None
    if ring_id:
        circles.append(
            f'<circle id="{escape(ring_id)}" cx="0" cy="0" r="10" fill="none" '
            f'stroke="{escape(color)}" stroke-width="2.5" opacity="0"/>'
        )
    svg = f'<g id="{escape(group_id)}">' + "".join(circles) + "</g>"
    opts: dict[str, Any] = {
        "t0": round(at, 4),
        "t1": round(max(at + 0.1, until), 4),
        "period": round(period, 4),
        "stop": round(max(0.05, min(1.0, stop)), 4),
        "means": means.strip(),
    }
    if ring_id:
        opts["ringSel"] = f"#{ring_id}"
    sels = [f"#{did}" for did in dot_ids]
    js = f'StageKit.flow(tl, "#{path_id}", {json.dumps(sels)}, {json.dumps(opts, ensure_ascii=False)});'
    return svg, js


def focus_context(
    active_sels: Sequence[str],
    context_sels: Sequence[str],
    *,
    at: float,
    dead_sels: Sequence[str] = (),
    dur: float = 0.35,
    dim_opacity: float = 0.50,
) -> str:
    """Two-tier Focus+Context: keep active at 1.0, dim context safely, exit dead cleanly."""
    opts = {
        "at": round(at, 4),
        "dur": round(dur, 4),
        "dimOpacity": round(dim_opacity, 3),
        "context": list(context_sels),
        "dead": list(dead_sels),
    }
    return f"StageKit.focus(tl, {json.dumps(list(active_sels))}, {json.dumps(opts)});"


def callout_mark(
    mark_id: str,
    x: float,
    y: float,
    w: float,
    h: float,
    *,
    at: float,
    kind: Literal["circle_draw", "highlight_sweep", "bracket_snap"] = "circle_draw",
    color: str = "#EAB308",
    label: str = "",
) -> tuple[str, str]:
    """Editorial animated emphasis mark: hand-drawn loop, highlighter sweep, or corner brackets."""
    cx, cy = x + w / 2.0, y + h / 2.0
    if kind == "highlight_sweep":
        svg = (
            f'<g id="{escape(mark_id)}">'
            f'<rect id="{escape(mark_id)}-bar" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
            f'rx="6" fill="{escape(color)}" opacity="0"/>'
            + (
                f'<text id="{escape(mark_id)}-lbl" x="{cx:.1f}" y="{cy + 8:.1f}" text-anchor="middle" font-size="24" '
                f'font-weight="700" fill="#1E2622" opacity="0">{escape(label)}</text>'
                if label else ""
            )
            + "</g>"
        )
        js = (
            f'tl.fromTo("#{mark_id}-bar", {{"scaleX": 0, "opacity": 0, "transformOrigin": "0% 50%"}}, '
            f'{{"scaleX": 1, "opacity": 0.34, "duration": 0.42, "ease": "power2.out", "immediateRender": false}}, {round(at, 4)});'
        )
        if label:
            js += (
                f'\ntl.fromTo("#{mark_id}-lbl", {{"autoAlpha": 0}}, '
                f'{{"autoAlpha": 1, "duration": 0.25, "immediateRender": false}}, {round(at + 0.12, 4)});'
            )
        return svg, js
    if kind == "bracket_snap":
        c = min(w, h) * 0.22
        d = (
            f"M {x:.1f} {y + c:.1f} L {x:.1f} {y:.1f} L {x + c:.1f} {y:.1f} "
            f"M {x + w - c:.1f} {y:.1f} L {x + w:.1f} {y:.1f} L {x + w:.1f} {y + c:.1f} "
            f"M {x:.1f} {y + h - c:.1f} L {x:.1f} {y + h:.1f} L {x + c:.1f} {y + h:.1f} "
            f"M {x + w - c:.1f} {y + h:.1f} L {x + w:.1f} {y + h:.1f} L {x + w:.1f} {y + h - c:.1f}"
        )
        svg = (
            f'<g id="{escape(mark_id)}" opacity="0">'
            f'<path d="{d}" fill="none" stroke="{escape(color)}" stroke-width="4" stroke-linecap="round"/>'
            + (
                f'<text x="{cx:.1f}" y="{y - 10:.1f}" text-anchor="middle" font-size="22" '
                f'font-weight="700" fill="{escape(color)}">{escape(label)}</text>'
                if label else ""
            )
            + "</g>"
        )
        js = (
            f'tl.fromTo("#{mark_id}", {{"autoAlpha": 0, "scale": 1.12}}, '
            f'{{"autoAlpha": 1, "scale": 1.0, "duration": 0.34, "ease": "power3.out", "immediateRender": false}}, {round(at, 4)});'
        )
        return svg, js
    # circle_draw default
    rx, ry = max(12.0, w / 2.0 + 8.0), max(12.0, h / 2.0 + 6.0)
    d = (
        f"M {cx - rx:.1f} {cy:.1f} "
        f"A {rx:.1f} {ry:.1f} 0 1 1 {cx + rx:.1f} {cy:.1f} "
        f"A {rx:.1f} {ry:.1f} 0 1 1 {cx - rx:.1f} {cy - 2:.1f}"
    )
    path_svg, path_js = trace_connector(f"{mark_id}-ring", d, at=at, dur=0.45, color=color, width=4.0)
    lbl_svg = (
        f'<text id="{escape(mark_id)}-lbl" x="{cx:.1f}" y="{y - 12:.1f}" text-anchor="middle" '
        f'font-size="22" font-weight="700" fill="{escape(color)}" opacity="0">{escape(label)}</text>'
        if label else ""
    )
    lbl_js = (
        f'\ntl.fromTo("#{mark_id}-lbl", {{"autoAlpha": 0}}, {{"autoAlpha": 1, "duration": 0.25, "immediateRender": false}}, {round(at + 0.3, 4)});'
        if label else ""
    )
    return f'<g id="{escape(mark_id)}">{path_svg}{lbl_svg}</g>', path_js + lbl_js


def ghost_origin_svg(svg_snippet: str, *, opacity: float = 0.18, dash: str = "6 5") -> str:
    """Wrap an SVG element as a dashed origin ghost outline showing where a moved/morphed element started."""
    return f'<g opacity="{opacity:.2f}" stroke-dasharray="{escape(dash)}" pointer-events="none">{svg_snippet}</g>'


def iso_box_svg(
    cx: float,
    cy: float,
    dx: float,
    dy: float,
    dz: float,
    *,
    base_hex: str = "#326BA3",
    stroke: str = "#1E2622",
    stroke_width: float = 2.0,
) -> str:
    """Pure 2D SVG 30-degree isometric box with deterministic painter-ordered 3-face shading (zero CSS 3D z-fighting)."""
    c30 = math.cos(math.radians(30.0))
    s30 = 0.5

    def proj(x: float, y: float, z: float) -> tuple[float, float]:
        return (cx + (x - y) * c30, cy + (x + y) * s30 - z)

    def pts(coords: Sequence[tuple[float, float]]) -> str:
        return " ".join(f"{px:.1f},{py:.1f}" for px, py in coords)

    top = [proj(0, 0, dz), proj(dx, 0, dz), proj(dx, dy, dz), proj(0, dy, dz)]
    left = [proj(0, dy, 0), proj(dx, dy, 0), proj(dx, dy, dz), proj(0, dy, dz)]
    right = [proj(dx, 0, 0), proj(dx, dy, 0), proj(dx, dy, dz), proj(dx, 0, dz)]
    c_top = _shade_hex(base_hex, 0.22)
    c_left = base_hex
    c_right = _shade_hex(base_hex, -0.22)
    return (
        f'<g stroke="{escape(stroke)}" stroke-width="{stroke_width}" stroke-linejoin="round">'
        f'<polygon points="{pts(left)}" fill="{c_left}"/>'
        f'<polygon points="{pts(right)}" fill="{c_right}"/>'
        f'<polygon points="{pts(top)}" fill="{c_top}"/>'
        f'</g>'
    )


def crescent_sphere_svg(
    cx: float,
    cy: float,
    r: float,
    *,
    fill: str = "#0E926F",
    halo: bool = True,
) -> str:
    """Flat editorial vector sphere with directional shadow crescent and optional soft halo."""
    dark = _shade_hex(fill, -0.24)
    halo_el = f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r * 1.28:.1f}" fill="{escape(fill)}" opacity="0.14"/>' if halo else ""
    # Crescent path along bottom-right rim
    cres = (
        f"M {cx + r * 0.22:.1f} {cy - r * 0.97:.1f} "
        f"A {r:.1f} {r:.1f} 0 1 1 {cx - r * 0.85:.1f} {cy + r * 0.52:.1f} "
        f"A {r * 0.88:.1f} {r * 0.88:.1f} 0 1 0 {cx + r * 0.22:.1f} {cy - r * 0.97:.1f} Z"
    )
    return (
        f'<g>{halo_el}'
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="{escape(fill)}"/>'
        f'<path d="{cres}" fill="{dark}" opacity="0.42"/>'
        f'</g>'
    )


def ink_boil_defs(*, prefix: str = "ink", scale: float = 2.0, hatch_color: str = "#1E2622") -> tuple[str, str]:
    """Return scoped 3-seed <feTurbulence> filters + diagonal hatch <pattern> defs and 12fps bindClock switcher."""
    seeds = (2, 9, 17)
    filters = "".join(
        f'<filter id="{escape(prefix)}-boil-{i}">'
        f'<feTurbulence type="fractalNoise" baseFrequency="0.02" numOctaves="2" seed="{seed}" result="n"/>'
        f'<feDisplacementMap in="SourceGraphic" in2="n" scale="{scale:.1f}" xChannelSelector="R" yChannelSelector="G"/>'
        f'</filter>'
        for i, seed in enumerate(seeds)
    )
    hatch = (
        f'<pattern id="{escape(prefix)}-hatch" width="10" height="10" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
        f'<line x1="0" y1="0" x2="0" y2="10" stroke="{escape(hatch_color)}" stroke-width="1.6" opacity="0.22"/>'
        f'</pattern>'
    )
    js = (
        f'function attachInkBoil(tl, sel, dur, at) {{\n'
        f'  const el = document.querySelector(sel);\n'
        f'  if (!el) return;\n'
        f'  EX.bindClock(tl, dur, function (t) {{\n'
        f'    const k = Math.floor(t * 12) % 3;\n'
        f'    el.setAttribute("filter", "url(#{prefix}-boil-" + k + ")");\n'
        f'  }}, at || 0);\n'
        f'}}'
    )
    return filters + hatch, js


# ---------------------------------------------------------------------------
# Stage Plan Validator (`stage-plan/1`)
# ---------------------------------------------------------------------------

GENERIC_PLACEHOLDER_RE = re.compile(
    r"^(?:input|process|output|step\s*\d+|change|result|point\s*\d+|item\s*\d+|"
    r"输入|过程|输出|内部变化|步骤[一二三四五六七八九十\d]+|原因\d+|要点\d*)$",
    re.I,
)


def lint_plan(
    plan: dict[str, Any] | None,
    *,
    authoritative_cues: Sequence[str] | None = None,
    cue_times: dict[str, float] | None = None,
    ink_hex: str = "#1E2622",
    ground_hex: str = "#F3F0E8",
    aspect: str = "16:9",
) -> list[dict[str, Any]]:
    """Validate a `stage-plan/1` JSON structure for coverage, causality, contrast, and density."""
    if not isinstance(plan, dict):
        return [{"code": "invalid_plan", "severity": "error", "stage": None, "message": "Stage plan must be a JSON object."}]

    stages = plan.get("stages")
    if not isinstance(stages, list):
        return [{"code": "invalid_plan", "severity": "error", "stage": None, "message": "Stage plan missing 'stages' list."}]

    findings: list[dict[str, Any]] = []
    auth_set = [str(c) for c in (authoritative_cues or []) if str(c).strip()]
    covered_cues: set[str] = set()
    min_alpha = min_text_alpha(ink_hex, ground_hex, 3.0)
    node_cap = 6 if aspect == "9:16" else 8

    for idx, st in enumerate(stages):
        if not isinstance(st, dict):
            findings.append({"code": "invalid_stage", "severity": "error", "stage": f"#{idx}", "message": "Stage entry must be an object."})
            continue
        sid = str(st.get("id") or f"stage-{idx + 1}")
        covers = [str(c) for c in (st.get("covers") or []) if str(c).strip()]
        covered_cues.update(covers)
        beats = st.get("beats") or []

        # Stage granularity check
        dur_s = st.get("duration_s")
        if (len(covers) == 1 or (isinstance(dur_s, (int, float)) and dur_s < 12.0)) and not st.get("solo_reason"):
            findings.append({
                "code": "stage_too_short",
                "severity": "warning",
                "stage": sid,
                "message": f"Stage '{sid}' covers only {len(covers)} cue(s) (dur={dur_s}) without 'solo_reason'; prefer paragraph-level stages.",
            })

        # Node budget & generic placeholder labels
        nodes = st.get("nodes") or []
        if len(nodes) > node_cap:
            findings.append({
                "code": "node_budget",
                "severity": "warning",
                "stage": sid,
                "message": f"Stage '{sid}' has {len(nodes)} nodes, exceeding {aspect} budget of {node_cap}.",
            })
        generic_nodes = [
            str(n.get("label") or n.get("id") or "")
            for n in nodes
            if isinstance(n, dict) and GENERIC_PLACEHOLDER_RE.match(str(n.get("label") or n.get("id") or "").strip())
        ]
        if nodes and len(generic_nodes) == len(nodes):
            findings.append({
                "code": "generic_label",
                "severity": "warning",
                "stage": sid,
                "message": f"Stage '{sid}' uses only generic placeholder labels ({generic_nodes}); use domain-specific concrete entities.",
            })

        # Edge map (for blocked-flow causal checks)
        edges_by_id: dict[str, dict[str, Any]] = {}
        for ed in (st.get("edges") or []):
            if isinstance(ed, dict) and ed.get("id"):
                edges_by_id[str(ed["id"])] = ed

        drawn_edges: set[str] = set()
        blocked_edges: set[str] = set()
        revealed_targets: dict[str, float] = {}
        reframe_times: list[float] = []
        build_cues: list[str] = []

        for b_idx, beat in enumerate(beats):
            if not isinstance(beat, dict):
                continue
            b_cue = str(beat.get("cue") or "")
            b_cue_id = b_cue.split(":")[0] if ":" in b_cue else b_cue
            if b_cue_id:
                covered_cues.add(b_cue_id)
            actions = beat.get("do") or []
            if not actions:
                findings.append({
                    "code": "beat_without_action",
                    "severity": "error",
                    "stage": sid,
                    "message": f"Stage '{sid}' beat #{b_idx + 1} (cue={b_cue or '?'}) has no visual action or hold.",
                })
                continue

            b_time = float(beat["at"]) if isinstance(beat.get("at"), (int, float)) else (
                float(cue_times[b_cue_id]) if (cue_times and b_cue_id in cue_times) else float(b_idx)
            )
            role = str(beat.get("role") or "").lower()
            if role in ("consequence", "result") and cue_times and b_cue_id in cue_times:
                if isinstance(beat.get("at"), (int, float)) and float(beat["at"]) + 0.05 < float(cue_times[b_cue_id]):
                    findings.append({
                        "code": "early_payoff",
                        "severity": "warning",
                        "stage": sid,
                        "message": f"Consequence beat #{b_idx + 1} fires at {beat['at']}s before cue '{b_cue_id}' ({cue_times[b_cue_id]}s).",
                    })

            for act in actions:
                if not isinstance(act, dict):
                    continue
                if "build" in act:
                    tgt = str(act["build"])
                    revealed_targets.setdefault(tgt, b_time)
                    build_cues.append(b_cue_id)
                if "draw" in act:
                    ed_id = str(act["draw"])
                    drawn_edges.add(ed_id)
                    revealed_targets.setdefault(ed_id, b_time)
                if "packet" in act or "flow" in act:
                    key = "packet" if "packet" in act else "flow"
                    ed_id = str(act[key])
                    if ed_id not in drawn_edges:
                        findings.append({
                            "code": "connector_not_drawn",
                            "severity": "error",
                            "stage": sid,
                            "message": f"Stage '{sid}' runs '{key}' on edge '{ed_id}' before drawing it.",
                        })
                    if key == "flow" and not str(act.get("means") or "").strip():
                        findings.append({
                            "code": "flow_without_means",
                            "severity": "error",
                            "stage": sid,
                            "message": f"Stage '{sid}' flow on '{ed_id}' is missing mandatory 'means' (no decorative idle motion).",
                        })
                    stop_val = act.get("stop")
                    if act.get("blocked") is True or (isinstance(stop_val, (int, float)) and float(stop_val) < 0.99):
                        blocked_edges.add(ed_id)
                if "react" in act or "respond" in act:
                    tgt = str(act.get("react") or act.get("respond"))
                    # Causal blocked-flow check: if an incoming edge to `tgt` is blocked and not unblocked, reject!
                    for bed in blocked_edges:
                        ed_meta = edges_by_id.get(bed, {})
                        to_node = str(ed_meta.get("to") or "").split(".")[0]
                        if to_node and to_node == tgt:
                            findings.append({
                                "code": "blocked_flow_leak",
                                "severity": "error",
                                "stage": sid,
                                "message": f"Causal violation in stage '{sid}': node '{tgt}' responds even though incoming edge '{bed}' is blocked.",
                            })
                if "focus" in act:
                    ctx_alpha = act.get("dim_opacity", act.get("alpha_text"))
                    has_text_ctx = bool(act.get("context_has_text", True)) and bool(act.get("context"))
                    if has_text_ctx and isinstance(ctx_alpha, (int, float)) and float(ctx_alpha) < min_alpha - 1e-6:
                        findings.append({
                            "code": "dim_text_contrast",
                            "severity": "error",
                            "stage": sid,
                            "message": (
                                f"Stage '{sid}' dims text context to opacity {ctx_alpha}, below {min_alpha} "
                                f"required for 3:1 contrast ({ink_hex} on {ground_hex})."
                            ),
                        })
                if "reframe" in act:
                    reframe_times.append(b_time)
                # Future-leak check: explicit early `at` before beat cue time
                if isinstance(act.get("at"), (int, float)) and cue_times and b_cue_id in cue_times:
                    if float(act["at"]) + 0.05 < float(cue_times[b_cue_id]):
                        findings.append({
                            "code": "future_leak",
                            "severity": "error",
                            "stage": sid,
                            "message": f"Stage '{sid}' reveals action at {act['at']}s before its bound cue '{b_cue_id}' ({cue_times[b_cue_id]}s).",
                        })

        # Enum dump check: >=3 builds all on the very first cue while stage covers >=3 cues
        if len(covers) >= 3 and len(build_cues) >= 3 and len(set(build_cues[:3])) == 1 and build_cues[0] == covers[0]:
            findings.append({
                "code": "enum_dump",
                "severity": "warning",
                "stage": sid,
                "message": f"Stage '{sid}' dumps {len(build_cues)} builds on first cue '{covers[0]}' across a {len(covers)}-cue stage.",
            })

        # Reframe cadence check
        for a, b in zip(reframe_times, reframe_times[1:]):
            if 0.0 < (b - a) < 3.0:
                findings.append({
                    "code": "reframe_rate",
                    "severity": "warning",
                    "stage": sid,
                    "message": f"Stage '{sid}' reframes twice within {b - a:.2f}s (< 3.0s cadence floor).",
                })

        # Seam carry check when switching world layouts between adjacent stages
        if idx + 1 < len(stages) and isinstance(stages[idx + 1], dict):
            nxt = stages[idx + 1]
            seam = st.get("seam") or {}
            if st.get("world") and nxt.get("world") and st.get("world") != nxt.get("world") and not seam.get("carry"):
                findings.append({
                    "code": "seam_without_carry",
                    "severity": "warning",
                    "stage": sid,
                    "message": f"Stage '{sid}' ({st.get('world')}) switches to '{nxt.get('id')}' ({nxt.get('world')}) without a seam carrier.",
                })

    # Bidirectional authoritative cue coverage check
    if auth_set:
        auth_lookup = set(auth_set)
        missing = [c for c in auth_set if c not in covered_cues]
        ghost = sorted(c for c in covered_cues if c not in auth_lookup)
        for mc in missing:
            findings.append({
                "code": "uncovered_sentence",
                "severity": "error",
                "stage": None,
                "message": f"Authoritative cue '{mc}' is not covered by any stage or beat.",
            })
        for gc in ghost:
            findings.append({
                "code": "ghost_cue",
                "severity": "error",
                "stage": None,
                "message": f"Plan references unknown cue '{gc}' absent from authoritative cue list.",
            })

    return findings


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Deterministic explainer motion primitives & stage-plan validator.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_emit = sub.add_parser("emit", help="Emit explainer-kit.js into output directory.")
    p_emit.add_argument("--out", required=True, type=Path)

    p_alpha = sub.add_parser("min-alpha", help="Solve minimum text opacity for target WCAG contrast ratio.")
    p_alpha.add_argument("--ink", required=True)
    p_alpha.add_argument("--ground", required=True)
    p_alpha.add_argument("--ratio", type=float, default=3.0)

    p_lint = sub.add_parser("lint-plan", help="Validate a stage-plan/1 JSON file.")
    p_lint.add_argument("plan", type=Path)
    p_lint.add_argument("--cues", type=Path, default=None, help="Optional JSON list of authoritative cue IDs or {id: start_s} map.")
    p_lint.add_argument("--ink", default="#1E2622")
    p_lint.add_argument("--ground", default="#F3F0E8")
    p_lint.add_argument("--aspect", default="16:9", choices=["16:9", "9:16"])
    p_lint.add_argument("--json", action="store_true", dest="as_json")

    args = ap.parse_args(argv)
    if args.cmd == "emit":
        print(json.dumps(emit_assets(args.out), ensure_ascii=False))
        return 0
    if args.cmd == "min-alpha":
        a = min_text_alpha(args.ink, args.ground, args.ratio)
        print(json.dumps({"ink": args.ink, "ground": args.ground, "ratio": args.ratio, "min_alpha": a,
                          "achieved_ratio": contrast_ratio(args.ink, args.ground, alpha=a)}))
        return 0

    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    auth_cues: list[str] | None = None
    cue_times: dict[str, float] | None = None
    if args.cues is not None:
        raw_cues = json.loads(args.cues.read_text(encoding="utf-8"))
        if isinstance(raw_cues, list):
            auth_cues = [str(x) for x in raw_cues]
        elif isinstance(raw_cues, dict):
            auth_cues = list(raw_cues.keys())
            cue_times = {str(k): float(v) for k, v in raw_cues.items() if isinstance(v, (int, float))}
    issues = lint_plan(plan, authoritative_cues=auth_cues, cue_times=cue_times,
                       ink_hex=args.ink, ground_hex=args.ground, aspect=args.aspect)
    if args.as_json:
        print(json.dumps(issues, ensure_ascii=False, indent=2))
    else:
        for iss in issues:
            print(f"[{iss['severity'].upper()}] {iss.get('stage') or 'PLAN'} ({iss['code']}): {iss['message']}")
    return 1 if any(i["severity"] == "error" for i in issues) else 0


if __name__ == "__main__":
    sys.exit(main())
