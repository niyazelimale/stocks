#!/usr/bin/env python3
"""
Relevant News Feed Fetcher for Dual-Market (NSE | NASDAQ) Scanner & Portfolio.
Zero extra dependencies (stdlib urllib + xml.etree.ElementTree; optional requests).

Fetches, deduplicates, prioritizes, and caches:
  1. PORTFOLIO: latest headlines for currently OPEN positions
  2. SCANNER:   latest headlines for current Recommended / near-trigger stocks
  3. MACRO:     curated market-wide headlines via Google News RSS

Caches:
  - data/news_cache_nse.json
  - data/news_cache_nasdaq.json
  (20-minute TTL; manual refresh supported)

CLI:
  python3 app/news_fetcher.py --market ALL --force
"""

from __future__ import annotations

import argparse
import datetime as dtmod
import email.utils
import hashlib
import json
import re
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import requests  # type: ignore
except ImportError:
    requests = None

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = REPO_ROOT / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

MARKET_CACHE_TTL = 1200  # 20 minutes
SYMBOL_CACHE_TTL = 900   # 15 minutes
HTTP_TIMEOUT = 8
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"

MACRO_QUERIES: Dict[str, Dict[str, str]] = {
    "NSE": {
        "q": '"Nifty 50" OR "NSE India" OR "RBI" OR "India VIX" OR "Sensex" when:3d',
        "hl": "en-IN",
        "gl": "IN",
        "ceid": "IN:en",
    },
    "NASDAQ": {
        "q": '"Nasdaq 100" OR "Federal Reserve" OR "US stocks" OR "tech earnings" when:3d',
        "hl": "en-US",
        "gl": "US",
        "ceid": "US:en",
    },
}

_PRIORITY = {"PORTFOLIO": 3, "SCANNER": 2, "MACRO": 1}
_SYMBOL_MEM_CACHE: Dict[Tuple[str, str], Tuple[float, Dict[str, Any]]] = {}
_CACHE_LOCK = threading.Lock()


def norm_market(raw: Optional[str]) -> str:
    m = (raw or "NSE").strip().upper()
    return m if m in ("NSE", "NASDAQ") else "NSE"


def _market_cache_path(market: str) -> Path:
    return DATA_DIR / f"news_cache_{norm_market(market).lower()}.json"


