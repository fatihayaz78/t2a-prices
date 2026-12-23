# T2A prices, stations and batteries

Published EV charging tariffs per operator (Turkey and Thailand), shown as **estimated prices** in the T2A Mobility app. The price at a station may differ; the operator's own app is always right.

- `prices.json`: price per kWh, source page and the date it was read, for each operator.
- `update_prices.py`: runs every Monday in GitHub Actions. It opens each operator's public tariff page, only where robots.txt allows it, and reads the price with a fixed pattern.
- When a price changes, `previous` keeps the one it replaced and the date (`until`) we saw the change; the app shows it as an up or down mark. Git history has the older ones.
- When a page can't be read or a price changes by more than 35%, the last price stays with its old date and `status.md` lists it.

Operators that are not in the script are updated by hand: move the old price to `previous`, change the price, its `checked` date and the `updated` date at the top, then run `python3 test_update_prices.py`.

Are you an operator and want a price corrected or removed? Please open an issue.

## Charging stations

`stations/` holds the stations of Turkey and Thailand that the app shows, one file per country. `build_stations.py` renews them every day in GitHub Actions; `stations/index.json` says when each list last changed (`generated`) and was last checked (`checked`).

- Source: [Open Charge Map](https://openchargemap.org), © Open Charge Map contributors, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Some records come from Otopriz and Toger.co, which share them under CC0. Changed by us: fewer fields, and the corrections in `station_overrides.json`.
- Records whose data provider does not allow free reuse are left out.
- When Open Charge Map can't be read or a list suddenly loses more than 20% of its stations, the published list stays.
- The lists say nothing about whether a charger is free at the moment.

To correct a station, edit `station_overrides.json` (its `_help` explains the fields); a change on main is published at once.

## Batteries and ranges

`batteries.json` lists battery capacities (kWh) and published WLTP ranges per car model, edited by hand. The app uses it for the estimated full-charge cost and range. Every row names its source:

- `open-ev-data-dataset`: [open-ev-data/open-ev-data-dataset](https://github.com/open-ev-data/open-ev-data-dataset), under CDLA-Permissive-2.0 ([LICENSE-batteries.txt](LICENSE-batteries.txt)). Some capacities are rounded or merged.
- `wikipedia`: figures from the model's page on [English Wikipedia](https://en.wikipedia.org).
- `manufacturer`: figures from pages, press releases and brochures of makers, importers or dealers.
- `press`: figures reported from the maker's launch by electrive.com, electrek.co or a local car magazine.

A row without `wltp_km` has no range we could confirm. Ranges are never calculated. `ac_kw`, `dc_kw` and `dc_time` (minutes between two charge levels, as published) follow the same rule: they are left out where they are unknown or where sources disagree; `charging_source` names their source. After an edit, change the `updated` date at the top; the app ignores an older list.
