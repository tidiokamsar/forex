"""Rollover verdict (LOT 3, master document 5.3, mandate 5.5): one pre-registered experiment, decided, not pursued.

Data: hourly summaries of the broker's real bid/ask ticks (first and last bid and ask of each UTC hour, median and
90th percentile spread), read back from the terminal's tick history by the bridge and, from LOT 1 on, from the
recorded ticks. Prices are executable: a long position over an hour buys at the first ask and sells at the last bid;
a short sells at the first bid and buys back at the last ask.

The rollover is the server's midnight (MetaQuotes-Demo: Europe/Athens), so 22:00 UTC in winter and 21:00 UTC in
summer, computed for each day from the zone and its clock changes, never set by hand. The window is the two hours
before it and the two hours from it (in winter 20:00 to 23:59 UTC, the hours the first study pointed at).

Rule, fixed before the test and written in the sheet: on the study period (the first 70 % of the days), each
instrument and window hour gets the sign of its mean mid move when |t| >= 2, else no position. On the sealed period
(the last 30 %, never used before), those positions are held each day at executable prices; the daily portfolio return
is the mean of the positions taken. Criterion: annualised net Sharpe above 1 (PRESET), otherwise the track is closed.

Under ``SIX_MONTHS_DAYS`` days the verdict is provisional; ``maybe_reevaluate`` registers and runs a new sheet once,
when six months exist.
"""

from __future__ import annotations

import math
import statistics
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from . import __version__
from .evidence import EvidenceError, EvidenceRegistry, sha_of
from .marketdata import INSTRUMENTS

ZONE = ZoneInfo("Europe/Athens")  # MetaQuotes-Demo server clock (same as brokers.mt5_demo.SERVER_ZONES)
OFFSETS = (-2, -1, 0, 1)          # window hours, relative to the rollover hour
T_MIN = 2.0
STUDY_SHARE = 0.7
SHARPE_MIN = 1.0                  # PRESET (master document 5.3)
SIX_MONTHS_DAYS = 126             # trading days in about six months
DAYS_PER_YEAR = 252
TITLE = "Rollover 20-23 UTC"
COMPLETE_LABEL = "univers complet"
OUT_OF_SAMPLE_LABEL = "hors échantillon"
OUT_OF_SAMPLE_DAYS = 60  # new trading days needed for the run on days never seen


def rollover_hour_utc(day: datetime) -> int:
    """UTC hour of the server's midnight on that day."""

    local_midnight = datetime(day.year, day.month, day.day, tzinfo=ZONE)
    return local_midnight.astimezone(UTC).hour


def hourly_from_ticks(symbol: str, ticks: list[tuple[int, int, float, float, int]]) -> list[dict[str, Any]]:
    """Ticks (raw ms, UTC ms, bid, ask, flags) to one row per UTC hour with its first and last bid and ask."""

    pip = INSTRUMENTS[symbol].pip
    groups: dict[str, list[tuple[int, float, float]]] = {}
    for _, utc_ms, bid, ask, _ in sorted(ticks, key=lambda t: t[1]):
        hour = datetime.fromtimestamp(utc_ms / 1000, UTC).replace(minute=0, second=0, microsecond=0).isoformat()
        groups.setdefault(hour, []).append((utc_ms, bid, ask))
    rows = []
    for hour, items in sorted(groups.items()):
        spreads = sorted((a - b) / pip for _, b, a in items)
        rows.append({"symbol": symbol, "hour": hour, "first_bid": items[0][1], "first_ask": items[0][2],
                     "last_bid": items[-1][1], "last_ask": items[-1][2],
                     "median_spread_pips": round(statistics.median(spreads), 4),
                     "p90_spread_pips": round(spreads[min(len(spreads) - 1, int(0.9 * len(spreads)))], 4),
                     "ticks": len(items)})
    return rows


def position_return(row: dict[str, Any], side: int) -> float:
    if side > 0:
        return row["last_bid"] / row["first_ask"] - 1
    if side < 0:
        return row["first_bid"] / row["last_ask"] - 1
    return 0.0


def _mid_move(row: dict[str, Any]) -> float:
    start = (row["first_bid"] + row["first_ask"]) / 2
    return ((row["last_bid"] + row["last_ask"]) / 2) / start - 1


