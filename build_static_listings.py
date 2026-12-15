#!/usr/bin/env python3
"""
build_static_listings.py

Reads listings.csv and injects pre-rendered ("SSR") listing cards into each
area/local/*.html page, so the raw HTML contains real listing content
(project name, price, zone, etc.) instead of just "Loading listings...".

Also injects a pre-rendered ("SSR") copy of the area directory into
kawasan.html, so the 25 area cards (and their links to area/local/*.html)
are present in the raw HTML instead of only existing inside a client-side
<script> that built them at runtime.

This is progressive enhancement, not a replacement:
- Your existing client-side JS (fetch + applyFilters, and kawasan.html's
  renderAreas()) still runs exactly as before and takes over once loaded,
  giving live filtering/search.
- Search engines and AI crawlers that don't execute JS now see real content
  on first load instead of an empty placeholder.

Safe to re-run any time listings.csv changes — it replaces only the content
between the SSR markers, it does not duplicate on repeat runs.

The AREAS list below is the single source of truth for the area directory:
each run re-renders both the static SSR cards AND the inline `const AREAS`
JS array inside kawasan.html from this one list, so the two can never drift
out of sync. To add/remove/edit an area, edit AREAS here and re-run — do not
hand-edit the AREAS array inside kawasan.html anymore.

Usage:
    python3 build_static_listings.py              # normal run
    python3 build_static_listings.py --restamp    # also force every area page's
                                                  # "Last updated" date to today

Each area page's "Last updated" stamp (and its schema dateModified) is set to
today automatically whenever that page's listings change; a rebuild with the
same CSV leaves the date untouched.
"""

import csv
import html
import re
import sys
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).parent
LISTINGS_CSV = ROOT / "listings.csv"
AREA_DIR = ROOT / "area" / "local"
KAWASAN_PATH = ROOT / "kawasan.html"
HOMEPAGE_PATH = ROOT / "index.html"
LELONG_CSV = ROOT / "lelong.csv"
LELONG_PATH = ROOT / "lelong.html"
WA_BASE = "https://wa.me/60125459182?text="

SSR_START = "<!--SSR_START-->"
SSR_END = "<!--SSR_END-->"


def wa(text: str) -> str:
    return WA_BASE + urllib.parse.quote(text)


def fmt_price(price) -> str:
    try:
        n = float(str(price).replace(",", ""))
        return "RM " + f"{int(n):,}"
    except (ValueError, TypeError):
        return "RM " + str(price)


def to_slug(*parts) -> str:
    joined = "-".join(str(p) for p in parts if p)
    slug = re.sub(r"[^a-z0-9]+", "-", joined.lower())
    return slug.strip("-")


def post_ref(code: str, source_link: str) -> str:
    """[COA code]_[post number], e.g. EXP_23494. The post number is the last
    number in source_link (t.me/<channel>/<post>). No number -> just the code."""
    code = (code or "").strip()
    m = re.search(r"/(\d+)/?$", (source_link or "").strip())
    return f"{code}_{m.group(1)}" if code and m else code


def esc(s) -> str:
    return html.escape(str(s or ""), quote=False)


# ---------------------------------------------------------------------------
# Area page unit rows (text only, no photos)
#
# Each unit is one row: name, zone/beds/size/furnishing (or tenure) and price.
# Tapping the row opens type, baths, move-in or instalment, the COA ref,
# what's nearby and the WhatsApp button. unit_row() here and unitRow() in the
# page's JS (ROWS_JS below) write the same markup -- change both together.
# Each detail sits in its own <span> (CSS adds the " · " between them) so the
# BM build can translate "3 bed", "Fully Furnished" etc. one by one.
# ---------------------------------------------------------------------------

def _clean(v) -> str:
    s = str(v or "").strip()
    return "" if s in ("", "-") else s


def _num_text(v) -> str:
    try:
        return f"{int(float(str(v).replace(',', ''))):,}"
    except ValueError:
        return ""


def _bed_text(b) -> str:
    b = _clean(b)
    return "" if not b else ("Studio" if b == "0" else f"{b} bed")


def _spans(items) -> str:
    return "".join(f"<span>{esc(x)}</span>" for x in items if x)


def pics_div(r: dict) -> str:
    """Unit photos were dropped from the site (Dec 2026): the CSV image field
    is now always "-", so an opened row shows details + WhatsApp only."""
    return ""


WA_ROW_TEXT = "\U0001F4AC WhatsApp for more pictures/info"


def wa_with_ref(r: dict, fallback: str) -> str:
    """WhatsApp link whose message carries the full ref (code_postnumber),
    so Hani knows the exact unit. Replaces a 'Ref: XXX' already in wa_text."""
    text = r.get("wa_text") or fallback
    ref = post_ref(r.get("code"), r.get("source_link"))
    if ref:
        text = (re.sub(r"Ref:\s*\S*", lambda m: "Ref: " + ref, text) if "Ref:" in text
                else f"{text} Ref: {ref}")
    return wa(text)


def unit_row(r: dict, rent: bool) -> str:
    size = _num_text(r.get("size")) if _clean(r.get("size")) else ""
    sub = [_clean(r.get("zone")), _bed_text(r.get("bed")), f"{size} sqft" if size else "",
           _clean(r.get("furnishing")) if rent else _clean(r.get("tenure"))]
    more = [_clean(r.get("type")), f"{_clean(r.get('bath'))} bath" if _clean(r.get("bath")) else ""]
    if rent:
        more.append("Move-in: " + (_clean(r.get("move_in_date")) or "TBC"))
    inst = _num_text(r.get("installment")) if (not rent and _clean(r.get("installment"))) else ""
    if inst:
        more.append(f"Est. RM {inst}/mo instalment")
    ref = post_ref(r.get("code"), r.get("source_link"))
    fallback = (f"Hi Hani, I'm interested in {r.get('project_name')}, {r.get('zone')}." if rent else
                f"Hi Hani, I'm interested in the subsale unit at {r.get('project_name')}, {r.get('zone')}.")
    anchors = (f'<div class="card-anchors"><b>Near:</b> {esc(r.get("anchors"))}</div>'
               if _clean(r.get("anchors")) else "")
    per = "<span>/mo</span>" if rent else ""
    return (
        f'<div class="card" id="{to_slug(r.get("project_name"), r.get("bed"), r.get("price"))}">'
        f'<button type="button" class="row-head" aria-expanded="false" onclick="toggleRow(this)">'
        f'<span class="row-main"><span class="row-title"><span class="card-name">{esc(r.get("project_name"))}</span>'
        f'<span class="row-sep" aria-hidden="true">|</span>'
        f'<span class="card-price">{fmt_price(r.get("price"))}{per}</span></span>'
        f'<span class="card-zone">{_spans(sub)}</span></span>'
        f'<svg class="chev" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>'
        f'</button>'
        f'<div class="row-more">{pics_div(r)}'
        f'<div class="row-specs"><span class="bits">{_spans(more)}</span>'
        + (f'<span class="badge-coa">{esc(ref)}</span>' if ref else "")
        + f'</div>{anchors}'
        f'<a href="{html.escape(wa_with_ref(r, fallback), quote=True)}" class="card-cta" target="_blank" '
        f'rel="noopener noreferrer">{WA_ROW_TEXT}</a>'
        f'</div></div>'
    )


def unit_card(r: dict) -> str:
    return unit_row(r, rent=True)


def subsale_card(r: dict) -> str:
    return unit_row(r, rent=False)


def _demand(r) -> float:
    """Demand % column as a number; blank/invalid sorts to the end."""
    try:
        return float(str(r.get("Demand %") or "").replace("%", "").strip())
    except ValueError:
        return -1.0


def _date_added(r) -> int:
    """date_added (D/M/YYYY) as YYYYMMDD; blank/invalid sorts to the end."""
    m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", (r.get("date_added") or "").strip())
    if not m:
        return 0
    return int(m.group(3)) * 10000 + int(m.group(2)) * 100 + int(m.group(1))


def sort_by_demand(rows):
    """Highest Demand % first; ties go to newest date_added. Matches the
    sortByDemand() function in the area pages' JS, so the static cards and
    the live cards appear in the same order."""
    return sorted(rows, key=lambda r: (_demand(r), _date_added(r)), reverse=True)


def empty_html(msg: str) -> str:
    return f'<div class="empty">{msg}</div>'


# ---------------------------------------------------------------------------
# Area summary
#
# Each area page's hero has a <p id="hero-summary-stat"> line. It used to be
# filled only by JavaScript, so the raw HTML Google first reads had it empty.
# The build now writes a factual, page-specific summary into it from
# listings.csv (counts, price ranges, main property types, a few building
# names). It updates itself on every rebuild, so it never goes stale.
# ---------------------------------------------------------------------------

# CSV "type" value (lowercase) -> plural wording used in the summary.
# Types not listed here fall back to "<type> units".
TYPE_PLURALS = {
    "condominium": "condos", "condo": "condos",
    "apartment": "apartments", "apartment (low cost)": "low-cost apartments",
    "service residence": "serviced residences", "serviced residence": "serviced residences",
    "service apartment": "serviced residences", "serviced apartment": "serviced residences",
    "terrace": "terrace homes", "townhouse": "townhouses", "cluster": "cluster homes",
    "semi d": "semi-Ds", "semi-d": "semi-Ds", "bungalow": "bungalows",
    "flat": "flats", "studio": "studios", "penthouse": "penthouses", "duplex": "duplexes",
    "soho": "SOHO units", "sofo": "SOFO units", "sovo": "SOVO units",
    "commercial": "commercial units", "shop lot": "shop lots", "shoplot": "shop lots",
    "office": "offices", "land": "land lots",
}


def _num_price(r):
    try:
        n = float(str(r.get("price") or "").replace(",", "").strip())
        return n if n > 0 else None
    except ValueError:
        return None  # ranges, TBC, blanks


def _join(items):
    items = list(items)
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _price_range(rows, suffix=""):
    prices = sorted(p for p in (_num_price(r) for r in rows) if p)
    if not prices:
        return ""
    lo, hi = prices[0], prices[-1]
    if lo == hi:
        return f"at RM {int(lo):,}{suffix}"
    return f"from RM {int(lo):,} to RM {int(hi):,}{suffix}"


def _type_phrase(rows, with_beds=False):
    """'mostly 3-bedroom condos and apartments' / 'a mix of ...' / ''."""
    counts = {}
    for r in rows:
        t = (r.get("type") or "").strip()
        if not t or t == "-":
            continue
        plural = TYPE_PLURALS.get(t.lower(), f"{t} units")
        counts[plural] = counts.get(plural, 0) + 1
    typed = sum(counts.values())
    top = sorted(counts, key=lambda k: -counts[k])

    bed = ""
    if with_beds:
        beds = {}
        for r in rows:
            b = (r.get("bed") or "").strip()
            if b.isdigit() and int(b) > 0:
                beds[b] = beds.get(b, 0) + 1
        if beds:
            b, n = max(beds.items(), key=lambda kv: kv[1])
            if n / len(rows) >= 0.6:
                bed = f"{b}-bedroom"

    if not top:
        return f"mostly {bed} units" if bed else ""
    if len(top) == 1 or sum(counts[k] for k in top[:2]) / typed >= 0.6:
        lead = f"mostly {bed} " if bed else "mostly "
        return lead + _join(top[:2])
    phrase = "a mix of " + _join(top[:3])
    return phrase + (f", mostly {bed}" if bed else "")


# Commercial and land listings would skew a home price range (one shop lot at
# RM 6,500 a month next to RM 1,500 condos), so when a page mixes them in,
# the price range and type wording describe the homes only. Same wording as
# COMMERCIAL_RE in the area pages' JS.
NON_HOME_TYPE = re.compile(
    r"\b(commercial|shop ?lot|shop ?unit|shop ?office|shophouse|office|retail|factory"
    r"|warehouse|industrial|kedai|gudang|land|tanah)\b", re.I)


def _is_home(r) -> bool:
    return not NON_HOME_TYPE.search(r.get("type") or "")


def _segment(rows, verb, unit_word, suffix, with_beds):
    """e.g. '9 for rent from RM 1,300 to RM 2,500 a month, mostly ...'"""
    if not rows:
        return ""
    n = len(rows)
    head = f"{n} {unit_word if n == 1 else unit_word + 's'} {verb}" if unit_word else f"{n} {verb}"
    homes = [r for r in rows if _is_home(r)]
    if homes and len(homes) < n:
        # mixed page: describe the homes, so the range isn't skewed
        price = _price_range(homes, suffix)
        types = _type_phrase(homes, with_beds)
        out = head + (f", with homes {price}" if price else "")
        return out + (f", {types}" if types else "") + "."
    price = _price_range(rows, suffix)
    types = _type_phrase(rows, with_beds)
    out = head + (f" {price}" if price else "")
    return out + (f", {types}" if types else "") + "."


def area_summary(place: str, units, subsales) -> str:
    total = len(units) + len(subsales)
    if not total:
        return (f"No listings in {place} at the moment. WhatsApp Hani to search "
                f"for units that aren't listed yet.")
    parts = [f"{total} active listing{'s' if total != 1 else ''} in {place}."]
    parts.append(_segment(units, "for rent", "", " a month", True))
    parts.append(_segment(subsales, "for sale", "", "", False))

    # A few building names (highest demand first), the words people search for
    # ("Penduline (End Lot)" counts as Penduline; a name that's just the
    # area name, e.g. "Bandar Saujana Putra", is skipped)
    names, seen = [], {place.lower()}
    for r in units + subsales:
        nm = re.sub(r"\s*\([^)]*\)\s*$", "", " ".join((r.get("project_name") or "").split()))
        if nm and nm.lower() not in seen:
            seen.add(nm.lower())
            names.append(nm)
    if len(names) >= 2:
        parts.append(f"Listed buildings include {_join(names[:4])}.")
    return " ".join(p for p in parts if p)


SUMMARY_P = re.compile(r'(<p class="hero-desc" id="hero-summary-stat">).*?(</p>)', re.DOTALL)


def inject_summary(text: str, summary: str) -> str:
    if not SUMMARY_P.search(text):
        print("    (warning: #hero-summary-stat not found, summary skipped)")
        return text
    return SUMMARY_P.sub(lambda m: m.group(1) + esc(summary) + m.group(2), text, count=1)


# The page's own JS used to overwrite the summary line with a shorter
# "N current listings..." text once listings.csv loaded. This makes it only
# fill the line when the build hasn't already written one.
JS_SUMMARY_OLD = "if (summaryEl && totalListings) {"
JS_SUMMARY_NEW = "if (summaryEl && totalListings && !summaryEl.textContent.trim()) {"

# Version tags for the shared scripts. Bump a value whenever that file
# changes, so browsers holding the old copy fetch the new one.
# (BM pages use the same lightbox version -- see bm_page_text.)
LIGHTBOX_VER = "20261118"
AREA_PAGER_VER = "20261115b"
UNIT_PICS_VER = "20261129b"
UNIT_PICS_TAG = f'<script src="/unit-pics.js?v={UNIT_PICS_VER}"></script>'


def add_unit_pics(text: str) -> str:
    """Template housekeeping: unit photos were dropped (Dec 2026), so this now
    REMOVES the /unit-pics.js tag from a page. Safe to re-run."""
    return re.sub(r'[ \t]*<script src="/unit-pics\.js(\?v=\w+)?"></script>\n?', '', text)


# Area pages' client-side coaBadge(): same data-ref as the static cards, so the
# full card shows [COA]_[post number] whichever way the card was drawn.
JS_COA_OLD = """function coaBadge(r) {
  if (!r.code) return '';
  return `<span class="card-badge badge-coa">${r.code}</span>`;
}"""
JS_COA_NEW = """function coaBadge(r) {
  if (!r.code) return '';
  const m = String(r.source_link || '').trim().match(/\\/(\\d+)\\/?$/);
  const ref = m ? `${r.code}_${m[1]}` : r.code;
  return `<span class="card-badge badge-coa" data-ref="${ref}">${r.code}</span>`;
}"""


def add_area_pager(text: str) -> str:
    """Template housekeeping (not a listings change): make sure the page loads
    /area-pager.js (12 cards per page) and the current lightbox.js version."""
    text = re.sub(r"/lightbox\.js\?v=\w+", f"/lightbox.js?v={LIGHTBOX_VER}", text)
    text = text.replace(JS_COA_OLD, JS_COA_NEW)
    if "/area-pager.js" in text:
        text = re.sub(r"/area-pager\.js(\?v=\w+)?", f"/area-pager.js?v={AREA_PAGER_VER}", text)
    else:
        text = text.replace(
            '<script src="/search.js"></script>',
            f'<script src="/area-pager.js?v={AREA_PAGER_VER}"></script>\n<script src="/search.js"></script>',
            1,
        )
    return text


# ---------------------------------------------------------------------------
# Row layout template (CSS + JS) for area pages
#
# The build writes these two blocks into every area page between their
# /*ROWS_CSS_START*/ ... /*ROWS_CSS_END*/ and /*ROWS_JS_START*/ ... /*ROWS_JS_END*/
# markers, so this file is the one place to change how unit rows look or
# behave -- edit here and re-run, don't hand-edit the pages. The first run
# also converts the old photo-card template (and the first hand-made Shah
# Alam row version) to this one.
# ---------------------------------------------------------------------------

