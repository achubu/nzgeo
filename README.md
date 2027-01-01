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

Retrolens placements stay in the browser they were made in. Nothing is uploaded.

## Lining up the old photos

`tools/align.py` matches Retrolens photos to the closest-dated LINZ survey with two free models, LightGlue (with DISK) and LoFTR, and saves the matched points in `data/aligned/`. That folder is a reusable database: one aligned photo serves every address it covers.

To add an address: search for it on the site, press **Retrolens**, then **Line these up automatically**, and submit the GitHub issue that opens. Only the repository owner can start it. You can also add a line to `data/sites.txt`, or run **Actions > Align photos**.

Photos that cannot be matched confidently are left for aligning by hand.

## Build

`python3 build.py` writes `index.html`. No packages are needed. Edit `src/app.html`, not the output.

`tools/` rebuilds `data/surveys.json` from clones of `linz/imagery` and `linz/basemaps-config` in the working folder.

## Credits

Imagery: LINZ and contributors (CC BY 4.0), Retrolens (licensed by LINZ, CC BY 3.0), Environment Canterbury, Auckland Council, Esri. Check the council and Esri terms before commercial use. Film survey index: derived by UoA-eResearch/NZ_land_use (MIT) from LINZ layer 51002 (CC BY 4.0). Leaflet: BSD 2-Clause.