def _offset(row: dict[str, Any]) -> int | None:
    moment = datetime.fromisoformat(row["hour"])
    for delta in OFFSETS:
        if moment.hour == (rollover_hour_utc(moment - timedelta(hours=delta)) + delta) % 24:
            return delta
    return None


def _days(rows: list[dict[str, Any]]) -> list[str]:
    return sorted({r["hour"][:10] for r in rows})


def bonferroni_z(tests: int, alpha: float = 0.05) -> float:
    """Two-sided normal threshold for ``tests`` simultaneous tests at a family error rate of ``alpha``."""

    return statistics.NormalDist().inv_cdf(1 - alpha / (2 * max(1, tests)))


def split(rows: list[dict[str, Any]], at: str | None = None) -> tuple[list[str], list[str]]:
    """Study days then sealed days: the first 70 % of the days, or everything before ``at`` (an ISO date-time)."""

    days = _days(rows)
    if at:
        return [d for d in days if d < at[:10]], [d for d in days if d >= at[:10]]
    cut = max(1, int(len(days) * STUDY_SHARE))
    return days[:cut], days[cut:]


def choose(rows: list[dict[str, Any]], study_days: set[str], t_min: float = T_MIN) -> dict[str, int]:
    """Sign per instrument and window offset from the study period only (|t| >= t_min), else no position."""

    moves: dict[str, list[float]] = {}
    for r in rows:
        if r["hour"][:10] in study_days:
            off = _offset(r)
            if off is not None:
                moves.setdefault(f"{r['symbol']}|{off}", []).append(_mid_move(r))
    rule = {}
    for key, values in sorted(moves.items()):
        if len(values) >= 20 and statistics.pstdev(values) > 0:
            t = statistics.fmean(values) / (statistics.pstdev(values) / math.sqrt(len(values)))
            if abs(t) >= t_min:
                rule[key] = 1 if t > 0 else -1
    return rule


def evaluate(rows: list[dict[str, Any]], rule: dict[str, int], sealed_days: set[str]) -> dict[str, Any]:
    daily: dict[str, list[float]] = {}
    for r in rows:
        if r["hour"][:10] not in sealed_days:
            continue
        off = _offset(r)
        side = rule.get(f"{r['symbol']}|{off}", 0) if off is not None else 0
        if side:
            daily.setdefault(r["hour"][:10], []).append(position_return(r, side))
    series = [statistics.fmean(daily.get(d, [0.0]) or [0.0]) for d in sorted(sealed_days)]
    sd = statistics.pstdev(series) if len(series) > 1 else 0.0
    sharpe = statistics.fmean(series) / sd * math.sqrt(DAYS_PER_YEAR) if sd > 0 else 0.0
    return {"metrics": {"net_sharpe": round(sharpe, 4),
                        "net_pct_year": round(statistics.fmean(series) * DAYS_PER_YEAR * 100, 4) if series else 0.0,
                        "days": len(series), "positions": sum(len(v) for v in daily.values())},
            "prices": "exécutables : achat à l'Ask, vente au Bid, écart réel de chaque heure"}


def uncertainty(metrics: dict[str, Any]) -> dict[str, Any]:
    """Standard error and 95 % interval of the annualised Sharpe (Lo, 2002, independent days), and what the sample
    size allows: with few days, a strategy without any edge often shows a Sharpe above 1."""

    days, sharpe = int(metrics["days"]), float(metrics["net_sharpe"])
    if days < 2:
        return {"days": days, "sharpe_se": None, "sharpe_ci95": [None, None], "conclusive": False,
                "chance_above_1_without_edge": None}
    daily = sharpe / math.sqrt(DAYS_PER_YEAR)
    se = math.sqrt((1 + 0.5 * daily * daily) / days) * math.sqrt(DAYS_PER_YEAR)
    null_se = math.sqrt(DAYS_PER_YEAR / days)
    return {"days": days, "sharpe_se": round(se, 4),
            "sharpe_ci95": [round(sharpe - 1.96 * se, 4), round(sharpe + 1.96 * se, 4)],
            "conclusive": sharpe - 1.96 * se > 0,
            "chance_above_1_without_edge": round(1 - statistics.NormalDist().cdf(SHARPE_MIN / null_se), 4)}


