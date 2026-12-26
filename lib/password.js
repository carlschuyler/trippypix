// Password hashes for the USERS secret: "pbkdf2$<iterations>$<salt>$<hash>" (base64url), from
// PBKDF2-HMAC-SHA256 with a random 16-byte salt and a 32-byte key. Web Crypto only, so it runs on
// Cloudflare and in Node alike. 100,000 iterations is the most Cloudflare Workers allow.
import { b64url, fromB64url, sameBytes } from "./b64url.js";

const enc = new TextEncoder();
export const ITERATIONS = 100000;

async function derive(password, salt, iterations) {
  const key = await crypto.subtle.importKey("raw", enc.encode(password), "PBKDF2", false, ["deriveBits"]);
  return new Uint8Array(await crypto.subtle.deriveBits(
    { name: "PBKDF2", hash: "SHA-256", salt, iterations }, key, 256));
}

export async function hashPassword(password, salt = crypto.getRandomValues(new Uint8Array(16)), iterations = ITERATIONS) {
  return `pbkdf2$${iterations}$${b64url(salt)}$${b64url(await derive(password, salt, iterations))}`;
}

export async function verifyPassword(password, stored) {
  const [scheme, iter, salt, hash] = String(stored || "").split("$");
  const iterations = Number(iter);
  if (scheme !== "pbkdf2" || !(iterations > 0 && iterations <= ITERATIONS) || !salt || !hash) return false;
  return sameBytes(await derive(password, fromB64url(salt), iterations), fromB64url(hash));
}
