# Dev Stockmarket Academy — English Edition integration guide

Site: https://devstockmarket-academy.pages.dev/ (Cloudflare Pages, Hindi, theme #0f1e3a)
Status: PREPARED. The site's source repository was not reachable from this session, so the files here are drop-ins.
Nothing has been deployed. The existing Hindi page must not change except for the one language link below.

## Files
- `en/index.html` — complete English landing page with the same sections as the Hindi page
  (Hero · What You'll Learn · Book Structure · Sample · Author · Why This Book · Footer), the same navy theme,
  a link back to Hindi, and hreflang tags. Buy button is disabled until the Payhip URL is filled in.

## Steps (author / site owner, after approval)
1. Fill every `[AUTHOR ...]` marker in `en/index.html` (title, subtitle, price) and set the buy button `href` to the
   English Payhip product URL; remove `aria-disabled="true"` and the "in preparation" notice.
2. Add the English sample PDF as `/sample/paise-ki-samajh-sample-en.pdf` and uncomment the sample button.
3. Copy `en/index.html` into the Academy site source as `/en/index.html`.
4. On the Hindi page, add one link in the nav next to the buy button: `<a href="/en/" hreflang="en" lang="en">English</a>`,
   and in `<head>`: `<link rel="alternate" hreflang="en" href="https://devstockmarket-academy.pages.dev/en/">`.
5. Preview on a Cloudflare Pages preview branch first; check mobile layout and both language links.
6. Merge to the production branch only after the author approves.

## Found on the live site (worth fixing separately)
- The canonical URL and og:url point to devcourse56.com while all links use devstockmarket-academy.pages.dev.
- The sample section's embedded preview frame has `src="about:blank"`, so the inline preview does not load.
