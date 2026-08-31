#!/usr/bin/env python3
"""Ground truth for OANDA realized P&L.

The bot's own CSV and daily report count virtual-book P&L as if it were cash.
OANDA nets positions per instrument, so closing 288u and opening 387u sends one
net +99u order: the position rolls and nothing is realized. This script ignores
the bot's bookkeeping entirely and reports only what OANDA itself says was
realized, taken from ORDER_FILL `pl` fields and the account's own counters.

Standard library only — nothing to install on the VPS.

    python3 true_pnl.py                        # live account from .env
    python3 true_pnl.py --env .env.practice    # practice account
    python3 true_pnl.py --since 2026-08-20     # window for the fill listing
    python3 true_pnl.py --csv /root/oanda-bot/oanda_trades2.csv   # compare
    python3 true_pnl.py --json                 # machine readable

The API token is read from the env file and never printed.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

LIVE_HOST = "https://api-fxtrade.oanda.com"
PRACTICE_HOST = "https://api-fxpractice.oanda.com"

TOKEN_KEYS = ("OANDA_API_TOKEN", "OANDA_TOKEN", "OANDA_API_KEY", "OANDA_ACCESS_TOKEN")
ACCOUNT_KEYS = ("OANDA_ACCOUNT_ID", "OANDA_ACCOUNT", "ACCOUNT_ID", "OANDA_ACCT")
ENV_KEYS = ("OANDA_ENV", "OANDA_ENVIRONMENT", "ENV")

TIMEOUT = 30


class ApiError(RuntimeError):
    pass


# ── config ───────────────────────────────────────────────────────────────────
def read_env_file(path: Path) -> dict[str, str]:
    if not path.exists():
        raise ApiError(f"env file not found: {path}")
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):]
        key, _, value = line.partition("=")
        value = value.strip().strip('"').strip("'")
        # Drop trailing inline comments on unquoted values.
        if " #" in value and not raw.strip().split("=", 1)[1].strip().startswith(("'", '"')):
            value = value.split(" #", 1)[0].strip()
        values[key.strip()] = value
    return values


def pick(values: dict[str, str], keys: tuple[str, ...]) -> str | None:
    for key in keys:
        if values.get(key):
            return values[key]
    return None


def resolve_host(values: dict[str, str], account_id: str, forced: str | None) -> str:
    if forced:
        return PRACTICE_HOST if forced == "practice" else LIVE_HOST
    hint = (pick(values, ENV_KEYS) or "").lower()
    if "practice" in hint or "demo" in hint:
        return PRACTICE_HOST
    if "live" in hint or "trade" in hint:
        return LIVE_HOST
    # OANDA practice account ids start with 101-, live with 001-.
    return PRACTICE_HOST if account_id.startswith("101-") else LIVE_HOST


# ── api ──────────────────────────────────────────────────────────────────────
def api_get(url: str, token: str) -> dict:
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept-Datetime-Format": "RFC3339",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:300]
        if exc.code == 401:
            raise ApiError("401 unauthorized — token rejected (wrong token, or live token on the practice host)") from exc
        if exc.code == 404:
            raise ApiError("404 not found — account id is wrong for this host") from exc
        raise ApiError(f"HTTP {exc.code} from {urllib.parse.urlsplit(url).path}: {body}") from exc
    except urllib.error.URLError as exc:
        raise ApiError(f"cannot reach OANDA: {exc.reason}") from exc


def get_summary(host: str, account: str, token: str) -> dict:
    return api_get(f"{host}/v3/accounts/{account}/summary", token)["account"]


def get_closed_trades(host: str, account: str, token: str) -> list[dict]:
    """Every closed trade, walking back through pages of 500."""
    trades: list[dict] = []
    before: str | None = None
    while True:
        url = f"{host}/v3/accounts/{account}/trades?state=CLOSED&count=500"
        if before:
            url += f"&beforeID={before}"
        page = api_get(url, token).get("trades", [])
        if not page:
            break
        trades.extend(page)
        ids = [int(t["id"]) for t in page if str(t.get("id", "")).isdigit()]
        if len(page) < 500 or not ids:
            break
        before = str(min(ids))
    return trades


def get_order_fills(host: str, account: str, token: str, since: dt.datetime) -> list[dict]:
    """ORDER_FILL transactions since `since`, following OANDA's page URLs."""
    params = urllib.parse.urlencode({
        "from": since.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "type": "ORDER_FILL",
        "pageSize": 500,
    })
    index = api_get(f"{host}/v3/accounts/{account}/transactions?{params}", token)

    fills: list[dict] = []
    for page_url in index.get("pages", []):
        fills.extend(api_get(page_url, token).get("transactions", []))

    if not index.get("pages") and index.get("count"):
        # Fall back to walking ids when the index returns no page urls.
        last = int(index.get("lastTransactionID", 0))
        start = 1
        while start <= last:
            end = min(start + 999, last)
            chunk = api_get(
                f"{host}/v3/accounts/{account}/transactions/idrange"
                f"?from={start}&to={end}&type=ORDER_FILL",
                token,
            )
            fills.extend(chunk.get("transactions", []))
            start = end + 1

    return [f for f in fills if f.get("type") == "ORDER_FILL"]