ROWS_CSS = """/*ROWS_CSS_START*/
    /* Unit list: one text row per unit (no photos); tap a row for details + WhatsApp.
       Written by build_static_listings.py (ROWS_CSS) -- edit it there. */
    .list-hint{font-size:12.5px;color:#7a7268;margin:0 0 10px}
    .listing-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(440px,100%),1fr));align-items:start;gap:10px;margin-bottom:8px}
    .card{background:#fff;border-radius:12px;border:1px solid #e3ddd0;overflow:hidden;transition:border-color .15s,box-shadow .15s}
    .card.open{border-color:#1B4D35}
    .card-highlight{box-shadow:0 0 0 3px rgba(0,190,99,.45)}
    .row-head{width:100%;display:flex;justify-content:space-between;align-items:flex-start;gap:12px;padding:14px 16px;background:none;border:0;text-align:left;font:inherit;color:inherit;cursor:pointer}
    .row-head:hover{background:#faf9f6}
    .row-head:focus-visible{outline:2px solid #00BE63;outline-offset:-2px}
    .row-main{min-width:0;display:flex;flex-direction:column;gap:3px}
    .card-name{font-size:15px;font-weight:700;color:#1c1c18;line-height:1.3}
    .card-zone{font-size:12.5px;color:#7a7268;line-height:1.5}
    .card-zone span+span::before,.row-specs .bits span+span::before{content:" · "}
    .row-title{display:block;line-height:1.35}
    .row-sep{color:#d4cfc6;font-weight:400;margin:0 7px}
    .card-price{font-size:16px;font-weight:900;color:#1B4D35;white-space:nowrap}
    .card-price span{font-size:11px;font-weight:500;color:#7a7268}
    .chev{flex-shrink:0;margin-top:2px;width:18px;height:18px;fill:none;stroke:#7a7268;stroke-width:2.2;stroke-linecap:round;stroke-linejoin:round;transition:transform .18s}
    .card.open .chev{transform:rotate(180deg)}
    .row-more{display:none;padding:0 16px 16px}
    .card.open .row-more{display:block}
    .row-specs{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:6px 10px;font-size:12.5px;color:#444;border-top:1px solid #f0ede8;padding-top:12px}
    .badge-coa{background:#f0ede8;color:#7a7268;font-size:10.5px;font-weight:700;letter-spacing:.04em;padding:3px 9px;border-radius:20px;white-space:nowrap}
    .card-anchors{font-size:12px;color:#7a7268;line-height:1.6;margin-top:8px}
    .card-anchors b{color:#444;font-weight:600}
    .card-cta{display:block;text-align:center;background:#1B4D35;color:#fff;font-size:13.5px;font-weight:700;padding:12px 8px;border-radius:8px;text-decoration:none;transition:background .18s;margin-top:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
    .card-cta:hover{background:#163f2b}
    @media(max-width:600px){
      .listing-grid{grid-template-columns:minmax(0,1fr);gap:8px}
      .row-head{padding:12px 14px}
      .row-more{padding:0 14px 14px}
      .card-name{font-size:14px}
      .card-zone{font-size:12px}
      .card-price{font-size:14.5px}
    }
    @media(max-width:360px){.card-cta{font-size:12.5px}}
    /* Slim hero; the area intro, summary, last-updated and overview link sit in the bottom band (.area-about) */
    .hero{padding-top:12px;padding-bottom:12px;display:grid;grid-template-columns:minmax(0,1fr) auto;column-gap:14px;align-items:center}
    .hero .hero-eyebrow{display:none}
    .hero h1{grid-column:1;grid-row:1;font-size:clamp(1.15rem,3vw,1.5rem);margin:0;line-height:1.2}
    .hero .lang-switch{grid-column:2;grid-row:1;margin:0!important;white-space:nowrap}
    .hero .hero-noreg{grid-column:1/-1;margin-top:3px;font-size:.78rem;font-weight:600;color:rgba(255,255,255,.85)}
    .area-about{text-align:left;max-width:780px;margin:0 auto 26px;padding-bottom:22px;border-bottom:1px solid rgba(255,255,255,.15)}
    .area-about .hero-desc{margin:0 0 8px}
    .area-about-links{display:flex;flex-wrap:wrap;align-items:center;gap:6px 18px;margin-top:10px}
    .area-about-links .hero-stamp,.area-about-links .hero-guide-link{margin:0}
    /* Search & filter popup (area pages): the filter bar lives inside .filter-sheet */
    .filter-open-row{display:flex;align-items:center;flex-wrap:wrap;gap:10px 14px;margin-bottom:18px}
    .filter-open{display:inline-flex;align-items:center;justify-content:center;gap:8px;font-family:'DM Sans',sans-serif;font-size:14px;font-weight:700;color:#1B4D35;background:#fff;border:1.5px solid #1B4D35;border-radius:10px;padding:11px 18px;cursor:pointer;transition:background .15s}
    .filter-open:hover{background:#f2f8f4}
    .filter-open svg{width:17px;height:17px;flex-shrink:0}
    .filter-badge{background:#1B4D35;color:#fff;font-size:11px;font-weight:700;border-radius:20px;padding:1px 7px;line-height:1.5}
    .filter-badge[hidden]{display:none}
    .filter-summary{font-size:12.5px;color:#7a7268}
    .filter-sheet{position:fixed;inset:0;z-index:400;background:rgba(20,20,16,.45);display:flex;align-items:center;justify-content:center;padding:16px}
    .filter-sheet[hidden]{display:none}
    .filter-sheet-box{background:#faf9f6;width:100%;max-width:560px;max-height:88vh;overflow:auto;border-radius:16px;padding:16px 18px 18px;box-shadow:0 12px 40px rgba(0,0,0,.25)}
    .fs-head{display:flex;align-items:center;justify-content:space-between;margin-bottom:10px}
    .fs-title{font-family:'Lora',serif;font-size:1.1rem;font-weight:700;color:#1c1c18}
    .fs-close{width:40px;height:40px;border:0;background:#f0ede8;border-radius:50%;font-size:16px;color:#444;cursor:pointer}
    .filter-sheet .filter-bar{margin:0 0 14px;padding:0;border:0;background:transparent}
    .filter-sheet .prop-choice{margin:0 0 12px}
    .filter-sheet .prop-tabs{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:6px}
    .filter-sheet .prop-btn{flex-direction:column;gap:2px;padding:8px 4px;font-size:12px;border-radius:9px}
    .filter-sheet .prop-btn svg{width:15px;height:15px}
    .filter-sheet .prop-btn .prop-count{font-size:10.5px}
    .fs-done{display:block;width:100%;background:#1B4D35;color:#fff;border:0;border-radius:10px;padding:14px;font-family:'DM Sans',sans-serif;font-size:15px;font-weight:700;cursor:pointer}
    .fs-done:hover{background:#163f2b}
    @media(max-width:600px){
      .filter-open{flex:1}
      .filter-sheet{align-items:flex-end;padding:0}
      .filter-sheet-box{border-radius:16px 16px 0 0;max-height:85vh;padding:14px 16px calc(16px + env(safe-area-inset-bottom))}
    }
    /*ROWS_CSS_END*/"""

ROWS_JS = r"""/*ROWS_JS_START*/
/* Unit rows (text only). Tap a row to open details + WhatsApp.
   (No unit photos since Dec 2026.)
   Written by build_static_listings.py (ROWS_JS); unit_row() there writes the
   same markup for the static copy -- edit both there. */
const ROW_TXT = { bed: 'bed', bath: 'bath', moveIn: 'Move-in: ', est: 'Est. RM ', inst: '/mo instalment', near: 'Near:', mo: '/mo', wa: '💬 WhatsApp for more pictures/info' };
function clean(v) { v = String(v || '').trim(); return (v && v !== '-') ? v : ''; }
function coaRef(r) {
  if (!r.code) return '';
  const m = String(r.source_link || '').trim().match(/\/(\d+)\/?$/);
  return m ? `${r.code}_${m[1]}` : r.code;
}
// WhatsApp text carries the full ref (code_post) so Hani knows the exact unit
function waRef(r, fallback) {
  let t = r.wa_text || fallback;
  const ref = coaRef(r);
  if (ref) t = /Ref:/.test(t) ? t.replace(/Ref:\s*\S*/, 'Ref: ' + ref) : `${t} Ref: ${ref}`;
  return wa(t);
}
function furnText(f) { f = clean(f); return (typeof FURNISHING_BM !== 'undefined' && FURNISHING_BM[f]) || f; }
function bedText(b) { b = clean(b); return !b ? '' : (b === '0' ? 'Studio' : `${b} ${ROW_TXT.bed}`); }
function numText(v) { const n = Number(String(v).replace(/,/g, '')); return isNaN(n) ? '' : n.toLocaleString('en-MY'); }
function spans(list) { return list.filter(Boolean).map(x => `<span>${escHtml(x)}</span>`).join(''); }

function unitRow(r, rent) {
  const sub = [clean(r.zone), bedText(r.bed), clean(r.size) ? `${numText(r.size)} sqft` : '', rent ? furnText(r.furnishing) : clean(r.tenure)];
  const more = [clean(r.type), clean(r.bath) ? `${r.bath} ${ROW_TXT.bath}` : ''];
  if (rent) more.push(ROW_TXT.moveIn + (clean(r.move_in_date) || 'TBC'));
  if (!rent && clean(r.installment)) more.push(ROW_TXT.est + numText(r.installment) + ROW_TXT.inst);
  const ref = coaRef(r);
  const fallback = rent ? `Hi Hani, I'm interested in ${r.project_name}, ${r.zone}.`
                        : `Hi Hani, I'm interested in the subsale unit at ${r.project_name}, ${r.zone}.`;
  return `<div class="card" id="${toSlug(r.project_name, r.bed, r.price)}">` +
    `<button type="button" class="row-head" aria-expanded="false" onclick="toggleRow(this)">` +
      `<span class="row-main"><span class="row-title"><span class="card-name">${escHtml(r.project_name)}</span>` +
      `<span class="row-sep" aria-hidden="true">|</span>` +
      `<span class="card-price">${fmt(r.price)}${rent ? `<span>${ROW_TXT.mo}</span>` : ''}</span></span>` +
      `<span class="card-zone">${spans(sub)}</span></span>` +
      `<svg class="chev" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>` +
    `</button>` +
    `<div class="row-more">` +
      `<div class="row-specs"><span class="bits">${spans(more)}</span>${ref ? `<span class="badge-coa">${escHtml(ref)}</span>` : ''}</div>` +
      (clean(r.anchors) ? `<div class="card-anchors"><b>${ROW_TXT.near}</b> ${escHtml(r.anchors)}</div>` : '') +
      `<a href="${escHtml(waRef(r, fallback))}" class="card-cta" target="_blank" rel="noopener noreferrer">${ROW_TXT.wa}</a>` +
    `</div></div>`;
}
function unitCard(r) { return unitRow(r, true); }
function subsaleCard(r) { return unitRow(r, false); }

function toggleRow(btn) {
  const card = btn.closest('.card');
  const open = card.classList.toggle('open');
  btn.setAttribute('aria-expanded', open ? 'true' : 'false');
  if (open && window.UnitPics) UnitPics.fill(card);
}

/* Search & filter popup: the page's own filter bar sits inside #filter-sheet,
   so applyFilters() etc. work unchanged. */
function filterSheet() { return document.getElementById('filter-sheet'); }
function openFilters() {
  const s = filterSheet(); if (!s) return;
  s.hidden = false;
  document.documentElement.style.overflow = 'hidden';
}
function closeFilters(scroll) {
  const s = filterSheet(); if (!s || s.hidden) return;
  s.hidden = true;
  document.documentElement.style.overflow = '';
  updateFilterBadge();
  const top = document.getElementById('listings');
  if (scroll !== false && top) top.scrollIntoView({ behavior: 'smooth', block: 'start' });
}
// Number of filters in use (only the ones shown for this tab)
function updateFilterBadge() {
  const badge = document.getElementById('filter-badge'); if (!badge) return;
  let n = (document.getElementById('f-q') || {}).value ? 1 : 0;
  const pb = document.querySelector('#prop-tabs .prop-btn.active');
  if (pb && pb.dataset.prop) n++;   // Residential / Commercial / Land picked
  ['f-furnishing', 'f-type', 'f-bed', 'f-price', 'f-instalment', 'f-tenure'].forEach(id => {
    const el = document.getElementById(id);
    const g = el && el.closest('.filter-group');
    if (el && el.value && !(g && g.style.display === 'none')) n++;
  });
  badge.textContent = n; badge.hidden = n === 0;
}
(function () {
  const count = document.getElementById('filter-count'); if (!count) return;
  // "Show 39 listings" button and the count beside the open button follow #filter-count
  const sync = () => {
    const txt = count.textContent.trim();
    const done = document.getElementById('fs-count'); if (done) done.textContent = txt;
    const sum = document.getElementById('filter-summary'); if (sum) sum.textContent = txt;
    updateFilterBadge();
  };
  new MutationObserver(sync).observe(count, { childList: true, characterData: true, subtree: true });
  const s = filterSheet();
  if (s) { s.addEventListener('change', updateFilterBadge); s.addEventListener('input', updateFilterBadge); }
  document.addEventListener('keydown', e => { if (e.key === 'Escape') closeFilters(false); });
  sync();
})();
/*ROWS_JS_END*/"""

ROWS_HINT = '<p class="list-hint">Tap a unit for details and WhatsApp.</p>'

# Old template pieces the first run replaces
_OLD_CARD_CSS = re.compile(
    r"\.listing-grid\{display:grid;grid-template-columns:repeat\(auto-fill,minmax\(280px,1fr\)\).*?"
    r"\.card-body \.card-pills:not\(:has\(\.pill-furnishing\)\)\{display:none\}", re.S)
_OLD_CARD_CSS_MOBILE = re.compile(
    r"      \.listing-grid\{grid-template-columns:repeat\(3,1fr\);gap:8px\}\n.*?max-width:100%\}\n", re.S)
_OLD_CARD_JS = re.compile(r"function unitCard\(r\) \{.*?\nfunction subsaleCard\(r\) \{.*?\n\}", re.S)
# first hand-made Shah Alam row version (24 Nov 2026)
_V1_ROW_CSS = re.compile(r"/\* TEXT-ONLY UNIT LIST.*?\.card-cta:hover\{background:#163f2b\}", re.S)
_V1_ROW_CSS_MOBILE = re.compile(
    r"      \.listing-grid\{grid-template-columns:minmax\(0,1fr\);gap:8px\}\n.*?\.card-price\{font-size:14\.5px\}\n", re.S)
_V1_ROW_JS = re.compile(
    r"/\* ── Text-only unit rows.*?btn\.setAttribute\('aria-expanded', open \? 'true' : 'false'\);\n\}", re.S)
_ROWS_CSS_BLOCK = re.compile(r"/\*ROWS_CSS_START\*/.*?/\*ROWS_CSS_END\*/", re.S)
_ROWS_JS_BLOCK = re.compile(r"/\*ROWS_JS_START\*/.*?/\*ROWS_JS_END\*/", re.S)


FILTER_SHEET = """<!--FILTER_SHEET_START-->
  <div class="filter-open-row">
    <button type="button" class="filter-open" onclick="openFilters()" aria-haspopup="dialog"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg><span>Search &amp; filter units</span><span class="filter-badge" id="filter-badge" hidden></span></button>
    <span class="filter-summary" id="filter-summary"></span>
  </div>
  <div class="filter-sheet" id="filter-sheet" hidden onclick="if(event.target===this)closeFilters()">
    <div class="filter-sheet-box" role="dialog" aria-modal="true" aria-labelledby="fs-title">
      <div class="fs-head"><span class="fs-title" id="fs-title">Search &amp; filter units</span><button type="button" class="fs-close" onclick="closeFilters()" aria-label="Close">✕</button></div>
      @@PROP@@<!--PROP_END-->
      @@FILTER_BAR@@<!--FB_END-->
      <button type="button" class="fs-done" onclick="closeFilters()"><span class="fs-done-label">Show</span> <span id="fs-count"></span></button>
    </div>
  </div>
  <!--FILTER_SHEET_END-->"""
_OLD_FILTER_BAR = re.compile(
    r'  <!-- FILTERS -->\n  (<div class="filter-bar" id="filter-bar">.*?\n  </div>)\n(?=  <div id="instalment-disclaimer")', re.S)
_FILTER_SHEET_BLOCK = re.compile(r"<!--FILTER_SHEET_START-->.*?<!--FILTER_SHEET_END-->", re.S)
_FILTER_BAR_IN_SHEET = re.compile(r'<div class="filter-bar" id="filter-bar">.*?</div>(?=<!--FB_END-->)', re.S)


_OLD_PROP = re.compile(
    r'  <!-- PROPERTY CLASS -->\n  (<div class="prop-choice">.*?\n  </div>)\n\n?(?=  <!-- FILTERS)', re.S)
_PROP_IN_SHEET = re.compile(r'<div class="prop-choice">.*?</div>(?=<!--PROP_END-->)', re.S)


def _sheet(bar: str, prop: str) -> str:
    return FILTER_SHEET.replace("@@PROP@@", prop).replace("@@FILTER_BAR@@", bar)


def apply_filter_sheet(text: str, name: str = "") -> str:
    """Template housekeeping: put the area page's Property type buttons and
    filter bar inside a 'Search & filter units' popup. For Rent / For Sale
    stays on the page. Safe to re-run (the wrapper is refreshed)."""
    # Property type block still on the page (old template, or the first popup version)
    prop = None
    pm = _OLD_PROP.search(text)
    if pm:
        prop = pm.group(1)
        text = text[:pm.start()] + text[pm.end():]

    m = _FILTER_SHEET_BLOCK.search(text)
    if m:
        bar = _FILTER_BAR_IN_SHEET.search(m.group(0))
        if prop is None:
            pp = _PROP_IN_SHEET.search(m.group(0))
            prop = pp.group(0) if pp else ""
        if bar:
            return text[:m.start()] + _sheet(bar.group(0), prop) + text[m.end():]
    m = _OLD_FILTER_BAR.search(text)
    if m:
        new = "  <!-- FILTERS (popup) -->\n  " + _sheet(m.group(1), prop or "") + "\n"
        return text[:m.start()] + new + text[m.end():]
    print(f"    (warning: {name} filter bar not found, popup not added)")
    return text


_HERO = re.compile(r'(<section class="hero">)(.*?)(</section>)', re.S)
_HERO_PARTS = [  # moved from the hero into the bottom band, in this order
    re.compile(r'\n[ \t]*<p class="hero-desc">.*?</p>', re.S),                        # area intro
    re.compile(r'\n[ \t]*<p class="hero-desc" id="hero-summary-stat">.*?</p>', re.S),  # listing summary
    re.compile(r'\n[ \t]*<div class="hero-stamp">.*?</div>', re.S),                     # last updated
    re.compile(r'\n[ \t]*<a href="[^"]*" class="hero-guide-link">.*?</a>', re.S),       # area overview link
]
_HERO_BROWSE = re.compile(r'\n[ \t]*<a href="#listings" class="btn-wa"[^>]*>.*?</a>', re.S)


