// Signed-in requests under /private/ (access is checked in _middleware.js):
//   /private/                           the list of private buckets this person may see
//   /private/<bucket>/photos.js         } redirect to a presigned S3 URL (5 minutes) for
//   /private/<bucket>/img/<name>.jpg    } <S3_PRIVATE_PREFIX><bucket>/photos.js or …/img/<name>.jpg
//   /private/<bucket>/img/sm/<name>.jpg } (or its small copy, …/img/sm/<name>.jpg)
//   GET/POST /private/<bucket>/api/favorites   this person's favorites in the bucket (JSON list;
//                                       POST {"name", "favorite"}), kept in S3 at
//                                       <S3_PRIVATE_PREFIX><bucket>/favorites/<person>.json
//   anything else (the bucket's page, icons) is served from site/private/<bucket>/.
// Needs AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY (a key that may read the private prefix and
// write the favorites files), S3_BUCKET, S3_REGION and S3_PRIVATE_PREFIX (e.g. "photo-collage/private/").
import { presignGet } from "../../lib/s3-presign.js";
import { BUCKET_NAME } from "../../lib/users.js";
import { PHOTO_NAME, s3Object, readFavorites, setFavorite } from "../../lib/favorites.js";

const s3Ready = (env) => env.AWS_ACCESS_KEY_ID && env.AWS_SECRET_ACCESS_KEY && env.S3_BUCKET && env.S3_REGION;
const prefixOf = (env) => (env.S3_PRIVATE_PREFIX || "").replace(/^\/+/, "").replace(/\/*$/, "/");
const json = (data, status = 200) => new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });
const isFavorites = (parts) => parts.length === 3 && BUCKET_NAME.test(parts[0]) && parts[1] === "api" && parts[2] === "favorites";
const favoritesObject = (context) => s3Object(context.env,
  `${prefixOf(context.env)}${context.params.path[0]}/favorites/${encodeURIComponent(context.data.user)}.json`);

async function favorites(context, change) {
  if (!s3Ready(context.env) || !context.data.user) return json({ error: "unavailable" }, 503);
  const obj = favoritesObject(context);
  try {
    return json(change ? await setFavorite(obj, change.name, change.favorite) : (await readFavorites(obj)).list);
  } catch (e) {
    console.error(e.message);
    return json({ error: "unavailable" }, 503);
  }
}

export async function onRequestPost(context) {
  if (!isFavorites(context.params.path || [])) return new Response("Not found", { status: 404 });
  let body;
  try { body = await context.request.json(); } catch { body = null; }
  if (!body || typeof body.name !== "string" || !PHOTO_NAME.test(body.name) || typeof body.favorite !== "boolean") {
    return json({ error: "bad request" }, 400);
  }
  return favorites(context, body);
}

const esc = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

function bucketList(context) {
  const buckets = context.data.record?.buckets || [];
  const known = (context.env.PRIVATE_BUCKETS || "").split(",").map((s) => s.trim()).filter(Boolean);
  const list = (buckets.includes("*") ? known : buckets).filter((s) => BUCKET_NAME.test(s));
  const items = list.map((s) => `<li><a href="/private/${esc(s)}/">${esc(s)}</a></li>`).join("");
  return new Response(`<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Private buckets · TrippyPix</title>
<link rel="icon" href="/favicon.ico" sizes="any">
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#1b1b1b;color:#e8e8e8;font:15px system-ui,sans-serif}
a{color:#e8e8e8}ul{padding-left:1.2em;line-height:2}.small{opacity:.7;font-size:13px}</style></head><body><div>
<h1 style="font-size:20px">Private buckets for ${esc(context.data.user)}</h1>
${items ? `<ul>${items}</ul>` : "<p>No private buckets yet.</p>"}
<p class="small"><a href="/">Public photos</a> · <a href="/logout">Sign out</a></p>
</div></body></html>`, { headers: { "Content-Type": "text/html; charset=utf-8" } });
}

export async function onRequestGet(context) {
  const { env, params } = context;
  const parts = params.path || [];
  if (parts.length === 0 || (parts.length === 1 && parts[0] === "")) return bucketList(context);
  if (isFavorites(parts)) return favorites(context, null);
  const [bucket, ...rest] = parts, file = rest.join("/");
  if (!BUCKET_NAME.test(bucket) || (file !== "photos.js" && !/^img\/(sm\/)?[\w.-]+\.jpg$/.test(file))) return context.next();
  if (!s3Ready(env)) {
    return new Response("Private photos aren't available right now.", { status: 503 });
  }
  const prefix = prefixOf(env);
  const url = await presignGet({
    accessKeyId: env.AWS_ACCESS_KEY_ID.trim(), secretAccessKey: env.AWS_SECRET_ACCESS_KEY.trim(),
    region: env.S3_REGION.trim(), bucket: env.S3_BUCKET.trim(), key: `${prefix}${bucket}/${file}`, expires: 300,
  });
  return new Response(null, { status: 302, headers: { Location: url } });
}
