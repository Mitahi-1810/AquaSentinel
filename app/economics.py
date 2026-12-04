"""Water economics: IWA water balance, infrastructure leakage index and the cost of waiting.

This layer does not change the ranking. It translates each ranked item into the units a utility manager and a
regulator use: kilolitres, taka, people, and the IWA performance indicators.

Sources and assumptions (also in docs/DATA_NOTE.md):
  * Production cost Tk 25 per kL: Dhaka WASA's managing director, as reported in the press. Real losses are valued at
    production cost because the utility paid to produce and pump that water.
  * Residential tariff Tk 15.18 per kL: as reported in the press. Apparent losses (meter error, theft, billing) are valued
    at tariff because that water reached a customer and the loss is revenue.
  * UARL (IWA Water Loss Task Force, Lambert et al. 1999): (18 x Lm + 0.8 x Nc + 25 x Lp) x P litres per day, with Lm
    mains km, Nc service connections, Lp private pipe km (taken as 0: meters at the property line) and P pressure in
    metres. The formula is only calibrated for Nc > 3,000 and P > 25 m. Dhaka DMAs are below both, so the ILI shown here
    is indicative and is labelled that way.
  * Connections: Dhaka connections serve multi-storey buildings, so Nc is estimated as population / 40 (assumption).
  * Leak flow is converted from night flow to daily volume with a night-day factor of 20 h (FAVAD practice, range 16-24 h).
  * People-equivalent uses 150 litres per person per day (assumption for a Dhaka residential customer).
  * A crew shift is costed at Tk 12,000 (assumption) to give a payback time for sending a crew.

Why we do not use absolute minimum-night-flow (BABE) leakage: Dhaka buildings refill underground and rooftop tanks at
night, so a large share of night inflow is legitimate and unmetered in time. Absolute MNF methods would read that as
leakage. We estimate the new loss from change against each DMA's own baseline instead.
"""
from .util import clamp

PROD_COST_TK_KL = 25.0
TARIFF_TK_KL = 15.18
PERSONS_PER_CONNECTION = 40
NDF_HOURS = 20.0
LPCD = 150.0
CREW_SHIFT_TK = 12000.0
NOMINAL_KPA = 180.0
EVENT_MIN_UPLIFT = 0.05

ASSUMPTIONS = {
    "production_cost_tk_per_kl": PROD_COST_TK_KL, "tariff_tk_per_kl": TARIFF_TK_KL,
    "persons_per_connection": PERSONS_PER_CONNECTION, "night_day_factor_h": NDF_HOURS,
    "litres_per_person_day": LPCD, "crew_shift_cost_tk": CREW_SHIFT_TK, "nominal_pressure_kpa": NOMINAL_KPA,
}


def _ili_band(ili):
    # World Bank Institute banding for developing countries (Liemberger & McKenzie): A < 4, B 4-8, C 8-16, D > 16
    if ili is None:
        return None
    return "A" if ili < 4 else "B" if ili < 8 else "C" if ili < 16 else "D"


BAND_MEANING = {
    "A": "further loss reduction may be uneconomic; focus on pressure and speed of repair",
    "B": "potential for marked improvement through pressure management and active leak control",
    "C": "poor leakage record; tolerable only where water is cheap and plentiful",
    "D": "highly inefficient use of resources; leakage reduction is the priority",
}


def _pressure_m(dma_id, snap):
    evs = [e for e in snap.pressure_events if e["dma_id"] == dma_id and e.get("pressure_kpa") is not None]
    if evs:
        kpa = sorted(evs, key=lambda e: e["ts_start"])[-1]["pressure_kpa"]
        return kpa / 9.81, f"latest pressure event {kpa:.0f} kPa"
    return NOMINAL_KPA / 9.81, f"no pressure reading; {NOMINAL_KPA:.0f} kPa service nominal assumed"


def _event_history(t):
    """Trailing days whose night flow sits above the DMA's own baseline: how long the current event has run."""
    series = [s for s in (t.get("series") or [])]
    base = (t.get("baseline") or {}).get("nf_median")
    if not series or not base:
        return 0, 0.0
    days, kl = 0, 0.0
    for s in reversed(series):
        excess = s["nf"] - base
        if excess <= max(EVENT_MIN_UPLIFT * base, 0.3) or "stale" in (s.get("flags") or []):
            break
        days += 1
        kl += excess * NDF_HOURS
    return days, kl


