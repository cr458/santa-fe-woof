"""Upgraded text_gate (with iterative auto-nudging), single-image QA contact sheet, archiving, and tight PNG save."""
from __future__ import annotations

import json
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Sequence

import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager
from matplotlib.text import Annotation, Text
from PIL import Image, ImageDraw, ImageFont

from .style import DOC, FAINT, INK, INK2, PAPER, Preset, find_inter_dir


def _iter_visible_texts(fig: plt.Figure):
    """Yield genuinely visible Text artists (skipping off/hidden axes and disabled Axis ticks)."""
    seen: set[int] = set()

    def _emit(t: Text, role_hint: str | None = None):
        if id(t) in seen:
            return
        seen.add(id(t))
        if not t.get_visible():
            return
        txt = t.get_text()
        if not txt or not txt.strip():
            return
        yield (t, role_hint)

    for t in fig.texts:
        yield from _emit(t, "fig_text")
    if getattr(fig, "_suptitle", None) is not None:
        yield from _emit(fig._suptitle, "fig_text")
    for ax in fig.axes:
        if not ax.get_visible():
            continue
        for t in ax.texts:
            role = "direct_label" if getattr(t, "_sfplot_movable", False) else ("annotation" if isinstance(t, Annotation) else "axes_text")
            yield from _emit(t, role)
        if ax.axison:
            if ax.xaxis.get_visible():
                for t in ax.xaxis.get_ticklabels():
                    yield from _emit(t, "tick")
                yield from _emit(ax.xaxis.label, "axis_label")
                yield from _emit(ax.xaxis.offsetText, "tick")
            if ax.yaxis.get_visible():
                for t in ax.yaxis.get_ticklabels():
                    yield from _emit(t, "tick")
                yield from _emit(ax.yaxis.label, "axis_label")
                yield from _emit(ax.yaxis.offsetText, "tick")
        for title_art in (ax.title, getattr(ax, "_left_title", None), getattr(ax, "_right_title", None)):
            if title_art is not None:
                yield from _emit(title_art, "axis_label")
        leg = ax.get_legend()
        if leg is not None and leg.get_visible():
            for t in leg.get_texts():
                yield from _emit(t, "legend_text")
            if leg.get_title() is not None:
                yield from _emit(leg.get_title(), "legend_text")


def _artist_role(artist: Text) -> str:
    """Classify a Text artist to guide safe auto-nudging and diagnostic reporting."""
    if getattr(artist, "_sfplot_movable", False):
        return "direct_label"
    ax = artist.axes
    if ax is None:
        return "fig_text"
    if isinstance(artist, Annotation):
        return "annotation"
    return "axes_text"


def _nudge_artist_px(artist: Text, dx_px: float, dy_px: float, fig: plt.Figure) -> bool:
    """Shift a Text/Annotation artist by ``(dx_px, dy_px)`` in display pixels."""
    if abs(dx_px) < 1e-3 and abs(dy_px) < 1e-3:
        return False
    if isinstance(artist, Annotation):
        tc = getattr(artist, "anncoords", getattr(artist, "_textcoords", None))
        if tc == "offset points":
            ox, oy = artist.xyann
            scale = 72.0 / fig.dpi
            artist.xyann = (ox + dx_px * scale, oy + dy_px * scale)
            return True
        if tc == "offset pixels":
            ox, oy = artist.xyann
            artist.xyann = (ox + dx_px, oy + dy_px)
            return True
    tr = artist.get_transform()
    try:
        inv = tr.inverted()
    except Exception:
        return False
    p_disp = tr.transform(artist.get_position())
    new_pos = inv.transform((p_disp[0] + dx_px, p_disp[1] + dy_px))
    artist.set_position((float(new_pos[0]), float(new_pos[1])))
    return True


