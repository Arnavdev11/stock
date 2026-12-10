# GetStockLens — English Edition integration

Status: PREPARED on branch `feature/english-edition-prep`. Safe to merge: the English entry is a hidden draft.

## What changed
- `books/books-config.js`: new entry `paise-ki-samajh-english` (language English, same 11/56/15 structure),
  `publicationStatus: "draft"`. Title, subtitle, description, cover, price and links are empty until confirmed.
- `books/books.js`: the page shows only books whose `publicationStatus` is `"published"`; the buy button label
  drops the price when no price is set.
- `tests/test_books.js`: checks that exactly one book is published, the English draft is hidden and holds no
  unconfirmed details. `node tests/test_books.js` → 78 checks pass.

## To launch the English Edition on getstocklens.in/books/
1. Fill the English entry: title, subtitle, description, `cover` (add `books/img/<file>.jpg`), `coverAlt`, price,
   `payhipUrl`, `sampleUrl`, `editions: ["Digital eBook (Payhip)"]`.
2. Set `publicationStatus: "published"`, `availabilityStatus: "available"`.
3. Update the page `<title>`/description ("Books in Hindi" → "Books in Hindi and English") and add a second
   JSON-LD Book entry with `inLanguage: "en"`; update `tests/test_books.js` to match.
4. Run `node tests/test_books.js`, open a PR, merge after approval.
