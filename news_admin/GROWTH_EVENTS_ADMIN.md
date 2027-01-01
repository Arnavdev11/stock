# Growth Events Admin foundation

This is an additive first implementation slice for the six website Growth Events types:

| Website label | Stable event_type |
|---|---|
| Orders / Contracts | `order` |
| Order Book | `order_book` |
| Capex | `capex` |
| Capacity Expansion | `capacity` |
| Acquisitions / JVs | `acquisition` |
| New Businesses | `business` |

The website's Growth Events records are separate from corporate-news items. They use event-specific fields (measure, status, value/currency/unit, source URL and exact evidence quote). The new `news_admin.growth_events` module provides a strict validation and label-mapping boundary for those records.

## Safety boundaries

- The existing 14 corporate-news categories and their schema are unchanged.
- This slice does not alter the encrypted vault format, signing, trust keys, sequence state, Publisher, production data, or workflows.
- No production file is generated or deployed.
- This is a backend foundation only; the offline HTML Admin UI, isolated Growth Events vault collection, export format and website ingestion must be integrated and tested in a subsequent phase before this can be used operationally.

## Local test

Run:

```sh
python -m unittest tests.test_growth_events_admin
```
