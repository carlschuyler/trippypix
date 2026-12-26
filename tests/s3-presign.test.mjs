import test from "node:test";
import assert from "node:assert/strict";
import { presignGet } from "../lib/s3-presign.js";

// The worked example in AWS's "Authenticating Requests: Using Query Parameters (SigV4)".
test("presigned GET matches the AWS documentation example", async () => {
  const url = await presignGet({
    accessKeyId: "AKIAIOSFODNN7EXAMPLE", secretAccessKey: "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
    region: "us-east-1", bucket: "examplebucket", key: "test.txt", expires: 86400,
    now: new Date("2013-05-24T00:00:00Z"), host: "examplebucket.s3.amazonaws.com",
  });
  assert.equal(url, "https://examplebucket.s3.amazonaws.com/test.txt?X-Amz-Algorithm=AWS4-HMAC-SHA256"
    + "&X-Amz-Credential=AKIAIOSFODNN7EXAMPLE%2F20130524%2Fus-east-1%2Fs3%2Faws4_request"
    + "&X-Amz-Date=20130524T000000Z&X-Amz-Expires=86400&X-Amz-SignedHeaders=host"
    + "&X-Amz-Signature=aeeed9bbccd4d02ee5c0109b86d86835f995330da4c265957d157751f604d404");
});

test("keys keep their slashes and other characters are percent-encoded", async () => {
  const url = await presignGet({ accessKeyId: "A", secretAccessKey: "S", region: "us-west-2", bucket: "b",
    key: "photo-collage/private/img/a b+c.jpg", now: new Date("2026-01-01T00:00:00Z") });
  assert.match(url, /^https:\/\/b\.s3\.us-west-2\.amazonaws\.com\/photo-collage\/private\/img\/a%20b%2Bc\.jpg\?/);
  assert.match(url, /X-Amz-Expires=300/);
});
