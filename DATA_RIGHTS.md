# StockLens data rights record

StockLens is free and non-commercial: no advertising, no paid subscriptions or features, no donations. This file records what is known about the right to show
provider data publicly, what it covers and what is still open. Update it when new written evidence arrives; quote the source, do not paraphrase it wider.

## Evidence on record

| # | Source | Date recorded | What it says (as reported) | Status |
|---|---|---|---|---|
| 1 | Ketan, Developer @ Upstox, reply on the Upstox developer forum (community.upstox.com). Reported by the repository owner on 2026-10-28; the thread link is still to be added here. | 2026-10-28 | Live prices and indices may be displayed on a public educational website for informational and educational purposes. Visitors do not need their own Upstox accounts. No separate permission or additional NSE/BSE market-data licence is needed for that stated use through Upstox APIs. Commercial features need a separate business arrangement. Data should be fetched server-side and served to visitors within the applicable limits. | Written statement by an Upstox developer on a public forum. Relevant evidence for the stated use. Not a signed agreement. |
| 2 | Earlier Upstox forum replies (undated in the page, author not shown): [Live data feed for startups](https://community.upstox.com/t/live-data-feed-for-startups-to-show-data-on-their-platform/6142), [API usage clarification](https://community.upstox.com/t/api-usage-clarification/13250) | 2026-10-28 | One says public display of live data for free or commercial use needs distribution rights from NSE (NSE Dotex); another allows distribution "to Upstox users". | Older and narrower; evidence 1 is the more specific statement for this site's use. Kept so the record is complete. |
| 3 | Official Upstox API Usage Policy: <https://upstox.com/developer/api-documentation/api-usage-policy> (page shows no effective date; read 2026-12-11). | 2026-12-11 | Its market-data table allows fetching historical, intraday and live data for your own analysis, and storing and keeping it long term **for your own private use only**. It lists "show market data to other users of your website, app, or platform" as **not allowed, free or paid**, and says educational platforms cannot show the data to their users. It calls sharing, showing or giving third parties access "redistribution", which is not allowed, and says Upstox offers no arrangement that permits it. It gives support@upstox.com and the developer community as the places to ask about uses it does not cover. | The official written policy. Newer than evidence 1 and stricter: it contradicts evidence 1 on public display. It does not say whether individual support replies can override it. |
| 4 | Upstox developer support reply reported by the repository owner on 2026-12-11. The correspondence itself (sender, date, exact wording) is **not yet in this repository**. | 2026-12-11 | As reported: permission to use Upstox market data "for non-commercial developer purposes". | **Not verifiable here** until the text is added below or linked. As reported, the wording does not explicitly mention public display, end-of-day or stored history, index data, BSE or SENSEX. |

## Scope

**Covered by evidence 1 (as worded):** live prices and index values shown on this free educational site, fetched server-side through the Upstox API.

**Open scope questions** (not answered explicitly by evidence 1; engineering continues, these are not blockers for unrelated work):

1. Full-universe daily OHLCV history (about 2,500 stocks), stored and republished as static JSON.
2. Stored annual and quarterly financial statements, the financial-history ledger and its revisions.
3. Fundamentals and valuation ratios (P/E, P/B, ROE and similar) as published by Upstox.
4. Corporate actions and shareholding (the shareholding collector reads NSE XBRL filings, not Upstox).
5. Retention: how long stored data may be kept and republished.
6. Index datasets other than live index values (for example the stored NIFTY 50 benchmark candles, and BSE SENSEX data, which stays behind its own closed gate in
   `sensex_publish.py`). See "SENSEX end-of-day: scope check" below.
7. NSE end-of-day bhavcopy files downloaded directly from NSE archives (`nse_updater.py`): a separate source with its own terms, not covered by an Upstox statement.

## SENSEX end-of-day: scope check (2026-12-11)

The question is whether the evidence covers **public display of non-commercial, stored end-of-day index data, including BSE SENSEX**.

| Evidence | Public display? | EOD or stored history? | Index or SENSEX? | Non-commercial? |
|---|---|---|---|---|
| 1 (forum reply, as reported) | Yes, on a public educational website | Not stated (it names "live prices and indices") | "Indices", no index named | Yes (educational) |
| 3 (official policy) | **No**, private use only; showing data to website users is not allowed, free or paid | Allowed only for private use | Not singled out | Free use is treated the same as paid |
| 4 (support reply, as reported) | **Not stated** | Not stated | Not stated | Yes ("non-commercial developer purposes") |

Findings:

* No written evidence on record explicitly covers public display of BSE SENSEX end-of-day data. Evidence 4, as reported, reads as permission for development use. It does not, on its face, extend to showing the data to the public.
* Evidence 3, the current official policy, prohibits public display; evidence 1 says the opposite. This record does not decide which applies.
* Nothing on record is limited to NIFTY 50 either: no statement names NIFTY or SENSEX. The same open question therefore applies to the NIFTY 50 data already on the site (open scope question 6).
* Private fetching, validation and testing of SENSEX end-of-day data falls within the private use allowed by evidence 3. That is the only part currently in use: `sensex_data.yml` is manual and keeps the file in a private cache.

**Status: public display of SENSEX is NOT yet verified as permitted.** `SENSEX_PAGE_APPROVED` in `index.html`, `SENSEX_PUBLIC_DISPLAY_APPROVED` in `update.yml` / `market_data.yml`, and the file's own `public_display_approved` all stay `false`.

To close this, add here: the full text, date and sender of the evidence 4 correspondence (or a link), and a written confirmation from Upstox that covers **public display of end-of-day index data, including BSE SENSEX, on this free non-commercial website**, and that states how it relates to the API Usage Policy.

## Rules this repository keeps

* No paid feature, advertising, subscription or commercial redistribution.
* Credentials stay server-side (GitHub secrets, the relay's environment); no token reaches a visitor.
* Provider limits are respected: call budgets per run, pacing, back-off; no uncontrolled parallel requests.
* Attribution: pages name the source of each dataset.
* If a provider or exchange objects, the affected dataset is withdrawn from the site first and the question is resolved after.
