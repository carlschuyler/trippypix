# Private photos

Besides the public site at `/`, TrippyPix serves private photo sets ("private buckets"), each at
`/private/<name>/` and visible only to signed-in people allowed to see it. This page sets one
up. It assumes the hosting is already in place ([CLOUDFLARE_SETUP.md](CLOUDFLARE_SETUP.md)).

## Where private data lives

| What | Where | In git? |
|---|---|---|
| Source photos (zips, HEIC/JPG/PNG) and originals | local folders | no (gitignored) |
| Web JPEGs | `web/img/` or `web/img-<name>/` locally, then S3 under `<private prefix><name>/img/` | no |
| The photo list, with GPS and times (`photos.js`) | S3, `<private prefix><name>/photos.js` | no |
| Each person's favorites | S3, `<private prefix><name>/favorites/<person>.json` | no |
| The set's manifest, albums and exclude list | the main set: `manifest.json`, `albums.json`, `exclude.txt` at the top; a named set: in `sets/<name>/` | yes |
| The set's page (no photos in it) | `site/private/<name>/`, written by `./deploy` | yes: Pages serves it from git |
| Who may see what | the `USERS` and `PRIVATE_BUCKETS` secrets in Pages | no |

Nothing under the private prefix is public: the bucket policy makes only the public image prefix
readable. A signed-in visitor gets each private file through a presigned link that expires after
5 minutes.

## Setting up a private set

Pick a name: lowercase letters, digits and hyphens, e.g. `my-album`.

1. **Prepare the photos.** Either the main set (no `--set`; inputs are zips and HEIC files at the
   top, level photos in `not-diag/`):

       uv run collage.py prep

   or a named set (inputs in `sets/<name>/src/`):

       uv run collage.py --set <name> prep

   This writes the originals, the web JPEGs and the manifest. Check the contact sheets and fix
   any crops (see [DEVELOPERS.md](DEVELOPERS.md)). Albums are optional: write `albums.json` by
   hand, as `{"key": {"title": "...", "photos": ["IMG_1234", ...]}}`.

2. **Deploy settings.** For the main set, copy `deploy.env.example` to `deploy.env`; for a named
   set, copy `deploy.private-bucket.env.example` to `deploy.<name>.env`. Replace the bucket, the
   name and the prefix. Neither file is committed. `PHOTOS_JS_S3` must point under the private
   prefix, so the photo list never goes into git.

3. **Deploy.** `./deploy --dry-run`, then `./deploy`. It uploads the JPEGs and `photos.js` to the
   private prefix, writes `site/private/<name>/`, commits that folder and pushes, which makes Pages
   publish the page.

4. **Allow people in.** Add the name to the `PRIVATE_BUCKETS` secret, and to the `buckets` of each
   person who may see it in `USERS` (`./add-user NAME BUCKET [BUCKET…]` makes a person's entry).
   Redeploy Pages so the secrets take effect.

5. **Check** in a private window: `/private/` asks you to sign in, then lists the set; its photos
   load; someone without the set in their `buckets` gets "You don't have access to this bucket".

## Keeping private data out of a public copy

If you publish a copy of your repository, leave out what's private to your sets, even though it
is committed in yours:

- `site/private/**`: your sets' pages (they name your sets).
- The main set's `manifest.json`, `albums.json` and `exclude.txt`, if the main set is private.
- `sets/<name>/` for each private named set.

The photos, the photo lists and the deploy settings are never committed, so they need nothing.
