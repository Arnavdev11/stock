# English Edition — Progress Tracker

Book: पैसे की समझ, अमीरी की राह — Dev Chandrakar (11 Parts · 56 Chapters · 15 Appendices)
Last updated: 11 Dec 2026, ~00:50 IST (interactive session)
Branch: `feature/english-edition-prep` — prepared work only. Nothing in this folder is deployed:
the site workflows copy only `index.html`, `books/` and `out/` (see `.github/workflows/update.yml`).

## Status

| # | Task | Status | Notes |
|---|------|--------|-------|
| 1 | Source extraction revalidation | BLOCKED | Hindi manuscript / `english_book_translation_v1.0` not found in this repo, Claude artifacts or Claude Docs |
| 2 | Translate remaining 55 chapters | BLOCKED | Needs the source manuscript and the Phase 2 pilot (glossary + style) |
| 3 | Translate 15 appendices (A–O) | BLOCKED | Same as above |
| 4 | English visual assets | BLOCKED (partly) | English cover needs the author's approved English title |
| 5 | Verify figures / formulas / completeness | BLOCKED | Depends on 2–3 |
| 6 | English PDF, DOCX, Markdown | BLOCKED | Depends on 2–5 |
| 7 | GetStockLens English Edition integration | DONE (prepared) | Hidden draft entry in `books/books-config.js`; page shows only `published` books; tests updated (78 checks pass) |
| 8 | Dev Stockmarket Academy integration | DONE (prepared) | `academy_site/` — drop-in English page, language switch, guide. Site source repo not reachable from here |
| 9 | Payhip upload-ready package | DONE (prepared, content pending) | `payhip/` — listing copy, checklist, button code. Final files depend on 6 |
| 10 | Project backup | DONE for this work | This branch on GitHub is the backup |

## Decisions waiting for the author
1. Official English title and subtitle (a working rendering is "Understanding Money, the Path to Wealth" — not confirmed).
2. English Edition price on Payhip.
3. English cover design.
4. Where the source manuscript and the Phase 2 pilot live — put them in this repo (e.g. a private repo or a `manuscript/` folder that is not deployed) or in Claude Docs so the translation can run.
5. Whether the Academy site gets an `/en/` page (recommended) or a section on the current page.

## How to resume (recovery instructions)
1. Make the Hindi source + Phase 2 pilot reachable (see decision 4).
2. Resume at task 1, then translate chapter by chapter, committing after every chapter to this branch.
3. When the English PDF is ready: fill `payhip/PAYHIP_LISTING.md`, create the Payhip product (author does this), then fill the English entry in `books/books-config.js` and switch it to `published`.
