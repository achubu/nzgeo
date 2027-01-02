# nzgeo: Site timeline NZ

Enter a New Zealand address and see every overhead image of it on one timeline.

## Put it online

1. **Settings > Pages > Source:** choose **GitHub Actions**.
2. **Settings > Secrets and variables > Actions > New repository secret:** name `LINZ_KEY`, value the key from the menu at https://basemaps.linz.govt.nz/.
3. Optional: add a second secret, `LINZ_DATA_API`, holding a LINZ Data Service key (https://data.linz.govt.nz/, **API Keys**). It is used only while publishing, to index historical photos, and never appears on the site. The index is rebuilt monthly.
4. **Actions > Publish site > Run workflow.**

The published page contains the key, so anyone using the site can read it. Use LINZ's free Developer key for a public site: it does not expire and LINZ can restrict it to your address. Standard keys last 90 days; to replace one, update the secret and run the workflow again. Never commit a key to this repository.

## Sources

| Source | Years | How it loads |
|---|---|---|
| LINZ Basemaps | 1938 on | Automatic, needs the key |
| Auckland Council GeoMaps | 1940s on | Automatic in Auckland |
| Canterbury Maps | 1925 to 2019 | Automatic in Canterbury |
| Esri World Imagery Wayback | 2014 on | Automatic |
| Retrolens | 1936 to 2005 | Available photos around the site appear by year; match points to align one |

Placements made by hand stay in the browser they were made in. Nothing is uploaded.

The service keeps its own copy of each automatically lined-up photo in Cloudflare KV, with its source and licence. The app uses that copy first and Retrolens second. KV's free plan needs no payment card and holds 1 GB, roughly 1,400 photos once repacked with no change to the picture. Each copy is deleted after 30 days (`KEEP_DAYS`), or sooner if the total passes 900 MB (`MAX_TOTAL`): then whole addresses are cleared, the oldest first. A deleted photo still works: it loads from Retrolens and is copied again. The lined-up positions are kept for good.

## Lining up the old photos

`tools/align.py` matches Retrolens photos to the closest-dated LINZ survey with two free models, LightGlue (with DISK) and LoFTR, and saves the matched points in `data/aligned/`. That folder is a reusable database: one aligned photo serves every address it covers.

To add an address: search for it on the site, press **Retrolens**, then **Line these up automatically**, and submit the GitHub issue that opens. Only the repository owner can start it. You can also add a line to `data/sites.txt`, or run **Actions > Align photos**.

To make this start by itself for every search, deploy the small service in `worker/`:

1. Make a fine-grained GitHub token at https://github.com/settings/personal-access-tokens/new, limited to this repository, with **Actions: Read and write** and nothing else.
2. [![Deploy to Cloudflare](https://deploy.workers.cloudflare.com/button)](https://deploy.workers.cloudflare.com/?url=https://github.com/achubu/nzgeo/tree/main/worker) and paste the token when asked for `GITHUB_TOKEN`.
3. Put the service's address in `data/service.txt`.

It starts at most 20 addresses a day and four at once (`DAILY_LIMIT`, `QUEUE_LIMIT`). Searched places are rounded to about 100 m, because run names on a public repository can be seen by anyone.

Photos that cannot be matched confidently are left for aligning by hand.

## Build

`python3 build.py` writes `index.html`. No packages are needed. Edit `src/app.html`, not the output.

`tools/` rebuilds `data/surveys.json` from clones of `linz/imagery` and `linz/basemaps-config` in the working folder.

## Credits

Imagery: LINZ and contributors (CC BY 4.0), Retrolens (licensed by LINZ, CC BY 3.0), Environment Canterbury, Auckland Council, Esri. Check the council and Esri terms before commercial use. Film survey index: derived by UoA-eResearch/NZ_land_use (MIT) from LINZ layer 51002 (CC BY 4.0). Leaflet: BSD 2-Clause.
