#!/usr/bin/env bash
# Website build step: fetch the PUBLIC Phase 1 news feed, verify it with news_feed.edition_feed, and write (or not) the display
# file <site>/out/news_editions.json. See news_feed/README.md.
#
#   bash news_feed/ci/feed_step.sh <site folder, e.g. _site>
#
# Environment (set by the workflow):
#   NEWS_PUBLIC_DISPLAY_APPROVED   the existing display gate; the file is written only if this is exactly "true"
#   NEWS_FEED_SITE                 the live website origin (default https://getstocklens.in), read for the previous snapshot
#   NEWS_FEED_CACHE                the build-cache folder holding the last snapshot (default news-feed-anchor); the workflow
#                                  restores it before and saves it after this step (the same pattern as the existing news step)
#   CURL_CA_BUNDLE                 (tests only) a CA bundle for a local HTTPS test server; production uses the system store
#
# Dormant unless news_feed_trust.json exists in the repository root. Only HTTPS is fetched, every response is size- and
# time-limited, nothing fetched is ever executed, and this step NEVER fails the website build: a feed that cannot be fetched
# or verified only means the last verified news (or none) is shown.
set -uo pipefail
SITE="${1:?usage: feed_step.sh <site folder>}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TRUST="$ROOT/news_feed_trust.json"
OUT="$SITE/out"
if [ ! -f "$TRUST" ]; then
  echo "News feed is not set up (no news_feed_trust.json): nothing is fetched and no news file is written."
  rm -f "$OUT/news_editions.json"; exit 0
fi
APPROVED=false; [ "${NEWS_PUBLIC_DISPLAY_APPROVED:-false}" = "true" ] && APPROVED=true
LIVE="${NEWS_FEED_SITE:-https://getstocklens.in}"
case "$LIVE" in https://*) ;; *) echo "::warning::NEWS_FEED_SITE must be https; no news file is written."; rm -f "$OUT/news_editions.json"; exit 0;; esac
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/feed/v1/editions"
FEED_URL="$(cd "$ROOT" && python3 -c 'import sys,news_feed.edition_feed as F; print(F.load_trust(open(sys.argv[1],encoding="utf-8").read())["feed_url"])' "$TRUST" 2>/dev/null)"
if [ -z "$FEED_URL" ]; then echo "::warning::news_feed_trust.json is not valid; no news file is written."; rm -f "$OUT/news_editions.json"; exit 0; fi
get() {  # url, output file, max bytes -> curl's status (0 = fetched)
  curl --proto '=https' --tlsv1.2 --fail --silent --show-error --location --max-redirs 0 --connect-timeout 10 --max-time 30 \
       --max-filesize "$3" --output "$2" "$1"
}
# 1. the feed (index, then each edition file it lists; the list is checked before any file is fetched)
if get "$FEED_URL/v1/feed.json" "$WORK/feed/v1/feed.json" 262144; then
  (cd "$ROOT" && python3 -m news_feed.edition_feed paths --index "$WORK/feed/v1/feed.json") > "$WORK/paths.txt"
  while IFS= read -r p; do
    case "$p" in v1/editions/[0-9a-f]*.json) get "$FEED_URL/$p" "$WORK/feed/$p" 65536 || echo "::warning::could not fetch an edition file";; *) ;; esac
  done < "$WORK/paths.txt"
else
  echo "::warning::the news feed could not be fetched; the last verified news is kept."
fi
# 2. the previous snapshot from the live site (the replay floor): ok, absent (404) or error
PREV_STATUS=error
code="$(curl --proto '=https' --tlsv1.2 --silent --location --max-redirs 0 --connect-timeout 10 --max-time 30 --max-filesize 4194304 \
        --output "$WORK/previous.json" --write-out '%{http_code}' "$LIVE/out/news_editions.json" 2>/dev/null)"
case "$code" in 200) PREV_STATUS=ok;; 404) PREV_STATUS=absent;; *) PREV_STATUS=error;; esac
CACHE="${NEWS_FEED_CACHE:-news-feed-anchor}"
CACHE_STATUS=absent; [ -f "$CACHE/news_editions.json" ] && CACHE_STATUS=ok
# 3. verify and decide (refusing is a decision, never an error)
(cd "$ROOT" && python3 -m news_feed.edition_feed decide --trust "$TRUST" --feed-dir "$WORK/feed" --previous "$WORK/previous.json" \
   --previous-status "$PREV_STATUS" --cache "$CACHE/news_editions.json" --cache-status "$CACHE_STATUS" --display-approved "$APPROVED" --out "$OUT") \
   || { echo "::warning::the news check did not run; no news file is written."; rm -f "$OUT/news_editions.json"; exit 0; }
# 4. the new cache anchor = exactly what is deployed (nothing when nothing is written)
if [ -f "$OUT/news_editions.json" ]; then mkdir -p "$CACHE" && cp "$OUT/news_editions.json" "$CACHE/news_editions.json"; fi
exit 0
