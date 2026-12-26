import test from "node:test";
import assert from "node:assert/strict";
import { hashPassword, verifyPassword } from "../lib/password.js";
import { signSession, verifySession, readCookie, cookieHeader, MAX_AGE } from "../lib/session.js";

test("password hashes verify only the right password", async () => {
  const h = await hashPassword("correct horse");
  assert.match(h, /^pbkdf2\$100000\$[\w-]+\$[\w-]+$/);
  assert.equal(await verifyPassword("correct horse", h), true);
  assert.equal(await verifyPassword("wrong", h), false);
  assert.equal(await verifyPassword("x", "garbage"), false);
  assert.equal(await verifyPassword("x", "pbkdf2$999999999$aa$bb"), false);   // over the Workers limit
});

test("sessions verify, expire and resist tampering", async () => {
  const t = await signSession("secret", "alice", 1_000_000_000_000);
  assert.equal(await verifySession("secret", t, 1_000_000_000_000), "alice");
  assert.equal(await verifySession("other", t, 1_000_000_000_000), null);
  assert.equal(await verifySession("secret", t, 1_000_000_000_000 + (MAX_AGE + 1) * 1000), null);
  const [p, s] = t.split(".");
  assert.equal(await verifySession("secret", `${p}x.${s}`, 1_000_000_000_000), null);
  assert.equal(await verifySession("secret", "", 0), null);
  assert.equal(await verifySession("", t, 0), null);
});

test("cookies are read by name and Secure only over https", () => {
  const req = new Request("https://x.test/", { headers: { Cookie: "a=1; tp_session=abc.def; b=2" } });
  assert.equal(readCookie(req), "abc.def");
  assert.match(cookieHeader(req, "v", 10), /HttpOnly; SameSite=Lax; Max-Age=10; Secure$/);
  assert.doesNotMatch(cookieHeader(new Request("http://localhost/"), "v", 10), /Secure/);
});