def _sheet(rows: list[dict[str, Any]], label: str, t_min: float, tests: int, split_at: str | None,
           prior_exposure: str = "aucune") -> dict[str, Any]:
    study, sealed = split(rows, split_at)
    if not sealed or not study:
        raise EvidenceError("historique trop court pour une période d'étude et une période scellée")
    end = (datetime.fromisoformat(sealed[-1]) + timedelta(days=1)).replace(tzinfo=UTC).isoformat()
    boundary = split_at or f"{sealed[0]}T00:00:00+00:00"
    return {"title": f"{TITLE} ({label})",
            "economic_reason": "au rollover, les fournisseurs de liquidité élargissent l'écart et règlent le financement "
                               "de nuit : un mouvement de prix récurrent peut exister, mais il est peut-être payé "
                               "entièrement par l'écart. Test unique pour trancher.",
            "source": "ticks Bid/Ask du terminal MT5 (MetaQuotes-Demo, NON_REPRESENTATIF d'un courtier)",
            "universe": sorted({r["symbol"] for r in rows}), "horizon": "1 heure, fenêtre de 4 heures autour du rollover",
            "study_period": [f"{study[0]}T00:00:00+00:00", boundary],
            "sealed_test_period": [boundary, end],
            "parameters": {"offsets": list(OFFSETS), "t_min": t_min, "study_share": STUDY_SHARE, "tests": tests,
                           "selection": "seuil de Bonferroni à 5 % sur le nombre d'heures-instruments testées",
                           "split_at": split_at or "70 % des jours"},
            "costs": "écart réel de chaque heure, entrée à l'Ask et sortie au Bid ; pas de commission sur ce compte",
            "expected_result": "Sharpe net annualisé > 1 sur la période scellée, publié avec son intervalle à 95 %",
            "abandon_criterion": "Sharpe net annualisé <= 1 sur la période scellée : piste close",
            "abandon_rule": {"metric": "net_sharpe", "op": "<=", "threshold": SHARPE_MIN},
            # what earlier runs already looked at inside this sheet's sealed period, written before the test
            "prior_exposure": prior_exposure,
            "planned_variants": 1, "code_version": __version__, "data_sha256": sha_of(rows)}


def _split_of(sheet: dict[str, Any]) -> str | None:
    at = sheet["parameters"].get("split_at")
    return at if isinstance(at, str) and at[:4].isdigit() else None


def _final_result(rows: list[dict[str, Any]], sheet: dict[str, Any]) -> dict[str, Any]:
    params = sheet["parameters"]
    study, sealed = split(rows, _split_of(sheet))
    rule = choose(rows, set(study), float(params["t_min"]))
    result = evaluate(rows, rule, set(sealed))
    if "tests" in params:  # second design (D-019): the Sharpe never goes without its uncertainty
        result = {**result, "uncertainty": uncertainty(result["metrics"]), "design": 2}
    return {**result, "rule": rule}


def run_final(registry: EvidenceRegistry, hid: int, rows: list[dict[str, Any]], now: datetime) -> dict[str, Any]:
    sheet = registry.hypothesis(hid)["sheet"]
    return registry.record_experiment(hid, "FINAL", {"offsets": list(OFFSETS), "t_min": sheet["parameters"]["t_min"]},
                                      sha_of(rows), _final_result(rows, sheet), now)


def prior_exposure(registry: EvidenceRegistry) -> str:
    """What the earlier rollover sheets already opened: written in the next sheet so that nobody reads its sealed
    period as data never seen when part of it was."""

    seen = [f"fiche n° {h['id']} ({h['sheet']['title']}, {h['status']}) a déjà ouvert la période "
            f"{h['sheet']['sealed_test_period'][0][:10]} à {h['sheet']['sealed_test_period'][1][:10]} pour "
            f"{', '.join(h['sheet']['universe'])}"
            for h in registry.all() if str(h["sheet"].get("title", "")).startswith(TITLE) and h["final_accesses"]]
    return " ; ".join(seen) if seen else "aucune"


