// Signed session cookie: base64url(JSON {u, exp}) + "." + base64url(HMAC-SHA256(SESSION_SECRET, payload)).
import { b64url, fromB64url, sameBytes } from "./b64url.js";

const enc = new TextEncoder();
export const COOKIE = "tp_session";
export const MAX_AGE = 30 * 24 * 3600;   // seconds

const hmacKey = (secret) => crypto.subtle.importKey("raw", enc.encode(secret),
  { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);

export async function signSession(secret, user, now = Date.now()) {
  const payload = b64url(enc.encode(JSON.stringify({ u: user, exp: Math.floor(now / 1000) + MAX_AGE })));
  const sig = b64url(await crypto.subtle.sign("HMAC", await hmacKey(secret), enc.encode(payload)));
  return `${payload}.${sig}`;
}

// the user name if the token is genuine and unexpired, otherwise null
export async function verifySession(secret, token, now = Date.now()) {
  if (!secret || !token) return null;
  const [payload, sig] = token.split(".");
  if (!payload || !sig) return null;
  const want = new Uint8Array(await crypto.subtle.sign("HMAC", await hmacKey(secret), enc.encode(payload)));
  let got;
  try { got = fromB64url(sig); } catch { return null; }
  if (!sameBytes(want, got)) return null;
  try {
    const { u, exp } = JSON.parse(new TextDecoder().decode(fromB64url(payload)));
    return typeof u === "string" && exp > now / 1000 ? u : null;
  } catch { return null; }
}

export function readCookie(request, name = COOKIE) {
  for (const part of (request.headers.get("Cookie") || "").split(";")) {
    const [k, ...v] = part.trim().split("=");
    if (k === name) return v.join("=");
  }
  return null;
}

// Secure except on plain-http local development
export function cookieHeader(request, value, maxAge) {
  const secure = new URL(request.url).protocol === "https:" ? "; Secure" : "";
  return `${COOKIE}=${value}; Path=/; HttpOnly; SameSite=Lax; Max-Age=${maxAge}${secure}`;
}
