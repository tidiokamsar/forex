"""MT5 servers ASTRA may connect to, by configuration (mandate 5.4, BESOINS B-001).

MetaQuotes-Demo is always allowed. Another server is added with ``ASTRA_MT5_EXTRA_SERVERS`` ("Name=IANA/Zone", several
separated by ";"), set for the web service, the worker, the CLI and the bridge. The zone is the IANA zone whose offsets
and switch dates match the server clock (most MT5 brokers run on UTC+2 in winter and UTC+3 in summer: Europe/Athens).
The bridge checks it against a live tick at connection and refuses a mismatch.

Allowing a server never allows a real account: the account must still report ACCOUNT_TRADE_MODE_DEMO.
MetaQuotes-Demo is the platform vendor's demonstration server, not a broker: its costs are not representative.
"""

from __future__ import annotations

import os
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_ZONES = {"MetaQuotes-Demo": "Europe/Athens"}
NON_REPRESENTATIVE = frozenset({"MetaQuotes-Demo"})
_NAME = re.compile(r"^[A-Za-z0-9._-]{3,64}$")


def parse_zones(text: str) -> dict[str, str]:
    zones = dict(DEFAULT_ZONES)
    for item in (part.strip() for part in (text or "").split(";")):
        if not item:
            continue
        name, sep, zone = (piece.strip() for piece in item.partition("="))
        if not sep or not _NAME.match(name) or not zone:
            raise ValueError(f"ASTRA_MT5_EXTRA_SERVERS : entrée illisible {item!r} (attendu Nom=Zone/IANA)")
        try:
            ZoneInfo(zone)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"ASTRA_MT5_EXTRA_SERVERS : fuseau inconnu {zone!r}") from exc
        zones[name] = zone
    return zones


def representative(server: str) -> bool:
    return server not in NON_REPRESENTATIVE


SERVER_ZONES = parse_zones(os.environ.get("ASTRA_MT5_EXTRA_SERVERS", ""))
ALLOWED_SERVERS = frozenset(SERVER_ZONES)


def slug(server: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", server.lower()).strip("-")
