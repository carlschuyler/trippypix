// AWS Signature Version 4, query-string form: a time-limited GET (or PUT) URL for one S3 object, so
// the bucket can stay private. Only "host" is signed: plain headers such as If-Match may be added. https://docs.aws.amazon.com/AmazonS3/latest/API/sigv4-query-string-auth.html
const enc = new TextEncoder();
const hex = (buf) => [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
const sha256Hex = async (s) => hex(await crypto.subtle.digest("SHA-256", enc.encode(s)));
async function hmac(key, data) {
  const k = await crypto.subtle.importKey("raw", typeof key === "string" ? enc.encode(key) : key,
    { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return crypto.subtle.sign("HMAC", k, enc.encode(data));
}
// URI-encode as AWS wants: everything but A-Z a-z 0-9 - _ . ~ (and "/" in paths)
const uriEncode = (s, keepSlash = false) => [...enc.encode(s)].map((b) => {
  const c = String.fromCharCode(b);
  return /[A-Za-z0-9\-_.~]/.test(c) || (keepSlash && c === "/") ? c : "%" + b.toString(16).toUpperCase().padStart(2, "0");
}).join("");

export const presignGet = (opts) => presign({ ...opts, method: "GET" });

export async function presign({ method, accessKeyId, secretAccessKey, region, bucket, key,
  expires = 300, now = new Date(), host = `${bucket}.s3.${region}.amazonaws.com` }) {
  const amzDate = now.toISOString().replace(/[-:]/g, "").replace(/\.\d{3}/, "");   // YYYYMMDDTHHMMSSZ
  const date = amzDate.slice(0, 8), scope = `${date}/${region}/s3/aws4_request`;
  const params = {
    "X-Amz-Algorithm": "AWS4-HMAC-SHA256", "X-Amz-Credential": `${accessKeyId}/${scope}`,
    "X-Amz-Date": amzDate, "X-Amz-Expires": String(expires), "X-Amz-SignedHeaders": "host",
  };
  const query = Object.keys(params).sort().map((k) => `${uriEncode(k)}=${uriEncode(params[k])}`).join("&");
  const path = "/" + uriEncode(key, true);
  const canonical = [method, path, query, `host:${host}\n`, "host", "UNSIGNED-PAYLOAD"].join("\n");
  const toSign = ["AWS4-HMAC-SHA256", amzDate, scope, await sha256Hex(canonical)].join("\n");
  let k = await hmac("AWS4" + secretAccessKey, date);
  for (const part of [region, "s3", "aws4_request"]) k = await hmac(k, part);
  return `https://${host}${path}?${query}&X-Amz-Signature=${hex(await hmac(k, toSign))}`;
}