def for_dma(dma, t, imp, snap):
    if not t or not t.get("available"):
        return None
    day, b, latest = t["day"], t["baseline"], t["latest"]
    billing = day.get("billing_artifact", 0) >= 0.5
    # Water balance: on a billing-distorted day the metered figure is not usable, so fall back to the baseline balance.
    if billing:
        system_input, billed, basis = b["inflow_median"], b["cons_median"], "baseline median (today's billing is distorted)"
    else:
        system_input, billed, basis = latest["inflow"], latest["cons"], f"metered day {latest['ts'][:10]}"
    nrw = max(0.0, system_input - billed)
    nrw_pct = nrw / system_input * 100 if system_input else None

    pop = dma.get("population_est") or 0
    lm = dma.get("pipe_km_est") or 0
    nc = pop / PERSONS_PER_CONNECTION if pop else 0
    p_m, p_src = _pressure_m(dma["dma_id"], snap)
    uarl_kl = (18 * lm + 0.8 * nc) * p_m / 1000 if lm and nc else None
    ili_max = nrw / uarl_kl if uarl_kl else None
    validity = []
    if nc and nc < 3000:
        validity.append(f"about {nc:,.0f} connections (formula calibrated above 3,000)")
    if p_m < 25:
        validity.append(f"pressure about {p_m:.0f} m (formula calibrated above 25 m)")

    band = (imp or {}).get("nrw_band_kl_day") or {}
    excess_kl_d = (band.get("low", 0) + band.get("high", 0)) / 2 if band.get("high", 0) >= 3 else 0.0
    days_running, lost_kl = _event_history(t)
    cost_day = excess_kl_d * PROD_COST_TK_KL
    payback_h = CREW_SHIFT_TK / (cost_day / 24) if cost_day > 0 else None
    stale = "stale" in (latest.get("flags") or [])

    return {
        "balance": {"system_input_kl": round(system_input, 1), "billed_metered_kl": round(billed, 1),
                    "nrw_kl": round(nrw, 1), "nrw_pct": round(nrw_pct, 1) if nrw_pct is not None else None,
                    "basis": basis, "nrw_value_tk_day": [round(nrw * TARIFF_TK_KL), round(nrw * PROD_COST_TK_KL)]},
        "iwa": {"uarl_kl_day": round(uarl_kl, 1) if uarl_kl else None, "ili_max": round(ili_max, 1) if ili_max else None,
                "band": _ili_band(ili_max), "band_meaning": BAND_MEANING.get(_ili_band(ili_max)),
                "pressure_m": round(p_m, 1), "pressure_source": p_src, "connections_est": round(nc),
                "indicative": bool(validity), "validity_notes": validity,
                "note": "upper bound: treats all NRW as real loss; IWA UARL with Lp = 0"},
        "event": {"excess_kl_day": round(excess_kl_d, 1), "cost_of_waiting_tk_day": round(cost_day),
                  "people_equivalent": round(excess_kl_d * 1000 / LPCD), "days_running": days_running,
                  "lost_so_far_kl": round(lost_kl), "lost_so_far_tk": round(lost_kl * PROD_COST_TK_KL),
                  "crew_shift_payback_h": round(payback_h, 1) if payback_h else None,
                  "basis": band.get("method") or "no material excess", "stale_inputs": stale},
    }


def city_summary(items):
    ev = [it.get("economics") for it in items if it.get("economics")]
    active = [it for it in items if (it.get("economics") or {}).get("event", {}).get("excess_kl_day", 0) > 0]
    nrw = sum(e["balance"]["nrw_kl"] for e in ev)
    inflow = sum(e["balance"]["system_input_kl"] for e in ev)
    excess = sum(e["event"]["excess_kl_day"] for e in ev)
    return {"dmas_with_economics": len(ev), "nrw_kl_day": round(nrw), "system_input_kl_day": round(inflow),
            "nrw_pct": round(nrw / inflow * 100, 1) if inflow else None,
            "active_events": len(active), "event_excess_kl_day": round(excess),
            "cost_of_waiting_tk_day": round(excess * PROD_COST_TK_KL), "people_equivalent": round(excess * 1000 / LPCD),
            "assumptions": ASSUMPTIONS}