def apply_hero_to_band(text: str, name: str = "") -> str:
    """Template housekeeping: slim hero (area name + 'No registration needed')
    so units start near the top; the area intro, listing summary, last-updated
    stamp and area overview link move into the bottom band. Safe to re-run."""
    if '<div class="area-about">' in text:
        return text
    m = _HERO.search(text)
    if not m or '<div class="cta-band">' not in text:
        print(f"    (warning: {name} hero or bottom band not found, hero left as is)")
        return text
    hero = m.group(2)
    moved = []
    for rx in _HERO_PARTS:
        pm = rx.search(hero)
        if pm:
            moved.append(pm.group(0).strip())
            hero = hero[:pm.start()] + hero[pm.end():]
    hero = _HERO_BROWSE.sub("", hero, count=1)   # units are right below now
    text = text[:m.start()] + m.group(1) + hero + m.group(3) + text[m.end():]
    about = ('<div class="area-about">\n      ' + "\n      ".join(moved[:2])
             + '\n      <div class="area-about-links">' + "".join(moved[2:]) + '</div>\n    </div>\n    ')
    return text.replace('<div class="cta-band">', '<div class="cta-band">\n    ' + about, 1)


def apply_row_layout(text: str, name: str = "") -> str:
    """Template housekeeping: give an area page the text-only row layout.
    Safe to re-run -- the blocks between the ROWS_* markers are just refreshed."""
    # 1. photo popup files are no longer used on area pages
    text = re.sub(r'[ \t]*<link rel="stylesheet" href="/lightbox\.css[^"]*">\n?', "", text)
    text = re.sub(r'<script src="/lightbox\.js[^"]*"></script>\n?', "", text)

    # 2. CSS -- old mobile rules are cleared first, and only while the page has no
    #    row block yet, so the row block's own mobile rules are never touched
    if not _ROWS_CSS_BLOCK.search(text):
        text = _OLD_CARD_CSS_MOBILE.sub("", text, count=1)
        text = _V1_ROW_CSS_MOBILE.sub("", text, count=1)
    if _ROWS_CSS_BLOCK.search(text):
        text = _ROWS_CSS_BLOCK.sub(lambda m: ROWS_CSS, text, count=1)
    elif _OLD_CARD_CSS.search(text):
        text = _OLD_CARD_CSS.sub(lambda m: ROWS_CSS, text, count=1)
    elif _V1_ROW_CSS.search(text):
        text = _V1_ROW_CSS.sub(lambda m: ROWS_CSS, text, count=1)
    else:
        print(f"    (warning: {name} card CSS not found, row CSS not added)")

    # 3. floating WhatsApp button: bottom corner on phones, off the unit prices
    text = text.replace(
        "      .wa-float{right:14px;width:50px;height:50px}\n",
        "      /* bottom corner on phones so it doesn't sit on top of unit prices */\n"
        "      .wa-float{right:14px;top:auto;bottom:18px;transform:none;width:50px;height:50px}\n"
        "      .wa-float:hover{transform:scale(1.08)}\n", 1)

    # 4. JS
    if _ROWS_JS_BLOCK.search(text):
        text = _ROWS_JS_BLOCK.sub(lambda m: ROWS_JS, text, count=1)
    elif _V1_ROW_JS.search(text):   # check before the old template: v1 also has a unitCard()
        text = _V1_ROW_JS.sub(lambda m: ROWS_JS, text, count=1)
    elif _OLD_CARD_JS.search(text):
        text = _OLD_CARD_JS.sub(lambda m: ROWS_JS, text, count=1)
    else:
        print(f"    (warning: {name} card JS not found, row JS not added)")

    # 5. filter bar -> "Search & filter units" popup
    text = apply_filter_sheet(text, name)

    # 5b. slim hero; its details move into the bottom band
    text = apply_hero_to_band(text, name)

    # 6. "tap a unit" hint above each list, and open a unit linked by #hash
    for gid in ("grid-unit", "grid-subsale"):
        grid = f'<div class="listing-grid" id="{gid}">'
        if grid in text and ROWS_HINT + "\n    " + grid not in text:
            text = text.replace(grid, ROWS_HINT + "\n    " + grid, 1)
    text = add_unit_pics(text)
    if "el.classList.add('open');" not in text:
        text = text.replace("      el.scrollIntoView({ behavior: 'smooth', block: 'center' });",
                            "      el.classList.add('open');\n"
                            "      el.scrollIntoView({ behavior: 'smooth', block: 'center' });", 1)
    if "UnitPics.fill(el)" not in text:
        text = text.replace("      el.classList.add('open');\n",
                            "      el.classList.add('open');\n"
                            "      if (window.UnitPics) UnitPics.fill(el);\n", 1)
    return text


def page_place_name(text: str, fallback: str) -> str:
    """Area name as shown in the page's <h1> ('Properties in X')."""
    m = re.search(r"<h1>Properties in ([^<]+)</h1>", text)
    return html.unescape(m.group(1)).strip() if m else fallback


