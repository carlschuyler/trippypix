// Favorites: one JSON file per person and private bucket in S3, a sorted list of photo names.
// Changes use optimistic concurrency: read the file and its ETag, apply the change, write it back
// only if the ETag still matches (If-None-Match: * when there was no file); if another write got
// there first, read again and retry. The change is "set this photo to on/off", so re-applying it is
// always right.
import { presign } from "./s3-presign.js";

export const PHOTO_NAME = /^[\w.-]{1,100}$/;

// S3 access for one object key, via presigned URLs and fetch (injectable for tests)
export function s3Object(env, key, fetchFn = fetch) {
  const url = (method) => presign({
    method, accessKeyId: env.AWS_ACCESS_KEY_ID.trim(), secretAccessKey: env.AWS_SECRET_ACCESS_KEY.trim(),
    region: env.S3_REGION.trim(), bucket: env.S3_BUCKET.trim(), key, expires: 60,
  });
  return {
    get: async () => fetchFn(await url("GET")),
    put: async (body, cond) => fetchFn(await url("PUT"), {
      method: "PUT", body, headers: { "Content-Type": "application/json", ...cond },
    }),
  };
}

// {list, etag}; a missing file is an empty list with etag null
export async function readFavorites(obj) {
  const res = await obj.get();
  if (res.status === 404) return { list: [], etag: null };
  if (!res.ok) throw new Error(`favorites read: S3 ${res.status}`);
  const list = await res.json();
  return { list: Array.isArray(list) ? list.filter((n) => typeof n === "string") : [], etag: res.headers.get("ETag") };
}

export async function setFavorite(obj, name, on, tries = 5) {
  for (let i = 0; i < tries; i++) {
    const { list, etag } = await readFavorites(obj);
    const set = new Set(list);
    if (on) set.add(name); else set.delete(name);
    const next = [...set].sort();
    if (next.length === list.length && next.every((n, k) => n === list[k])) return next;   // nothing to write
    const res = await obj.put(JSON.stringify(next), etag ? { "If-Match": etag } : { "If-None-Match": "*" });
    if (res.ok) return next;
    if (res.status !== 412 && res.status !== 409) throw new Error(`favorites write: S3 ${res.status}`);
  }
  throw new Error("favorites write: too many concurrent changes");
}