def _collect_text_state(fig: plt.Figure, check_font: bool = True, check_legends: bool = True):
    """Return ``(width, height, entries, overflows, legend_overflows, overlaps)``."""
    renderer = fig.canvas.get_renderer()
    width, height = fig.canvas.get_width_height()
    entries = []
    overflows = []
    legend_overflows = []
    overlaps = []
    font_checked: dict[tuple, str] = {}

    for artist, role_hint in _iter_visible_texts(fig):
        txt = artist.get_text()
        box = artist.get_window_extent(renderer)
        if box.width <= 0 or box.height <= 0:
            continue
        if check_font:
            fp = artist.get_fontproperties()
            fkey = (fp.get_file(), tuple(fp.get_family()), fp.get_weight(), fp.get_style())
            rname = font_checked.get(fkey)
            if rname is None:
                resolved = font_manager.findfont(fp, fallback_to_default=False)
                rname = Path(resolved).name
                if "Inter-" not in rname:
                    raise AssertionError(f"Non-Inter font resolved for {txt!r}: {resolved}")
                font_checked[fkey] = rname
        role = role_hint or _artist_role(artist)
        fsize = float(artist.get_fontsize())
        entries.append((artist, txt, box, role, fsize))
        if box.x0 < -0.5 or box.y0 < -0.5 or box.x1 > width + 0.5 or box.y1 > height + 0.5:
            overflows.append({
                "overflow": txt,
                "role": role,
                "bounds": [round(float(v), 1) for v in (box.x0, box.y0, box.x1, box.y1)],
                "_artist": artist,
            })

    if check_legends:
        for ax in fig.axes:
            leg = ax.get_legend()
            if leg is not None and leg.get_visible():
                lb = leg.get_window_extent(renderer)
                if lb.x0 < -0.5 or lb.y0 < -0.5 or lb.x1 > width + 0.5 or lb.y1 > height + 0.5:
                    legend_overflows.append({
                        "legend_overflow": True,
                        "bounds": [round(float(v), 1) for v in (lb.x0, lb.y0, lb.x1, lb.y1)],
                    })

    for i in range(len(entries)):
        a1, t1, b1, r1, _ = entries[i]
        for j in range(i + 1, len(entries)):
            a2, t2, b2, r2, _ = entries[j]
            dx = min(b1.x1, b2.x1) - max(b1.x0, b2.x0)
            dy = min(b1.y1, b2.y1) - max(b1.y0, b2.y0)
            if dx > 1.0 and dy > 1.0:
                if r1 == "tick" and r2 == "tick":
                    pair_kind = "tick_vs_tick"
                elif "tick" in (r1, r2):
                    pair_kind = "tick_vs_label"
                elif "direct_label" in (r1, r2):
                    pair_kind = "direct_label"
                else:
                    pair_kind = "text_vs_text"
                overlaps.append({
                    "first": t1,
                    "second": t2,
                    "kind": pair_kind,
                    "overlap_px": [round(float(dx), 1), round(float(dy), 1)],
                    "_i": i,
                    "_j": j,
                })

    return width, height, entries, overflows, legend_overflows, overlaps


