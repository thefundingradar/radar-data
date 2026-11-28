# radar-data

Call data for [The Funding Radar](https://thefundingradar.com).

| File | What it holds | How it is updated |
|---|---|---|
| `horizon.json` | All open and forthcoming Horizon Europe topics | Automatically every 2 days by GitHub Actions (`.github/workflows/update-horizon.yml`), from the EU Funding & Tenders Portal |
| `calls.json` | Curated calls for Albania and Kosovo: EU programmes, embassies, foundations, UN agencies, national agencies | Checked every 2 days and edited by hand |

The website reads both files directly from this repository, so updating them does not need a new website upload.

To run the Horizon update by hand: **Actions → Update Horizon Europe calls → Run workflow**.

The data is a guide. Always confirm eligibility, dates and rules in the official call documents.
