# Developers

Diamond photo collage: `collage.py` (Python) prepares photos and serves the page locally;
`web/index.html` is the whole app (no build step, three.js and d3-delaunay load from a CDN).

`collage.py` declares its dependencies inline (PEP 723). The commands below and the scripts use
[uv](https://docs.astral.sh/uv/) to run it; any runner that reads inline script metadata works,
or install the listed dependencies and use `python collage.py`.

## Local development

```sh
uv run collage.py prep     # photos -> photos/, web/img/*.jpg (+ 512px copies in web/img/sm/), manifest.json, contact sheets
./run-dev [port]           # build web/photos.js, serve on http://localhost:8000/
```

- Diagonal photos (camera tilted 45°): set each one's turn in `manifest.json` to 45, -45, 135 or
  -135 (degrees clockwise). `contact-sheet.jpg` shows all four options.
- Upright photos (in `not-diag/`): `prep` sets `{"rot": 0, "focus": [fx, fy]}` from a saliency
  estimate. Check `contact-upright.jpg`; if a diamond misses the subject, fix it in the crop
  editor: with `./run-dev` running, open http://localhost:8000/edit.html (or `edit.html#IMG_1234`
  for one photo), drag the diamond to move it and a corner or the mouse wheel to resize it. Each
  change is saved to the manifest (`focus`, and `size`: the crop's side as a fraction of the
  photo's shorter side, default 1). Restart `./run-dev` to see it in the collage views. Local only:
  it isn't deployed.
- The crop editor also lists the diagonal photos (shown turned level) and has Delete: it takes a
  photo out of the set: onto the set's `exclude.txt` (`exclude.txt` at the top for the main set,
  `sets/NAME/exclude.txt` for a named one) so prep never adds it back, out of the manifest and
  albums, its web JPEG deleted. The original stays. The next `./deploy` removes its JPEG from S3.
- Diamond photos from any directory of photos (HEIC/JPG/PNG), outside the photo sets:
  `uv run collage.py crop DIR`, then open http://localhost:8000/edit.html and place each diamond
  the same way. Everything goes in `DIR/diamonds/`: `NAME.jpg` (full resolution, stored like the
  diagonal photos: the diamond turned 45 degrees to fill a square), `manifest.json` (their
  rotation, 45), `crops.json` (each diamond's position and size) and `.preview/` (the images the
  editor shows). Each photo starts with a diamond file from its estimated subject; each change
  rewrites it.
- Favorites are kept in memory by `collage.py serve` and are lost when it stops. On the deployed
  site they work in the private buckets, per person, in S3 (`<bucket>/favorites/<person>.json`
  under the private prefix); the public page has no sign-in, so the heart is hidden there.
- `uv run collage.py render layout.json` redraws a downloaded layout from the full-size originals
  (fade borders only).

## Photo sets

The photo sets:
- **Public** (`--set public`): what everyone sees at `/`. Inputs in `sets/public/src/`, originals in
  `sets/public/photos/`, `sets/public/manifest.json`, JPEGs in `web/img-public/`.
- **A private bucket, e.g. `my-album`** (the main set, no `--set`): only for signed-in visitors
  allowed it, at `/private/my-album/`. Uses the root paths above: `photos/`, `manifest.json`, `web/img/`.
- **More private buckets:** any named set, prepped with `--set NAME` and deployed to
  `/private/NAME/` (see Deploy).

Setting up a private set, and what stays out of git: [PRIVATE_PHOTOS.md](PRIVATE_PHOTOS.md).

```sh
mkdir -p sets/public/src && cp ~/Downloads/*.zip sets/public/src/   # zips and/or HEIC/JPG/PNG files
uv run collage.py --set public prep  # -> sets/public/photos/, web/img-public/, sets/public/manifest.json
./run-dev 8000 public                # view it locally (./run-dev with no set: the private photos)
```

- Videos are ignored. Duplicate file names (the same photo in two zips) are kept once, and the
  skipped names are listed.
- Photos in a named set are treated as upright (level), except diamond photos made with
  `collage.py crop`: put their entries (rotation 45, from `diamonds/manifest.json`) into the set's
  manifest before running prep, and copy the JPEGs into `sets/NAME/src/`. Check
  `sets/public/contact-upright.jpg` and adjust `focus` in `sets/public/manifest.json` where a
  diamond misses.
