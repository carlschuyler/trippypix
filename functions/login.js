// GET /login: the sign-in form. POST /login: check the name and password against the USERS secret
// (see lib/users.js), then set the session cookie and go to `next` (a /private/ path).
// Needs secrets USERS and SESSION_SECRET.
import { verifyPassword, hashPassword } from "../lib/password.js";
import { signSession, cookieHeader, MAX_AGE } from "../lib/session.js";
import { parseUsers, findUser } from "../lib/users.js";

const noStore = { "Cache-Control": "no-store" };
const safeNext = (n) => (typeof n === "string" && n.startsWith("/private/") && !n.startsWith("//") ? n : "/private/");
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
let dummyHash;   // for unknown names: verify anyway, so timing doesn't reveal which names exist

function form(next, failed) {
  return new Response(`<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Sign in · TrippyPix</title>
<link rel="icon" href="/favicon.ico" sizes="any">
<style>
  body { margin: 0; min-height: 100vh; display: grid; place-items: center; background: #1b1b1b; color: #e8e8e8; font: 15px system-ui, sans-serif; }
  form { display: grid; gap: 12px; width: min(320px, 90vw); }
  input, button { font: inherit; padding: 8px 10px; border-radius: 4px; border: 1px solid #555; background: #262626; color: inherit; }
  button { background: #3a3a3a; cursor: pointer; }
  .err { color: #ff8080; }
  a { color: #aaa; }
</style></head><body>
<form method="post" action="/login">
  <h1 style="font-size:20px;margin:0">Private photos</h1>
  ${failed ? '<p class="err">That name and password don’t match.</p>' : ""}
  <input name="username" autocomplete="username" placeholder="Name" required autofocus>
  <input name="password" type="password" autocomplete="current-password" placeholder="Password" required>
  <input type="hidden" name="next" value="${esc(next)}">
  <button>Sign in</button>
  <a href="/">Back to the public photos</a>
</form></body></html>`, { status: failed ? 401 : 200, headers: { ...noStore, "Content-Type": "text/html; charset=utf-8" } });
}

export async function onRequestGet({ request }) {
  const url = new URL(request.url);
  return form(safeNext(url.searchParams.get("next")), url.searchParams.has("failed"));
}

export async function onRequestPost({ request, env }) {
  if (!env.SESSION_SECRET || !env.USERS) return new Response("Sign-in isn't available right now.", { status: 503, headers: noStore });
  const users = parseUsers(env.USERS);
  if (!users) return new Response("Sign-in is misconfigured.", { status: 503, headers: noStore });
  const f = await request.formData();
  const name = String(f.get("username") || "").trim(), next = safeNext(f.get("next"));
  const rec = findUser(users, name);
  const stored = rec ? rec.password : (dummyHash ||= await hashPassword("x"));
  const ok = (await verifyPassword(String(f.get("password") || ""), stored)) && !!rec;
  if (!ok) return form(next, true);
  return new Response(null, { status: 303, headers: {
    ...noStore, Location: next,
    "Set-Cookie": cookieHeader(request, await signSession(env.SESSION_SECRET, name), MAX_AGE),
  } });
}
