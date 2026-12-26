"""Refresh delayed Yahoo Finance charts, retaining each last good snapshot."""
import json
import math
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

SYMBOLS = {"sp": "^GSPC", "vn": "^VNINDEX.VN", "gold": "GC=F"}
FILE = Path("markets.json")


def chart(symbol, period, interval):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(symbol)}?range={period}&interval={interval}"
    request = Request(url, headers={"User-Agent": "InsuranceMastery/1.0 contact: github.com/duytrungnguyen06-blip"})
    with urlopen(request, timeout=18) as response:
        data = json.load(response)["chart"]["result"][0]
    meta = data["meta"]
    if meta["symbol"] != symbol:
        raise ValueError("Unexpected instrument")
    rows = [(t, round(v, 2)) for t, v in zip(data["timestamp"], data["indicators"]["quote"][0]["close"])
            if t and v and math.isfinite(v) and v > 0]
    if not rows:
        raise ValueError("Empty chart")
    return meta, rows


def snapshot(symbol):
    # Daily candles can be missing on Yahoo for VN-Index. Use the last
    # available hourly observation on each local trading date instead.
    _, history = chart(symbol, "1y", "1h" if symbol == "^VNINDEX.VN" else "1d")
    meta, ticks = chart(symbol, "1d", "5m")
    zone = ZoneInfo(meta["exchangeTimezoneName"])

    def day(t):
        return datetime.fromtimestamp(t, zone).date().isoformat()

    stamp = meta["regularMarketTime"]
    current = day(stamp)
    daily = {day(t): price for t, price in history if day(t) < current}
    prices = sorted(daily.items())
    if len(prices) < 180 or stamp > time.time() + 300:
        raise ValueError("Insufficient history or invalid date")
    session = [price for t, price in ticks if t < stamp and stamp - t < 86400]
    last = round(meta["regularMarketPrice"], 2)
    if not 0 < last < 1e7:
        raise ValueError("Invalid quote")
    session.append(last)
    return dict(symbol=symbol, asOf=stamp, date=current, prices=prices,
                base=prices[-1][1], session=session, source="Yahoo Finance")


if __name__ == "__main__":
    old = json.loads(FILE.read_text()) if FILE.exists() else {}
    data = {k: v for k, v in old.items() if v.get("symbol") == SYMBOLS.get(k)
            and v.get("source") == "Yahoo Finance"}
    failed = []
    for key, symbol in SYMBOLS.items():
        try:
            item = snapshot(symbol)
            if item["asOf"] >= data.get(key, {}).get("asOf", 0):
                data[key] = item
            print(symbol, item["date"], item["session"][-1], len(item["prices"]), len(item["session"]))
        except Exception as error:
            failed.append(symbol)
            print(f"::warning::{symbol} update failed ({error})")
    if set(data) != set(SYMBOLS) or len(failed) == len(SYMBOLS):
        raise SystemExit("Yahoo Finance update unavailable")
    FILE.write_text(json.dumps(data, separators=(",", ":"), allow_nan=False) + "\n")
