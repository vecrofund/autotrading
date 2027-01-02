"""Shared fail-closed classifier for Bybit crypto USDT linear perpetual instruments.

Keep this module dependency-free so both the PAPER engine and dashboard market
selector use exactly the same asset-class rules.
"""
from __future__ import annotations


def bybit_crypto_linear_rejection_reason(item):
    """Return a rejection reason, or None for a verified crypto USDT perpetual.

    Bybit's `linear` category includes crypto and TradFi perpetual contracts.
    The metadata fields are evaluated rather than base-ticker deny-lists, because
    legitimate crypto tickers can collide with public-company ticker symbols.
    """
    if not isinstance(item, dict):
        return "invalid instrument metadata"

    symbol = str(item.get("symbol") or "").strip().upper()
    base = str(item.get("baseCoin") or "").strip().upper()

    if not symbol or not symbol.endswith("USDT"):
        return "not a USDT-quoted symbol"
    if not base:
        return "missing baseCoin"
    if symbol != f"{base}USDT":
        return "symbol/baseCoin mismatch"
    if item.get("status") != "Trading":
        return "instrument is not Trading"
    if item.get("quoteCoin") != "USDT" or item.get("settleCoin") != "USDT":
        return "not USDT-quoted and USDT-settled"
    if item.get("contractType") != "LinearPerpetual":
        return "not a linear perpetual contract"

    if "tags" not in item or not isinstance(item.get("tags"), list):
        return "missing/invalid Bybit instrument tags metadata"
    tags = item["tags"]
    if any(not isinstance(tag, str) for tag in tags):
        return "invalid Bybit instrument tags metadata"
    if any(tag.strip().upper() == "ST" for tag in tags):
        return "Bybit ST (Special Treatment) risk tag; new entries disabled"

    # Bybit documents "innovation" as a valid LINEAR crypto instrument type.
    # TradFi categories (stock / commodity / forex / ETF / xstocks) are rejected.
    if "symbolType" not in item or item.get("symbolType") is None:
        return "missing Bybit classification field: symbolType"
    symbol_type = str(item.get("symbolType") or "").strip().lower()
    if symbol_type not in {"", "innovation"}:
        return f"non-crypto Bybit symbolType: {symbol_type}"

    for field in ("marketRegion", "underlyingTicker"):
        if field not in item or item.get(field) is None:
            return f"missing Bybit classification field: {field}"
        value = str(item.get(field)).strip()
        if value:
            return f"non-crypto/region metadata: {field}={value}"

    # Explicit exclusion: gold-backed token products are commodity exposure.
    if base in {"XAUT", "PAXG"}:
        return f"commodity-backed token excluded: {base}"

    return None


def is_bybit_crypto_linear_instrument(item) -> bool:
    return bybit_crypto_linear_rejection_reason(item) is None


def instruments_info_request_params(cursor: str | None = None) -> dict:
    """Build documented /v5/market/instruments-info request parameters.

    settleCoin is a response attribute, not a supported query parameter.
    """
    params = {"category": "linear", "limit": 1000}
    if cursor:
        params["cursor"] = str(cursor)
    return params


def collect_verified_crypto_assets(fetch_page, max_pages: int = 100) -> list[dict]:
    """Collect and validate all eligible crypto assets using a page-fetch callback.

    The callback receives documented request parameters and must return the
    decoded Bybit response object. Existing callers should only replace their
    cache after this function returns successfully.
    """
    if not callable(fetch_page):
        raise TypeError("fetch_page must be callable")
    try:
        max_pages = int(max_pages)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("max_pages must be a positive integer") from exc
    if max_pages <= 0:
        raise ValueError("max_pages must be a positive integer")

    cursor = None
    seen_cursors = set()
    found = {}

    for _page_number in range(max_pages):
        payload = fetch_page(instruments_info_request_params(cursor))
        if not isinstance(payload, dict):
            raise RuntimeError("Bybit instruments-info returned a non-object JSON payload")
        if payload.get("retCode") != 0:
            raise RuntimeError(f"Bybit instruments-info failed: {payload.get('retMsg')}")
        result = payload.get("result")
        if not isinstance(result, dict) or not isinstance(result.get("list"), list):
            raise RuntimeError("Bybit instruments-info returned an invalid result/list")

        for item in result["list"]:
            if not is_bybit_crypto_linear_instrument(item):
                continue
            symbol = str(item.get("symbol") or "").strip().upper()
            base = str(item.get("baseCoin") or "").strip().upper()
            if symbol and base:
                found[symbol] = {"symbol": symbol, "name": base, "ticker": base}

        next_cursor = result.get("nextPageCursor")
        if not next_cursor:
            break
        next_cursor = str(next_cursor)
        if next_cursor in seen_cursors or next_cursor == cursor:
            raise RuntimeError("Bybit instruments-info returned a repeated pagination cursor")
        seen_cursors.add(next_cursor)
        cursor = next_cursor
    else:
        raise RuntimeError(f"Bybit instruments-info pagination exceeded {max_pages} pages")

    if not found:
        raise RuntimeError("Bybit instruments-info returned no verified crypto USDT LinearPerpetual symbols")
    return sorted(found.values(), key=lambda item: item["symbol"])