def load_listings():
    with open(LISTINGS_CSV, encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        return list(reader)


# ---------------------------------------------------------------------------
# Instalment estimates
#
# Every subsale instalment is recomputed from its price with ONE formula,
# so cards never show figures worked out on different assumptions. These three
# numbers must match the disclaimer shown on the area pages ("Est. instalment
# based on 90% loan, 35-year tenure, 4.5% interest rate") -- change both
# together.
# ---------------------------------------------------------------------------
LOAN_MARGIN = 0.90      # 90% loan
LOAN_YEARS = 35         # 35-year tenure
LOAN_RATE = 4.5         # 4.5% p.a.
INSTALMENT_TYPES = ("subsale",)

# Land is financed differently from homes (lower margins, shorter tenures), so
# land listings show no instalment. Matches "Agricultural Land", "Land",
# "Tanah Pertanian" etc. in the type column -- but not "Landed" or "Landed Terrace".
LAND_TYPE = re.compile(r"\bland\b|\btanah\b", re.I)


def is_land(r) -> bool:
    return bool(LAND_TYPE.search(r.get("type") or ""))


def calc_instalment(price):
    """Monthly repayment (RM, rounded) on a standard reducing-balance loan."""
    try:
        p = float(str(price).replace(",", "").strip())
    except (ValueError, TypeError):
        return None  # price ranges like "300000-350000", "TBC", blanks
    if p <= 0:
        return None
    loan = p * LOAN_MARGIN
    r = LOAN_RATE / 100 / 12
    n = LOAN_YEARS * 12
    return round(loan * r / (1 - (1 + r) ** -n))


def normalise_instalments(rows) -> int:
    """Overwrite the installment column of every subsale row with the
    formula value. listings.csv is what the area pages' JavaScript and
    instalment filter read, so the CSV itself must hold the correct number --
    fixing only the static cards would be undone as soon as the JS loads.
    Returns how many rows changed."""
    changed = 0
    for r in rows:
        if r.get("listing_type") not in INSTALMENT_TYPES or "installment" not in r:
            continue
        if is_land(r):
            if (r.get("installment") or "").strip():
                print(f"    instalment: {r.get('project_name')} ({r.get('type')}) "
                      f"{r['installment']} -> removed (land)")
                r["installment"] = ""
                changed += 1
            continue
        val = calc_instalment(r.get("price"))
        if val is None:
            continue
        old = str(r.get("installment") or "").replace(",", "").strip()
        try:
            same = old and int(float(old)) == val
        except ValueError:
            same = False
        if not same:
            print(f"    instalment: {r.get('project_name')} (RM {r.get('price')}) "
                  f"{old or 'blank'} -> {val}")
            r["installment"] = str(val)
            changed += 1
    return changed


WA_PRICE = re.compile(r"(Price:\s*RM\s*)([\d,]+(?:\.\d+)?)", re.I)


def normalise_wa_prices(rows) -> int:
    """Keep the price inside each WhatsApp enquiry message (wa_text column,
    e.g. "... Price: RM310000. Ref: MMN") equal to the listing's price
    column, so the message a buyer sends always quotes the price on the card.
    Only rows with a plain numeric price are touched; ranges/TBC are skipped.
    Returns how many rows changed."""
    changed = 0
    for r in rows:
        text = r.get("wa_text") or ""
        if not text:
            continue
        price_raw = str(r.get("price") or "").replace(",", "").strip()
        try:
            price = int(float(price_raw))
        except ValueError:
            continue
        m = WA_PRICE.search(text)
        if not m:
            continue
        try:
            current = int(float(m.group(2).replace(",", "")))
        except ValueError:
            continue
        if current != price:
            r["wa_text"] = WA_PRICE.sub(lambda mm: f"{mm.group(1)}{price}", text, count=1)
            print(f"    whatsapp: {r.get('project_name')} Price: RM{current} -> RM{price}")
            changed += 1
    return changed


def save_listings(rows):
    """Write rows back to listings.csv, keeping its column order, BOM and
    line endings so the file stays as close to your original as possible."""
    raw = LISTINGS_CSV.read_bytes()
    has_bom = raw.startswith(b"\xef\xbb\xbf")
    newline = "\r\n" if b"\r\n" in raw else "\n"
    with open(LISTINGS_CSV, encoding="utf-8-sig") as f:
        fieldnames = next(csv.reader(f))
    with open(LISTINGS_CSV, "w", encoding="utf-8-sig" if has_bom else "utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, lineterminator=newline, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def inject_grid(html_text: str, grid_id: str, cards_markup: str) -> str:
    """Replace content inside <div class="listing-grid" id="{grid_id}">...</div>
    with SSR-marked static cards. Works whether or not SSR markers already exist."""
    marker_pattern = re.compile(
        rf'(<div class="listing-grid" id="{grid_id}">){SSR_START}.*?{SSR_END}(</div>)',
        re.DOTALL,
    )
    loading_pattern = re.compile(
        rf'(<div class="listing-grid" id="{grid_id}"><div class="loading">Loading listings…</div>)(</div>)'
    )
    replacement = rf'\g<1>{SSR_START}{cards_markup}{SSR_END}\g<2>'

    if marker_pattern.search(html_text):
        return marker_pattern.sub(lambda m: f'<div class="listing-grid" id="{grid_id}">{SSR_START}{cards_markup}{SSR_END}</div>', html_text)
    if loading_pattern.search(html_text):
        return loading_pattern.sub(lambda m: f'<div class="listing-grid" id="{grid_id}">{SSR_START}{cards_markup}{SSR_END}</div>', html_text)
    print(f"    (warning: grid#{grid_id} not found in expected form, skipped)")
    return html_text


def _strip_date_stamps(text: str) -> str:
    """Page text with the 'Last updated' / dateModified stamps blanked out,
    so a rebuild can tell whether the listings themselves actually changed."""
    text = re.sub(r"Last updated: [^<]*", "Last updated: ", text)
    text = re.sub(r' data-ref="[^"]*"', "", text)  # full-card ref isn't a listings change
    return re.sub(r'"dateModified": "[^"]*"', '"dateModified": ""', text)


def stamp_dates(text: str, today) -> str:
    """Set the visible hero 'Last updated' stamp and the schema dateModified
    to today's date (e.g. 'Last updated: 1 Oct 2026' / "2026-10-01")."""
    text = re.sub(r"Last updated: [^<]*",
                  f"Last updated: {today.day} {today.strftime('%b %Y')}", text)
    return re.sub(r'"dateModified": "[^"]*"',
                  f'"dateModified": "{today.isoformat()}"', text)


# Area pages that were renamed or merged. Any link to an old file name inside
# an area page (e.g. a "Nearby Areas" link) is rewritten to the new page on
# every build. Add a line here whenever an area page is renamed or merged.
RENAMED_AREA_PAGES = {
    "sepang.html": "sepang-dengkil-banting.html",
    "sepang_dengkil_banting.html": "sepang-dengkil-banting.html",
    "kajang.html": "kajang-bangi.html",
    "bangi.html": "kajang-bangi.html",
    "nilai.html": "nilai-seremban.html",
}


def is_area_page(text: str) -> bool:
    """True if the page defines an AREA or AREAS constant (i.e. it's a real
    area listing page, not a stray file like area/local/search.html)."""
    return bool(re.search(r"const AREA\s*=\s*'", text) or re.search(r"const AREAS\s*=\s*\[", text))


def fix_area_urls(text: str, path: Path) -> str:
    """Keep each area page's own URLs correct and its links to other area
    pages pointing at the current file names:
      1. canonical and og:url always match this file's real name
      2. links to renamed/merged pages (RENAMED_AREA_PAGES) point to the new page
    """
    self_url = f"{SITE_BASE}/area/local/{path.name}"
    # Tolerant of attribute order, extra spaces and self-closing "/>".
    text = re.sub(r'(<link\b[^>]*\brel="canonical"[^>]*\bhref=")[^"]*(")',
                  rf'\g<1>{self_url}\g<2>', text)
    text = re.sub(r'(<link\b[^>]*\bhref=")[^"]*("[^>]*\brel="canonical")',
                  rf'\g<1>{self_url}\g<2>', text)
    text = re.sub(r'(<meta\b[^>]*\bproperty="og:url"[^>]*\bcontent=")[^"]*(")',
                  rf'\g<1>{self_url}\g<2>', text)
    text = re.sub(r'(<meta\b[^>]*\bcontent=")[^"]*("[^>]*\bproperty="og:url")',
                  rf'\g<1>{self_url}\g<2>', text)
    for old, new in RENAMED_AREA_PAGES.items():
        # matches href="sepang.html", href="/area/local/sepang.html",
        # href="https://haniproperties.com/area/local/sepang.html", meta
        # content="..." URLs, and the same URLs inside JSON-LD
        # ("item": "...sepang.html", "url": ..., "@id": ...)
        text = re.sub(rf'((?:href=|content=|"item":\s*|"url":\s*|"@id":\s*)"(?:[^"]*/)?){re.escape(old)}([#"])',
                      rf'\g<1>{new}\g<2>', text)
    return text


# ---------------------------------------------------------------------------
# AEO housekeeping for English area pages (Dec 2026)
#   1. Visible FAQ: the FAQPage schema's Q&A is also printed on the page (just
#      above the WhatsApp band), so the schema matches what visitors and AI
#      engines can read. Rebuilt every run from the schema, between markers.
#   2. One business entity: the page's RealEstateAgent node becomes a pointer
#      to the homepage business (https://haniproperties.com/#business), and
#      the area itself (name + geo) moves to CollectionPage.about as a Place.
# Both are housekeeping, so they never move the page's 'Last updated' date.
# ---------------------------------------------------------------------------
HOME_BUSINESS_ID = "https://haniproperties.com/#business"
# The business as shown on every area page: same @id as the homepage, with
# the core contact fields Google's Local business check looks for.
HOME_BUSINESS = {
    "@type": "RealEstateAgent", "@id": HOME_BUSINESS_ID,
    "name": "Hani Properties", "url": "https://haniproperties.com/",
    "telephone": "+60125459182",
    "image": "https://haniproperties.com/og-cover.jpg",
    "priceRange": "Free to enquire",
    "address": {"@type": "PostalAddress", "addressLocality": "Shah Alam",
                "addressRegion": "Selangor", "addressCountry": "MY"},
}
EN_FAQ_RE = re.compile(r"<!--EN_FAQ_START-->.*?<!--EN_FAQ_END-->\n?\s*", re.S)


def apply_aeo_area(text: str) -> str:
    import json
    text = EN_FAQ_RE.sub("", text)
    faq = []
    for m in reversed(_json_ld_blocks(text)):
        try:
            d = json.loads(m.group(2))
        except ValueError:
            continue
        if d.get("@type") == "FAQPage":
            faq = [(q.get("name", ""), (q.get("acceptedAnswer") or {}).get("text", ""))
                   for q in d.get("mainEntity", [])]
            continue
        if "@graph" not in d:
            continue
        graph = d["@graph"]
        page = next((n for n in graph if n.get("@type") == "CollectionPage"), None)
        changed = False
        for i, node in enumerate(graph):
            ty = node.get("@type")
            is_agent = ty == "RealEstateAgent" or (isinstance(ty, list) and "RealEstateAgent" in ty)
            if not is_agent:
                continue
            if node.get("@id") == HOME_BUSINESS_ID:
                if node != HOME_BUSINESS:  # refresh an older pointer node
                    graph[i] = dict(HOME_BUSINESS)
                    changed = True
                continue
            served = node.get("areaServed") or {}
            # areaServed may be one place or a list (e.g. Kajang & Bangi)
            served = served if isinstance(served, list) else [served]
            locality = (node.get("address") or {}).get("addressLocality", "")
            places = []
            for a in served:
                name = a.get("name", "") if isinstance(a, dict) else str(a)
                if name:
                    places.append({"@type": "Place", "name": name})
            if not places:
                places = [{"@type": "Place", "name": locality}]
            if node.get("geo"):
                places[0]["geo"] = node["geo"]
            place = places[0] if len(places) == 1 else places
            if page is not None:
                page["about"] = place
                page["publisher"] = {"@id": HOME_BUSINESS_ID}
            graph[i] = dict(HOME_BUSINESS)
            changed = True
        if changed:
            new = json.dumps(d, ensure_ascii=False)
            text = text[:m.start(2)] + new + text[m.end(2):]
    if faq:
        place = page_place_name(text, "this area")
        items = "".join(
            f'<details style="border-bottom:1px solid #e3ddd0;padding:12px 0">'
            f'<summary style="cursor:pointer;font-weight:700;color:#1B4D35;font-size:15px">{esc(q)}</summary>'
            f'<p style="margin:8px 0 0;color:#4a4540;font-size:14px;line-height:1.6">{esc(a)}</p></details>'
            for q, a in faq)
        block = (f'<!--EN_FAQ_START--><section class="en-faq" style="margin:32px 0 8px">'
                 f'<h2 style="font-family:Lora,serif;color:#1B4D35;font-size:22px;margin:0 0 6px">'
                 f'Common Questions: Property in {esc(place)}</h2>{items}</section><!--EN_FAQ_END-->\n  ')
        text = text.replace('<div class="cta-band">', block + '<div class="cta-band">', 1)
    return text


def process_area_file(path: Path, all_rows):
    text = path.read_text(encoding="utf-8")
    # A page may define a single AREA, a multi-value AREAS list, or both
    # (kajang-bangi.html only has AREAS, so it must not be skipped).
    m = re.search(r"const AREA\s*=\s*'([^']*)'", text)
    area = m.group(1) if m else None
    if not is_area_page(text):
        print(f"  skip {path.name}: no AREA or AREAS constant found")
        return

    # URL fixes are housekeeping, not a listings change, so they're applied
    # before the "did the listings change?" comparison below -- fixing a
    # canonical never moves the page's 'Last updated' date.
    text = fix_area_urls(text, path)
    # hreflang tags + EN | BM switch when a BM version exists (housekeeping)
    text = set_lang_links(text, path.stem, is_bm=False)
    # Template housekeeping (not a listings change): stop the page's JS from
    # overwriting the build-written summary line.
    text = text.replace(JS_SUMMARY_OLD, JS_SUMMARY_NEW)
    # Pagination script + current lightbox.js version (housekeeping)
    text = add_area_pager(text)
    # Text-only unit rows instead of photo cards (housekeeping)
    text = apply_row_layout(text, path.name)
    # Visible FAQ + single business entity in schema (AEO housekeeping)
    text = apply_aeo_area(text)
    url_fixed = text != path.read_text(encoding="utf-8")
    original = text

    # Optional ZONE constant lets a page target a specific sub-area/township
    # within a broader CSV "area" value (e.g. Setia Alam is a "zone" inside
    # the "Shah Alam" area, not its own top-level area). When present, only
    # rows matching both area and zone are pulled into this page.
    zm = re.search(r"const ZONE\s*=\s*'([^']*)'", text)
    zone = zm.group(1) if zm else None

    # Optional AREAS constant lets one page cover several CSV "area" values
    # (e.g. sepang.html: const AREAS = ['Sepang', 'Dengkil', 'Banting'];).
    # Keeps the static SSR cards in sync with the page's client-side filter.
    # Falls back to the single AREA value when not present.
    am = re.search(r"const AREAS\s*=\s*\[([^\]]*)\]", text)
    areas = re.findall(r"'([^']*)'", am.group(1)) if am else []
    if not areas:
        if not area:
            print(f"  skip {path.name}: AREAS constant is empty")
            return
        areas = [area]

    filtered = [
        r for r in all_rows
        if r.get("area") in areas
        and (zone is None or r.get("zone") == zone)
        and (r.get("status") in ("-", "", None))
    ]
    units = sort_by_demand([r for r in filtered if r.get("listing_type") == "rental"])
    subsales = sort_by_demand([r for r in filtered if r.get("listing_type") == "subsale"])

    unit_html = "".join(unit_card(r) for r in units) if units else empty_html("No unit rentals available right now.")
    subsale_html = "".join(subsale_card(r) for r in subsales) if subsales else empty_html("No subsale listings available right now.")

    text = inject_grid(text, "grid-unit", unit_html)
    text = inject_grid(text, "grid-subsale", subsale_html)

    place = page_place_name(text, " / ".join(areas))
    text = inject_summary(text, area_summary(place, units, subsales))

    # Only move the 'Last updated' date when the listings on this page really
    # changed -- re-running the build with the same CSV leaves the date alone,
    # so the stamp stays an honest freshness signal for visitors and Google.
    if _strip_date_stamps(text) == _strip_date_stamps(original) and "--restamp" not in sys.argv:
        if url_fixed:
            path.write_text(text, encoding="utf-8")
        note = "URLs fixed, date kept" if url_fixed else "no change"
        print(f"  {path.name}: {' / '.join(areas)} -> {len(units)} rental, {len(subsales)} subsale ({note})")
        return units, subsales

    import datetime
    text = stamp_dates(text, datetime.date.today())
    path.write_text(text, encoding="utf-8")
    print(f"  {path.name}: {' / '.join(areas)} -> {len(units)} rental, {len(subsales)} subsale (updated, stamped {datetime.date.today().isoformat()})")
    return units, subsales


# ---------------------------------------------------------------------------
# Area directory (kawasan.html)
#
# AREAS is the single source of truth for the "Areas We Cover" directory.
# Each run re-renders both:
#   1. the static SSR cards inside <div id="area-results"> in kawasan.html
#   2. the inline `const AREAS = [...]` JS array inside the same file
# from this one list, so the crawlable static HTML and the client-side
# renderAreas() script can never drift apart. Edit AREAS here, not in the
# HTML file.
# ---------------------------------------------------------------------------

AREAS = [
    {"slug": "shah-alam", "name": "Shah Alam", "region": "Selangor", "popular": True, "tag": "UiTM, Blue Mosque, PKNS"},
    {"slug": "setia-alam", "name": "Setia Alam", "region": "Selangor", "popular": True, "tag": "Setia City Mall, Setia Eco Park, NKVE"},
    {"slug": "petaling-jaya", "name": "Petaling Jaya / Damansara", "region": "Selangor", "popular": True, "tag": "1 Utama, IKEA Damansara, The Curve"},
    {"slug": "puchong", "name": "Puchong", "region": "Selangor", "popular": True, "tag": "IOI Mall, Setiawalk, PFCC"},
    {"slug": "subang-jaya", "name": "Subang Jaya", "region": "Selangor", "popular": True, "tag": "Sunway Pyramid, Empire, SS15"},
    {"slug": "klang", "name": "Klang", "region": "Selangor", "popular": True, "tag": "Bandar Botanic, AEON Bukit Tinggi"},
    {"slug": "kajang-bangi", "name": "Kajang & Bangi", "region": "Selangor", "tag": "MRT Kajang, UKM, IOI Mall Bangi"},
    {"slug": "semenyih", "name": "Semenyih", "region": "Selangor", "tag": "UNITEN, EcoHill Mall"},
    {"slug": "seri-kembangan", "name": "Seri Kembangan", "region": "Selangor", "tag": "The Mines, MRT Serdang Jaya"},
    {"slug": "cyberjaya-putrajaya", "name": "Cyberjaya / Putrajaya", "region": "Selangor", "popular": True, "tag": "MMU, IOI City Mall, KLIA Transit"},
    {"slug": "sepang", "page": "sepang-dengkil-banting", "name": "Sepang / Dengkil / Banting", "region": "Selangor", "tag": "KLIA, klia2, Sepang Circuit"},
    {"slug": "bandar-saujana-putra", "name": "Bandar Saujana Putra", "region": "Selangor", "tag": "Cyberjaya, Putra Heights, ELITE Hwy"},
    {"slug": "rimbayu-tpg", "name": "Rimbayu / TPG", "region": "Selangor", "tag": "Central Park, Kota Kemuning"},
    {"slug": "puncak-alam", "name": "Puncak Alam", "region": "Selangor", "tag": "UiTM Puncak Alam, AEON Bukit Raja"},
    {"slug": "rawang", "name": "Rawang", "region": "Selangor", "tag": "KTM Rawang, Templer Park"},
    {"slug": "sungai-buloh", "name": "Sungai Buloh", "region": "Selangor", "tag": "MRT/KTM Interchange, Sierramas"},
    {"slug": "kuala-lumpur", "name": "Kuala Lumpur", "region": "Kuala Lumpur", "popular": True, "tag": "KLCC, Bukit Bintang, Mid Valley"},
    {"slug": "bukit-jalil", "name": "Bukit Jalil", "region": "Kuala Lumpur", "popular": True, "tag": "Pavilion, National Stadium, LRT"},
    {"slug": "cheras", "name": "Cheras", "region": "Kuala Lumpur", "popular": True, "tag": "Sunway Velocity, IKEA, Taman Connaught"},
    {"slug": "ampang", "name": "Ampang", "region": "Kuala Lumpur", "popular": True, "tag": "Jalan Ampang, AKLEH, KL Golden Triangle"},
    {"slug": "kepong", "name": "Kepong", "region": "Kuala Lumpur", "popular": True, "tag": "Desa ParkCity, KTM Kepong"},
    {"slug": "setapak", "name": "Setapak", "region": "Kuala Lumpur", "tag": "UTAR, Wangsa Walk Mall"},
    {"slug": "sentul", "name": "Sentul", "region": "Kuala Lumpur", "tag": "Sentul Timur LRT, KL Sentral"},
    {"slug": "selayang", "name": "Selayang", "region": "Kuala Lumpur", "tag": "Batu Caves, Selayang Hospital"},
    {"slug": "nilai", "page": "nilai-seremban", "name": "Nilai & Seremban", "region": "Negeri Sembilan", "tag": "USIM, AEON Nilai, Seremban 2, Senawang"},
]

REGION_ORDER = ["Selangor", "Kuala Lumpur", "Negeri Sembilan"]

# index.html's "Popular Areas We Cover" shows every area marked popular in
# AREAS above, in the same order. Mark/unmark "popular" there to change it.
HOME_AREAS = [a["slug"] for a in AREAS if a.get("popular")]


def area_card_html(a: dict) -> str:
    """Mirrors kawasan.html's client-side cardHtml() function exactly, so the
    SSR markup and the JS-rendered markup are visually identical."""
    popular = bool(a.get("popular"))
    popular_class = " popular" if popular else ""
    badge = '<span class="badge-popular">Popular</span>' if popular else ""
    name = html.escape(a["name"], quote=True)
    tag = html.escape(a["tag"], quote=False)
    slug = a["slug"]
    page = a.get("page") or slug  # page file name, if it differs from the image slug
    href = a.get("href") or f"area/local/{page}.html"  # BM directory passes its own link
    return (
        f'<a class="area-card{popular_class}" href="{href}">'
        f'<img class="area-card-img" src="/images/areas/{slug}.webp" alt="{name}" '
        f'loading="lazy" width="112" height="112" onerror="this.style.display=\'none\'">'
        f'<div class="area-card-body">'
        f'<div class="area-card-name">{name}{badge}</div>'
        f'<div class="area-card-tag">{tag}</div>'
        f'</div></a>'
    )


def render_area_directory_html(areas=None, bm=False) -> str:
    """Mirrors kawasan.html's client-side renderAreas() function: groups
    AREAS by region (in REGION_ORDER) and renders each region's label + grid."""
    areas = AREAS if areas is None else areas
    blocks = []
    for region in REGION_ORDER:
        items = [a for a in areas if a["region"] == region]
        if not items:
            continue
        count_label = (f'{len(items)} kawasan' if bm
                       else f'{len(items)} area{"s" if len(items) != 1 else ""}')
        cards = "".join(area_card_html(a) for a in items)
        blocks.append(
            f'<div class="region-label"><span>{html.escape(region)}</span>'
            f'<span class="region-count">{count_label}</span></div>'
            f'<div class="area-grid">{cards}</div>'
        )
    return "".join(blocks)


def inject_area_directory(html_text: str, cards_markup: str) -> str:
    """Same technique as inject_grid(): replace whatever is inside
    <div id="area-results">...</div> with SSR-marked static area cards.
    Works whether the div is still empty (first run) or already has SSR
    markers from a previous run."""
    marker_pattern = re.compile(
        rf'(<div id="area-results">){SSR_START}.*?{SSR_END}(</div>)',
        re.DOTALL,
    )
    empty_pattern = re.compile(r'(<div id="area-results">)(</div>)')
    replacement_html = f'{SSR_START}{cards_markup}{SSR_END}'

    if marker_pattern.search(html_text):
        return marker_pattern.sub(lambda m: f'<div id="area-results">{replacement_html}</div>', html_text)
    if empty_pattern.search(html_text):
        return empty_pattern.sub(lambda m: f'<div id="area-results">{replacement_html}</div>', html_text)
    print("    (warning: #area-results div not found in expected form, skipped)")
    return html_text


def _js_str(s: str) -> str:
    """Escape a string for embedding inside a single-quoted JS string literal."""
    return s.replace("\\", "\\\\").replace("'", "\\'")


def js_areas_literal(areas=None) -> str:
    """Re-serialize AREAS as the `const AREAS = [...]` JS array literal, in
    the same shape kawasan.html's renderAreas()/cardHtml() already expect,
    so the inline <script> stays byte-for-byte in sync with the AREAS list
    above -- one source of truth, no hand-editing the JS array anymore."""
    lines = ["const AREAS = ["]
    for a in (AREAS if areas is None else areas):
        parts = [f"slug: '{_js_str(a['slug'])}'"]
        if a.get("page"):
            parts.append(f"page: '{_js_str(a['page'])}'")
        if a.get("href"):
            parts.append(f"href: '{_js_str(a['href'])}'")
        parts += [
            f"name: '{_js_str(a['name'])}'",
            f"region: '{_js_str(a['region'])}'",
        ]
        if a.get("popular"):
            parts.append("popular: true")
        parts.append(f"tag: '{_js_str(a['tag'])}'")
        lines.append("  { " + ", ".join(parts) + " },")
    lines.append("];")
    return "\n".join(lines)


def process_kawasan_page():
    if not KAWASAN_PATH.exists():
        print(f"  skip {KAWASAN_PATH.name}: not found")
        return

    text = KAWASAN_PATH.read_text(encoding="utf-8")

    directory_html = render_area_directory_html()
    text = inject_area_directory(text, directory_html)

    js_pattern = re.compile(r"const AREAS\s*=\s*\[.*?\];", re.DOTALL)
    text, n = js_pattern.subn(lambda m: js_areas_literal(), text, count=1)
    if n == 0:
        print("    (warning: const AREAS array not found in kawasan.html, JS copy not synced)")

    text = kawasan_lang_links(text, is_bm=False)
    KAWASAN_PATH.write_text(text, encoding="utf-8")
    print(f"  {KAWASAN_PATH.name}: {len(AREAS)} areas injected as static HTML across {len([r for r in REGION_ORDER if any(a['region'] == r for a in AREAS)])} regions")
    build_bm_kawasan(text)


# ---------------------------------------------------------------------------
# Homepage "New this week" list (index.html #home-new-units)
#
# The newest active units (by date_added), as short name | price rows. Each
# row links to the unit on its area page (#slug opens its row there), or to
# search.html when no area page carries it. The heading says "New this week"
# only while the newest unit was added in the last 7 days, otherwise "Latest units".
# ---------------------------------------------------------------------------
HOME_NEW_COUNT = 6
_HOME_NEW = re.compile(r'(<div class="nu-wrap" id="home-new-units">)' + SSR_START + r'.*?' + SSR_END + r'(</div>)', re.S)


def _home_new_row(r: dict, page_map: dict) -> str:
    rent = r.get("listing_type") == "rental"
    zone, area = _clean(r.get("zone")), _clean(r.get("area"))
    where = f"{zone}, {area}" if zone and area and area.lower() not in zone.lower() else (zone or area)
    size = _num_text(r.get("size")) if _clean(r.get("size")) else ""
    sub = [where, _bed_text(r.get("bed")), f"{size} sqft" if size else "",
           _clean(r.get("furnishing")) if rent else _clean(r.get("tenure"))]
    slug = to_slug(r.get("project_name"), r.get("bed"), r.get("price"))
    stem = page_map.get(id(r))
    href = (f"area/local/{stem}.html#{slug}" if stem
            else "search.html?q=" + urllib.parse.quote(r.get("project_name") or ""))
    per = "<span>/mo</span>" if rent else ""
    tag = "Rent" if rent else "Sale"
    return (f'<a class="nu-row" href="{html.escape(href, quote=True)}">'
            f'<span class="nu-main"><span class="nu-title"><span class="nu-name">{esc(r.get("project_name"))}</span>'
            f'<span class="nu-sep" aria-hidden="true">|</span><span class="nu-price">{fmt_price(r.get("price"))}{per}</span></span>'
            f'<span class="nu-sub"><span class="nu-tag nu-{tag.lower()}">{tag}</span>{_spans(sub)}</span></span>'
            f'<span class="nu-go" aria-hidden="true">›</span></a>')


def sync_homepage_new_units(all_rows, area_results):
    """Write the newest units into index.html's #home-new-units block."""
    if not HOMEPAGE_PATH.exists():
        return
    import datetime
    # row -> area page; a row on two pages (e.g. Shah Alam + its Setia Alam zone page)
    # goes to the page with fewer listings, i.e. the more specific one
    page_map, page_size = {}, {}
    for stem, groups in area_results.items():
        n = sum(len(g) for g in groups)
        for g in groups:
            for r in g:
                if id(r) not in page_map or n < page_size[id(r)]:
                    page_map[id(r)], page_size[id(r)] = stem, n
    active = [r for r in all_rows
              if r.get("status") in ("-", "", None) and r.get("listing_type") in ("rental", "subsale")]
    newest = sorted(active, key=lambda r: (_date_added(r), _demand(r)), reverse=True)[:HOME_NEW_COUNT]
    week_ago = int((datetime.date.today() - datetime.timedelta(days=7)).strftime("%Y%m%d"))
    title = "New this week" if newest and _date_added(newest[0]) >= week_ago else "Latest units"
    rows_html = "".join(_home_new_row(r, page_map) for r in newest) or '<p class="nu-empty">New units coming soon.</p>'
    block = f'<h2 class="nu-h">{title}</h2><div class="nu-list">{rows_html}</div>'
    text = HOMEPAGE_PATH.read_text(encoding="utf-8")
    if not _HOME_NEW.search(text):
        print("    (warning: #home-new-units not found in index.html, skipped)")
        return
    new_text = _HOME_NEW.sub(lambda m: m.group(1) + SSR_START + block + SSR_END + m.group(2), text, count=1)
    if new_text != text:
        HOMEPAGE_PATH.write_text(new_text, encoding="utf-8")
    print(f"  {HOMEPAGE_PATH.name}: {len(newest)} units in '{title}'")


def sync_homepage_areas():
    """Renders the HOME_AREAS cards into index.html's #home-areas grid, using
    the same area_card_html() as kawasan.html so the two pages always match."""
    if not HOMEPAGE_PATH.exists():
        return
    by_slug = {a["slug"]: a for a in AREAS}
    missing = [s for s in HOME_AREAS if s not in by_slug]
    if missing:
        print(f"    (warning: HOME_AREAS slugs not in AREAS: {', '.join(missing)})")
    # Homepage cards show at most 2 landmarks; kawasan.html keeps the full tag.
    cards = "".join(
        area_card_html({**by_slug[s], "tag": ", ".join(by_slug[s]["tag"].split(", ")[:2])})
        for s in HOME_AREAS if s in by_slug
    )
    text = HOMEPAGE_PATH.read_text(encoding="utf-8")
    pattern = re.compile(rf'<div class="area-grid" id="home-areas">{SSR_START}.*?{SSR_END}</div>', re.DOTALL)
    if not pattern.search(text):
        print("    (warning: #home-areas grid not found in index.html, skipped)")
        return
    new_text = pattern.sub(lambda m: f'<div class="area-grid" id="home-areas">{SSR_START}{cards}{SSR_END}</div>', text)
    if new_text != text:
        HOMEPAGE_PATH.write_text(new_text, encoding="utf-8")
    print(f"  {HOMEPAGE_PATH.name}: {len(HOME_AREAS)} homepage area cards rendered")


def sync_homepage_area_count():
    """Keeps index.html's 'View all N areas we cover' link text in sync with
    len(AREAS). This is the line that drifted stale before (it said 26 while
    AREAS only had 25 entries) -- deriving it from AREAS here means it can't
    go stale again, whatever the count changes to."""
    if not HOMEPAGE_PATH.exists():
        print(f"  skip {HOMEPAGE_PATH.name}: not found")
        return

    text = HOMEPAGE_PATH.read_text(encoding="utf-8")
    pattern = re.compile(r"View all \d+ areas? we cover")
    label = f"View all {len(AREAS)} area{'s' if len(AREAS) != 1 else ''} we cover"
    new_text, n = pattern.subn(label, text)

    if n == 0:
        print("    (warning: 'View all N areas we cover' text not found in index.html, skipped)")
        return
    if new_text == text:
        print(f"  {HOMEPAGE_PATH.name}: area count link already correct ({len(AREAS)})")
        return

    HOMEPAGE_PATH.write_text(new_text, encoding="utf-8")
    print(f"  {HOMEPAGE_PATH.name}: area count link updated to {len(AREAS)}")


SITEMAP_PATH = ROOT / "sitemap.xml"
SITE_BASE = "https://haniproperties.com"

# Core (non-area) pages that always belong in the sitemap.
# path relative to site root, changefreq, priority
CORE_PAGES = [
    ("/", "weekly", "1.0"),
    ("/kawasan.html", "weekly", "0.9"),
    ("/simple.html", "monthly", "0.8"),
    ("/calculator.html", "monthly", "0.8"),
    ("/projects/projects.html", "weekly", "0.8"),
    ("/buying/guide_freehold_vs_leasehold_malaysia.html", "monthly", "0.7"),
    ("/buying/guide_subsale_property_malaysia.html", "monthly", "0.7"),
    ("/rental/guide_rental_deposit_malaysia.html", "monthly", "0.7"),
    ("/commercial.html", "weekly", "0.8"),
    ("/land.html", "weekly", "0.8"),
    ("/lelong.html", "weekly", "0.8"),
    ("/search.html", "monthly", "0.6"),
    ("/request.html", "monthly", "0.5"),
]


def _lastmod(rel_path: str) -> str:
    """YYYY-MM-DD the file was last committed (falls back to mtime, then today)."""
    import datetime
    import subprocess

    fs_path = ROOT / rel_path.lstrip("/")
    if rel_path == "/":
        fs_path = ROOT / "index.html"

    try:
        out = subprocess.run(
            ["git", "log", "-1", "--format=%ad", "--date=short", "--", str(fs_path)],
            cwd=ROOT, capture_output=True, text=True, timeout=5,
        )
        date = out.stdout.strip()
        if date:
            return date
    except Exception:
        pass

    try:
        ts = fs_path.stat().st_mtime
        return datetime.date.fromtimestamp(ts).isoformat()
    except OSError:
        return datetime.date.today().isoformat()


def regenerate_sitemap(area_files, bm_files=()) -> None:
    """Rebuild sitemap.xml from CORE_PAGES + every file currently in area/local/.

    This runs every time the script runs, so any area page added or removed
    from area/local/ is automatically reflected -- no more manual sitemap
    edits, no more drift between the folder and what crawlers are told about.
    Each <url> gets a <lastmod> from the file's on-disk modified date so
    crawlers get a real freshness signal instead of none at all.
    """
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
        "",
        "  <!-- Core pages -->",
    ]
    for path, changefreq, priority in CORE_PAGES:
        lines += [
            "  <url>",
            f"    <loc>{SITE_BASE}{path}</loc>",
            f"    <lastmod>{_lastmod(path)}</lastmod>",
            f"    <changefreq>{changefreq}</changefreq>",
            f"    <priority>{priority}</priority>",
            "  </url>",
        ]

    lines += ["", "  <!-- Area pages (auto-generated from area/local/) -->"]
    for f in sorted(area_files, key=lambda p: p.name):
        rel = f"/area/local/{f.name}"
        lines += [
            "  <url>",
            f"    <loc>{SITE_BASE}{rel}</loc>",
            f"    <lastmod>{_lastmod(rel)}</lastmod>",
            "    <changefreq>weekly</changefreq>",
            "    <priority>0.7</priority>",
            "  </url>",
        ]

    # BM area pages (ms/area/*.html) -- built from bm_content.json
    if bm_files:
        lines += ["", "  <!-- BM area pages (auto-generated from bm_content.json) -->"]
    if bm_files and load_bm_kawasan():
        lines += [
            "  <url>",
            f"    <loc>{BM_KAWASAN_URL}</loc>",
            f"    <lastmod>{_lastmod('/ms/kawasan.html')}</lastmod>",
            "    <changefreq>weekly</changefreq>",
            "    <priority>0.8</priority>",
            "  </url>",
        ]
    for f in sorted(bm_files, key=lambda p: p.name):
        rel = f"/ms/area/{f.name}"
        lines += [
            "  <url>",
            f"    <loc>{SITE_BASE}{rel}</loc>",
            f"    <lastmod>{_lastmod(rel)}</lastmod>",
            "    <changefreq>weekly</changefreq>",
            "    <priority>0.7</priority>",
            "  </url>",
        ]

    # Area guides (guides/*.html) -- picked up automatically like area pages
    guide_files = sorted((ROOT / "guides").glob("*.html"))
    if guide_files:
        lines += ["", "  <!-- Area guides (auto-generated from guides/) -->"]
    for f in guide_files:
        rel = f"/guides/{f.name}"
        lines += [
            "  <url>",
            f"    <loc>{SITE_BASE}{rel}</loc>",
            f"    <lastmod>{_lastmod(rel)}</lastmod>",
            "    <changefreq>monthly</changefreq>",
            "    <priority>0.7</priority>",
            "  </url>",
        ]

    lines += ["", "</urlset>", ""]
    SITEMAP_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"\nsitemap.xml regenerated: {len(CORE_PAGES)} core pages + {len(area_files)} area pages + {len(bm_files)} BM area pages{' + BM kawasan' if bm_files and load_bm_kawasan() else ''} + {len(guide_files)} area guides")


