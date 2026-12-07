"""Screenshot web/v2/nest.html at phone and laptop widths and check that nothing scrolls sideways.

    /home/christopherren/last-street/.venv/bin/python -I scripts/nest_stills/check_nest_page.py --round N

(Playwright 1.62 lives in that venv; its Chromium is in ~/.cache/ms-playwright.) Writes full-page PNGs to
figures/nest_stills/web_check/ (earlier rounds kept in previous/) and prints, per width: the page's scroll width
against the viewport, every element wider than the viewport, each image's natural and shown size, and whether the
video is playing.
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "web" / "v2" / "nest.html"
OUT = ROOT / "figures" / "nest_stills" / "web_check"

JS = """() => {
  const vw = document.documentElement.clientWidth;
  const wide = [];
  for (const el of document.querySelectorAll('body *')) {
    const r = el.getBoundingClientRect();
    if (r.width > 0 && (r.right > vw + 0.5 || r.left < -0.5)) wide.push({tag: el.tagName, cls: el.className,
      left: Math.round(r.left), right: Math.round(r.right)});
  }
  const imgs = [...document.images].map(i => ({src: i.currentSrc.split('/').slice(-1)[0], natural: [i.naturalWidth,
    i.naturalHeight], shown: [Math.round(i.getBoundingClientRect().width), Math.round(i.getBoundingClientRect().height)],
    complete: i.complete}));
  const vids = [...document.querySelectorAll('video')].map(v => ({src: v.currentSrc.split('/').slice(-1)[0],
    paused: v.paused, readyState: v.readyState, shown: [Math.round(v.getBoundingClientRect().width),
    Math.round(v.getBoundingClientRect().height)]}));
  const pressed = [...document.querySelectorAll('#colours button')].filter(b => b.getAttribute('aria-pressed') === 'true')
    .map(b => b.textContent);
  return {viewport: vw, scrollWidth: document.documentElement.scrollWidth, bodyScroll: document.body.scrollWidth,
    wide: wide.slice(0, 20), imgs, videos: vids, pressed,
    fonts: [...document.fonts].filter(f => f.status === 'loaded').map(f => f.family + ' ' + f.weight)};
}"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--round", type=int, default=1)
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "previous").mkdir(exist_ok=True)
    res = {}
    with sync_playwright() as p:
        b = p.chromium.launch()
        for name, (w, h, dpr, mobile) in {"phone_375": (375, 812, 2, True), "laptop_1440": (1440, 900, 1, False)}.items():
            ctx = b.new_context(viewport={"width": w, "height": h}, device_scale_factor=dpr, is_mobile=mobile,
                                has_touch=mobile)
            pg = ctx.new_page()
            pg.goto(PAGE.as_uri(), wait_until="networkidle")
            pg.evaluate("() => Promise.all([...document.images].map(i => { i.loading = 'eager'; return i.decode()"
                        ".catch(() => null); }))")
            pg.wait_for_timeout(1500)
            info = pg.evaluate(JS)
            f = OUT / f"nest_{name}.png"
            if f.exists():
                shutil.move(str(f), OUT / "previous" / f"nest_{name}_r{a.round - 1}.png")
            pg.screenshot(path=str(f), full_page=True)
            # the top of the page at real viewport size, for a first-screen look
            ftop = OUT / f"nest_{name}_top.png"
            if ftop.exists():
                shutil.move(str(ftop), OUT / "previous" / f"nest_{name}_top_r{a.round - 1}.png")
            pg.screenshot(path=str(ftop), full_page=False)
            # the toggle: switch to house colours, check every pair swapped, screenshot the top, switch back
            pg.click('#colours button[data-c="house"]')
            pg.wait_for_timeout(1200)
            pg.evaluate("() => Promise.all([...document.images].map(i => i.decode().catch(() => null)))")
            info["after_house"] = pg.evaluate(JS)
            fh = OUT / f"nest_{name}_house_top.png"
            if fh.exists():
                shutil.move(str(fh), OUT / "previous" / f"nest_{name}_house_top_r{a.round - 1}.png")
            pg.screenshot(path=str(fh), full_page=False)
            pg.click('#colours button[data-c="nws"]')
            pg.wait_for_timeout(600)
            info["back_to_nws"] = pg.evaluate("() => [...document.images].map(i => i.currentSrc.split('/').pop())")
            info["screenshot"] = str(f)
            info["screenshot_top"] = str(ftop)
            res[name] = info
            ctx.close()
        b.close()
    (OUT / f"check_round{a.round}.json").write_text(json.dumps(res, indent=1) + "\n")
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
