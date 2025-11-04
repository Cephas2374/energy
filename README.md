# SmartDownloader (QGIS Plugin)

A three-step plugin:
1. **Configuration** — Sign in or open the Sign Up page.
2. **Filter Data** — Search Gemeinde by name or ID with live suggestions; optionally pick a Gemarkung.
3. **Upload to QGIS** — Select dataset types and load them into the map.

## Installation

1. Download the `SmartDownloader.zip` from this export. Or get the plugin from the repository
2. In QGIS: *Plugins → Manage and Install Plugins… → Install from ZIP* and select the file. Or look in the list and search for "SmartDownloader" and install it.
3. Configure your API base URL and sign-up page through QGIS Settings Registry keys (see below) or adapt the code.

## API contract (expected)

- `POST /auth/login` → `{ "token": "..." }`
- `GET /geo/gemeinden/search?q=Sto` → `[{"id":"08111","name":"Stuttgart"}]`
- `GET /geo/gemarkungen?gemeinde_id=08111` → `[{"id":"0811101","name":"Stuttgart-Mitte"}]`
- `GET /datasets/available?gemeinde_id=08111&gemarkung_id=0811101` → `{ "datasets": ["buildings","co2","energy","pipes"] }`
- `POST /datasets/download` body `{ "gemeinde_id": "...", "gemarkung_id": "...", "datasets": ["buildings"] }`
  → `{ "files": [{"type":"vector","format":"geojson","url":"https://.../buildings.geojson"}] }`

Adjust endpoints in `QSettings('steg','SmartDownloader')` keys:
- `api/base_url` (default: `https://gisworld-tech.com`)
- `api/signup_url` (default: `https://gisworld-tech.com/register-login?returnUrl=%2Fweb-gis`)

## Notes

- Networking uses `QNetworkAccessManager` (async); UI stays responsive.
- Suggestions debounce at 250 ms.
- Downloads are saved to a temp folder and added via OGR/GDAL providers.
- Replace placeholder endpoints and icon as needed.