def _http_get_text(url: str, timeout: int = HTTP_TIMEOUT) -> Optional[str]:
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json,application/rss+xml,application/xml,text/xml,*/*"}
    try:
        if requests is not None:
            r = requests.get(url, headers=headers, timeout=timeout)
            if r.status_code != 200:
                return None
            return r.text
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if getattr(resp, "status", 200) != 200:
                return None
            return resp.read().decode("utf-8", errors="replace")
    except Exception:
        return None


def _norm_title(title: str) -> str:
    t = re.sub(r"\s+", " ", (title or "").strip().lower())
    t = re.sub(r"[^a-z0-9 ]+", "", t)
    return t


def _make_item(
    category: str,
    symbol: Optional[str],
    title: str,
    publisher: str,
    link: str,
    published_ts: int,
) -> Dict[str, Any]:
    clean_title = re.sub(r"\s+", " ", (title or "").strip())
    clean_pub = re.sub(r"\s+", " ", (publisher or "").strip()) or "News"
    clean_link = (link or "").strip()
    ts = int(published_ts) if published_ts and published_ts > 0 else int(time.time())
    iso = dtmod.datetime.fromtimestamp(ts, dtmod.UTC).isoformat().replace("+00:00", "Z")
    uid = hashlib.sha1(f"{clean_title}|{clean_link}".encode("utf-8")).hexdigest()[:12]
    return {
        "id": uid,
        "category": category,
        "symbol": symbol,
        "title": clean_title,
        "publisher": clean_pub,
        "link": clean_link,
        "published_ts": ts,
        "published_at": iso,
    }


def _fetch_yahoo_news(yf_sym: str, limit: int = 5) -> List[Dict[str, Any]]:
    q = urllib.parse.quote(yf_sym, safe="")
    url = f"https://query1.finance.yahoo.com/v1/finance/search?q={q}&quotesCount=0&newsCount={int(limit)}"
    raw = _http_get_text(url)
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except Exception:
        return []
    out: List[Dict[str, Any]] = []
    for n in (data.get("news") or [])[:limit]:
        title = str(n.get("title") or "").strip()
        link = str(n.get("link") or "").strip()
        if not title or not link:
            continue
        pub = str(n.get("publisher") or "Yahoo Finance").strip()
        ts = int(n.get("providerPublishTime") or 0)
        out.append({
            "title": title,
            "publisher": pub,
            "link": link,
            "published_ts": ts,
        })
    return out


def _fetch_google_rss(query: str, market: str, limit: int = 10) -> List[Dict[str, Any]]:
    m = norm_market(market)
    cfg = MACRO_QUERIES[m]
    params = urllib.parse.urlencode({
        "q": query,
        "hl": cfg["hl"],
        "gl": cfg["gl"],
        "ceid": cfg["ceid"],
    })
    url = f"https://news.google.com/rss/search?{params}"
    raw = _http_get_text(url)
    if not raw:
        return []
    try:
        root = ET.fromstring(raw)
    except Exception:
        return []

    out: List[Dict[str, Any]] = []
    for item in root.findall(".//item")[:limit]:
        title_el = item.find("title")
        link_el = item.find("link")
        pub_el = item.find("pubDate")
        src_el = item.find("source")

        title = (title_el.text or "").strip() if title_el is not None else ""
        link = (link_el.text or "").strip() if link_el is not None else ""
        publisher = (src_el.text or "").strip() if src_el is not None else ""
        if not title or not link:
            continue
        if not publisher and " - " in title:
            parts = title.rsplit(" - ", 1)
            if len(parts) == 2 and len(parts[1]) <= 60:
                title, publisher = parts[0].strip(), parts[1].strip()
        elif publisher and title.endswith(f" - {publisher}"):
            title = title[: -(len(publisher) + 3)].strip()
        if not publisher:
            publisher = "Google News"

        ts = 0
        if pub_el is not None and pub_el.text:
            try:
                dt = email.utils.parsedate_to_datetime(pub_el.text.strip())
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=dtmod.UTC)
                ts = int(dt.timestamp())
            except Exception:
                ts = 0

        out.append({
            "title": title,
            "publisher": publisher,
            "link": link,
            "published_ts": ts,
        })
    return out


def _fetch_for_symbol(market: str, symbol: str, category: str, limit: int) -> List[Dict[str, Any]]:
    m = norm_market(market)
    sym = symbol.strip().upper()
    yf_sym = f"{sym}.NS" if m == "NSE" else sym
    raw_items = _fetch_yahoo_news(yf_sym, limit=limit)
    if len(raw_items) < 2:
        rss_q = f'"{sym}" {"NSE India stock" if m == "NSE" else "NASDAQ stock"} when:7d'
        raw_items.extend(_fetch_google_rss(rss_q, m, limit=max(4, limit)))

    items: List[Dict[str, Any]] = []
    seen = set()
    for r in raw_items:
        nt = _norm_title(r["title"])
        if not nt or nt in seen:
            continue
        seen.add(nt)
        items.append(_make_item(category, sym, r["title"], r["publisher"], r["link"], r["published_ts"]))
        if len(items) >= limit:
            break
    return items


def _dedupe_prioritized(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    best: Dict[str, Dict[str, Any]] = {}
    for it in items:
        nt = _norm_title(it["title"])
        if not nt:
            continue
        prev = best.get(nt)
        if prev is None:
            best[nt] = it
        else:
            p_new = _PRIORITY.get(it["category"], 0)
            p_old = _PRIORITY.get(prev["category"], 0)
            if p_new > p_old or (p_new == p_old and it["published_ts"] > prev["published_ts"]):
                best[nt] = it
    out = list(best.values())
    out.sort(key=lambda x: (x["published_ts"], _PRIORITY.get(x["category"], 0)), reverse=True)
    return out


def get_symbol_news(market: str, symbol: str, force: bool = False) -> Dict[str, Any]:
    m = norm_market(market)
    sym = symbol.strip().upper()
    key = (m, sym)
    now = time.time()

    if not force:
        with _CACHE_LOCK:
            hit = _SYMBOL_MEM_CACHE.get(key)
            if hit and (now - hit[0]) < SYMBOL_CACHE_TTL:
                return hit[1]

    items = _fetch_for_symbol(m, sym, category="STOCK", limit=6)
    items.sort(key=lambda x: x["published_ts"], reverse=True)
    payload = {
        "ok": True,
        "market": m,
        "symbol": sym,
        "fetched_at": dtmod.datetime.now().isoformat(timespec="seconds"),
        "items": items,
    }
    with _CACHE_LOCK:
        _SYMBOL_MEM_CACHE[key] = (now, payload)
    return payload


def load_cached_market_news(market: str) -> Optional[Dict[str, Any]]:
    cp = _market_cache_path(market)
    if not cp.exists():
        return None
    try:
        data = json.loads(cp.read_text())
        if isinstance(data, dict) and data.get("ok") and isinstance(data.get("items"), list):
            return data
    except Exception:
        return None
    return None


def get_market_news(
    market: str,
    portfolio_symbols: List[str],
    scanner_symbols: List[str],
    force: bool = False,
) -> Dict[str, Any]:
    m = norm_market(market)
    port_syms = sorted({str(s).strip().upper() for s in portfolio_symbols if str(s).strip()})[:10]
    port_set = set(port_syms)
    scan_syms: List[str] = []
    for s in scanner_symbols:
        u = str(s).strip().upper()
        if u and u not in port_set and u not in scan_syms:
            scan_syms.append(u)
        if len(scan_syms) >= 8:
            break

    cp = _market_cache_path(m)
    if not force and cp.exists():
        try:
            cached = json.loads(cp.read_text())
            age = time.time() - cp.stat().st_mtime
            if age < MARKET_CACHE_TTL and cached.get("portfolio_symbols") == port_syms:
                return cached
        except Exception:
            pass

    all_items: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = []
        cfg = MACRO_QUERIES[m]
        futs.append(ex.submit(lambda: [
            _make_item("MACRO", None, r["title"], r["publisher"], r["link"], r["published_ts"])
            for r in _fetch_google_rss(cfg["q"], m, limit=12)
        ]))
        for sym in port_syms:
            futs.append(ex.submit(_fetch_for_symbol, m, sym, "PORTFOLIO", 4))
        for sym in scan_syms:
            futs.append(ex.submit(_fetch_for_symbol, m, sym, "SCANNER", 3))
        for fut in as_completed(futs):
            try:
                all_items.extend(fut.result() or [])
            except Exception:
                continue

    deduped = _dedupe_prioritized(all_items)

    # If network failed completely and we have an older cache, return stale cache gracefully
    if not deduped and not force:
        stale = load_cached_market_news(m)
        if stale:
            return stale

    counts = {
        "total": len(deduped),
        "portfolio": sum(1 for x in deduped if x["category"] == "PORTFOLIO"),
        "scanner": sum(1 for x in deduped if x["category"] == "SCANNER"),
        "macro": sum(1 for x in deduped if x["category"] == "MACRO"),
    }
    payload = {
        "ok": True,
        "market": m,
        "fetched_at": dtmod.datetime.now().isoformat(timespec="seconds"),
        "counts": counts,
        "portfolio_symbols": port_syms,
        "scanner_symbols": scan_syms,
        "items": deduped,
    }
    try:
        cp.write_text(json.dumps(payload))
    except Exception:
        pass
    return payload


def main() -> None:
    ap = argparse.ArgumentParser(description="Dual-Market News Feed Fetcher")
    ap.add_argument("--market", choices=["NSE", "NASDAQ", "ALL"], default="ALL")
    ap.add_argument("--force", action="store_true", help="Bypass 20m local cache")
    args = ap.parse_args()

    markets = ["NSE", "NASDAQ"] if args.market == "ALL" else [args.market]
    defaults = {
        "NSE": (["RELIANCE", "TCS", "HDFCBANK"], ["INFY", "ICICIBANK"]),
        "NASDAQ": (["NVDA", "AAPL"], ["MSFT", "CSCO"]),
    }
    for m in markets:
        p_syms, s_syms = defaults[m]
        res = get_market_news(m, p_syms, s_syms, force=args.force)
        c = res["counts"]
        print(f"\n=== {m} News ({c['total']} total: {c['portfolio']} portfolio, {c['scanner']} scanner, {c['macro']} macro) ===")
        for it in res["items"][:5]:
            tag = f"{it['category']}:{it['symbol']}" if it["symbol"] else it["category"]
            print(f"  [{tag}] {it['title']} ({it['publisher']})")


if __name__ == "__main__":
    main()
