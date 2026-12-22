# T2A prices

Published EV charging tariffs per operator (Turkey and Thailand), shown as **estimated prices** in the T2A Mobility app. The price at a station may differ; the operator's own app is always right.

- `prices.json`: price per kWh, source page and the date it was read, for each operator.
- `update_prices.py`: runs every Monday in GitHub Actions. It opens each operator's public tariff page, only where robots.txt allows it, and reads the price with a fixed pattern.
- When a page can't be read or a price changes by more than 35%, the last price stays with its old date and an issue labelled `fiyat-servisi` is opened.

Operators that are not in the script are updated by hand: change the price, its `checked` date and the `updated` date at the top, then run `python3 test_update_prices.py`.

Are you an operator and want a price corrected or removed? Please open an issue.
