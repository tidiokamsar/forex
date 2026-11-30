"""MetaTrader 5 DEMO data feed: account check and closed candles from the MT5 terminal running on Windows.

On a desktop, ASTRA never holds the account password: the account holder signs in once in the terminal
(password saved there), and the official ``MetaTrader5`` package (MetaQuotes Ltd., Windows only) attaches to
that running terminal. On the server (terminal under Wine, no one at the screen), the password deposited by the
account holder (deploy/astra-set-mt5-demo-password) is handed to the bridge by systemd and passed to
``initialize`` only. This module reads only; it has no order function.

Guards, checked on every connection:
- the account must report ``ACCOUNT_TRADE_MODE_DEMO`` and its server must be in ``ALLOWED_SERVERS``,
  otherwise nothing is read (a real or contest account is refused, whatever the server name says);
- the bar still forming is never returned, only closed candles.

Time: MT5 stamps bars in the trade server's clock, not UTC. On MetaQuotes-Demo that clock is UTC+2 in winter
and UTC+3 in summer with the European switch dates (``SERVER_ZONES``). Measured on 2026-10-28 (live tick
2.00 h ahead of UTC, between the European and US switches) and checked against the ECB 14:15 CET fixes: on
the 42 days where the two rules differ, the European rule is 3.36 pips from the fix on average, the US rule
(New York + 7) 11.72 pips; on 60 other days both give 1.55 pips.
"""

from __future__ import annotations

import csv
import io
import time
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from types import ModuleType
from typing import Any
from zoneinfo import ZoneInfo

from ..marketdata import (
    INSTRUMENTS,
    KIND_OHLC,
    PAIRS,  # noqa: F401 - re-exported: the bridge's tradable pairs
    Candle,
    MarketDataError,
    canonical_symbol,
    canonical_timeframe,
)
from ..ticks import server_ms_to_utc_ms

DEFAULT_TERMINAL = r"C:\Program Files\MetaTrader 5\terminal64.exe"
from ..mt5_servers import ALLOWED_SERVERS, SERVER_ZONES  # noqa: E402  (configuration: ASTRA_MT5_EXTRA_SERVERS)

CLOCK_TOLERANCE_SECONDS = 900   # a fresh tick whose server time is this far from the configured zone: refused
FRESH_TICK_SECONDS = 600        # an older tick (market closed) cannot tell the server clock: the check is skipped
CLOCK_RECHECK_SECONDS = 2.0     # a tick that looks like another zone is read again: only a moving tick is live
TIMEFRAMES = ("M5", "M15", "H1", "H4", "D1")
MAX_BARS = 100_000


class Mt5DemoError(RuntimeError):
    """The terminal is unreachable, or the account is not an allowed DEMO account: nothing was read."""


def source_name(server: str) -> str:
    return "MT5_" + server.upper().replace("-", "_")


def _load() -> ModuleType:
    try:
        import MetaTrader5  # official package, Windows only; not a dependency of the server

        return MetaTrader5
    except ImportError as exc:
        raise Mt5DemoError("paquet MetaTrader5 absent : pip install MetaTrader5 (Windows, terminal MT5 installé)") from exc