# ---------------------------------------------------------------------------
# Bahasa Malaysia area pages (ms/area/*.html)
#
# Many people search in BM ("rumah sewa shah alam"), and Google prefers pages
# written in the searcher's language. For every area listed in bm_content.json
# the build writes a BM copy of the English area page to ms/area/<same name>,
# with:
#   - BM title, meta description, H1, intro, summary line and FAQ
#   - BM tabs, filters, buttons and card labels (listings data is unchanged)
#   - hreflang tags on BOTH pages, so Google treats them as language versions
#     of each other (not duplicates) and shows each searcher the right one
#   - an "EN | BM" switch at the top of both pages
# ms/area/ sits at the same folder depth as area/local/, so every relative
# link (../../index.html, ../../listings.csv, nearby areas) keeps working.
#
# To add an area: add its entry to bm_content.json and run the build.
# ---------------------------------------------------------------------------

BM_CONTENT_PATH = ROOT / "bm_content.json"
BM_DIR = ROOT / "ms" / "area"
BM_MONTHS = {"Jan": "Jan", "Feb": "Feb", "Mar": "Mac", "Apr": "Apr", "May": "Mei", "Jun": "Jun",
             "Jul": "Jul", "Aug": "Ogo", "Sep": "Sep", "Oct": "Okt", "Nov": "Nov", "Dec": "Dis"}
FURNISHING_BM = {"Fully Furnished": "Perabot Penuh", "Partially Furnished": "Separa Perabot",
                 "Unfurnished": "Tanpa Perabot"}

_BM_CACHE = None


def load_bm_content() -> dict:
    """{slug: entry} from bm_content.json (empty if the file is missing)."""
    global _BM_CACHE
    if _BM_CACHE is None:
        _BM_CACHE = {}
        if BM_CONTENT_PATH.exists():
            import json
            data = json.loads(BM_CONTENT_PATH.read_text(encoding="utf-8"))
            common = data.get("_common", {})
            for k, v in data.items():
                if not k.startswith("_"):
                    v = dict(v)
                    v["faq"] = list(v.get("faq", [])) + [
                        [q.replace("{place}", v["place"]), a.replace("{place}", v["place"])]
                        for q, a in common.get("faq", [])]
                    _BM_CACHE[k] = v
    return _BM_CACHE


def en_url(slug: str) -> str:
    return f"{SITE_BASE}/area/local/{slug}.html"


def bm_url(slug: str) -> str:
    return f"{SITE_BASE}/ms/area/{slug}.html"


HREFLANG_RE = re.compile(r"\s*<!--HREFLANG_START-->.*?<!--HREFLANG_END-->", re.S)
LANGSW_RE = re.compile(r"\s*<!--LANG_START-->.*?<!--LANG_END-->", re.S)
_SW_STYLE = ("margin:0 auto 12px;font-size:12px;font-weight:700;letter-spacing:.06em;"
             "color:rgba(255,255,255,.45)")
_SW_ON = "color:#fff"
_SW_LINK = "color:rgba(255,255,255,.7);text-decoration:underline;text-underline-offset:3px"


def set_lang_links(text: str, slug: str, is_bm: bool) -> str:
    """Add (or refresh) the hreflang tags and the EN | BM switch. On an English
    page they're only added when a BM version exists; otherwise removed."""
    text = HREFLANG_RE.sub("", text)
    text = LANGSW_RE.sub("", text)
    if slug not in load_bm_content():
        return text
    tags = (f'\n  <!--HREFLANG_START--><link rel="alternate" hreflang="en" href="{en_url(slug)}" />'
            f'<link rel="alternate" hreflang="ms" href="{bm_url(slug)}" />'
            f'<link rel="alternate" hreflang="x-default" href="{en_url(slug)}" /><!--HREFLANG_END-->')
    text = re.sub(r'(<link\b[^>]*\brel="canonical"[^>]*>)', lambda m: m.group(1) + tags, text, count=1)
    if is_bm:
        sw = (f'<a href="/area/local/{slug}.html" hreflang="en" lang="en" style="{_SW_LINK}">EN</a>'
              f' &nbsp;|&nbsp; <span style="{_SW_ON}" aria-current="page">BM</span>')
    else:
        sw = (f'<span style="{_SW_ON}" aria-current="page">EN</span> &nbsp;|&nbsp; '
              f'<a href="/ms/area/{slug}.html" hreflang="ms" lang="ms" style="{_SW_LINK}">BM</a>')
    block = f'\n  <!--LANG_START--><div class="lang-switch" style="{_SW_STYLE}">{sw}</div><!--LANG_END-->'
    return text.replace('<section class="hero">', '<section class="hero">' + block, 1)


# --- BM summary line (same facts as area_summary, in BM) --------------------

TYPE_BM = {
    "condominium": "kondominium", "condo": "kondominium",
    "apartment": "apartmen", "apartment (low cost)": "apartmen kos rendah",
    "service residence": "servis residensi", "serviced residence": "servis residensi",
    "service apartment": "servis residensi", "serviced apartment": "servis residensi",
    "terrace": "rumah teres", "townhouse": "townhouse", "cluster": "rumah kluster",
    "semi d": "semi-D", "semi-d": "semi-D", "bungalow": "banglo",
    "flat": "flat", "studio": "studio", "penthouse": "penthouse", "duplex": "dupleks",
    "soho": "unit SOHO", "sofo": "unit SOFO", "sovo": "unit SOVO",
    "commercial": "unit komersial", "shop lot": "lot kedai", "shoplot": "lot kedai",
    "office": "pejabat", "land": "tanah",
}


def _join_bm(items):
    items = list(items)
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " dan " + items[-1]


def _price_range_bm(rows, suffix=""):
    prices = sorted(p for p in (_num_price(r) for r in rows) if p)
    if not prices:
        return ""
    lo, hi = prices[0], prices[-1]
    if lo == hi:
        return f"pada RM {int(lo):,}{suffix}"
    return f"dari RM {int(lo):,} hingga RM {int(hi):,}{suffix}"


def _type_phrase_bm(rows, with_beds=False):
    counts = {}
    for r in rows:
        t = (r.get("type") or "").strip()
        if not t or t == "-":
            continue
        word = TYPE_BM.get(t.lower(), t)
        counts[word] = counts.get(word, 0) + 1
    typed = sum(counts.values())
    top = sorted(counts, key=lambda k: -counts[k])
    bed = ""
    if with_beds:
        beds = {}
        for r in rows:
            b = (r.get("bed") or "").strip()
            if b.isdigit() and int(b) > 0:
                beds[b] = beds.get(b, 0) + 1
        if beds:
            b, n = max(beds.items(), key=lambda kv: kv[1])
            if n / len(rows) >= 0.6:
                bed = f"{b} bilik"
    if not top:
        return f"kebanyakannya unit {bed}" if bed else ""
    if len(top) == 1 or sum(counts[k] for k in top[:2]) / typed >= 0.6:
        return "kebanyakannya " + _join_bm(top[:2]) + (f" {bed}" if bed else "")
    return "gabungan " + _join_bm(top[:3]) + (f", kebanyakannya {bed}" if bed else "")


def _segment_bm(rows, verb, unit_word, suffix, with_beds):
    if not rows:
        return ""
    n = len(rows)
    head = f"{n} {unit_word} {verb}" if unit_word else f"{n} {verb}"
    homes = [r for r in rows if _is_home(r)]
    if homes and len(homes) < n:
        price = _price_range_bm(homes, suffix)
        types = _type_phrase_bm(homes, with_beds)
        out = head + (f", dengan rumah {price}" if price else "")
        return out + (f", {types}" if types else "") + "."
    price = _price_range_bm(rows, suffix)
    types = _type_phrase_bm(rows, with_beds)
    out = head + (f" {price}" if price else "")
    return out + (f", {types}" if types else "") + "."


def area_summary_bm(place, units, subsales) -> str:
    total = len(units) + len(subsales)
    if not total:
        return (f"Tiada iklan di {place} buat masa ini. WhatsApp Hani untuk cari "
                f"unit yang belum disenaraikan.")
    parts = [f"{total} iklan aktif di {place}."]
    parts.append(_segment_bm(units, "untuk disewa", "", " sebulan", True))
    parts.append(_segment_bm(subsales, "untuk dijual", "", "", False))
    names, seen = [], {place.lower()}
    for r in units + subsales:
        nm = re.sub(r"\s*\([^)]*\)\s*$", "", " ".join((r.get("project_name") or "").split()))
        if nm and nm.lower() not in seen:
            seen.add(nm.lower())
            names.append(nm)
    if len(names) >= 2:
        parts.append(f"Antara bangunan yang disenaraikan: {_join_bm(names[:4])}.")
    return " ".join(p for p in parts if p)