def _attempt_auto_fix(fig, width, height, entries, overflows, overlaps, pad_px: float, margin_px: float = 4.0) -> list[str]:
    """Perform one gentle, deterministic auto-fix pass returning descriptions of fixes made."""
    fixes: list[str] = []

    # 1. Fix direct-label / annotation / fig_text canvas overflows first
    # Group right-overflowing chart direct_labels per axes so each axes shrinks at most ONCE per pass.
    ax_right_shrink: dict[int, tuple[plt.Axes, float, list[str]]] = {}
    deferred_ov = []
    for ov in overflows:
        artist = ov["_artist"]
        role = ov["role"]
        x0, y0, x1, y1 = ov["bounds"]
        ax = artist.axes
        if role == "direct_label" and ax is not None and ax.get_aspect() == "auto" and x1 > width + 0.5:
            need = (x1 - width + margin_px + 4.0) / width
            aid = id(ax)
            prev = ax_right_shrink.get(aid)
            if prev is None or need > prev[1]:
                names = (prev[2] if prev else []) + [ov["overflow"]]
                ax_right_shrink[aid] = (ax, need, names)
            else:
                prev[2].append(ov["overflow"])
            continue
        deferred_ov.append(ov)

    for ax, shrink, names in ax_right_shrink.values():
        pos = ax.get_position()
        if 0 < shrink < 0.30 and pos.width - shrink > 0.35:
            ax.set_position([pos.x0, pos.y0, pos.width - shrink, pos.height])
            fixes.append(f"shrank axes right by {shrink * width:.0f}px for {len(names)} label(s)")
        else:
            # Fallback: nudge individual labels inward
            for ov in overflows:
                if ov["_artist"].axes is ax:
                    deferred_ov.append(ov)

    for ov in deferred_ov:
        artist = ov["_artist"]
        role = ov["role"]
        x0, y0, x1, y1 = ov["bounds"]
        dx = dy = 0.0
        if x0 < margin_px and x0 < -0.5:
            dx = margin_px - x0
        elif x1 > width - margin_px and x1 > width + 0.5:
            dx = (width - margin_px) - x1
        if y0 < margin_px and y0 < -0.5:
            dy = margin_px - y0
        elif y1 > height - margin_px and y1 > height + 0.5:
            dy = (height - margin_px) - y1

        ax = artist.axes
        if role in ("direct_label", "annotation", "axes_text", "fig_text"):
            if abs(dx) <= 160.0 and abs(dy) <= 100.0 and _nudge_artist_px(artist, dx, dy, fig):
                fixes.append(f"nudged {role} {ov['overflow']!r} by ({dx:+.0f}, {dy:+.0f})px")
        elif role in ("tick", "axis_label") and ax is not None and ax.get_aspect() == "auto":
            pos = ax.get_position()
            nx0, ny0, nw, nh = pos.x0, pos.y0, pos.width, pos.height
            changed = False
            if dx > 0 and dx / width < 0.12 and nw - dx / width > 0.3:
                s = (dx + 2.0) / width
                nx0 += s; nw -= s; changed = True
            elif dx < 0 and (-dx) / width < 0.12 and nw + dx / width > 0.3:
                nw -= (-dx + 2.0) / width; changed = True
            if dy > 0 and dy / height < 0.15 and nh - dy / height > 0.3:
                s = (dy + 2.0) / height
                ny0 += s; nh -= s; changed = True
            elif dy < 0 and (-dy) / height < 0.15 and nh + dy / height > 0.3:
                nh -= (-dy + 2.0) / height; changed = True
            if changed:
                ax.set_position([nx0, ny0, nw, nh])
                fixes.append(f"adjusted axes box for {role} {ov['overflow']!r}")

    if fixes:
        return fixes

    # 2. Fix text<->text overlaps
    for ol in overlaps:
        a1, t1, b1, r1, _ = entries[ol["_i"]]
        a2, t2, b2, r2, _ = entries[ol["_j"]]
        dx_ov, dy_ov = ol["overlap_px"]

        if ol["kind"] == "tick_vs_tick" and a1.axes is not None and a1.axes is a2.axes:
            ax = a1.axes
            xtl = ax.get_xticklabels()
            ytl = ax.get_yticklabels()
            if a1 in xtl and a2 in xtl:
                ticks = list(ax.get_xticks())
                if len(ticks) >= 5:
                    ax.set_xticks(ticks[::2])
                    fixes.append(f"thinned colliding x-ticks ({len(ticks)} -> {len(ticks[::2])})")
                    return fixes
            elif a1 in ytl and a2 in ytl:
                ticks = list(ax.get_yticks())
                if len(ticks) >= 5:
                    ax.set_yticks(ticks[::2])
                    fixes.append(f"thinned colliding y-ticks ({len(ticks)} -> {len(ticks[::2])})")
                    return fixes
            elif (a1 in xtl and a2 in ytl) or (a2 in xtl and a1 in ytl):
                if ax.get_aspect() == "auto":
                    xl0, xl1 = ax.get_xlim()
                    yl0, yl1 = ax.get_ylim()
                    ax.set_xlim(xl0 - 0.04 * (xl1 - xl0), xl1)
                    ax.set_ylim(yl0 - 0.05 * (yl1 - yl0), yl1)
                    fixes.append(f"expanded corner xlim/ylim padding for ticks {t1!r} & {t2!r}")
                    return fixes
            continue

        m1 = r1 in ("direct_label", "annotation")
        m2 = r2 in ("direct_label", "annotation")
        if not (m1 or m2):
            # Allow nudging generic axes_text/fig_text only when small vertical overlap
            m1 = r1 == "axes_text" and a1.axes is not None
            m2 = r2 == "axes_text" and a2.axes is not None
        if not (m1 or m2):
            continue

        step_y = 0.5 * (dy_ov + pad_px) + 1.0
        c1y = 0.5 * (b1.y0 + b1.y1)
        c2y = 0.5 * (b2.y0 + b2.y1)
        sign = 1.0 if c1y >= c2y else -1.0

        # If a movable label collides with a top/bottom ceiling inside chart axes, expand ylim headroom
        if m1 and m2:
            # Separate symmetrically in y; clamp inside canvas
            s1 = sign * step_y
            s2 = -sign * step_y
            if b1.y1 + s1 > height - margin_px:
                s2 -= (b1.y1 + s1) - (height - margin_px)
                s1 = (height - margin_px) - b1.y1
            if b2.y0 + s2 < margin_px:
                s1 += margin_px - (b2.y0 + s2)
                s2 = margin_px - b2.y0
            _nudge_artist_px(a1, 0.0, s1, fig)
            _nudge_artist_px(a2, 0.0, s2, fig)
            fixes.append(f"separated {t1!r} & {t2!r} by dy=({s1:+.0f},{s2:+.0f})px")
        elif m1:
            sy = sign * (dy_ov + pad_px + 1.0)
            if b1.y1 + sy > height - margin_px or b1.y0 + sy < margin_px:
                sy = -sy
            _nudge_artist_px(a1, 0.0, sy, fig)
            fixes.append(f"nudged {t1!r} off {t2!r} by dy={sy:+.0f}px")
        elif m2:
            sy = -sign * (dy_ov + pad_px + 1.0)
            if b2.y1 + sy > height - margin_px or b2.y0 + sy < margin_px:
                sy = -sy
            _nudge_artist_px(a2, 0.0, sy, fig)
            fixes.append(f"nudged {t2!r} off {t1!r} by dy={sy:+.0f}px")

    return fixes