class Mt5DemoFeed:
    """Read-only access to one DEMO account of a running MT5 terminal."""

    def __init__(self, terminal_path: str = DEFAULT_TERMINAL, module: ModuleType | None = None,
                 timeout_ms: int = 20_000, credentials: tuple[int, str, str] | None = None,
                 pause: Callable[[float], None] = time.sleep) -> None:
        """``credentials`` (login, password, server) signs the terminal in, for an unattended terminal (server);
        without it the terminal must already be signed in by the account holder."""

        self.mt5 = module or _load()
        self.terminal_path = terminal_path
        self.timeout_ms = timeout_ms
        self.account: dict[str, Any] | None = None
        self._depth = 0  # the terminal connection can be entered again by the code running inside it
        self._pause = pause
        if credentials is not None and credentials[2] not in ALLOWED_SERVERS:
            raise Mt5DemoError(f"serveur {credentials[2]!r} non vérifié (autorisés : {', '.join(sorted(ALLOWED_SERVERS))})")
        self._credentials = credentials  # never logged nor returned

    def __enter__(self) -> Mt5DemoFeed:
        if self._depth == 0:
            self.connect()
        self._depth += 1
        return self

    def __exit__(self, *exc: object) -> None:
        self._depth -= 1
        if self._depth == 0:
            self.mt5.shutdown()

    def connect(self) -> dict[str, Any]:
        mt5 = self.mt5
        signin = {}
        if self._credentials is not None:
            login, password, server = self._credentials
            signin = {"login": int(login), "password": password, "server": server}
        if not mt5.initialize(path=self.terminal_path, timeout=self.timeout_ms, **signin):
            raise Mt5DemoError(f"terminal MT5 injoignable : {mt5.last_error()}")
        info = mt5.account_info()
        if info is None:
            mt5.shutdown()
            raise Mt5DemoError("aucun compte connecté dans le terminal MT5")
        if info.trade_mode != mt5.ACCOUNT_TRADE_MODE_DEMO:
            mt5.shutdown()
            raise Mt5DemoError(f"compte {info.login} refusé : ce n'est pas un compte DEMO")
        if info.server not in ALLOWED_SERVERS:
            mt5.shutdown()
            raise Mt5DemoError(f"serveur {info.server!r} non vérifié (autorisés : {', '.join(sorted(ALLOWED_SERVERS))})")
        terminal = mt5.terminal_info()
        self.account = {"login": info.login, "server": info.server, "environment": "DEMO", "currency": info.currency,
                        "balance": info.balance, "equity": info.equity, "leverage": info.leverage,
                        "margin": getattr(info, "margin", 0.0), "margin_free": getattr(info, "margin_free", info.equity),
                        "terminal_connected": bool(terminal and terminal.connected),
                        "algo_trading_enabled": bool(terminal and terminal.trade_allowed),
                        "company": str(getattr(info, "company", "") or "")[:80],
                        "margin_mode": int(getattr(info, "margin_mode", -1)),  # 0 netting, 1 exchange, 2 hedging
                        "source": source_name(info.server)}
        try:
            self.account["clock_checked"] = self._check_clock()
        except Mt5DemoError:
            mt5.shutdown()
            raise
        return self.account

    def _check_clock(self) -> bool:
        """The server clock of a fresh tick must match the configured zone (wrong zone = every time shifted)."""

        now = datetime.now(UTC)
        expected = ZoneInfo(SERVER_ZONES[self.account["server"]]).utcoffset(now.replace(tzinfo=None)).total_seconds()
        for symbol in ("EURUSD", *INSTRUMENTS):
            try:
                if not self.mt5.symbol_select(symbol, True):
                    continue
                tick = self.mt5.symbol_info_tick(symbol)
            except AttributeError:
                return False
            if tick is None or not getattr(tick, "time", 0):
                continue
            offset = int(tick.time) - now.timestamp()  # server clock minus UTC, for a tick that just arrived
            if abs(offset - expected) <= CLOCK_TOLERANCE_SECONDS:
                return True
            if all(abs(offset - h * 3600) > FRESH_TICK_SECONDS for h in range(-14, 15)):
                return False  # not a fresh tick in any whole-hour zone: the market is closed, nothing to measure
            # A tick about k hours old looks exactly like a fresh tick of another zone (market closed for an hour,
            # the Friday close). Only a tick whose time moves between two reads is live and can accuse the clock.
            self._pause(CLOCK_RECHECK_SECONDS)
            again = self.mt5.symbol_info_tick(symbol)

            def stamp(t: Any) -> int:
                return int(getattr(t, "time_msc", 0) or int(t.time) * 1000)

            if again is None or stamp(again) <= stamp(tick):
                return False
            offset = int(again.time) - datetime.now(UTC).timestamp()
            if abs(offset - expected) <= CLOCK_TOLERANCE_SECONDS:
                return True
            raise Mt5DemoError(f"horloge du serveur {self.account['server']} décalée de {offset / 3600:+.1f} h, fuseau "
                               f"configuré {expected / 3600:+.1f} h : corriger ASTRA_MT5_EXTRA_SERVERS")
        return False

    def refresh_account(self) -> dict[str, Any]:
        """The account figures as they are now (balance, equity and margins move with every price tick)."""

        info = self.mt5.account_info()
        if info is None or self.account is None:
            raise Mt5DemoError("compte indisponible")
        self.account.update(balance=info.balance, equity=info.equity, margin=getattr(info, "margin", 0.0),
                            margin_free=getattr(info, "margin_free", info.equity))
        return self.account

    def _zone(self) -> ZoneInfo:
        if self.account is None:
            raise Mt5DemoError("connect() d'abord")
        return ZoneInfo(SERVER_ZONES[self.account["server"]])

    def _utc(self, server_seconds: int) -> str:
        """A time written in the trade server's clock, as an ISO time in UTC."""

        wall = datetime.fromtimestamp(int(server_seconds), UTC).replace(tzinfo=self._zone())
        return wall.astimezone(UTC).isoformat()

    def quotes(self) -> list[dict[str, Any]]:
        """Latest bid and ask of every registry instrument the terminal quotes, with the tick time in UTC."""

        out = []
        for symbol in INSTRUMENTS:
            if not self.mt5.symbol_select(symbol, True):
                continue
            tick = self.mt5.symbol_info_tick(symbol)
            if tick is None or not tick.bid or not tick.ask:
                continue
            stamp = self._utc(tick.time) if getattr(tick, "time", 0) else datetime.now(UTC).isoformat()
            out.append({"symbol": symbol, "bid": float(tick.bid), "ask": float(tick.ask), "time": stamp})
        return out

    def catalogue(self) -> list[dict[str, Any]]:
        """Every instrument the DEMO account's server lists, read only: group, contract size, currencies, volume rules.

        Nothing is selected, subscribed or traded. The terminal answers None when it cannot list: that is an error,
        never an empty catalogue taken for the truth."""

        symbols = self.mt5.symbols_get()
        if symbols is None:
            raise Mt5DemoError(f"liste des symboles indisponible : {self.mt5.last_error()}")
        out = []
        for s in symbols:
            path = str(getattr(s, "path", "") or "")
            out.append({"name": str(s.name)[:24], "path": path[:120], "group": (path.split("\\")[0] or "?")[:40],
                        "description": str(getattr(s, "description", "") or "")[:80],
                        "contract_size": float(getattr(s, "trade_contract_size", 0) or 0),
                        "currency_base": str(getattr(s, "currency_base", "") or "")[:8],
                        "currency_profit": str(getattr(s, "currency_profit", "") or "")[:8],
                        "currency_margin": str(getattr(s, "currency_margin", "") or "")[:8],
                        "digits": int(getattr(s, "digits", 0) or 0), "volume_min": float(getattr(s, "volume_min", 0) or 0),
                        "volume_max": float(getattr(s, "volume_max", 0) or 0),
                        "volume_step": float(getattr(s, "volume_step", 0) or 0),
                        "trade_mode": int(getattr(s, "trade_mode", 0) or 0), "spread": int(getattr(s, "spread", 0) or 0),
                        "swap_long": float(getattr(s, "swap_long", 0) or 0),
                        "swap_short": float(getattr(s, "swap_short", 0) or 0),
                        "swap_mode": int(getattr(s, "swap_mode", 0) or 0),
                        "swap_rollover3days": int(getattr(s, "swap_rollover3days", 0) or 0),
                        "spread_float": bool(getattr(s, "spread_float", False)),
                        "trade_calc_mode": int(getattr(s, "trade_calc_mode", 0) or 0),
                        "trade_stops_level": int(getattr(s, "trade_stops_level", 0) or 0),
                        "margin_initial": float(getattr(s, "margin_initial", 0) or 0)})
        return out

    def ticks_range(self, symbol: str, start_utc: datetime, end_utc: datetime) -> list[tuple[int, int, float, float, int]]:
        """Raw ticks of a UTC interval from the terminal's history (LOT 3 backfill). The interval is asked in the
        server clock, as ``ticks_since`` does, then the ticks are converted to UTC and kept inside the interval."""

        mt5 = self.mt5
        if not hasattr(mt5, "copy_ticks_range"):
            raise Mt5DemoError("ce terminal ne fournit pas l'historique des ticks")
        if not mt5.symbol_select(symbol, True):
            raise Mt5DemoError(f"{symbol} indisponible")
        zone = self._zone()
        lo, hi = int(start_utc.timestamp() * 1000), int(end_utc.timestamp() * 1000)
        offset = int(zone.utcoffset(start_utc.replace(tzinfo=None)).total_seconds())
        rows = mt5.copy_ticks_range(symbol, lo // 1000 + offset - 3600, hi // 1000 + offset + 3600,
                                    getattr(mt5, "COPY_TICKS_ALL", -1))
        if rows is None:
            raise Mt5DemoError(f"historique des ticks {symbol} indisponible : {mt5.last_error()}")
        out = []
        for row in rows:
            raw = int(row["time_msc"])
            utc = server_ms_to_utc_ms(raw, zone)
            if lo <= utc < hi:
                out.append((raw, utc, float(row["bid"]), float(row["ask"]), int(row["flags"])))
        return out

    def ticks_since(self, symbol: str, after_raw_ms: int | None, count: int) -> list[tuple[int, int, float, float, int]]:
        """Raw ticks of ``symbol`` from ``after_raw_ms`` (server clock, milliseconds) on, at most ``count``.

        Each tick is (raw server-clock ms, UTC ms, bid, ask, flags). Times stay in the server clock to ask the terminal
        (no conversion on the way in), and are converted to UTC once for the server. On the first call the last minute
        is read. Ticks at exactly ``after_raw_ms`` come again: the server stores each tick once."""

        mt5 = self.mt5
        if not hasattr(mt5, "copy_ticks_from"):
            raise Mt5DemoError("ce terminal ne fournit pas les ticks")
        if not mt5.symbol_select(symbol, True):
            raise Mt5DemoError(f"{symbol} indisponible")
        if after_raw_ms is None:
            last = mt5.symbol_info_tick(symbol)
            if last is None or not getattr(last, "time", 0):
                return []
            after_raw_ms = int(getattr(last, "time_msc", 0) or last.time * 1000) - 60_000
        rows = mt5.copy_ticks_from(symbol, after_raw_ms // 1000, count, getattr(mt5, "COPY_TICKS_ALL", -1))
        if rows is None:
            raise Mt5DemoError(f"ticks {symbol} indisponibles : {mt5.last_error()}")
        zone = self._zone()
        out = []
        for row in rows:
            raw = int(row["time_msc"])
            if raw < after_raw_ms:
                continue
            out.append((raw, server_ms_to_utc_ms(raw, zone), float(row["bid"]), float(row["ask"]), int(row["flags"])))
        return out

    def _deal(self, d: Any) -> dict[str, Any]:
        return {"ticket": int(d.ticket), "order": int(d.order), "position_id": int(d.position_id), "ts": self._utc(d.time),
                "symbol": d.symbol or "", "type": int(d.type), "entry": int(d.entry), "volume": float(d.volume),
                "price": float(d.price), "commission": float(d.commission), "swap": float(d.swap), "fee": float(d.fee),
                "profit": float(d.profit), "magic": int(d.magic), "comment": str(d.comment or "")[:60], "reason": int(d.reason)}

    def _order(self, o: Any) -> dict[str, Any]:
        return {"ticket": int(o.ticket), "position_id": int(o.position_id), "ts": self._utc(o.time_setup),
                "symbol": o.symbol or "", "type": int(o.type), "state": int(o.state), "volume": float(o.volume_initial),
                "magic": int(o.magic), "comment": str(o.comment or "")[:60]}

    def history(self, days: int = 30) -> dict[str, Any]:
        """The broker's own deal and order history (times in UTC). A terminal that has not loaded its history answers
        empty, so three questions are asked in turn and the one that answered is reported: the recent window, a very
        wide window, then each open position by its ticket. Nothing is invented: an empty answer stays empty."""

        mt5 = self.mt5
        end = datetime.now(UTC).replace(tzinfo=None) + timedelta(days=1)
        wide = datetime(2015, 1, 1, tzinfo=UTC).replace(tzinfo=None)
        attempts = [("fenêtre récente", end - timedelta(days=days + 1)), ("fenêtre large", wide)]
        deals: dict[int, dict[str, Any]] = {}
        orders: dict[int, dict[str, Any]] = {}
        answered = "aucune réponse"
        for label, start in attempts:
            for d in mt5.history_deals_get(start, end) or ():
                deals[int(d.ticket)] = self._deal(d)
            for o in mt5.history_orders_get(start, end) or ():
                orders[int(o.ticket)] = self._order(o)
            if deals or orders:
                answered = label
                break
        if not deals:
            for p in mt5.positions_get() or ():
                for d in mt5.history_deals_get(position=int(p.ticket)) or ():
                    deals[int(d.ticket)] = self._deal(d)
                for o in mt5.history_orders_get(position=int(p.ticket)) or ():
                    orders[int(o.ticket)] = self._order(o)
            if deals or orders:
                answered = "par position ouverte (le reste de l'historique n'est pas chargé par ce terminal)"
        return {"deals": sorted(deals.values(), key=lambda d: (d["ts"], d["ticket"])),
                "orders": sorted(orders.values(), key=lambda o: (o["ts"], o["ticket"])), "answered": answered,
                "last_error": str(mt5.last_error())}

    def candles(self, symbol: str, timeframe: str, count: int) -> list[Candle]:
        """The ``count`` most recent closed candles, timestamps in UTC (bar open time)."""

        try:
            symbol, timeframe = canonical_symbol(symbol), canonical_timeframe(timeframe)
        except MarketDataError as exc:
            raise Mt5DemoError(str(exc)) from exc
        if symbol not in INSTRUMENTS or timeframe not in TIMEFRAMES:
            raise Mt5DemoError(f"série non prise en charge : {symbol} {timeframe}")
        if not 1 <= count <= MAX_BARS:
            raise Mt5DemoError(f"nombre de bougies entre 1 et {MAX_BARS}")
        mt5 = self.mt5
        if not mt5.symbol_select(symbol, True):
            raise Mt5DemoError(f"symbole {symbol} indisponible : {mt5.last_error()}")
        # Position 1 skips the bar still forming at position 0.
        rates = mt5.copy_rates_from_pos(symbol, getattr(mt5, f"TIMEFRAME_{timeframe}"), 1, count)
        if rates is None:
            raise Mt5DemoError(f"historique {symbol} {timeframe} indisponible : {mt5.last_error()}")
        return to_candles(rates, symbol, timeframe, self._zone(), self.account["source"])


def to_candles(rates: Iterable[Any], symbol: str, timeframe: str, zone: ZoneInfo, source: str) -> list[Candle]:
    result = []
    for row in rates:
        # The server clock is written as if it were UTC seconds: read it as wall time in the server zone.
        wall = datetime.fromtimestamp(int(row["time"]), UTC).replace(tzinfo=zone)
        result.append(Candle(symbol, timeframe, wall.astimezone(UTC), float(row["open"]), float(row["high"]),
                             float(row["low"]), float(row["close"]), float(row["tick_volume"]), source, KIND_OHLC))
    return result


def to_csv(candles: Iterable[Candle]) -> bytes:
    """CSV in the dashboard import format (UTC timestamps)."""

    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["timestamp", "open", "high", "low", "close", "volume"])
    for c in candles:
        writer.writerow([c.timestamp.strftime("%Y-%m-%d %H:%M:%S"), repr(c.open), repr(c.high), repr(c.low),
                         repr(c.close), repr(c.volume)])
    return out.getvalue().encode()
