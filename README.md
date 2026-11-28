# radar-data

Call data for [The Funding Radar](https://thefundingradar.com).

| File | What it holds | How it is updated |
|---|---|---|
| `eu.json` | Every open and forthcoming call on the EU Funding & Tenders Portal (all programmes), plus open calls run by EU-funded projects, incl. EIT | Automatically every 2 days by GitHub Actions (`.github/workflows/update-eu.yml`) |
| `horizon.json` | Horizon Europe topics only (older format) | Same robot |
| `calls.json` | Curated calls for Albania and Kosovo: EU programmes, embassies, foundations, UN agencies, national agencies | Checked every 2 days and edited by hand |

The website reads both files directly from this repository, so updating them does not need a new website upload.

To run the EU update by hand: **Actions → Update EU calls → Run workflow**.

The data is a guide. Always confirm eligibility, dates and rules in the official call documents.
