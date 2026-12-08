# Earlier site designs (not deployed)

Moved out of `web/v2/` on 7 Dec 2026, when Plain (`web/v2/src/plain.html`) became the site and `web/v2/` became
the folder Cloudflare Pages deploys. Kept for reference:

- `index.html` (+ `src/index.html`, `_preview_index.html`): the design chooser;
- `almanac.html`, `survey.html` (+ `src/`): the other two front-end designs;
- `nest.html` + `nest/`, `physics.html` + `physics/`: explainer pages for the 333 m nest and the physics comparison.

They load files relative to `web/v2/` (`palette.js`, `data/`, `live/`), so they will not render from here as they
are. To view one, copy it back into `web/v2/` locally. `scripts/build_v2.py` no longer builds them.
