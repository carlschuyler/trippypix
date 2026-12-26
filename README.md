# TrippyPix

[![Live site](https://img.shields.io/badge/site-live-brightgreen)](https://trippypix.pages.dev)
![License: MIT (code)](https://img.shields.io/badge/license-MIT%20(code)-blue)
![JavaScript](https://img.shields.io/badge/JavaScript-F7DF1E?logo=javascript&logoColor=black)
![three.js](https://img.shields.io/badge/three.js-000000?logo=threedotjs&logoColor=white)
![Python](https://img.shields.io/badge/Python-3776AB?logo=python&logoColor=white)
![Cloudflare Pages](https://img.shields.io/badge/Cloudflare%20Pages-F38020?logo=cloudflarepages&logoColor=white)
![AWS S3](https://img.shields.io/badge/AWS%20S3-569A31?logo=amazons3&logoColor=white)

![TrippyPix](docs/trippypix.webp)

A photo site with some experimental effects. It shows photos as diamonds and other shapes,
depending on the geometry they're tiled on: a grid, a slideshow, tiled patterns, world-map
projections, or a sphere you can spin, with fading or stained-glass borders between photos.
Click any photo for where and when it was taken.

The public site shows murals and graffiti from travels. Private albums sit behind sign-in, each
visible only to the people allowed to see it.

The whole app is one page with no build step. A Python tool prepares the photos, the site runs
on Cloudflare Pages, and the photos live in S3.

## History

It started in December 2026 with photos taken with the camera tilted 45 degrees, which made
diamonds a natural shape for them. The collage, sphere, stained-glass and world-map views, upright
photos and private albums behind sign-in all arrived in the first few days; per-person favorites
in the private albums followed.

## More

- [Developers](docs/DEVELOPERS.md): preparing photos, running it locally, photo sets, deploying
- [Cloudflare setup](docs/CLOUDFLARE_SETUP.md): how it's designed to run, and setting it up
- [Private photos](docs/PRIVATE_PHOTOS.md): setting up a private set, and where its data lives
- [License](LICENSE): MIT, for the code only. The photos aren't in this repository, and are
  all rights reserved.