# ── csv cross-check ──────────────────────────────────────────────────────────
def csv_claimed_pnl(path: Path) -> tuple[float, int, str] | None:
    """Sum whatever column in the bot's CSV looks like P&L."""
    import csv

    if not path.exists():
        return None
    with path.open(newline="", encoding="utf-8", errors="replace") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        return None

    candidates = [
        name for name in (rows[0].keys() or [])
        if name and name.strip().lower() in
        ("pnl", "pl", "profit", "realized_pnl", "realizedpl", "realised_pnl", "net", "result")
    ]
    if not candidates:
        return None

    column = candidates[0]
    total = 0.0
    counted = 0
    for row in rows:
        try:
            total += float(str(row.get(column, "")).replace("+", "").strip())
            counted += 1
        except (TypeError, ValueError):
            continue
    return total, counted, column


# ── report ───────────────────────────────────────────────────────────────────
def money(value: float, currency: str) -> str:
    return f"{value:+,.2f} {currency}"


def build_report(host: str, account: str, token: str, since: dt.datetime, csv_path: Path | None) -> dict:
    summary = get_summary(host, account, token)
    currency = summary.get("currency", "USD")

    realized = float(summary.get("pl", 0))
    financing = float(summary.get("financing", 0))
    commission = float(summary.get("commission", 0))
    balance = float(summary.get("balance", 0))
    nav = float(summary.get("NAV", balance))
    unrealized = float(summary.get("unrealizedPL", 0))

    closed = get_closed_trades(host, account, token)
    closed_pl = [float(t.get("realizedPL", 0)) for t in closed]
    winners = [p for p in closed_pl if p > 0]
    losers = [p for p in closed_pl if p < 0]
    scratches = [p for p in closed_pl if p == 0]

    fills = get_order_fills(host, account, token, since)
    fills_with_pl = [f for f in fills if float(f.get("pl", 0) or 0) != 0]

    gross_win = sum(winners)
    gross_loss = abs(sum(losers))
    profit_factor = (gross_win / gross_loss) if gross_loss > 0 else None

    return {
        "host": "practice" if host == PRACTICE_HOST else "live",
        "account": account,
        "currency": currency,
        "balance": balance,
        "nav": nav,
        "unrealized_pl": unrealized,
        "open_trade_count": int(summary.get("openTradeCount", 0)),
        "realized_pl": realized,
        "financing": financing,
        "commission": commission,
        "closed_trade_count": len(closed),
        "winners": len(winners),
        "losers": len(losers),
        "scratches": len(scratches),
        "gross_win": gross_win,
        "gross_loss": gross_loss,
        "profit_factor": profit_factor,
        "fills_since": since.strftime("%Y-%m-%d"),
        "fill_count": len(fills),
        "fills_with_nonzero_pl": len(fills_with_pl),
        "sum_fill_pl": sum(float(f.get("pl", 0) or 0) for f in fills),
        "csv": None if csv_path is None else csv_claimed_pnl(csv_path),
        "_closed": closed,
        "_fills_with_pl": fills_with_pl,
    }