- Only `sets/NAME/manifest.json` is committed. Inputs, originals, contact sheets and
  `web/img-NAME/` are not.
- The page loads the full set of images only when a collage view needs them. The Photos grid and
  Slides start straight away.

## Deployment overview

- **Hosting:** Cloudflare Pages serves `site/` from the git repository. Functions in `functions/`
  handle sign-in and the private photos.
- **Public photos** (`web/img-public/*.jpg`) go to `s3://<bucket>/photo-collage/img/`.
  That prefix is public-read, and the page at `/` loads from it directly. Their `photos.js` goes
  there too, never into git: `/photos.js` redirects to it (`site/_redirects`, written by
  `./deploy`).
- **Private buckets:** each private bucket NAME is a folder, `photo-collage/private/NAME/`, with
  `img/*.jpg` and its `photos.js` (with GPS and times). Neither ever goes into git, and nothing
  under `private/` is public.
  - `/private/NAME/` is the same page (`site/private/NAME/index.html`).
  - Its `photos.js` and `img/*.jpg` requests are answered with 5-minute presigned S3 links by
    `functions/private/[[path]].js`.
  - `/private/` lists the private buckets the signed-in person may see.
- **Sign-in and access:**
  - `functions/login.js` checks named users against the `USERS` secret and sets an HMAC-signed,
    HttpOnly session cookie for 30 days.
  - `USERS` is JSON: `{"bob": {"password": "pbkdf2$…", "buckets": ["my-album"]}}`; `"*"` means
    every private bucket.
  - `functions/private/_middleware.js` sends anyone without a valid session to `/login`, and
    answers 403 for a private bucket that isn't in the person's `buckets`.
  - `USERS` is read on every request, so removing someone or changing their buckets takes effect
    as soon as the secret is redeployed.

The page reads image pixels (sphere textures, stained glass, PNG export), and the images come from
S3, so the bucket needs a CORS rule for the site's origin.

Tests for the functions and their helpers: `node --test tests/` (or `npm test`).

## One-time S3 setup

Needs the AWS CLI with credentials that can manage the bucket (`aws configure`, or `AWS_PROFILE`).

1. Create the bucket (pick a name and region):

   ```sh
   aws s3api create-bucket --bucket my-bucket --region eu-west-1 \
     --create-bucket-configuration LocationConstraint=eu-west-1
   ```

2. Allow public read of the image prefix. Turn off "block public policy" for this bucket (the
   account-level setting must allow it too), then attach a policy:

   ```sh
   aws s3api put-public-access-block --bucket my-bucket \
     --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=false,RestrictPublicBuckets=false
   aws s3api put-bucket-policy --bucket my-bucket --policy '{
     "Version": "2012-10-17",
     "Statement": [{
       "Effect": "Allow", "Principal": "*", "Action": "s3:GetObject",
       "Resource": "arn:aws:s3:::my-bucket/photo-collage/img/*"
     }]
   }'
   ```

3. Add CORS for the page's origin (use your site's exact origin; add `http://localhost:8000` if
   you want to test a local page against the bucket):

   ```sh
   aws s3api put-bucket-cors --bucket my-bucket --cors-configuration '{
     "CORSRules": [{
       "AllowedOrigins": ["https://collage.example.com"],
       "AllowedMethods": ["GET", "HEAD"],
       "AllowedHeaders": ["*"],
       "MaxAgeSeconds": 86400
     }]
   }'
   ```

The public image URL is then `https://my-bucket.s3.eu-west-1.amazonaws.com/photo-collage/img/`.
A CDN in front of the bucket works too: use its URL as `IMG_BASE`, and make sure it passes the
CORS headers through.

## One-time access setup (IAM)

- **The deploying user** (whoever runs `./deploy`) needs:
  - `s3:ListBucket` on the bucket.
  - `s3:PutObject` and `s3:GetObject` on `photo-collage/img/*` and `photo-collage/private/*`.
  - `s3:DeleteObject` on `photo-collage/img/*`, because the public deploy removes photos that
    left the set.
