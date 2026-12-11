# StockLens data rights record

StockLens is free and non-commercial: no advertising, no paid subscriptions or features, no donations. This file records what is known about the right to show
provider data publicly, what it covers and what is still open. Update it when new written evidence arrives; quote the source, do not paraphrase it wider.

## Evidence on record

| # | Source | Date recorded | What it says (as reported) | Status |
|---|---|---|---|---|
| 1 | Ketan, Developer @ Upstox, reply on the Upstox developer forum (community.upstox.com), dated **Oct 14** (the screenshot shows no year; 2026 is inferred from the date it was reported), addressed to @KARUNA_18558328, an Upstox Community account registered to the repository owner's wife and used by the repository owner to ask on behalf of this site (confirmed by the owner, 2026-12-11). Full text below (transcribed from the owner's screenshot, 2026-12-11). The thread link is still to be added here. | 2026-10-28 (text added 2026-12-11) | Live prices and indices may be displayed on a public educational website for informational and educational purposes. Visitors do not need their own Upstox accounts. No separate permission or additional NSE/BSE market-data licence is needed for that stated use through Upstox APIs. Commercial features need a separate business arrangement. Data should be fetched server-side and served to visitors within the applicable limits. | Written statement by an Upstox developer on a public forum; exact wording now on record. Not a signed agreement. |
| 2 | Earlier Upstox forum replies (undated in the page, author not shown): [Live data feed for startups](https://community.upstox.com/t/live-data-feed-for-startups-to-show-data-on-their-platform/6142), [API usage clarification](https://community.upstox.com/t/api-usage-clarification/13250) | 2026-10-28 | One says public display of live data for free or commercial use needs distribution rights from NSE (NSE Dotex); another allows distribution "to Upstox users". | Older and narrower; evidence 1 is the more specific statement for this site's use. Kept so the record is complete. |
| 3 | Official Upstox API Usage Policy: <https://upstox.com/developer/api-documentation/api-usage-policy> (page shows no effective date; read 2026-12-11). | 2026-12-11 | Its market-data table allows fetching historical, intraday and live data for your own analysis, and storing and keeping it long term **for your own private use only**. It lists "show market data to other users of your website, app, or platform" as **not allowed, free or paid**, and says educational platforms cannot show the data to their users. It calls sharing, showing or giving third parties access "redistribution", which is not allowed, and says Upstox offers no arrangement that permits it. It gives support@upstox.com and the developer community as the places to ask about uses it does not cover. | The official written policy. Newer than evidence 1 and stricter: it contradicts evidence 1 on public display. It does not say whether individual support replies can override it. |
| 4 | Upstox developer support reply reported by the repository owner on 2026-12-11. The correspondence itself (sender, date, exact wording) is **not yet in this repository**. | 2026-12-11 | As reported: permission to use Upstox market data "for non-commercial developer purposes". | **Not verifiable here** until the text is added below or linked. As reported, the wording does not explicitly mention public display, end-of-day or stored history, index data, BSE or SENSEX. |

### Evidence 1: full text (as shown in the owner's screenshot)

> Hi @KARUNA_18558328,
>
> 1. **Live prices and indices on a public educational website:** Yes, this is fine for informational and educational purposes.
> 2. **Visitors without Upstox accounts:** Yes, they can view the data on your website. Only you need the API access.
> 3. **Licensing:** No separate permission or additional NSE/BSE market-data licence is needed for this through the Upstox APIs, and there's no extra charge.
> 4. **Ads or paid features:** Once the website becomes commercial (paid access, ad-supported monetisation, or redistribution of the data feed at scale), it needs a separate business arrangement. Please reach out to our business team through the Business Trading API form or at api@upstox.com before launching those features.
>
> Please stay within the rate limits and WebSocket limits. Since every visitor sees the same data, stream it once on your server and serve it to visitors from there, instead of opening a connection per visitor.
>
> Thanks!

Account: @KARUNA_18558328 is registered to the repository owner's wife, not to the owner, and the owner uses it; the question was asked on behalf of this site (confirmed by the owner, 2026-12-11).

Still to add: the thread URL.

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
| 1 (forum reply, exact text on record) | **Yes**, on a public educational website, to visitors without Upstox accounts | Not named: it says "live prices and indices". End-of-day closes are less than live prices, but stored history is not mentioned | "Indices", none named; item 3 covers **NSE and BSE** licensing, so BSE indices such as SENSEX fall within its wording | **Yes**: informational and educational; commercial use needs a business arrangement |
| 3 (official policy) | **No**, private use only; showing data to website users is not allowed, free or paid | Allowed only for private use | Not singled out | Free use is treated the same as paid |
| 4 (support reply, as reported) | **Not stated** | Not stated | Not stated | Yes ("non-commercial developer purposes") |

Findings:

* Evidence 1 (exact text now on record) covers showing index data, with NSE and BSE named for licensing, on this free educational website. That reaches SENSEX by its wording. It does not name end-of-day closes or stored history.
* Evidence 4, as reported, reads as permission for development use. It does not, on its face, extend to showing the data to the public. If evidence 4 is in fact the same reply as evidence 1, merge the two rows.
* Evidence 3, the current official policy, prohibits public display; evidence 1 says the opposite. This record does not decide which applies.
* Nothing on record is limited to NIFTY 50 either: no statement names NIFTY or SENSEX. The same open question therefore applies to the NIFTY 50 data already on the site (open scope question 6).
* Private fetching, validation and testing of SENSEX end-of-day data falls within the private use allowed by evidence 3. That is the only part currently in use: `sensex_data.yml` is manual and keeps the file in a private cache.

**Intended use (stated by the repository owner, 2026-12-11):** only basic NIFTY 50 and SENSEX end-of-day index figures (latest close, 1D/1W/30D/90D performance and the latest trading date) on this free, non-commercial educational website. No live prices, streaming or intraday data for SENSEX.

**Pending from the owner:** whether the "non-commercial developer purposes" permission (evidence 4) is a separate support message or the same as evidence 1. (The account behind evidence 1 is confirmed above.)

**Decision (2026-12-11): public display of SENSEX end-of-day figures approved by the repository owner.** The owner authorised publishing the SENSEX
end-of-day card (latest close, 1D/1W/30D/90D performance and the latest trading date, the same format as NIFTY 50) on the basis of evidence 1. This was done
**knowing the conflict above is unresolved**: the official API Usage Policy (evidence 3) allows private use only, and no written Upstox statement names
end-of-day history or SENSEX. The gates opened for this are `SENSEX_PAGE_APPROVED=true` in `index.html`, and `SENSEX_PUBLIC_DISPLAY_APPROVED: "true"`
in `sensex_data.yml` (written into the file) and in the "Build site folder" step of `update.yml`. `market_data.yml` still sets `"false"`.

**To withdraw SENSEX**, set `SENSEX_PUBLIC_DISPLAY_APPROVED` back to `"false"` in `update.yml`: the guard then removes the file from the next published site.
Setting `SENSEX_PAGE_APPROVED=false` in `index.html` also hides the card at once.

Still open: the text of evidence 4 (or confirmation that it is the same as evidence 1), the evidence 1 thread link, and a written Upstox confirmation
covering public display of end-of-day index data, including BSE SENSEX, that states how it relates to the API Usage Policy.

## Rules this repository keeps

* No paid feature, advertising, subscription or commercial redistribution.
* Credentials stay server-side (GitHub secrets, the relay's environment); no token reaches a visitor.
* Provider limits are respected: call budgets per run, pacing, back-off; no uncontrolled parallel requests.
* Attribution: pages name the source of each dataset.
* If a provider or exchange objects, the affected dataset is withdrawn from the site first and the question is resolved after.
