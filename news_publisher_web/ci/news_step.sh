#!/usr/bin/env bash
# News step of the website build. Run from the repository root, after "Build site folder" has made _site/out, and only when
# news_trust.json exists (the workflows check that first; without it nothing about news runs).
#
#   bash news_publisher_web/ci/news_step.sh accept          update.yml only: may accept a NEW signed publication
#   bash news_publisher_web/ci/news_step.sh carry-forward   market_data.yml: only re-deploys the exact anchored, verified publication
#
# It reads, never writes, the live anchor (out/news_state.json) and live publication (out/news.json) of the published site, plus the
# restored cache anchor (news-anchor/news_state.json) and, in accept mode, the candidate news-repo/news/approved_news.json (a data
# file from the private news repository; nothing from that repository is ever executed). The decision is made by
# news_admin/publication.py (standard library only). Outputs: _site/out/news_state.json (the anchor, carried or new),
# _site/out/news.json (only when NEWS_PUBLIC_DISPLAY_APPROVED is exactly "true"), and the step outputs new_anchor / sequence.
# Exit 2: the last accepted publication cannot be determined, so the deploy must not run and the live site stays unchanged.
set -u
mode="${1:-}"
case "$mode" in accept|carry-forward) ;; *) echo "::error::news_step.sh: mode must be accept or carry-forward"; exit 1 ;; esac
: "${REPO:?REPO (owner/name) must be set}"
owner="${REPO%%/*}"; name="${REPO#*/}"
base="${NEWS_SITE_BASE:-https://${owner,,}.github.io/${name}/out}"   # NEWS_SITE_BASE: tests only (a local server); never set by a workflow
mkdir -p news-work

# url file -> prints ok | absent | error (anything but 200 or 404 is an error; a fresh query string avoids a cached copy)
fetch() {
  local code
  code=$(curl -sS -L --retry 2 --max-time 60 -o "$2" -w '%{http_code}' "$1?run=${GITHUB_RUN_ID:-0}-${RANDOM}") || code=000
  case "$code" in
    200) echo ok ;;
    404) rm -f "$2"; echo absent ;;
    *) rm -f "$2"; echo error ;;
  esac
}
live_status=$(fetch "$base/news_state.json" news-work/live_state.json)
snap_status=$(fetch "$base/news.json" news-work/live_news.json)
if [ -f news-anchor/news_state.json ]; then cache_status=ok; else cache_status=absent; fi
echo "News ($mode): live anchor $live_status, cache anchor $cache_status, live publication $snap_status"

args=(decide --mode "$mode" --trust news_trust.json
      --live-state news-work/live_state.json --live-state-status "$live_status"
      --cache-state news-anchor/news_state.json --cache-state-status "$cache_status"
      --display-approved "${NEWS_PUBLIC_DISPLAY_APPROVED:-false}" --out _site/out)
if [ "$snap_status" = ok ]; then args+=(--live-snapshot news-work/live_news.json); fi
if [ "$mode" = accept ] && [ -f news-repo/news/approved_news.json ]; then args+=(--candidate news-repo/news/approved_news.json); fi

python -m news_admin.publication "${args[@]}" > news-work/decision.json
rc=$?
cat news-work/decision.json
if [ "$rc" -eq 2 ]; then
  echo "::error::News: the last accepted publication cannot be determined (no anchor could be read). The deploy is stopped so the live site and its anchor stay unchanged."
  exit 2
fi
if [ "$rc" -ne 0 ]; then echo "::error::News: the decision failed (exit $rc). The deploy is stopped."; exit "$rc"; fi

new=$(python -c 'import json; print("true" if json.load(open("news-work/decision.json"))["new_anchor"] else "false")')
echo "new_anchor=$new" >> "${GITHUB_OUTPUT:-/dev/null}"
if [ "$new" = true ]; then
  if [ "$mode" != accept ]; then echo "::error::News: carry-forward mode produced a new anchor; refusing."; exit 1; fi
  mkdir -p news-anchor
  cp _site/out/news_state.json news-anchor/news_state.json
  seq=$(python -c 'import json; print(json.load(open("news-anchor/news_state.json"))["sequence"])')
  echo "sequence=$seq" >> "${GITHUB_OUTPUT:-/dev/null}"
  echo "News: accepted publication $seq (new anchor)."
fi
exit 0