def text_gate(
    fig: plt.Figure,
    auto_fix: bool = True,
    max_iters: int = 18,
    pad_px: float = 3.0,
    check_legends: bool = True,
    check_font: bool = True,
    strict: bool = True,
    return_boxes: bool = False,
) -> dict:
    """Verify bundled Inter fonts, zero canvas/legend overflow, and zero text<->text collisions.

    When ``auto_fix=True``, iteratively nudges colliding direct labels/annotations and
    expands margins cleanly before failing. Set ``strict=False`` to inspect failures
    without raising ``AssertionError``.
    """
    fig.canvas.draw()
    all_fixes: list[str] = []
    iters = 0
    while True:
        width, height, entries, overflows, leg_ov, overlaps = _collect_text_state(
            fig, check_font=check_font, check_legends=check_legends
        )
        if not overflows and not leg_ov and not overlaps:
            break
        if not auto_fix or iters >= max_iters:
            break
        step_fixes = _attempt_auto_fix(fig, width, height, entries, overflows, overlaps, pad_px=pad_px)
        if not step_fixes:
            break
        all_fixes.extend(step_fixes)
        iters += 1
        fig.canvas.draw()

    clean_ov = [{k: v for k, v in d.items() if not k.startswith("_")} for d in overflows]
    clean_ol = [{k: v for k, v in d.items() if not k.startswith("_")} for d in overlaps]
    passed = (not clean_ov) and (not leg_ov) and (not clean_ol)
    qa = {
        "text_gate": "pass" if passed else "FAIL",
        "canvas_px": [int(width), int(height)],
        "text_artists": len(entries),
        "auto_fix_iters": iters,
        "fixes": all_fixes,
        "overflow": clean_ov,
        "legend_overflow": leg_ov,
        "overlaps": clean_ol,
    }
    if return_boxes:
        # Store in top-origin image pixel coords (x0, y0_top, x1, y1_top)
        qa["_boxes"] = [
            {
                "text": txt,
                "role": role,
                "fontsize": round(fsize, 1),
                "xyxy": [float(b.x0), float(height - b.y1), float(b.x1), float(height - b.y0)],
            }
            for _, txt, b, role, fsize in entries
        ]
    if strict and not passed:
        msg = {k: qa[k] for k in ("overflow", "legend_overflow", "overlaps", "fixes") if qa[k]}
        raise AssertionError(f"text_gate failed: {json.dumps(msg, ensure_ascii=False)}")
    return qa