def run_experiment(registry: EvidenceRegistry, rows: list[dict[str, Any]], now: datetime,
                   label: str = "provisoire", split_at: str | None = None) -> dict[str, Any]:
    """Register the sheet, record the study (the positions chosen), open the sealed period once, give the verdict."""

    tests = len({r["symbol"] for r in rows}) * len(OFFSETS)
    t_min = bonferroni_z(tests)
    sheet = _sheet(rows, label, t_min, tests, split_at, prior_exposure(registry))
    hid = registry.register(sheet, now)
    study, _ = split(rows, split_at)
    rule = choose(rows, set(study), t_min)
    params = {"offsets": list(OFFSETS), "t_min": t_min}
    registry.record_experiment(hid, "STUDY", params, sheet["data_sha256"],
                               {"rule": rule, "study_days": len(study), "tests": tests}, now)
    final = run_final(registry, hid, rows, now)
    if not rule:
        finding = "AUCUNE_HEURE_RETENUE"  # nothing passed the selection: nothing was traded, there is no effect to cost
    elif final["abandon"]:
        finding = "HEURES_RETENUES_PERDANTES_OU_INSUFFISANTES"
    else:
        finding = "HEURES_RETENUES_GAGNANTES"
    return {"hypothesis_id": hid, "final_run_id": final["run_id"], "rule": rule, "tests": tests, "t_min": round(t_min, 4),
            "metrics": final["result"]["metrics"], "uncertainty": final["result"]["uncertainty"],
            "verdict": "PISTE_CLOSE" if final["abandon"] else "PISTE_OUVERTE", "finding": finding,
            "conclusive": bool(final["result"]["uncertainty"]["conclusive"]), "prior_exposure": sheet["prior_exposure"],
            "provisional": len(_days(rows)) < SIX_MONTHS_DAYS,
            "study_period": sheet["study_period"], "sealed_period": sheet["sealed_test_period"],
            "costs": sheet["source"]}


def replay(registry: EvidenceRegistry, rows: list[dict[str, Any]], run_id: int) -> dict[str, Any]:
    """Recompute a FINAL run from the rows with the parameters of its sheet; identical or not."""

    sheet = registry.hypothesis(registry.run_hypothesis(run_id))["sheet"]
    digest = sha_of(_final_result(rows, sheet))
    return {"run_id": run_id, "identical": digest == registry.recorded_sha(run_id), "result_sha256": digest}


def _days_per_symbol(rows: list[dict[str, Any]], since: str = "") -> dict[str, int]:
    seen: dict[str, set[str]] = {}
    for r in rows:
        if r["hour"] >= since:
            seen.setdefault(r["symbol"], set()).add(r["hour"][:10])
    return {symbol: len(days) for symbol, days in seen.items()}


def maybe_reevaluate(registry: EvidenceRegistry, rows: list[dict[str, Any]], now: datetime,
                     expected: tuple[str, ...] | None = None) -> dict[str, Any] | None:
    """The automatic runs, each once. First the complete run: every expected instrument must have six months of
    hourly rows (the 16-11 run started while the history was still being backfilled: 4 instruments out of 19).
    Then, once ``OUT_OF_SAMPLE_DAYS`` new days exist for every instrument, a run whose sealed period is only those
    days, which no earlier run has seen."""

    coverage = _days_per_symbol(rows)
    if not coverage or (expected and any(symbol not in coverage for symbol in expected)):
        return None
    if min(coverage.values()) < SIX_MONTHS_DAYS:
        return None
    complete = registry.find(f"{TITLE} ({COMPLETE_LABEL})")
    if not complete:
        return run_experiment(registry, rows, now, label=COMPLETE_LABEL)
    if registry.find(f"{TITLE} ({OUT_OF_SAMPLE_LABEL})"):
        return None
    end = complete[0]["sheet"]["sealed_test_period"][1]
    fresh = _days_per_symbol(rows, since=end)
    if any(fresh.get(symbol, 0) < OUT_OF_SAMPLE_DAYS for symbol in coverage):
        return None
    return run_experiment(registry, rows, now, label=OUT_OF_SAMPLE_LABEL, split_at=end)
