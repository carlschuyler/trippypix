# Cloudflare setup

TrippyPix is designed to run on **Cloudflare Pages**, with the photos in **Amazon S3**:

- Pages serves the static site (`site/`) straight from the git repository: no build step.
- Pages Functions (`functions/`) handle sign-in and everything under `/private/`.
- Public photos are read straight from a public-read prefix of the bucket.
- Private photos stay in a private prefix. A signed-in visitor gets them through short-lived
  presigned S3 links, and only for the private buckets they're allowed to see.

These are the one-time steps. Placeholders in angle brackets are yours to choose.

## 1. S3: the bucket

Create the bucket, allow public read on the public image prefix only, and add a CORS rule: see
"One-time S3 setup" in [DEVELOPERS.md](DEVELOPERS.md). Private photos go under a separate
prefix (e.g. `photo-collage/private/`) that the bucket policy never makes public.

## 2. AWS: two identities, each with the least it needs

**Deploying** (whoever runs `./deploy`):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    { "Effect": "Allow", "Action": "s3:ListBucket", "Resource": "arn:aws:s3:::<bucket>" },
    { "Effect": "Allow", "Action": ["s3:PutObject", "s3:GetObject"],
      "Resource": ["arn:aws:s3:::<bucket>/<public prefix>/*",
                   "arn:aws:s3:::<bucket>/<private prefix>/*"] },
    { "Effect": "Allow", "Action": "s3:DeleteObject",
      "Resource": "arn:aws:s3:::<bucket>/<public prefix>/*" }
  ]
}
```

Delete is needed only on the public prefix, so a deploy can remove photos no longer in the set.

**The site** (a separate user with no console access, used only by the Pages Functions):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    { "Effect": "Allow", "Action": "s3:GetObject",
      "Resource": "arn:aws:s3:::<bucket>/<private prefix>/*" },
    { "Effect": "Allow", "Action": "s3:PutObject",
      "Resource": "arn:aws:s3:::<bucket>/<private prefix>/*/favorites/*" },
    { "Effect": "Allow", "Action": "s3:ListBucket", "Resource": "arn:aws:s3:::<bucket>" }
  ]
}
```

PutObject on `favorites/` lets the site save each person's favorites. ListBucket makes S3 answer
"not found" rather than "access denied" for someone with no favorites yet; it must name the whole
bucket, and it lists names only. Give this user no other policies or groups. Create one access
key for it ("application running outside AWS") and put it only in the Pages secrets below.

## 3. Cloudflare: create a Pages project

It must be a **Pages** project, not a Worker: the sign-in code is Pages Functions. The
dashboard's Create application menu now makes Workers, so open the Pages creation page directly,
`https://dash.cloudflare.com/<account id>/pages/new/provider/github`, and pick the repository.
You're on the right screen if it asks for a build output directory.

- Framework preset: None
- Production branch: `main`
- Build command: empty
- Build output directory: `site`

Note the address it gives (`https://<project>.pages.dev`), and add it to the bucket's CORS
origins, along with any custom domain.

## 4. Cloudflare: variables

Project → Settings → Variables and Secrets → Production, each as a Secret:

| Name | Value |
|---|---|
| `USERS` | who may sign in, and which private buckets each may see (below) |
| `SESSION_SECRET` | a random value, e.g. `openssl rand -base64 32` |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | the site user's key from step 2 |
| `S3_BUCKET`, `S3_REGION` | the bucket and its region |
| `S3_PRIVATE_PREFIX` | the private prefix, e.g. `photo-collage/private/` |
| `PRIVATE_BUCKETS` | comma-separated private bucket names, e.g. `my-album` |

For `USERS`, run `./add-user NAME BUCKET [BUCKET…]` for each person (`'*'` means every
private bucket). Each prints one entry; join them, separated by commas, inside one pair of braces:

```json
{"alice": {"password": "pbkdf2$…", "buckets": ["*"]}, "bob": {"password": "pbkdf2$…", "buckets": ["my-album"]}}
```

Variables take effect on the next deployment: push a commit, or retry the latest deployment from
the project's Deployments list.

## 5. Deploy and check

Run `./deploy` (see [DEVELOPERS.md](DEVELOPERS.md)): it uploads each set's photos and pushes
the site, which Pages then publishes. Then, in a private window:

- `/private/` sends you to the sign-in form; a wrong password keeps you there.
- Signed in, `/private/` lists your private buckets, and each one shows its photos.
- The 3D view works, which shows CORS is right.

What a problem looks like:

- 503 "isn't available" or "misconfigured": a variable is missing, or `USERS` isn't valid JSON.
- "You don't have access to this bucket": the bucket isn't in your `buckets`.
- Empty tiles: the site user can't read the private prefix, or the photos aren't uploaded.
- The grid works but the 3D view doesn't: CORS is missing the site's address.