# --------------------------------------------------------------------------- single-image QA contact sheet
def _clamp_box(x0: float, y0: float, x1: float, y1: float, W: int, H: int) -> tuple[int, int, int, int]:
    ix0 = max(0, int(np.floor(x0)))
    iy0 = max(0, int(np.floor(y0)))
    ix1 = min(W, int(np.ceil(x1)))
    iy1 = min(H, int(np.ceil(y1)))
    return (ix0, iy0, max(ix0 + 1, ix1), max(iy0 + 1, iy1))


def _auto_select_crop_boxes(
    W: int,
    H: int,
    text_boxes: list[dict] | None,
    max_tiles: int = 6,
    crop_w: int = 680,
    crop_h: int = 440,
) -> list[tuple[str, tuple[int, int, int, int]]]:
    """Choose representative 1:1 crop boxes: smallest text, densest cluster, tightest edge, key/scale."""
    picks: list[tuple[str, tuple[int, int, int, int]]] = []

    def _iou(a, b) -> float:
        ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
        iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
        inter = ix * iy
        if inter <= 0:
            return 0.0
        ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
        return inter / max(ua, 1)

    def _add(label: str, cx: float, cy: float, w: float = crop_w, h: float = crop_h):
        w = min(w, W)
        h = min(h, H)
        x0 = np.clip(cx - w / 2.0, 0, max(0, W - w))
        y0 = np.clip(cy - h / 2.0, 0, max(0, H - h))
        box = _clamp_box(x0, y0, x0 + w, y0 + h, W, H)
        if any(_iou(box, prev_b) > 0.48 for _, prev_b in picks):
            return False
        picks.append((label, box))
        return True

    if text_boxes:
        scale_re = re.compile(r"^\d+(?:\.\d+)?\s*(?:km|mi|m)$")
        num_re = re.compile(r"^[+\-−]?\d+(?:\.\d+)?$")

        # 1. Scale bar & north arrow (strict numeric+unit match so "HRRR 3 km" does not false-match)
        km_boxes = [b for b in text_boxes if scale_re.match(b["text"].strip()) or b["text"].strip() == "N"]
        if km_boxes:
            xs0 = min(b["xyxy"][0] for b in km_boxes)
            ys0 = min(b["xyxy"][1] for b in km_boxes)
            xs1 = max(b["xyxy"][2] for b in km_boxes)
            ys1 = max(b["xyxy"][3] for b in km_boxes)
            if (xs1 - xs0) < crop_w * 1.12 and (ys1 - ys0) < crop_h * 1.12:
                _add(
                    "scale bar & N arrow",
                    0.5 * (xs0 + xs1),
                    0.5 * (ys0 + ys1),
                    max(crop_w * 0.85, xs1 - xs0 + 160),
                    max(crop_h * 0.72, ys1 - ys0 + 140),
                )
            else:
                b0 = km_boxes[0]["xyxy"]
                _add(f"scale ({km_boxes[0]['text'].strip()})", 0.5 * (b0[0] + b0[2]), 0.5 * (b0[1] + b0[3]))

        # 2. Densest non-tick direct/map label cluster (1:1)
        direct = [b for b in text_boxes if b["role"] in ("direct_label", "annotation")]
        if len(direct) >= 2:
            dc = [(0.5 * (b["xyxy"][0] + b["xyxy"][2]), 0.5 * (b["xyxy"][1] + b["xyxy"][3])) for b in direct]
            best = max(
                ((sum(1 for ox, oy in dc if abs(ox - cx) <= crop_w * 0.45 and abs(oy - cy) <= crop_h * 0.45), i, cx, cy)
                 for i, (cx, cy) in enumerate(dc)),
                key=lambda item: item[0],
            )
            if best[0] >= 2:
                _add(f"label cluster ({best[0]} labels)", best[2], best[3])

        # 3. Smallest text artist (1:1)
        by_size = sorted(text_boxes, key=lambda b: (b["fontsize"], b["xyxy"][3] - b["xyxy"][1]))
        for b in by_size[:10]:
            x0, y0, x1, y1 = b["xyxy"]
            if _add(f"smallest {b['fontsize']:g}pt: {b['text'].strip()[:18]}", 0.5 * (x0 + x1), 0.5 * (y0 + y1)):
                break

        # 4. Top of colour key / numeric tick group (1:1, preferring aligned key bars over full-width spans)
        num_boxes = [b for b in text_boxes if num_re.match(b["text"].strip())]
        if len(num_boxes) >= 2 and len(picks) < max_tiles:
            # Group vertical key ticks sharing ~same x0 (within 45 px)
            v_groups = []
            for b in num_boxes:
                bx0 = b["xyxy"][0]
                g = [o for o in num_boxes if abs(o["xyxy"][0] - bx0) <= 45]
                if len(g) >= 3:
                    v_groups.append(g)
            h_groups = []
            for b in num_boxes:
                by0 = b["xyxy"][1]
                g = [o for o in num_boxes if abs(o["xyxy"][1] - by0) <= 35]
                if len(g) >= 3:
                    h_groups.append(g)
            if v_groups:
                vg = max(v_groups, key=len)
                top_b = min(vg, key=lambda o: o["xyxy"][1])["xyxy"]
                bot_b = max(vg, key=lambda o: o["xyxy"][3])["xyxy"]
                _add("key bar (top)", 0.5 * (top_b[0] + top_b[2]) - 40, top_b[1] + 60)
                if len(picks) < max_tiles:
                    _add("key bar (bottom)", 0.5 * (bot_b[0] + bot_b[2]) - 40, bot_b[3] - 60)
            elif h_groups:
                hg = max(h_groups, key=len)
                left_b = min(hg, key=lambda o: o["xyxy"][0])["xyxy"]
                right_b = max(hg, key=lambda o: o["xyxy"][2])["xyxy"]
                _add("key / axis ticks (left)", left_b[0] + crop_w * 0.42, 0.5 * (left_b[1] + left_b[3]) - 50)
                if len(picks) < max_tiles:
                    _add("key / axis ticks (right)", right_b[2] - crop_w * 0.42, 0.5 * (right_b[1] + right_b[3]) - 50)

        # 5. Tightest canvas-edge text (1:1, fill remaining slots)
        def _edge_dist(b):
            x0, y0, x1, y1 = b["xyxy"]
            return min(x0, y0, W - x1, H - y1)

        for b in sorted(text_boxes, key=_edge_dist):
            if len(picks) >= max_tiles:
                break
            d = _edge_dist(b)
            x0, y0, x1, y1 = b["xyxy"]
            _add(f"edge {d:.0f}px: {b['text'].strip()[:16]}", 0.5 * (x0 + x1), 0.5 * (y0 + y1))

    # Fallback / fill corners if standalone PNG with no text_boxes
    if not picks:
        for lbl, (fx, fy) in (
            ("top-left", (0.18, 0.18)),
            ("top-right", (0.82, 0.18)),
            ("centre", (0.50, 0.50)),
            ("bottom-left", (0.18, 0.85)),
            ("bottom-right", (0.82, 0.85)),
            ("mid-right", (0.85, 0.50)),
        ):
            if len(picks) >= max_tiles:
                break
            _add(lbl, fx * W, fy * H)

    return picks[:max_tiles]


