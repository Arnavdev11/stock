"""
news_admin - the core library of the private News Admin Panel (phase 1: no server, no storage, no export, no network).

The panel is a local, private tool: the owner pastes or uploads NSE/BSE announcements, company and official press releases and media
headlines, adds an own reviewed summary, and approves items one by one. This package only turns that input into checked records:

  parsing     form fields, the paste box (NSE/BSE table rows, spreadsheet rows), CSV and XLSX uploads -> drafts
  xlsx        a small read-only .xlsx reader (standard library only; formulas are read as text and never evaluated)
  symbols     NSE symbol / ISIN verification against stock_directory.json; name-only input gives at most 3 candidates
  categories  the 14 news categories and the keyword rules that suggest them
  text        limits, HTML / control-character checks, the 8-consecutive-word copy check
  rights      the per-item rights status (Blocked / Review / Clear)
  duplicates  same link, or same symbol + normalised headline within 3 days
  process     draft -> pending item (stream, symbol status, categories, rights, problems, warnings, duplicates)
  schema      the internal item check, the publishability check and the strict public-record validator

Nothing here opens a socket, writes a file or reads anything except the paths and bytes it is given.
"""

SCHEMA_VERSION = 1
