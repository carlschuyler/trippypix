// The USERS secret: JSON {"name": {"password": "pbkdf2$…", "buckets": ["my-album", …]}}. "buckets"
// lists the private buckets the person may see; "*" means all of them.
export function parseUsers(json) {
  try {
    const u = JSON.parse(json || "{}");
    return u && typeof u === "object" && !Array.isArray(u) ? u : null;
  } catch { return null; }
}

export const BUCKET_NAME = /^[a-z0-9][a-z0-9-]*$/;

// the user's record if they exist and have a password, else null
export function findUser(users, name) {
  const rec = users && Object.hasOwn(users, name) ? users[name] : null;
  return rec && typeof rec.password === "string" ? rec : null;
}

export function mayView(rec, bucket) {
  const buckets = Array.isArray(rec?.buckets) ? rec.buckets : [];
  return buckets.includes("*") || buckets.includes(bucket);
}
