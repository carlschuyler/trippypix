import test from "node:test";
import assert from "node:assert/strict";
import { onRequest as guard } from "../functions/private/_middleware.js";
import { onRequestGet as privateFile } from "../functions/private/[[path]].js";
import { onRequestGet as loginForm, onRequestPost as login } from "../functions/login.js";
import { onRequest as logout } from "../functions/logout.js";
import { hashPassword } from "../lib/password.js";
import { signSession } from "../lib/session.js";

const users = { alice: { password: "", buckets: ["my-album"] }, bob: { password: "", buckets: ["*"] }, nobody: { password: "", buckets: [] } };
const env = {
  USERS: JSON.stringify(users), PRIVATE_BUCKETS: "my-album, trips",
  SESSION_SECRET: "s3cret", AWS_ACCESS_KEY_ID: "AKIDEXAMPLE", AWS_SECRET_ACCESS_KEY: "secret",
  S3_BUCKET: "my-bucket", S3_REGION: "eu-west-1", S3_PRIVATE_PREFIX: "photo-collage/private/",
};
const served = () => new Response("static", { status: 200 });

test("private pages redirect to sign-in without a session", async () => {
  const res = await guard({ request: new Request("https://x.test/private/?a=1"), env, data: {}, next: served });
  assert.equal(res.status, 302);
  assert.equal(res.headers.get("Location"), "/login?next=%2Fprivate%2F%3Fa%3D1");
});

const as = async (name, path) => {
  const cookie = `tp_session=${await signSession(env.SESSION_SECRET, name)}`;
  const data = {};
  const res = await guard({ request: new Request(`https://x.test${path}`, { headers: { Cookie: cookie } }), env, data, next: served });
  return { res, data };
};

test("private buckets need the bucket in the person's list; * means all", async () => {
  const ok = await as("alice", "/private/my-album/");
  assert.equal(ok.res.status, 200);
  assert.equal(await ok.res.text(), "static");
  assert.equal(ok.data.user, "alice");
  assert.match(ok.res.headers.get("Cache-Control"), /^private/);
  assert.equal((await as("alice", "/private/trips/")).res.status, 403);
  assert.equal((await as("bob", "/private/trips/photos.js")).res.status, 200);
  assert.equal((await as("nobody", "/private/my-album/")).res.status, 403);
  assert.equal((await as("nobody", "/private/")).res.status, 200);   // the bucket list itself
});

test("a session for someone no longer in USERS counts as signed out", async () => {
  const { res } = await as("eve", "/private/my-album/");
  assert.equal(res.status, 302);
  assert.match(res.headers.get("Location"), /^\/login\?next=/);
});

test("bucket files redirect to presigned S3 URLs under the bucket; other paths are static", async () => {
  const ctx = (path) => ({ env, params: { path }, data: { user: "bob", record: users.bob }, next: served });
  const js = await privateFile(ctx(["my-album", "photos.js"]));
  assert.equal(js.status, 302);
  assert.match(js.headers.get("Location"), /^https:\/\/my-bucket\.s3\.eu-west-1\.amazonaws\.com\/photo-collage\/private\/my-album\/photos\.js\?X-Amz-Algorithm=.*X-Amz-Expires=300.*X-Amz-Signature=[0-9a-f]{64}$/);
  const img = await privateFile(ctx(["my-album", "img", "IMG_2560.jpg"]));
  assert.match(img.headers.get("Location"), /\/photo-collage\/private\/my-album\/img\/IMG_2560\.jpg\?/);
  const sm = await privateFile(ctx(["my-album", "img", "sm", "IMG_2560.jpg"]));          // its small copy
  assert.match(sm.headers.get("Location"), /\/photo-collage\/private\/my-album\/img\/sm\/IMG_2560\.jpg\?/);
  assert.equal((await privateFile(ctx(["my-album", "img", "..", "x.jpg"]))).status, 200);   // not a photo: static
  assert.equal((await privateFile(ctx(["my-album", "img", "x", "IMG_2560.jpg"]))).status, 200);   // only sm/
  assert.equal((await privateFile(ctx(["my-album", ""]))).status, 200);                    // the bucket's page
  assert.equal((await privateFile({ env: {}, params: { path: ["my-album", "photos.js"] }, data: {}, next: served })).status, 503);
});

test("/private/ lists the person's private buckets (* lists PRIVATE_BUCKETS)", async () => {
  const list = async (name) => (await privateFile({ env, params: {}, data: { user: name, record: users[name] }, next: served })).text();
  assert.match(await list("alice"), /href="\/private\/my-album\/"/);
  assert.doesNotMatch(await list("alice"), /trips/);
  const all = await list("bob");
  assert.match(all, /href="\/private\/my-album\/"/);
  assert.match(all, /href="\/private\/trips\/"/);
  assert.match(await list("nobody"), /No private buckets yet/);
});

test("sign-in sets a session only for the right password, and only redirects within /private/", async () => {
  const e = { ...env, USERS: JSON.stringify({ alice: { password: await hashPassword("hunter22"), buckets: ["my-album"] } }) };
  const post = (fields) => login({ request: new Request("https://x.test/login", { method: "POST", body: new URLSearchParams(fields) }), env: e });
  const bad = await post({ username: "alice", password: "nope", next: "/private/" });
  assert.equal(bad.status, 401);
  assert.equal(bad.headers.get("Set-Cookie"), null);
  const unknown = await post({ username: "eve", password: "hunter22" });
  assert.equal(unknown.status, 401);
  const ok = await post({ username: "alice", password: "hunter22", next: "https://evil.test/" });
  assert.equal(ok.status, 303);
  assert.equal(ok.headers.get("Location"), "/private/");
  assert.match(ok.headers.get("Set-Cookie"), /^tp_session=[\w-]+\.[\w-]+; Path=\/; HttpOnly; SameSite=Lax; Max-Age=\d+; Secure$/);
  const form = await loginForm({ request: new Request("https://x.test/login?next=%2Fprivate%2F%3Fv%3D1") });
  assert.match(await form.text(), /name="next" value="\/private\/\?v=1"/);
  assert.equal((await login({ request: new Request("https://x.test/login", { method: "POST", body: new URLSearchParams({}) }), env: {} })).status, 503);
});

test("sign-out clears the cookie", () => {
  const res = logout({ request: new Request("https://x.test/logout") });
  assert.equal(res.status, 303);
  assert.match(res.headers.get("Set-Cookie"), /^tp_session=; .*Max-Age=0/);
});
