/**
 * Cloudflare Pages Function: GET, POST /api/report  (the page's "report a problem" form)
 *
 * GET   { enabled, sitekey }: whether reports are switched on, and the public Cloudflare Turnstile site key the form
 *       needs. The page shows its "report a problem" links only when enabled.
 * POST  { text, contact?, context?, turnstile }: checks the Turnstile answer with Cloudflare, then files the report
 *       as an issue in a private GitHub repository. The owner gets GitHub's usual notification, and no address of
 *       theirs appears anywhere. Nothing is stored here; the visitor's IP address goes only to Turnstile's check.
 *
 * Settings (Cloudflare Pages > the project > Settings > Variables and Secrets; a new deployment picks them up):
 *   REPORT_TOKEN       secret: a fine-grained GitHub token for the reports repository only, Issues: read and write
 *   REPORT_REPO        optional: owner/name of that private repository (default below)
 *   TURNSTILE_SITEKEY  the Turnstile widget's site key (public)
 *   TURNSTILE_SECRET   secret: the Turnstile widget's secret key
 */
const DEFAULT_REPO = "cr458/santa-fe-woof-reports";
const LIMITS = { text: 3000, contact: 200, context: 4000 };
const JSON_HEADERS = { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" };

const reply = (obj, status = 200, extra = {}) =>
  new Response(JSON.stringify({ schema: "sfwx.report/v1", ...obj }), { status, headers: { ...JSON_HEADERS, ...extra } });
const enabled = (env) => !!(env && env.REPORT_TOKEN && env.TURNSTILE_SITEKEY && env.TURNSTILE_SECRET);

// a fenced block the text cannot close, so a report's own markdown, links, images and @mentions stay inert
export function fence(s, lang = "text") {
  const runs = [...String(s).matchAll(/`+/g)].map((m) => m[0].length + 1);
  const f = "`".repeat(Math.max(3, ...runs));
  return `${f}${lang}\n${s}\n${f}`;
}

export function issueFor(text, contact, ctx, now = new Date()) {
  const first = text.split("\n")[0].replace(/\s+/g, " ").replace(/@/g, "@​").slice(0, 70);
  const body = [
    "**What went wrong**",
    fence(text),
    contact ? `**Reply to**\n\n${fence(contact)}` : "_No reply address given._",
    "**What the page was showing**",
    fence(ctx, "json"),
    `<sub>Filed by the site's report form, ${now.toISOString()}.</sub>`,
  ].join("\n\n");
  return { title: `Report: ${first}`, body };
}

export async function onRequest(context) {
  const { request, env } = context;
  if (request.method === "GET" || request.method === "HEAD") {
    const on = enabled(env);
    return reply({ enabled: on, sitekey: on ? env.TURNSTILE_SITEKEY : null }, 200, { "Cache-Control": "public, max-age=300" });
  }
  if (request.method !== "POST") return reply({ ok: false, error: "Use GET or POST." }, 405, { Allow: "GET, POST" });
  if (!enabled(env)) return reply({ ok: false, error: "Reports are not switched on yet." }, 503);
  const origin = request.headers.get("Origin");
  if (origin && origin !== new URL(request.url).origin) return reply({ ok: false, error: "Reports come from this site's own form." }, 403);

  let b;
  try { b = await request.json(); } catch (e) { return reply({ ok: false, error: "That did not arrive in one piece. Please try again." }, 400); }
  const text = String((b && b.text) || "").trim(), contact = String((b && b.contact) || "").trim();
  if (text.length < 5 || text.length > LIMITS.text) return reply({ ok: false, error: "Please write between 5 and 3,000 characters." }, 400);
  if (contact.length > LIMITS.contact) return reply({ ok: false, error: "That reply address is too long." }, 400);
  let ctx = "{}";
  try { ctx = JSON.stringify((b && b.context) || {}, null, 1); } catch (e) { /* keep {} */ }
  if (ctx.length > LIMITS.context) ctx = ctx.slice(0, LIMITS.context) + "\n…";

  // the bot check: Turnstile answers are single-use, so every report needs a fresh one
  const fd = new FormData();
  fd.append("secret", env.TURNSTILE_SECRET);
  fd.append("response", String((b && b.turnstile) || ""));
  const ip = request.headers.get("CF-Connecting-IP");
  if (ip) fd.append("remoteip", ip);
  const v = await fetch("https://challenges.cloudflare.com/turnstile/v0/siteverify", { method: "POST", body: fd })
    .then((r) => r.json()).catch(() => null);
  if (!v || !v.success) return reply({ ok: false, error: "The check that you are a person did not pass. Please try again." }, 403);

  const repo = env.REPORT_REPO || DEFAULT_REPO;
  const r = await fetch(`https://api.github.com/repos/${repo}/issues`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${env.REPORT_TOKEN}`,
      "User-Agent": "santa-fe-woof-report/1.0",
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "Content-Type": "application/json",
    },
    body: JSON.stringify(issueFor(text, contact, ctx)),
  }).catch(() => null);
  if (!r || !r.ok) return reply({ ok: false, error: "Could not file the report just now. Please try again later." }, 502);
  return reply({ ok: true });
}
