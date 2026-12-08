/**
 * Cloudflare Pages Function: GET /api/run
 *
 * Whether a new forecast is being made right now, for the page's status bar. Reads the public GitHub Actions
 * runs of .github/workflows/live_forecast.yml and returns the one in progress (if any) and how long recent
 * successful runs took, so the page can say "new forecast being made now, ready about 9:40 pm".
 *
 * No key is needed (the repository is public). If GitHub's limit for unsigned requests is hit, set a
 * read-only token as the Pages secret GITHUB_TOKEN and it is used. Cached at the edge for 60 seconds.
 */
const RUNS_URL =
  "https://api.github.com/repos/cr458/santa-fe-woof/actions/workflows/live_forecast.yml/runs?per_page=15";
const TYPICAL_MIN_FALLBACK = 130;

const HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
  "Content-Type": "application/json; charset=utf-8",
};

const reply = (obj, status, maxAge) =>
  new Response(JSON.stringify(obj), {
    status,
    headers: { ...HEADERS, "Cache-Control": `public, max-age=${maxAge}, s-maxage=${maxAge}` },
  });

export async function onRequest(context) {
  if (context.request.method === "OPTIONS") return new Response(null, { status: 204, headers: HEADERS });

  const cache = caches.default;
  const cacheKey = new Request(new URL(context.request.url).origin + "/api/run", { method: "GET" });
  const cached = await cache.match(cacheKey);
  if (cached) return cached;

  try {
    const headers = {
      "User-Agent": "santa-fe-woof-forecast/1.0 (https://github.com/cr458/santa-fe-woof)",
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
    };
    const token = context.env && context.env.GITHUB_TOKEN;
    if (token) headers.Authorization = `Bearer ${token}`;
    const resp = await fetch(RUNS_URL, { headers });
    if (!resp.ok) return reply({ schema: "sfwx.run/v1", ok: false, status: resp.status, running: null }, 502, 60);

    const runs = ((await resp.json()).workflow_runs || []).map((r) => ({
      id: r.id,
      status: r.status, // queued | in_progress | completed (and a few GitHub-internal waiting states)
      conclusion: r.conclusion,
      started: Date.parse(r.run_started_at || r.created_at),
      updated: Date.parse(r.updated_at),
      url: r.html_url,
    }));
    // newest first; the workflow runs one at a time (concurrency group sf-woof-live), so at most one is going
    const live = runs.find((r) => r.status !== "completed");
    const took = runs
      .filter((r) => r.status === "completed" && r.conclusion === "success" && r.updated > r.started)
      .map((r) => (r.updated - r.started) / 6e4)
      .filter((m) => m > 30 && m < 600)
      .sort((a, b) => a - b);
    const typical = took.length ? Math.round(took[Math.floor((took.length - 1) / 2)]) : TYPICAL_MIN_FALLBACK;
    const last = runs.find((r) => r.status === "completed");

    const out = reply(
      {
        schema: "sfwx.run/v1",
        ok: true,
        fetched_utc: new Date().toISOString(),
        running: live
          ? { id: live.id, status: live.status, started_utc: new Date(live.started).toISOString(), url: live.url }
          : null,
        typical_min: typical,
        last: last ? { conclusion: last.conclusion, finished_utc: new Date(last.updated).toISOString() } : null,
      },
      200,
      60,
    );
    context.waitUntil(cache.put(cacheKey, out.clone()));
    return out;
  } catch (err) {
    return reply({ schema: "sfwx.run/v1", ok: false, error: String(err), running: null }, 502, 60);
  }
}