# --- Fixed UI wording: English -> BM ----------------------------------------
# Exact text swaps on the page (visible labels, filter options, card labels
# and the page's own JavaScript). Option values stay English so the filters
# still match listings.csv.
BM_UI = [
    # nav, hero, tabs
    ('>Home</a>', '>Utama</a>'),
    ('>Calculator</a>', '>Kalkulator</a>'),
    ("Can't Find It? Let Us Help", "Tak Jumpa? Kami Bantu Carikan"),
    ('>Browse units ↓</a>', '>Lihat unit ↓</a>'),
    ('✅ No registration needed — tap WhatsApp on any unit.', '✅ Tak perlu daftar — tekan WhatsApp pada mana-mana unit.'),
    ('>For Rent</button>', '>Sewa</button>'),
    ('>For Sale</button>', '>Jual</button>'),
    ('>Rooms</button>', '>Bilik</button>'),
    ('<div class="prop-choice-label">Property type</div>', '<div class="prop-choice-label">Jenis hartanah</div>'),
    ('<span>All</span>', '<span>Semua</span>'),
    ('<span>Residential</span>', '<span>Kediaman</span>'),
    ('<span>Commercial</span>', '<span>Komersial</span>'),
    ('<span>Land</span>', '<span>Tanah</span>'),
    # filters
    ('<div class="filter-label">Search</div>', '<div class="filter-label">Cari</div>'),
    ('placeholder="Project, seksyen, LRT, UiTM…"', 'placeholder="Projek, seksyen, LRT, UiTM…"'),
    ('aria-label="Search listings in this area"', 'aria-label="Cari iklan di kawasan ini"'),
    ('<div class="filter-label">Furnishing</div>', '<div class="filter-label">Perabot</div>'),
    ('<div class="filter-label">Type</div>', '<div class="filter-label">Jenis</div>'),
    ('<div class="filter-label">Bedrooms</div>', '<div class="filter-label">Bilik Tidur</div>'),
    ('<div class="filter-label">Room Type</div>', '<div class="filter-label">Jenis Bilik</div>'),
    ('<div class="filter-label">Max Price</div>', '<div class="filter-label">Harga Maksimum</div>'),
    ('<div class="filter-label">Max Instalment</div>', '<div class="filter-label">Ansuran Maksimum</div>'),
    ('<div class="filter-label">Tenure</div>', '<div class="filter-label">Pegangan</div>'),
    ('<option value="">All</option>', '<option value="">Semua</option>'),
    ('<option value="">Any</option>', '<option value="">Tiada had</option>'),
    ('<option>Fully Furnished</option>', '<option value="Fully Furnished">Perabot Penuh</option>'),
    ('<option>Partially Furnished</option>', '<option value="Partially Furnished">Separa Perabot</option>'),
    ('<option>Unfurnished</option>', '<option value="Unfurnished">Tanpa Perabot</option>'),
    ('<option>Freehold</option>', '<option value="Freehold">Pegangan Bebas (Freehold)</option>'),
    ('<option>Leasehold</option>', '<option value="Leasehold">Pajakan (Leasehold)</option>'),
    ('/mo</option>', '/bulan</option>'),
    ('/mo`', '/bulan`'),
    ('>Reset</button>', '>Set Semula</button>'),
    ('⚠️ Est. instalment based on 90% loan, 35-year tenure, 4.5% interest rate. Actual amount may vary depending on bank and eligibility.',
     '⚠️ Anggaran ansuran berdasarkan pinjaman 90%, tempoh 35 tahun dan kadar faedah 4.5%. Jumlah sebenar bergantung pada bank dan kelayakan anda.'),
    ('alt="Unit Rentals"', 'alt="Rumah sewa"'),
    ('alt="Room Rentals"', 'alt="Bilik sewa"'),
    ('alt="Subsales"', 'alt="Rumah dijual"'),
    # unit rows (ROW_TXT is the JS wording; swap it before the plain-text swaps)
    ("const ROW_TXT = { bed: 'bed', bath: 'bath', moveIn: 'Move-in: ', est: 'Est. RM ', inst: '/mo instalment', near: 'Near:', mo: '/mo', wa: '💬 WhatsApp for more pictures/info' };",
     "const ROW_TXT = { bed: 'bilik', bath: 'bilik air', moveIn: 'Masuk: ', est: 'Anggaran RM ', inst: '/bulan ansuran', near: 'Berhampiran:', mo: '/bulan', wa: '💬 WhatsApp untuk lebih gambar & info' };"),
    ('Tap a unit for details and WhatsApp.', 'Tekan unit untuk maklumat dan WhatsApp.'),
    ('💬 WhatsApp for more pictures/info', '💬 WhatsApp untuk lebih gambar & info'),
    ('Search &amp; filter units', 'Cari &amp; tapis unit'),
    ('aria-label="Close">✕</button>', 'aria-label="Tutup">✕</button>'),
    ('<span class="fs-done-label">Show</span>', '<span class="fs-done-label">Tunjuk</span>'),
    ('<b>Near:</b>', '<b>Berhampiran:</b>'),
    ('<span>/mo</span>', '<span>/bulan</span>'),
    # cards (static HTML and the JS that redraws them)
    ('>Unit Rental</span>', '>Sewa Unit</span>'),
    ('>Room Rental</span>', '>Sewa Bilik</span>'),
    ('<span> / month</span>', '<span> / bulan</span>'),
    ('💬 Enquire on WhatsApp', '💬 Tanya di WhatsApp'),
    ('\U0001F5D3 Move-in: ', '\U0001F5D3 Masuk: '),
    ('${r.bed} bed', '${r.bed} bilik'),
    ('${r.bath} bath', '${r.bath} bilik air'),
    ('">Est. <strong', '">Anggaran <strong'),
    ('</strong>/mo instalment</div>', '</strong>/bulan ansuran</div>'),
    ('${r.furnishing}</span>', '${FURNISHING_BM[r.furnishing] || r.furnishing}</span>'),
    ("Hi Hani, I'm interested in the subsale unit at ${r.project_name}",
     "Hai Hani, saya berminat dengan unit dijual di ${r.project_name}"),
    ("Hi Hani, I'm interested in a room at ${r.project_name}", "Hai Hani, saya berminat dengan bilik di ${r.project_name}"),
    ("Hi Hani, I'm interested in ${r.project_name}", "Hai Hani, saya berminat dengan ${r.project_name}"),
    # counts, empty states, errors
    ("${fu.length} listing${fu.length !== 1 ? 's' : ''}", "${fu.length} iklan"),
    ("${fs.length} listing${fs.length !== 1 ? 's' : ''}", "${fs.length} iklan"),
    ("${fr.length} listing${fr.length !== 1 ? 's' : ''}", "${fr.length} iklan"),
    ("'No unit rentals match your filters.'", "'Tiada rumah sewa yang sepadan dengan pilihan anda.'"),
    ("'No room rentals match your filters.'", "'Tiada bilik sewa yang sepadan dengan pilihan anda.'"),
    ("'No subsale listings match your filters.'", "'Tiada rumah dijual yang sepadan dengan pilihan anda.'"),
    ("No unit rentals available right now.", "Tiada rumah sewa buat masa ini."),
    ("No room rentals available right now.", "Tiada bilik sewa buat masa ini."),
    ("No subsale listings available right now.", "Tiada rumah dijual buat masa ini."),
    ('Nothing for "${escHtml(q)}" in ', 'Tiada hasil untuk "${escHtml(q)}" di '),
    ("'this area'", "'kawasan ini'"),
    ('Search all areas →', 'Cari semua kawasan →'),
    ('Tell us what you need', 'Beritahu kami apa yang anda cari'),
    ("'Unable to load listings. Please try again.'", "'Tidak dapat memuatkan iklan. Sila cuba lagi.'"),
    # bottom of page
    ("<h2>Don't see what you need?</h2>", "<h2>Tak jumpa yang anda cari?</h2>"),
    ('>Nearby Areas</span>', '>Kawasan Berdekatan</span>'),
    ('aria-label="Chat on WhatsApp"', 'aria-label="Sembang di WhatsApp"'),
    ('?text=Hi%20Hani%2C%20can%20you%20help%20me%3F"', '?text=Hai%20Hani%2C%20boleh%20bantu%20saya%3F"'),
]


def _json_ld_blocks(text):
    return list(re.finditer(r'(<script type="application/ld\+json">\s*)(.*?)(\s*</script>)', text, re.S))


