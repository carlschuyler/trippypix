import test from "node:test";
import assert from "node:assert/strict";
import { readFavorites, setFavorite } from "../lib/favorites.js";
import { onRequestGet, onRequestPost } from "../functions/private/[[path]].js";

// An S3 object in memory with ETags and conditional PUT; `race` runs before a PUT is checked, to
// simulate another writer getting in between this one's read and write.
function fakeObject(initial = null) {
  let body = initial, version = 0, race = null;
  const etag = () => `"v${version}"`;
  return {
    get state() { return body && JSON.parse(body); },
    set race(fn) { race = fn; },
    writes: 0,
    async get() {
      return body === null ? new Response("", { status: 404 }) : new Response(body, { headers: { ETag: etag() } });
    },
    async put(b, cond) {
      if (race) { const r = race; race = null; await r(); }
      if (cond["If-None-Match"] === "*" && body !== null) return new Response("", { status: 412 });
      if (cond["If-Match"] && cond["If-Match"] !== etag()) return new Response("", { status: 412 });
      body = b; version++; this.writes++;
      return new Response("", { status: 200 });
    },
  };
}

test("a missing file is an empty list", async () => {
  assert.deepEqual(await readFavorites(fakeObject()), { list: [], etag: null });
});

test("setting and clearing favorites keeps a sorted list", async () => {
  const o = fakeObject();
  assert.deepEqual(await setFavorite(o, "IMG_2", true), ["IMG_2"]);
  assert.deepEqual(await setFavorite(o, "IMG_1", true), ["IMG_1", "IMG_2"]);
  assert.deepEqual(await setFavorite(o, "IMG_2", false), ["IMG_1"]);
  assert.deepEqual(o.state, ["IMG_1"]);
});

test("no write when nothing changes", async () => {
  const o = fakeObject('["IMG_1"]');
  assert.deepEqual(await setFavorite(o, "IMG_1", true), ["IMG_1"]);
  assert.equal(o.writes, 0);
});

test("a concurrent change is kept: the write retries on 412", async () => {
  const o = fakeObject('["IMG_1"]');
  o.race = () => setFavorite(o, "IMG_9", true);          // another tab, between our read and write
  assert.deepEqual(await setFavorite(o, "IMG_5", true), ["IMG_1", "IMG_5", "IMG_9"]);
  assert.deepEqual(o.state, ["IMG_1", "IMG_5", "IMG_9"]);
});

test("two first-ever writes: the second retries against the file the first created", async () => {
  const o = fakeObject();
  o.race = () => setFavorite(o, "IMG_A", true);
  assert.deepEqual(await setFavorite(o, "IMG_B", true), ["IMG_A", "IMG_B"]);
});

test("gives up after repeated conflicts; other S3 errors are not retried", async () => {
  const busy = { get: async () => new Response("[]", { headers: { ETag: '"x"' } }), put: async () => new Response("", { status: 412 }) };
  await assert.rejects(setFavorite(busy, "IMG_1", true, 3), /too many/);
  let puts = 0;
  const denied = { get: busy.get, put: async () => { puts++; return new Response("", { status: 403 }); } };
  await assert.rejects(setFavorite(denied, "IMG_1", true), /S3 403/);
  assert.equal(puts, 1);
});

const env = { AWS_ACCESS_KEY_ID: "AKIDEXAMPLE", AWS_SECRET_ACCESS_KEY: "secret", S3_BUCKET: "b", S3_REGION: "eu-west-1",
  S3_PRIVATE_PREFIX: "photo-collage/private/" };
const ctx = (path, request) => ({ env, request, params: { path }, data: { user: "alice" }, next: () => new Response("static") });

test("the endpoint reads and writes the person's file under the bucket", async (t) => {
  const seen = [];
  t.mock.method(globalThis, "fetch", async (url, init = {}) => {
    seen.push([init.method || "GET", new URL(url).pathname, init.headers?.["If-None-Match"]]);
    return init.method === "PUT" ? new Response("") : new Response("", { status: 404 });
  });
  const get = await onRequestGet(ctx(["my-album", "api", "favorites"]));
  assert.deepEqual(await get.json(), []);
  const post = await onRequestPost(ctx(["my-album", "api", "favorites"], new Request("https://x.test/", {
    method: "POST", body: JSON.stringify({ name: "IMG_2560", favorite: true }) })));
  assert.deepEqual(await post.json(), ["IMG_2560"]);
  assert.deepEqual(seen.at(-1), ["PUT", "/photo-collage/private/my-album/favorites/alice.json", "*"]);
});

test("the endpoint rejects bad input and unknown paths", async () => {
  const post = (path, body) => onRequestPost(ctx(path, new Request("https://x.test/", { method: "POST", body })));
  assert.equal((await post(["my-album", "api", "favorites"], '{"name": "../x", "favorite": true}')).status, 400);
  assert.equal((await post(["my-album", "api", "favorites"], '{"name": "IMG_1"}')).status, 400);
  assert.equal((await post(["my-album", "api", "favorites"], "nope")).status, 400);
  assert.equal((await post(["my-album", "photos.js"], "{}")).status, 404);
});