def print_report(r: dict) -> None:
    cur = r["currency"]
    print(f"OANDA {r['host']} account {r['account']}")
    print("─" * 62)
    print("ACCOUNT (OANDA's own counters)")
    print(f"  balance            {r['balance']:>12,.2f} {cur}")
    print(f"  NAV                {r['nav']:>12,.2f} {cur}")
    print(f"  unrealized         {r['unrealized_pl']:>12,.2f} {cur}  ({r['open_trade_count']} open)")
    print()
    print("REALIZED — this is the only number that is cash")
    print(f"  strategy P&L       {r['realized_pl']:>12,.2f} {cur}")
    print(f"  financing          {r['financing']:>12,.2f} {cur}")
    print(f"  commission         {r['commission']:>12,.2f} {cur}")
    total = r["realized_pl"] + r["financing"] + r["commission"]
    print(f"  {'':<18} {'-' * 12}")
    print(f"  total banked       {total:>12,.2f} {cur}")
    print()
    print("CLOSED TRADES (OANDA trade objects)")
    print(f"  closed             {r['closed_trade_count']:>12d}")
    print(f"  winners            {r['winners']:>12d}")
    print(f"  losers             {r['losers']:>12d}")
    print(f"  scratches          {r['scratches']:>12d}")
    if r["profit_factor"] is not None:
        print(f"  profit factor      {r['profit_factor']:>12.2f}")
    else:
        print(f"  profit factor      {'n/a':>12}   (no losing trades yet)")
    print()
    print(f"ORDER_FILLS since {r['fills_since']}")
    print(f"  fills              {r['fill_count']:>12d}")
    print(f"  with non-zero pl   {r['fills_with_nonzero_pl']:>12d}")
    print(f"  sum of fill pl     {r['sum_fill_pl']:>12,.2f} {cur}")

    if r["_fills_with_pl"]:
        print()
        for fill in r["_fills_with_pl"]:
            when = str(fill.get("time", ""))[:19].replace("T", " ")
            print(f"  {when}  {fill.get('instrument', '?'):<8} "
                  f"units={fill.get('units', '?'):>8}  pl={float(fill.get('pl', 0)):+.4f}")

    if r["csv"]:
        claimed, rows, column = r["csv"]
        print()
        print("BOT'S CSV vs REALITY")
        print(f"  csv column '{column}' over {rows} rows: {money(claimed, cur)}")
        print(f"  OANDA realized:                        {money(r['realized_pl'], cur)}")
        gap = claimed - r["realized_pl"]
        if abs(gap) > 0.005:
            print(f"  >> OVERSTATED BY {money(gap, cur)} — the CSV is counting rolls as closes")
        else:
            print("  >> csv agrees with OANDA")

    print()
    if r["closed_trade_count"] == 0:
        print("VERDICT: zero closed trades. There is no forward result yet — not a good")
        print("one, not a bad one. Any P&L the bot reports is virtual-book, not cash.")
    else:
        print(f"VERDICT: {r['closed_trade_count']} closed trades, realized {money(r['realized_pl'], cur)}.")
        print("Judge against the pre-committed rules: >=30 closed trades or 4 weeks,")
        print("whichever is later. KILL if pf<0.9. KEEP TESTING if pf 0.9-1.1.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Report OANDA realized P&L from the API, not the bot's books.")
    parser.add_argument("--env", default="/root/oanda-bot/.env", help="env file with token and account id")
    parser.add_argument("--account", help="override account id")
    parser.add_argument("--host", choices=["live", "practice"], help="override host selection")
    parser.add_argument("--since", default="2026-08-20", help="YYYY-MM-DD for the fill listing")
    parser.add_argument("--csv", help="bot CSV to cross-check, e.g. /root/oanda-bot/oanda_trades2.csv")
    parser.add_argument("--json", action="store_true", help="emit json instead of the report")
    args = parser.parse_args(argv)

    try:
        values = read_env_file(Path(args.env))
        token = pick(values, TOKEN_KEYS)
        if not token:
            raise ApiError(f"no API token in {args.env} (looked for {', '.join(TOKEN_KEYS)})")
        account = args.account or pick(values, ACCOUNT_KEYS)
        if not account:
            raise ApiError(f"no account id in {args.env} (looked for {', '.join(ACCOUNT_KEYS)})")

        host = resolve_host(values, account, args.host)
        since = dt.datetime.strptime(args.since, "%Y-%m-%d").replace(tzinfo=dt.timezone.utc)

        report = build_report(host, account, token, since, Path(args.csv) if args.csv else None)
    except ApiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        payload = {k: v for k, v in report.items() if not k.startswith("_")}
        print(json.dumps(payload, indent=2))
    else:
        print_report(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