def bm_page_text(en_text: str, slug: str, c: dict, summary: str) -> str:
    import json
    from urllib.parse import quote
    t = EN_FAQ_RE.sub("", en_text)
    place = c["place"]
    E = esc  # html-escape BM text going into the page

    # language + URLs
    t = t.replace('<html lang="en">', '<html lang="ms">', 1)
    t = t.replace('content="en_MY"', 'content="ms_MY"')
    t = re.sub(r'(<link\b[^>]*\brel="canonical"[^>]*\bhref=")[^"]*(")', rf'\g<1>{bm_url(slug)}\g<2>', t)
    t = re.sub(r'(<meta\b[^>]*\bproperty="og:url"[^>]*\bcontent=")[^"]*(")', rf'\g<1>{bm_url(slug)}\g<2>', t)

    # title + descriptions
    t = re.sub(r"<title>.*?</title>", lambda m: f"<title>{E(c['title'])}</title>", t, count=1, flags=re.S)
    for attr in ('name="description"', 'property="og:description"', 'name="twitter:description"'):
        t = re.sub(rf'(<meta {attr} content=")[^"]*(")', lambda m: m.group(1) + E(c["description"]) + m.group(2), t)
    for attr in ('property="og:title"', 'name="twitter:title"'):
        t = re.sub(rf'(<meta {attr} content=")[^"]*(")', lambda m: m.group(1) + E(c["title"]) + m.group(2), t)

    # structured data
    for m in reversed(_json_ld_blocks(t)):
        try:
            d = json.loads(m.group(2))
        except ValueError:
            continue
        if d.get("@type") == "FAQPage":
            d["inLanguage"] = "ms"
            d["mainEntity"] = [{"@type": "Question", "name": q,
                                "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in c["faq"]]
        elif "@graph" in d:
            for node in d["@graph"]:
                ty = node.get("@type")
                if ty == "CollectionPage":
                    node["@id"] = bm_url(slug) + "#page"
                    node["url"] = bm_url(slug)
                    node["name"] = c["h1"]
                    node["inLanguage"] = "ms"
                elif isinstance(ty, list) and "RealEstateAgent" in ty:
                    node["@id"] = bm_url(slug) + "#business"
                    node["url"] = bm_url(slug)
                    node["description"] = c["schema_description"]
                elif ty == "BreadcrumbList":
                    for it in node.get("itemListElement", []):
                        if it.get("name") in ("Areas", "Kawasan"):
                            it["name"] = "Kawasan"
                            if load_bm_kawasan():
                                it["item"] = BM_KAWASAN_URL
                        if it.get("item") == en_url(slug):
                            it["item"] = bm_url(slug)
        else:
            continue
        new = json.dumps(d, ensure_ascii=False)
        t = t[:m.start(2)] + new + t[m.end(2):]

    # hero
    t = re.sub(r"<h1>.*?</h1>", lambda m: f"<h1>{E(c['h1'])}</h1>", t, count=1, flags=re.S)
    t = re.sub(r'<p class="hero-desc">.*?</p>', lambda m: f'<p class="hero-desc">{E(c["intro"])}</p>',
               t, count=1, flags=re.S)
    t = SUMMARY_P.sub(lambda m: m.group(1) + E(summary) + m.group(2), t, count=1)

    def stamp(m):
        d, mon, y = m.group(1), m.group(2), m.group(3)
        return f"Dikemas kini setiap minggu · Kemas kini terakhir: {d} {BM_MONTHS.get(mon, mon)} {y}"
    t = re.sub(r"Updated weekly · Last updated: (\d+) ([A-Za-z]{3}) (\d{4})", stamp, t)
    t = re.sub(r"(📍 )(.*?) area overview →", r"\1Panduan kawasan \2 →", t)

    t = t.replace("&nbsp;·&nbsp; City Centre</div>", "&nbsp;·&nbsp; Pusat Bandar</div>")

    # breadcrumb label
    t = t.replace('kawasan.html">Areas</a>', 'kawasan.html">Kawasan</a>')
    if load_bm_kawasan():
        t = t.replace('href="../../kawasan.html">Kawasan</a>', 'href="../kawasan.html">Kawasan</a>')

    # CTA band
    t = re.sub(r"<p>Listings move fast\. WhatsApp Hani directly for the latest available units in .*?\.</p>",
               lambda m: f"<p>Unit cepat bertukar tangan. WhatsApp Hani terus untuk unit terkini di {E(place)}.</p>", t)
    msg = quote(f"Hai Hani, saya sedang mencari hartanah di {place}.")
    t = re.sub(r'(<div class="cta-band">.*?<a href="https://wa\.me/60125459182\?text=)[^"]*(")',
               lambda m: m.group(1) + msg + m.group(2), t, count=1, flags=re.S)

    # the JS fallback summary line (only shown if the build summary is empty)
    t = re.sub(r"`\$\{totalListings\} current listing\$\{totalListings !== 1 \? 's' : ''\} in (.*?) — for rent and for sale\.`",
               lambda m: f"`${{totalListings}} iklan semasa di {place} — untuk disewa dan dijual.`", t)

    # fixed UI wording
    for old, new in BM_UI:
        t = t.replace(old, new)
    for en, bm in FURNISHING_BM.items():
        t = t.replace(f'<span class="pill">{en}</span>', f'<span class="pill">{bm}</span>')
    # unit rows (static copy): each detail is its own <span>
    for en, bm in FURNISHING_BM.items():
        t = t.replace(f'<span>{en}</span>', f'<span>{bm}</span>')
    t = re.sub(r"<span>(\d+) bed</span>", r"<span>\1 bilik</span>", t)
    t = re.sub(r"<span>(\d+) bath</span>", r"<span>\1 bilik air</span>", t)
    t = t.replace("<span>Move-in: ", "<span>Masuk: ")
    t = re.sub(r"<span>Est\. RM ([\d,]+)/mo instalment</span>", r"<span>Anggaran RM \1/bulan ansuran</span>", t)
    t = re.sub(r"(🛏 [^<]*?) bed<", r"\1 bilik<", t)
    t = re.sub(r"(🚿 [^<]*?) bath<", r"\1 bilik air<", t)
    t = t.replace("const WA_BASE =",
                  "const FURNISHING_BM = " + json.dumps(FURNISHING_BM, ensure_ascii=False) + ";\nconst WA_BASE =", 1)

    # lightbox.js / search.js show BM labels on BM pages; new version tags so
    # browsers holding the older copy fetch the updated file
    t = re.sub(r"/lightbox\.js\?v=\w+", f"/lightbox.js?v={LIGHTBOX_VER}", t)
    t = t.replace('src="/search.js"', 'src="/search.js?v=20261103"')

    # links to other area pages: BM page if it exists, else the English one
    bm_slugs = set(load_bm_content())
    t = re.sub(r'href="([a-z0-9-]+)\.html"',
               lambda m: m.group(0) if m.group(1) in bm_slugs else f'href="../../area/local/{m.group(1)}.html"', t)

    # visible FAQ (same Q&A as the schema), just above the WhatsApp band
    items = "".join(
        f'<details style="border-bottom:1px solid #e3ddd0;padding:12px 0">'
        f'<summary style="cursor:pointer;font-weight:700;color:#1B4D35;font-size:15px">{E(q)}</summary>'
        f'<p style="margin:8px 0 0;color:#4a4540;font-size:14px;line-height:1.6">{E(a)}</p></details>'
        for q, a in c["faq"])
    faq = (f'<!--BM_FAQ_START--><section class="bm-faq" style="margin:32px 0 8px">'
           f'<h2 style="font-family:Lora,serif;color:#1B4D35;font-size:22px;margin:0 0 6px">'
           f'Soalan Lazim: Hartanah di {E(place)}</h2>{items}</section><!--BM_FAQ_END-->\n  ')
    t = t.replace('<div class="cta-band">', faq + '<div class="cta-band">', 1)

    return set_lang_links(t, slug, is_bm=True)


def build_bm_pages(area_results) -> list:
    """Write ms/area/<slug>.html for every area in bm_content.json.
    area_results: {slug: (units, subsales)} from the English build."""
    content = load_bm_content()
    if not content:
        return []
    BM_DIR.mkdir(parents=True, exist_ok=True)
    written = []
    print(f"\nBuilding {len(content)} BM area pages (ms/area/)...")
    for slug, c in content.items():
        en_path = AREA_DIR / f"{slug}.html"
        if not en_path.exists() or slug not in area_results:
            print(f"  skip {slug}: no English page area/local/{slug}.html")
            continue
        units, subsales = area_results[slug]
        text = bm_page_text(en_path.read_text(encoding="utf-8"), slug, c,
                            area_summary_bm(c["place"], units, subsales))
        out = BM_DIR / f"{slug}.html"
        old = out.read_text(encoding="utf-8") if out.exists() else None
        if text != old:
            out.write_text(text, encoding="utf-8")
        print(f"  ms/area/{slug}.html: {'updated' if text != old else 'no change'}")
        written.append(out)
    # remove BM pages whose entry was taken out of bm_content.json
    for f in BM_DIR.glob("*.html"):
        if f.stem not in content:
            f.unlink()
            print(f"  removed ms/area/{f.name} (not in bm_content.json)")
    return written


# ---------------------------------------------------------------------------
# Bahasa Malaysia area directory (ms/kawasan.html)
#
# Built from the finished English kawasan.html, with the wording from the
# "_kawasan" entry in bm_content.json. Each card links to the area's BM page
# (or the English one if that area has no BM page yet). Both directories get
# hreflang tags and an EN | BM switch, like the area pages.
# ---------------------------------------------------------------------------

BM_KAWASAN_PATH = ROOT / "ms" / "kawasan.html"
BM_KAWASAN_URL = f"{SITE_BASE}/ms/kawasan.html"
EN_KAWASAN_URL = f"{SITE_BASE}/kawasan.html"


def load_bm_kawasan() -> dict:
    """The "_kawasan" entry of bm_content.json (empty if missing)."""
    if not BM_CONTENT_PATH.exists():
        return {}
    import json
    return json.loads(BM_CONTENT_PATH.read_text(encoding="utf-8")).get("_kawasan") or {}


def kawasan_lang_links(text: str, is_bm: bool) -> str:
    text = HREFLANG_RE.sub("", text)
    text = LANGSW_RE.sub("", text)
    if not load_bm_kawasan():
        return text
    tags = (f'\n<!--HREFLANG_START--><link rel="alternate" hreflang="en" href="{EN_KAWASAN_URL}" />'
            f'<link rel="alternate" hreflang="ms" href="{BM_KAWASAN_URL}" />'
            f'<link rel="alternate" hreflang="x-default" href="{EN_KAWASAN_URL}" /><!--HREFLANG_END-->')
    text = re.sub(r'(<link\b[^>]*\brel="canonical"[^>]*>)', lambda m: m.group(1) + tags, text, count=1)
    if is_bm:
        sw = (f'<a href="/kawasan.html" hreflang="en" lang="en" style="{_SW_LINK}">EN</a>'
              f' &nbsp;|&nbsp; <span style="{_SW_ON}" aria-current="page">BM</span>')
    else:
        sw = (f'<span style="{_SW_ON}" aria-current="page">EN</span> &nbsp;|&nbsp; '
              f'<a href="/ms/kawasan.html" hreflang="ms" lang="ms" style="{_SW_LINK}">BM</a>')
    block = f'\n    <!--LANG_START--><div class="lang-switch" style="{_SW_STYLE}">{sw}</div><!--LANG_END-->'
    return text.replace('<section class="area-hero">', '<section class="area-hero">' + block, 1)


def bm_kawasan_text(en_text: str, k: dict) -> str:
    import json
    E = esc
    t = en_text
    misses = []

    def sub(pattern, repl, flags=0):
        nonlocal t
        t, n = re.subn(pattern, repl, t, count=1, flags=flags)
        if not n:
            misses.append(pattern[:50])

    def swap(old, new):
        nonlocal t
        if old not in t:
            misses.append(old[:50])
        t = t.replace(old, new)

    # language, URLs, meta
    swap('<html lang="en">', '<html lang="ms">')
    swap('content="en_MY"', 'content="ms_MY"')
    sub(r'(<link\b[^>]*\brel="canonical"[^>]*\bhref=")[^"]*(")', rf'\g<1>{BM_KAWASAN_URL}\g<2>')
    sub(r'(<meta\b[^>]*\bproperty="og:url"[^>]*\bcontent=")[^"]*(")', rf'\g<1>{BM_KAWASAN_URL}\g<2>')
    sub(r"<title>.*?</title>", lambda m: f"<title>{E(k['title'])}</title>", re.S)
    sub(r'(<meta name="description" content=")[^"]*(")', lambda m: m.group(1) + E(k["description"]) + m.group(2))
    sub(r'(<meta property="og:title" content=")[^"]*(")', lambda m: m.group(1) + E(k["title"]) + m.group(2))
    sub(r'(<meta property="og:description" content=")[^"]*(")',
        lambda m: m.group(1) + E(k.get("og_description") or k["description"]) + m.group(2))

    # structured data
    for m in reversed(_json_ld_blocks(t)):
        try:
            d = json.loads(m.group(2))
        except ValueError:
            continue
        for node in d.get("@graph", []):
            if node.get("@type") == "CollectionPage":
                node["@id"] = BM_KAWASAN_URL + "#webpage"
                node["url"] = BM_KAWASAN_URL
                node["name"] = k["title"].split(" | ")[0]
                node["inLanguage"] = "ms"
            elif node.get("@type") == "BreadcrumbList":
                for it in node.get("itemListElement", []):
                    if it.get("item") == EN_KAWASAN_URL:
                        it["name"] = "Kawasan"
                        it["item"] = BM_KAWASAN_URL
        t = t[:m.start(2)] + json.dumps(d, ensure_ascii=False, indent=2) + t[m.end(2):]

    # nav (relative links in a page one folder down)
    swap('>Projects</a>', '>Projek</a>')
    swap('>Calculator</a>', '>Kalkulator</a>')

    # hero, breadcrumb, CTA
    sub(r'<div class="area-hero-eyebrow">.*?</div>', lambda m: f'<div class="area-hero-eyebrow">{E(k["eyebrow"])}</div>', re.S)
    sub(r'(<section class="area-hero">.*?)<h1>.*?</h1>', lambda m: m.group(1) + f'<h1>{E(k["h1"])}</h1>', re.S)
    sub(r'<p class="area-hero-desc">.*?</p>', lambda m: f'<p class="area-hero-desc">{E(k["intro"])}</p>', re.S)
    sub(r'(<span>›</span>\s*)Areas(\s*</div>)', r'\g<1>Kawasan\g<2>')
    sub(r"(<div class=\"cta-band\">\s*<h2>).*?(</h2>\s*<p>).*?(</p>\s*<a href=\")request\.html(\">).*?(</a>)",
        lambda m: (m.group(1) + E(k["cta_title"]) + m.group(2) + E(k["cta_text"]) + m.group(3)
                   + "/request.html" + m.group(4) + E(k["cta_button"]) + m.group(5)), re.S)

    # footer + floating WhatsApp button
    swap('Property in Selangor, KL &amp; Negeri Sembilan', 'Hartanah di Selangor, KL &amp; Negeri Sembilan')
    swap('aria-label="Chat on WhatsApp"', 'aria-label="Sembang di WhatsApp"')
    swap('?text=Hi%20Hani%2C%20can%20you%20help%20me%3F"', '?text=Hai%20Hani%2C%20boleh%20bantu%20saya%3F"')

    # area cards: BM landmarks + links to BM pages (static HTML and the JS copy)
    bm_slugs = set(load_bm_content())
    tags = k.get("tags", {})
    areas = []
    for a in AREAS:
        page = a.get("page") or a["slug"]
        href = f"/ms/area/{page}.html" if page in bm_slugs else f"/area/local/{page}.html"
        areas.append({**a, "tag": tags.get(a["slug"], a["tag"]), "href": href})
    t = inject_area_directory(t, render_area_directory_html(areas, bm=True))
    sub(r"const AREAS\s*=\s*\[.*?\];", lambda m: js_areas_literal(areas), re.S)
    swap('href="area/local/${a.page || a.slug}.html"', 'href="${a.href}"')
    swap("area${items.length > 1 ? 's' : ''}", "kawasan")

    if misses:
        print("    (warning: ms/kawasan.html -- not found in kawasan.html, left in English: "
              + "; ".join(misses) + ")")
    return kawasan_lang_links(t, is_bm=True)


def build_bm_kawasan(en_text: str):
    k = load_bm_kawasan()
    if not k:
        return
    text = bm_kawasan_text(en_text, k)
    BM_KAWASAN_PATH.parent.mkdir(parents=True, exist_ok=True)
    old = BM_KAWASAN_PATH.read_text(encoding="utf-8") if BM_KAWASAN_PATH.exists() else None
    if text != old:
        BM_KAWASAN_PATH.write_text(text, encoding="utf-8")
    print(f"  ms/kawasan.html: {'updated' if text != old else 'no change'}")


# ---------------------------------------------------------------------------
# Commercial page (commercial.html) and Land page (land.html)
#
# Site-wide pages for every commercial and land listing, so these units are
# findable from the homepage (they are thin per area). Classified the same way
# as the Residential / Commercial / Land tabs on area pages and search.html
# (propClass() in their JS), so the counts always agree.
# ---------------------------------------------------------------------------
COMMERCIAL_PATH = ROOT / "commercial.html"
LAND_PATH = ROOT / "land.html"
COMMERCIAL_TYPE = re.compile(
    r"\b(commercial|shop ?lot|shop ?unit|shop ?office|shophouse|office|retail|"
    r"factory|warehouse|industrial|kedai|gudang)\b", re.I)
AGRI_TYPE = re.compile(r"agri|pertanian|kebun|orchard|farm", re.I)


def prop_class(r) -> str:
    c = (r.get("category") or "").strip().lower()
    if c in ("residential", "commercial", "land"):
        return c
    if is_land(r):
        return "land"
    if COMMERCIAL_TYPE.search(r.get("type") or ""):
        return "commercial"
    return "residential"


def _has(v) -> bool:
    s = str(v or "").strip()
    return bool(s) and s != "-"


def lc_card(r: dict) -> str:
    """Row for the Commercial and Land pages: the same text-row markup as the
    area pages (unit_row), minus bedrooms and the instalment line, which don't
    apply to shops or land. Shows the area too, since these pages mix areas."""
    rent = r.get("listing_type") == "rental"
    where = ", ".join(_clean(x) for x in (r.get("zone"), r.get("area")) if _clean(x))
    size = _num_text(r.get("size")) if _clean(r.get("size")) else ""
    sub = [where, f"{size} sqft" if size else "",
           _clean(r.get("furnishing")) if rent else _clean(r.get("tenure"))]
    more = [_clean(r.get("type"))]
    if rent:
        more += [_clean(r.get("parking/floor")),
                 "Move-in: " + (_clean(r.get("move_in_date")) or "TBC")]
    ref = post_ref(r.get("code"), r.get("source_link"))
    fallback = f"Hi Hani, I'm interested in {r.get('project_name')}, {r.get('zone')}."
    anchors = (f'<div class="card-anchors"><b>Near:</b> {esc(r.get("anchors"))}</div>'
               if _clean(r.get("anchors")) else "")
    per = "<span>/mo</span>" if rent else ""
    return (
        f'<div class="card" id="{to_slug(r.get("project_name"), r.get("size"), r.get("price"))}">'
        f'<button type="button" class="row-head" aria-expanded="false" onclick="toggleRow(this)">'
        f'<span class="row-main"><span class="row-title"><span class="card-name">{esc(r.get("project_name"))}</span>'
        f'<span class="row-sep" aria-hidden="true">|</span>'
        f'<span class="card-price">{fmt_price(r.get("price"))}{per}</span></span>'
        f'<span class="card-zone">{_spans(sub)}</span></span>'
        f'<svg class="chev" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>'
        f'</button>'
        f'<div class="row-more">{pics_div(r)}'
        f'<div class="row-specs"><span class="bits">{_spans(more)}</span>'
        + (f'<span class="badge-coa">{esc(ref)}</span>' if ref else "")
        + f'</div>{anchors}'
        f'<a href="{html.escape(wa_with_ref(r, fallback), quote=True)}" class="card-cta" target="_blank" '
        f'rel="noopener noreferrer">{WA_ROW_TEXT}</a>'
        f'</div></div>'
    )


def _rng(rows, suffix=""):
    r = _price_range(rows, suffix)
    return " " + r if r else ""


def _n(rows, one, many):
    return f"{len(rows)} {one if len(rows) == 1 else many}"


def _areas(rows):
    n = len({r.get("area") for r in rows})
    return f"{n} area{'s' if n != 1 else ''}"


# Commercial / Land pages: same row CSS as the area pages, plus a tiny script
# for opening rows (these pages have no other listing JS).
ROWS_TOGGLE_JS = """<script>/*ROWS_TOGGLE_START*/
/* Open/close a unit row. Written by build_static_listings.py -- edit it there. */
function toggleRow(btn) {
  const card = btn.closest('.card');
  const open = card.classList.toggle('open');
  btn.setAttribute('aria-expanded', open ? 'true' : 'false');
  if (open && window.UnitPics) UnitPics.fill(card);
}
/*ROWS_TOGGLE_END*/</script>"""
_LC_OLD_CSS = re.compile(
    r"\.listing-grid\{display:grid;grid-template-columns:repeat\(auto-fill,minmax\(280px,1fr\)\).*?"
    r"\.card-body \.card-pills \.pill-size\{display:inline-block\}", re.S)
_LC_OLD_CSS_MOBILE = re.compile(
    r"      \.listing-grid\{grid-template-columns:repeat\(3,1fr\);gap:8px\}\n.*?"
    r"\.card-body \.card-pills \.pill-size\{font-size:8px;padding:2px 6px\}\n", re.S)
_ROWS_TOGGLE_BLOCK = re.compile(r"<script>/\*ROWS_TOGGLE_START\*/.*?/\*ROWS_TOGGLE_END\*/</script>", re.S)


def apply_lc_row_layout(text: str, name: str, grid_ids) -> str:
    """Template housekeeping for commercial.html / land.html: text rows instead
    of photo cards. Safe to re-run."""
    text = re.sub(r'[ \t]*<link rel="stylesheet" href="/lightbox\.css[^"]*">\n?', "", text)
    text = re.sub(r'<script src="/lightbox\.js[^"]*"></script>\n?', "", text)
    if not _ROWS_CSS_BLOCK.search(text):
        text = _LC_OLD_CSS_MOBILE.sub("", text, count=1)
    if _ROWS_CSS_BLOCK.search(text):
        text = _ROWS_CSS_BLOCK.sub(lambda m: ROWS_CSS, text, count=1)
    elif _LC_OLD_CSS.search(text):
        text = _LC_OLD_CSS.sub(lambda m: ROWS_CSS, text, count=1)
    else:
        print(f"    (warning: {name} card CSS not found, row CSS not added)")
    if _ROWS_TOGGLE_BLOCK.search(text):
        text = _ROWS_TOGGLE_BLOCK.sub(lambda m: ROWS_TOGGLE_JS, text, count=1)
    else:
        text = text.replace('<script src="/search.js"></script>',
                            ROWS_TOGGLE_JS + '\n<script src="/search.js"></script>', 1)
    text = add_unit_pics(text)
    text = text.replace("No registration needed — tap any photo, then WhatsApp.",
                        "No registration needed — tap any unit, then WhatsApp.")
    for gid in grid_ids:
        grid = f'<div class="listing-grid" id="{gid}">'
        if grid in text and ROWS_HINT + "\n    " + grid not in text:
            text = text.replace(grid, ROWS_HINT + "\n    " + grid, 1)
    return text


def _build_page(path: Path, grids, counts, summary, label) -> None:
    """Inject cards, jump-button counts and the summary line into a page,
    moving its 'Last updated' date only when the listings really changed."""
    if not path.exists():
        print(f"  {path.name} not found, skipped")
        return
    text = path.read_text(encoding="utf-8")
    original = text
    text = apply_lc_row_layout(text, path.name, list(grids))
    for gid, (rows, empty_msg) in grids.items():
        cards = "".join(lc_card(r) for r in rows) if rows else empty_html(empty_msg)
        text = inject_grid(text, gid, cards)
    for nid, n in counts.items():
        text = re.sub(rf'(<span class="n" id="n-{nid}">)[^<]*(</span>)', rf"\g<1>{n}\g<2>", text)
    text = re.sub(r'(<p class="hero-desc" id="hero-summary-stat">).*?(</p>)',
                  lambda m: m.group(1) + esc(summary) + m.group(2), text, flags=re.S)
    note = "no change"
    if _strip_date_stamps(text) != _strip_date_stamps(original) or "--restamp" in sys.argv:
        import datetime
        text = stamp_dates(text, datetime.date.today())
        note = "updated"
    if text != original:
        path.write_text(text, encoding="utf-8")
    print(f"  {path.name}: {label} ({note})")


def process_commercial_land_pages(all_rows) -> None:
    active = [r for r in all_rows if r.get("status") in ("-", "", None)]

    com = [r for r in active if prop_class(r) == "commercial"]
    rent = sort_by_demand([r for r in com if r.get("listing_type") == "rental"])
    sale = sort_by_demand([r for r in com if r.get("listing_type") == "subsale"])
    parts = []
    if rent:
        parts.append(_n(rent, "space for rent", "spaces for rent") + _rng(rent, " a month"))
    if sale:
        parts.append(_n(sale, "property for sale", "properties for sale") + _rng(sale))
    summary = (f"{len(rent) + len(sale)} commercial listings across {_areas(rent + sale)}: "
               + _join(parts) + ".") if parts else \
        "No commercial listings right now. WhatsApp Hani for off-market options."
    _build_page(COMMERCIAL_PATH,
                {"grid-commercial-rent": (rent, "No commercial space for rent right now."),
                 "grid-commercial-sale": (sale, "No commercial property for sale right now.")},
                {"commercial-rent": len(rent), "commercial-sale": len(sale)},
                summary, f"{len(rent)} rent, {len(sale)} sale")

    land = [r for r in active if prop_class(r) == "land"]
    agri = sort_by_demand([r for r in land if AGRI_TYPE.search(r.get("type") or "")])
    res = sort_by_demand([r for r in land if not AGRI_TYPE.search(r.get("type") or "")])
    # The page lists land for sale AND for rent; the summary counts them apart
    # so a monthly rent never ends up inside a sale price range.
    sale = lambda rows: [r for r in rows if r.get("listing_type") != "rental"]
    land_rent = [r for r in land if r.get("listing_type") == "rental"]
    parts = []
    if sale(res):
        parts.append(_n(sale(res), "residential or development lot", "residential or development lots")
                     + " for sale" + _rng(sale(res)))
    if sale(agri):
        parts.append(_n(sale(agri), "agricultural lot", "agricultural lots") + " for sale" + _rng(sale(agri)))
    if land_rent:
        parts.append(_n(land_rent, "lot", "lots") + " for rent" + _rng(land_rent, " a month"))
    summary = (f"{len(land)} land listings across {_areas(land)}: "
               + _join(parts) + ".") if parts else \
        "No land listings right now. WhatsApp Hani for off-market options."
    _build_page(LAND_PATH,
                {"grid-land-res": (res, "No residential land for sale right now."),
                 "grid-land-agri": (agri, "No agricultural land for sale right now.")},
                {"land-res": len(res), "land-agri": len(agri)},
                summary, f"{len(res)} residential, {len(agri)} agricultural")

# ---------------------------------------------------------------------------
# Lelong page (lelong.html), built from lelong.csv
#
# Auction units live in their own lelong.csv (never in listings.csv). The
# page's own JS still loads lelong.csv and redraws the list with live filters;
# this writes a static copy into #grid-lelong (and the three stat boxes) so
# Google sees the units without running JS.
# lelong_row() mirrors lelongRow() in lelong.html's JS -- change both together.
# One difference on purpose: the static badge shows only the date ("15 Dec"),
# not "in 4 days", since that would be stale the day after a build.
# A unit shows when status is blank/"-" and its auction date is today or
# later; a blank auction date shows as "Date TBC". Past auctions drop off on
# the next build (and straight away for visitors, via the JS).
# ---------------------------------------------------------------------------
_LELONG_GRID = re.compile(
    r'(<div class="listing-grid" id="grid-lelong">)(?:' + SSR_START + r'.*?' + SSR_END
    + r'|<div class="loading">[^<]*</div>)(</div>)', re.S)
_LELONG_STATS = re.compile(r'<div class="lelong-stats" id="lelong-stats"(?: hidden)?>')
_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_WA_SAFE = "-_.!~*'()"   # same characters JS encodeURIComponent leaves alone


def _lnum(v):
    s = re.sub(r"[^0-9.]", "", str(v or ""))
    try:
        return float(s)
    except ValueError:
        return None


def _lfmt(v) -> str:
    n = _lnum(v)
    return "TBC" if n is None else f"RM {int(n + 0.5):,}"


def _auction_date(v):
    import datetime
    m = re.match(r"^(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})$", _clean(v))
    if not m:
        return None
    try:
        return datetime.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def _discount(r):
    rp, mv = _lnum(r.get("reserve_price")), _lnum(r.get("estimated_mv"))
    if rp is None or mv is None or mv <= 0 or rp >= mv:
        return None
    return int((1 - rp / mv) * 100 + 0.5)


def load_lelong(today):
    """Active, upcoming lelong rows, nearest auction first (then biggest discount)."""
    if not LELONG_CSV.exists():
        return None
    with open(LELONG_CSV, encoding="utf-8-sig") as f:
        sample = f.readline()
        f.seek(0)
        rows = list(csv.DictReader(f, delimiter="\t" if "\t" in sample else ","))
    out = []
    for r in rows:
        r = {(k or "").strip().lower().replace(" ", "_"): (v or "").strip() for k, v in r.items()}
        if not _clean(r.get("project_name")) or _clean(r.get("status")):
            continue
        d = _auction_date(r.get("auction_date"))
        if d is not None and d < today:
            continue   # auction already held
        r["_d"], r["_off"] = d, _discount(r)
        out.append(r)
    far = __import__("datetime").date.max
    out.sort(key=lambda r: (r["_d"] or far, -(r["_off"] if r["_off"] is not None else -1)))
    return out


def lelong_row(r) -> str:
    zone, area = _clean(r.get("zone")), _clean(r.get("area"))
    where = f"{zone}, {area}" if zone and area and area.lower() not in zone.lower() else (zone or area)
    size = _num_text(r.get("size")) if _clean(r.get("size")) else ""
    sub = [where, _bed_text(r.get("bed")), f"{size} sqft" if size else "", _clean(r.get("tenure"))]
    d = r["_d"]
    badges = []
    if r["_off"] is not None:
        badges.append(f'<span class="pill pill-off">{r["_off"]}% below MV</span>')
    badges.append('<span class="pill pill-date">🔨 Date TBC</span>' if d is None
                  else f'<span class="pill pill-date">🔨 {d.day} {_MONTHS[d.month - 1]}</span>')
    if _clean(r.get("auction_type")):
        badges.append(f'<span class="pill pill-type">{html.escape(r["auction_type"])}</span>')
    rp = _lnum(r.get("reserve_price"))
    long_date = f"{d.day} {_MONTHS[d.month - 1]} {d.year}" if d else ""
    figs = [("Reserve price", _lfmt(r.get("reserve_price"))),
            ("Est. market value", _lfmt(r.get("estimated_mv")) if _clean(r.get("estimated_mv")) else "TBC"),
            ("Est. deposit (10%)", "TBC" if rp is None else _lfmt(rp * 0.1))]
    more = [_clean(r.get("type")), f"{_clean(r.get('bath'))} bath" if _clean(r.get("bath")) else "",
            f"Auction {long_date}" if d else ""]
    ref = post_ref(r.get("code"), r.get("source_link"))
    msg = (f"Hi Hani, I'm interested in the lelong unit at {r.get('project_name')}"
           f"{', ' + zone if zone else ''}. Reserve: {_lfmt(r.get('reserve_price'))}."
           + (f" Auction: {long_date}." if d else "")
           + " Can I get the POS?" + (f" Ref: {ref}" if ref else ""))
    href = WA_BASE + urllib.parse.quote(msg, safe=_WA_SAFE)
    q = lambda s: html.escape(str(s), quote=True)
    return (
        f'<div class="card" id="{to_slug(r.get("project_name"), r.get("bed"), r.get("reserve_price"))}">'
        f'<button type="button" class="row-head" aria-expanded="false" onclick="toggleRow(this)">'
        f'<span class="row-main"><span class="row-title"><span class="card-name">{q(r.get("project_name"))}</span>'
        f'<span class="row-sep" aria-hidden="true">|</span><span class="card-price">{_lfmt(r.get("reserve_price"))}</span></span>'
        f'<span class="card-zone">{_spans(sub)}</span>'
        f'<span class="row-badges">{"".join(badges)}</span></span>'
        f'<svg class="chev" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>'
        f'</button>'
        f'<div class="row-more">'
        f'<div class="lelong-figs">' + "".join(f'<div class="fig"><span>{k}</span><b>{q(v)}</b></div>' for k, v in figs) + '</div>'
        f'<div class="row-specs"><span class="bits">{_spans(more)}</span>'
        + (f'<span class="badge-coa">{q(ref)}</span>' if ref else "") + '</div>'
        + (f'<div class="card-notes">{q(r["notes"])}</div>' if _clean(r.get("notes")) else "")
        + (f'<div class="card-anchors"><b>Near:</b> {q(r["anchors"])}</div>' if _clean(r.get("anchors")) else "")
        + f'<a href="{q(href)}" class="card-cta" target="_blank" rel="noopener noreferrer">💬 WhatsApp Hani about this auction</a>'
        f'</div></div>'
    )


def process_lelong_page() -> None:
    import datetime
    if not LELONG_PATH.exists():
        print(f"  {LELONG_PATH.name} not found, skipped")
        return
    today = datetime.date.today()
    rows = load_lelong(today)
    if rows is None:
        print(f"  {LELONG_CSV.name} not found, lelong.html left as is")
        return
    text = LELONG_PATH.read_text(encoding="utf-8")
    original = text
    cards = "".join(lelong_row(r) for r in rows) if rows else (
        '<div class="empty"><b>New auction units coming soon.</b><br>WhatsApp Hani your area and '
        "budget and she'll send lelong units as they come in.</div>")
    text, n = _LELONG_GRID.subn(lambda m: m.group(1) + SSR_START + cards + SSR_END + m.group(2), text, count=1)
    if not n:
        print("    (warning: #grid-lelong not found in lelong.html, cards not injected)")
    # the three stat boxes (the JS fills the same numbers on load)
    if rows:
        dated = [r["_d"] for r in rows if r["_d"]]
        offs = [r["_off"] for r in rows if r["_off"] is not None]
        stats = {"stat-units": str(len(rows)),
                 "stat-next": f"{min(dated).day} {_MONTHS[min(dated).month - 1]}" if dated else "TBC",
                 "stat-off": f"{max(offs)}% off" if offs else "—"}
        for sid, val in stats.items():
            text = re.sub(rf'(<b id="{sid}">)[^<]*(</b>)', lambda m: m.group(1) + val + m.group(2), text, count=1)
        text = _LELONG_STATS.sub('<div class="lelong-stats" id="lelong-stats">', text, count=1)
    else:
        text = _LELONG_STATS.sub('<div class="lelong-stats" id="lelong-stats" hidden>', text, count=1)
    if text != original:
        LELONG_PATH.write_text(text, encoding="utf-8")
    print(f"  {LELONG_PATH.name}: {len(rows)} upcoming auction units ({'updated' if text != original else 'no change'})")



# ---------------------------------------------------------------------------
# Area guides (guides/<slug>.html): live price ranges (Dec 2026)
#
# Each guide's "Typical prices" section, and its "How much is rent in ...?"
# FAQ (on the page and in the FAQPage schema), are rebuilt from the same
# listings the matching area page shows (area_results), so the numbers stay
# current. Ranges are the middle 60% of prices (20th-80th percentile), and a
# group with fewer than 5 listings is left out.
# The guide's 'Last updated' stamp and Article dateModified only move when
# the price section really changed.
# ---------------------------------------------------------------------------
GUIDES_DIR = ROOT / "guides"
PRICE_START, PRICE_END = "<!--PRICES_START-->", "<!--PRICES_END-->"

# (label, property types in listings.csv "type" column)
PRICE_GROUPS = [
    ("Studio / SOHO", {"Studio", "SOHO"}),
    ("Apartment / flat", {"Apartment", "Flat", "Apartment (Low Cost)"}),
    ("Condominium / serviced residence", {"Condominium", "Service Residence", "Serviced Residence",
                                          "Serviced Apartment", "Service Apartment", "Duplex", "Penthouse"}),
    ("Terrace / townhouse", {"Terrace", "Townhouse", "Duplex Townhouse"}),
    ("Semi-D / bungalow", {"Semi D", "Bungalow"}),
]


def _pct(vals, p):
    vals = sorted(vals)
    k = (len(vals) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(vals) - 1)
    return vals[lo] + (vals[hi] - vals[lo]) * (k - lo)


def _rent_fmt(n):
    return f"RM {int(round(n / 50.0) * 50):,}"


def _sale_fmt(n):
    n = round(n / 10000.0) * 10000
    if n >= 1_000_000:
        return f"RM {n / 1_000_000:.2f}".rstrip("0").rstrip(".") + "M"
    return f"RM {int(n / 1000)}k"


def _price_rows(rows, fmt):
    out = []
    for label, types in PRICE_GROUPS:
        vals = [p for r in rows if (r.get("type") or "").strip() in types for p in [_num_price(r)] if p]
        if len(vals) < 5:  # too few to show a fair range
            continue
        lo, hi = _pct(vals, .2), _pct(vals, .8)
        a, b = fmt(lo), fmt(hi)
        rng = a if a == b else f"{a} – {b.replace('RM ', '')}"
        out.append((label, rng, len(vals)))
    return out


def _median(rows):
    vals = [p for r in rows for p in [_num_price(r)] if p]
    return (_pct(vals, .5), len(vals)) if vals else (None, 0)


def guide_price_html(place, units, subsales, month):
    E = esc
    rent = _price_rows(units, _rent_fmt)
    sale = _price_rows(subsales, _sale_fmt)
    rmed, rn = _median(units)
    smed, sn = _median(subsales)

    def table(title, rows):
        body = "".join(f"<tr><td>{E(l)}</td><td>{E(r)}</td><td>{n}</td></tr>" for l, r, n in rows)
        return (f'<table>\n    <thead><tr><th>{title}</th><th>Typical range</th><th>Listings</th></tr></thead>\n'
                f'    <tbody>{body}</tbody>\n  </table>\n  ')

    facts = []
    if rn >= 5:
        facts.append(f"the median asking rent across {rn} rental listing{'s' if rn != 1 else ''} is "
                     f"<strong>{_rent_fmt(rmed)} a month</strong>")
    if sn >= 5:
        facts.append(f"the median subsale asking price across {sn} unit{'s' if sn != 1 else ''} for sale is "
                     f"<strong>{_sale_fmt(smed)}</strong>")
    lead = (f"<p class=\"price-summary\">In {E(place)}, " + " and ".join(facts) +
            f" (Hani Properties listings, {month}).</p>\n  ") if facts else ""
    tables = (table("Rent (per month)", rent) if rent else "") + (table("Sale (subsale)", sale) if sale else "")
    if not tables:
        tables = f"<p>We don't have enough current listings in {E(place)} to show price ranges right now. WhatsApp Hani for the latest units.</p>\n  "
    return (f'{PRICE_START}<h2>How much does it cost to rent or buy in {E(place)}?</h2>\n  '
            f'{lead}'
            f'<p>Ranges below are the middle of the asking prices for units listed with us in {month}. '
            f'They are a guide, not a valuation: condition, furnishing, floor and exact location all move the price.</p>\n\n  '
            f'{tables}'
            f'<p class="note">Based on Hani Properties listings, {month}. Updated automatically as listings change.</p>{PRICE_END}')


def guide_rent_answer(place, units, month):
    rows = _price_rows(units, _rent_fmt)
    med, n = _median(units)
    if n < 5:
        return (f"Hani Properties has too few rental listings in {place} right now to give a reliable range. "
                f"WhatsApp Hani at 012-545 9182 for the latest units.")
    parts = [f"{l}: {r}" for l, r, _ in rows]
    s = f"Based on {n} rental listing{'s' if n != 1 else ''} with Hani Properties in {month}, the median asking rent in {place} is {_rent_fmt(med)} a month."
    if parts:
        s += " Typical ranges: " + "; ".join(parts) + "."
    return s



def guide_movein_answer(place, units, month):
    med, n = _median(units)
    if n < 5:
        return (f"Most Malaysian tenancies ask for 2 months' security deposit, 1 month's advance rent and half a month's "
                f"utility deposit (the 2+1+0.5 rule), so plan for about 3.5 months' rent upfront. "
                f"We have too few rental listings in {place} right now to give a typical figure.")
    total = med * 3.5
    return (f"Most tenancies ask for 2 months' security deposit, 1 month's advance rent and half a month's utility deposit "
            f"(the 2+1+0.5 rule), about 3.5 months' rent upfront. At the median asking rent in {place} of "
            f"{_rent_fmt(med)} a month (Hani Properties listings, {month}), that is about {_rent_fmt(total)} before any "
            f"agent fee or stamp duty on the tenancy agreement.")


def guide_sale_answer(place, subsales, month, terrace_only=False):
    rows = _price_rows(subsales, _sale_fmt)
    if terrace_only:
        rows = [x for x in rows if x[0].startswith("Terrace")]
    med, n = _median(subsales)
    if not rows:
        return (f"We have too few units for sale in {place} right now to give a reliable range. "
                f"WhatsApp Hani at 012-545 9182 for the latest units.")
    parts = "; ".join(f"{l}: {r} ({c} listings)" for l, r, c in rows)
    lead = (f"The median subsale asking price in {place} is {_sale_fmt(med)} across {n} units. " if n >= 5 and not terrace_only else "")
    return f"{lead}Typical asking prices from Hani Properties listings in {month}: {parts}."


def _tenure_split(subsales):
    t = [(r.get("tenure") or "").strip().lower() for r in subsales]
    fh, lh = t.count("freehold"), t.count("leasehold")
    return fh, lh


def guide_tenure_answer(place, subsales, month):
    fh, lh = _tenure_split(subsales)
    n = fh + lh
    if n < 5:
        return (f"{place} has both freehold and leasehold property. Always check the title on the land search before you "
                f"pay a booking fee, because tenure affects financing and resale.")
    pct = round(fh * 100 / n)
    return (f"Both. Of {n} subsale listings in {place} with Hani Properties in {month} where tenure is stated, "
            f"{pct}% are freehold and {100 - pct}% leasehold. Always check the title on the land search before you pay "
            f"a booking fee, because tenure affects financing and resale.")


def guide_quick_items(place, units, subsales, month):
    E = esc
    items = []
    rmed, rn = _median(units)
    smed, sn = _median(subsales)
    if rn >= 5:
        items.append(f"<li><strong>Median rent:</strong> {_rent_fmt(rmed)} a month ({rn} rental listings, {month}).</li>")
        items.append(f"<li><strong>Move-in cost:</strong> about {_rent_fmt(rmed * 3.5)} upfront at that rent (2+1+0.5 deposit rule).</li>")
    if sn >= 5:
        items.append(f"<li><strong>Median subsale price:</strong> {_sale_fmt(smed)} ({sn} units for sale, {month}).</li>")
    fh, lh = _tenure_split(subsales)
    if fh + lh >= 5:
        items.append(f"<li><strong>Tenure:</strong> {round(fh * 100 / (fh + lh))}% of units for sale are freehold.</li>")
    return "".join(items)


QUICK_START, QUICK_END = "<!--QUICK_LIVE_START-->", "<!--QUICK_LIVE_END-->"
_QUICK = re.compile(re.escape(QUICK_START) + r".*?" + re.escape(QUICK_END), re.S)

_PRICE_OLD = re.compile(r'<h2>Typical prices</h2>.*?<p class="note">.*?</p>', re.S)
_PRICE_NEW = re.compile(re.escape(PRICE_START) + r".*?" + re.escape(PRICE_END), re.S)


def process_guides(area_results):
    import json, datetime
    from html import unescape as html_unescape
    if not GUIDES_DIR.exists():
        return
    today = datetime.date.today()
    month = today.strftime("%B %Y")
    print(f"\nProcessing {len(list(GUIDES_DIR.glob('*.html')))} area guides (live prices)...")
    for path in sorted(GUIDES_DIR.glob("*.html")):
        res = area_results.get(path.stem)
        if not res:
            print(f"  {path.name}: no matching area page, skipped")
            continue
        units, subsales = res
        text = original = path.read_text(encoding="utf-8")
        m = re.search(r"<h1>Living in (.*?)</h1>", text)
        place = (m.group(1) if m else path.stem.replace("-", " ").title()).replace("&amp;", "&")

        block = guide_price_html(place, units, subsales, month)
        if _PRICE_NEW.search(text):
            text = _PRICE_NEW.sub(lambda _: block, text, count=1)
        elif _PRICE_OLD.search(text):
            text = _PRICE_OLD.sub(lambda _: block, text, count=1)
        else:
            print(f"  {path.name}: price section not found, skipped")
            continue

        # quick-answer box (only on guides that have the markers)
        text = _QUICK.sub(lambda _: QUICK_START + guide_quick_items(place, units, subsales, month) + QUICK_END,
                          text, count=1)

        # live FAQ answers, matched by how the question starts
        live = [
            (lambda q: q.startswith("How much is rent in"), guide_rent_answer(place, units, month)),
            (lambda q: q.startswith("How much do I need to move into a rental in"), guide_movein_answer(place, units, month)),
            (lambda q: q.startswith("Is property in") and "freehold" in q, guide_tenure_answer(place, subsales, month)),
            (lambda q: q.startswith("How much does a terrace house cost in"), guide_sale_answer(place, subsales, month, True)),
            (lambda q: q.startswith("How much does a house cost in") or q.startswith("How much does it cost to buy in"),
             guide_sale_answer(place, subsales, month)),
        ]
        def _live_for(q):
            for test, ans in live:
                if test(q):
                    return ans
            return None
        # visible FAQ answers
        def _vis(mm):
            ans = _live_for(html_unescape(mm.group(2)))
            return mm.group(0) if ans is None else mm.group(1) + esc(ans) + mm.group(3)
        text = re.sub(r"(<summary>([^<]*)</summary>\s*<p>).*?(</p>)", _vis, text, flags=re.S)
        # schema FAQ answers
        for mm in reversed(_json_ld_blocks(text)):
            try:
                d = json.loads(mm.group(2))
            except ValueError:
                continue
            if d.get("@type") != "FAQPage":
                continue
            for q in d.get("mainEntity", []):
                ans = _live_for(str(q.get("name", "")))
                if ans is not None:
                    q["acceptedAnswer"] = {"@type": "Answer", "text": ans}
            text = text[:mm.start(2)] + json.dumps(d, ensure_ascii=False) + text[mm.end(2):]

        if text == original:
            print(f"  {path.name}: prices unchanged")
            continue
        # prices changed: move the freshness stamps
        text = re.sub(r'(<div class="hero-stamp">Last updated: )[^<]*(</div>)',
                      lambda mm: mm.group(1) + f"{today.day} {today.strftime('%b %Y')}" + mm.group(2), text, count=1)
        text = re.sub(r'("dateModified": ")\d{4}-\d{2}-\d{2}(")', rf"\g<1>{today.isoformat()}\g<2>", text)
        path.write_text(text, encoding="utf-8")
        print(f"  {path.name}: {len(units)} rental, {len(subsales)} subsale -> prices updated")


def main():
    if not LISTINGS_CSV.exists():
        print(f"ERROR: {LISTINGS_CSV} not found", file=sys.stderr)
        sys.exit(1)
    rows = load_listings()
    print(f"Loaded {len(rows)} rows from listings.csv\n")

    print(f"Checking instalments ({int(LOAN_MARGIN*100)}% loan, {LOAN_YEARS} yrs, {LOAN_RATE}%)...")
    fixed = normalise_instalments(rows)
    print("Checking WhatsApp message prices match the price column...")
    wa_fixed = normalise_wa_prices(rows)
    if not wa_fixed:
        print("  all WhatsApp prices already match")
    fixed += wa_fixed
    if fixed:
        try:
            save_listings(rows)
            print(f"  {fixed} fix(es) saved to listings.csv\n")
        except PermissionError:
            print("\n  !! Could not save listings.csv -- it is open in another program "
                  "(usually Excel) or OneDrive is syncing it.")
            print("  !! Close it and run this script again. Nothing was changed in the CSV;")
            print("  !! the rest of this build continues with the corrected figures, but the")
            print("  !! live pages will show the old figures until the CSV itself is saved.\n")
    else:
        print("  listings.csv already correct, not changed\n")

    area_files = sorted(AREA_DIR.glob("*.html"))
    print(f"Processing {len(area_files)} area pages...")
    area_results = {}
    for f in area_files:
        res = process_area_file(f, rows)
        if res:
            area_results[f.stem] = res

    # Bahasa Malaysia copies of the area pages listed in bm_content.json
    bm_files = build_bm_pages(area_results)

    # Live price ranges + rent FAQ in the area guides (guides/*.html)
    process_guides(area_results)

    # Only real area pages go in the sitemap -- stray files in area/local/
    # (e.g. search.html) are left out.
    regenerate_sitemap([f for f in area_files if is_area_page(f.read_text(encoding="utf-8"))], bm_files)

    print("\nProcessing commercial.html and land.html...")
    process_commercial_land_pages(rows)

    print("\nProcessing lelong.html (from lelong.csv)...")
    process_lelong_page()

    print("\nProcessing kawasan.html area directory...")
    process_kawasan_page()
    sync_homepage_areas()
    sync_homepage_area_count()
    # sync_homepage_new_units(rows, area_results)  # homepage "New this week" list -- off; homepage kept as is

    print("\nDone. Static SSR cards injected -- JS filtering/fetch still works as before.")


if __name__ == "__main__":
    main()