- **A separate read-only user for the site** (e.g. `my-site-reader`) needs only `s3:GetObject`
  on `photo-collage/private/*`. Its access key goes into the Cloudflare secrets below and nowhere
  else.

## One-time Cloudflare Pages setup

In short here; step by step, with the IAM policies, in [CLOUDFLARE_SETUP.md](CLOUDFLARE_SETUP.md).

1. Workers & Pages → Create → Pages → Connect to Git, choosing this repository.
2. Build command: leave empty. Build output directory: `site`. Functions are picked up from
   `functions/`.
3. Settings → Variables and Secrets, for Production (all encrypted):

   | Name | Value |
   |---|---|
   | `USERS` | JSON of name to password hash and private buckets, e.g. `{"alice": {"password": "pbkdf2$100000$…", "buckets": ["*"]}}` |
   | `PRIVATE_BUCKETS` | comma-separated names of all private buckets, e.g. `my-album`, used to list them for `"*"` users |
   | `SESSION_SECRET` | a long random string, e.g. from `openssl rand -base64 32` |
   | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | the read-only user's key |
   | `S3_BUCKET` | the bucket, e.g. `my-bucket` |
   | `S3_REGION` | its region, e.g. `eu-west-1` |
   | `S3_PRIVATE_PREFIX` | `photo-collage/private/` |

4. Add the site's origin (`https://<project>.pages.dev`, plus any custom domain) to the bucket's
   CORS `AllowedOrigins`.

**Adding a user:** `./add-user NAME BUCKET [BUCKET…]` (BUCKET `*` = every private bucket) asks for
the password (not shown). It prints the `USERS` entry and the steps: where to put it, redeploying
so the secret takes effect, and sending the name and password through separate channels.

To change someone's buckets, edit their `buckets` list. To remove them, delete their entry. Either
way, redeploy. Changing `SESSION_SECRET` signs everyone out.

## Deploy

```sh
cp deploy.env.example deploy.env                 # once each; not committed
cp deploy.public.env.example deploy.public.env
./deploy --dry-run && ./deploy                   # every set whose env file exists:
                                                 #   deploy.env: private bucket my-album (S3 private/my-album/, site/private/my-album/)
                                                 #   deploy.public.env: public (S3 img/, removing what left; site/)
```

A deploy ends by committing the sets' `SITE_DIR`s (only those folders, whatever else is changed
or staged) in one commit and pushing, which is what makes Pages publish. Options:
- `--dry-run` lists the S3 changes and writes the local files, without uploading, committing or
  pushing.
- `--no-push` stops after the commit.

Changes to code, manifests and docs are still committed by hand.

The settings each env file holds are described at the top of `deploy`: `S3_DEST`, `IMG_BASE`,
`SITE_DIR`, and the optional `PHOTOS_JS_S3`, `PHOTOS_JS_URL` and `SYNC_DELETE`. `./sync-to-s3`
also works on its own: `./sync-to-s3 [s3://bucket/prefix] [--dry-run] [--from DIR] [--delete]`.

**Another private bucket NAME:**
1. Prep it with `uv run collage.py --set NAME prep`.
2. Copy `deploy.private-bucket.env.example` to `deploy.NAME.env`, replacing NAME.
3. Run `./deploy` (it deploys every set with an env file).
4. Add NAME to `PRIVATE_BUCKETS` and to the `buckets` of the people who may see it.

Run `prep` first whenever photos are added or changed. Manifest-only edits need no extra step:
`deploy` regenerates `photos.js` itself.

## Troubleshooting

- **Photos don't load, or the console says the canvas is "tainted" / blocked by CORS:** the bucket's
  CORS `AllowedOrigins` must match the page's origin exactly (scheme, host and port), and the
  public objects must be publicly readable. Check with
  `curl -sI -H 'Origin: https://collage.example.com' "$IMG_BASE/IMG_2560.jpg"`: look for
  `Access-Control-Allow-Origin`.
- **`/private/` loops back to sign-in, or its photos fail:** check the Cloudflare secrets (a
  missing one gives a 503 that says so), that the person is still in `USERS` with the private
  bucket in their `buckets`, and that the read-only key can read `photo-collage/private/*`.
- **Old images after a re-deploy:** images are sent with a one-day cache lifetime; reload hard,
  or wait.