def save_contact_sheet(
    png_path: Path | str,
    out_path: Path | str | None = None,
    boxes: Sequence[tuple[str, tuple[int, int, int, int]]] | None = None,
    text_boxes: list[dict] | None = None,
    tile_w: int = 760,
    max_tiles: int = 6,
    cols: int = 3,
) -> Path:
    """Extract full-resolution 1:1 QA crops into ONE single contact-sheet PNG.

    Allows an agent to inspect smallest text, colorbar keys, scale bars, north arrows,
    dense label clusters, and edge margins in a single ``read_file`` call instead of 4-6.
    """
    png_path = Path(png_path)
    out = Path(out_path) if out_path is not None else png_path.with_name(f"{png_path.stem}_qa_sheet.png")
    with Image.open(png_path) as im:
        src = im.convert("RGB")
        W, H = src.size
        picks = list(boxes) if boxes else _auto_select_crop_boxes(W, H, text_boxes, max_tiles=max_tiles)
        crops = []
        for label, (x0, y0, x1, y1) in picks:
            bx = _clamp_box(x0, y0, x1, y1, W, H)
            c = src.crop(bx)
            scale_note = "1:1"
            if c.width > tile_w:
                nh = max(1, int(round(c.height * tile_w / c.width)))
                c = c.resize((tile_w, nh), Image.Resampling.LANCZOS)
                scale_note = f"{tile_w / (bx[2] - bx[0]):.2f}x"
            crops.append((f"{label}  [{scale_note} · {bx[0]}:{bx[2]}, {bx[1]}:{bx[3]}]", c))

    n = len(crops)
    ncols = min(cols, max(1, n))
    nrows = int(np.ceil(n / ncols))
    pad = 22
    cap_h = 34
    cell_w = max(c.width for _, c in crops)
    cell_h = max(c.height for _, c in crops)
    sheet_w = pad + ncols * (cell_w + pad)
    sheet_h = pad + nrows * (cap_h + cell_h + pad) + 38

    sheet = Image.new("RGB", (sheet_w, sheet_h), PAPER)
    draw = ImageDraw.Draw(sheet)
    try:
        fdir = find_inter_dir()
        hdr_font = ImageFont.truetype(str(fdir / "Inter-SemiBold.ttf"), 20)
        cap_font = ImageFont.truetype(str(fdir / "Inter-Regular.ttf"), 16)
    except Exception:
        hdr_font = ImageFont.load_default()
        cap_font = ImageFont.load_default()

    draw.text((pad, pad - 4), f"QA contact sheet · {png_path.name} ({W}×{H} px)", fill=INK, font=hdr_font)
    y_off = pad + 32
    for idx, (cap, c) in enumerate(crops):
        r, col = divmod(idx, ncols)
        tx = pad + col * (cell_w + pad)
        ty = y_off + r * (cap_h + cell_h + pad)
        draw.text((tx, ty + 4), cap[:62], fill=INK2, font=cap_font)
        # Subtle 1 px border so white margins inside crops remain visible
        sheet.paste(c, (tx, ty + cap_h))
        draw.rectangle([tx - 1, ty + cap_h - 1, tx + c.width, ty + cap_h + c.height], outline=FAINT, width=1)

    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, compress_level=4)
    return out


