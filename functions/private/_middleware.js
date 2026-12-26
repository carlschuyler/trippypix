// Everything under /private/ needs a valid session for someone still in USERS; otherwise go to the
// sign-in form. A private bucket (/private/<bucket>/…) also needs that bucket in the person's
// "buckets". USERS is
// read on every request, so access changes apply as soon as the secret is redeployed.
import { verifySession, readCookie } from "../../lib/session.js";
import { parseUsers, findUser, mayView } from "../../lib/users.js";

const page = (status, title, body) => new Response(`<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>${title}</title>
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#1b1b1b;color:#e8e8e8;font:15px system-ui,sans-serif}a{color:#ccc}</style>
</head><body><div>${body}</div></body></html>`, { status, headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" } });

export async function onRequest(context) {
  const { request, env } = context;
  const url = new URL(request.url);
  const name = await verifySession(env.SESSION_SECRET, readCookie(request));
  const rec = name && findUser(parseUsers(env.USERS), name);
  if (!rec) {
    return new Response(null, { status: 302, headers: {
      Location: `/login?next=${encodeURIComponent(url.pathname + url.search)}`, "Cache-Control": "no-store",
    } });
  }
  const bucket = url.pathname.split("/")[2];   // /private/<bucket>/…
  if (bucket && !mayView(rec, bucket)) {
    return page(403, "No access", `<p>You don’t have access to this bucket.</p><p><a href="/private/">Your buckets</a> · <a href="/logout">Sign out</a></p>`);
  }
  context.data.user = name;
  context.data.record = rec;
  const res = await context.next();
  const out = new Response(res.body, res);
  out.headers.set("Cache-Control", res.status === 302 ? "private, max-age=240" : "private, no-cache");
  return out;
}