# --------------------------------------------------------------------------- archiving, crop & save
def archive_existing(png: Path, round_num: int | None = None) -> Path | None:
    """Move an existing ``png`` into ``png.parent / 'previous'`` without clobbering."""
    if not png.exists():
        return None
    prev = png.parent / "previous"
    prev.mkdir(parents=True, exist_ok=True)
    if round_num is not None and round_num > 1:
        dest = prev / f"{png.stem}_r{round_num - 1}.png"
    else:
        dest = prev / f"{png.stem}.png"
        if dest.exists():
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            dest = prev / f"{png.stem}_{stamp}.png"
    shutil.move(str(png), str(dest))
    return dest


def crop_vertical_whitespace(rgb: np.ndarray, pad_px: int, threshold: int = 250) -> tuple[np.ndarray, int]:
    """Crop excess top/bottom near-white rows (``rgb < threshold``) keeping exact pixel width."""
    rows = np.where((rgb < threshold).any(axis=2).any(axis=1))[0]
    if rows.size == 0:
        return rgb, 0
    top = max(int(rows[0]) - pad_px, 0)
    bottom = min(int(rows[-1]) + pad_px + 1, rgb.shape[0])
    return rgb[top:bottom], top


def save(
    fig: plt.Figure,
    stem: str,
    out_dir: Path | str,
    preset: Preset = DOC,
    strict: bool = True,
    auto_fix: bool = True,
    crop: bool = True,
    pad_in: float = 0.08,
    contact_sheet: bool = False,
    crop_boxes: Sequence[tuple[str, tuple[int, int, int, int]]] | None = None,
    archive: bool = True,
    write_qa: bool = True,
    round_num: int | None = None,
    compress_level: int = 4,
    close: bool = True,
    extra_meta: dict | None = None,
) -> dict:
    """Run ``text_gate``, archive prior render, save tight-cropped PNG, verify exact target width.

    Renders directly from the already-drawn Agg RGBA buffer (zero double-draw penalty!).
    Returns dict with ``png``, ``qa_sheet`` (if requested), and full ``qa`` metadata.
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    qa = text_gate(fig, auto_fix=auto_fix, strict=strict, return_boxes=contact_sheet)
    text_boxes = qa.pop("_boxes", None)

    png = out / f"{stem}.png"
    archived = archive_existing(png, round_num=round_num) if archive else None

    # Extract RGB directly from the Agg canvas buffer already rendered by text_gate()!
    buf = np.asarray(fig.canvas.buffer_rgba())
    rgb = buf[..., :3].copy()
    if close:
        plt.close(fig)

    crop_top = 0
    if crop:
        rgb, crop_top = crop_vertical_whitespace(rgb, pad_px=int(round(pad_in * preset.dpi)))

    assert rgb.shape[1] == preset.target_px, (
        f"Expected saved width {preset.target_px} px for preset {preset.name!r}, got {rgb.shape[1]} px"
    )
    Image.fromarray(rgb, mode="RGB").save(png, compress_level=compress_level)

    qa["saved_px"] = [int(rgb.shape[1]), int(rgb.shape[0])]
    qa["preset"] = preset.name
    qa["figure"] = str(png)
    if archived is not None:
        qa["archived_prev"] = str(archived)
    if extra_meta:
        qa["meta"] = extra_meta

    sheet_path = None
    if contact_sheet:
        if text_boxes is not None and crop_top:
            for b in text_boxes:
                b["xyxy"][1] -= crop_top
                b["xyxy"][3] -= crop_top
        sheet_path = save_contact_sheet(png, boxes=crop_boxes, text_boxes=text_boxes)
        qa["qa_sheet"] = str(sheet_path)

    if write_qa:
        (out / f"{stem}_qa.json").write_text(json.dumps(qa, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")

    return {"png": png, "qa_sheet": sheet_path, "qa": qa}
