"""plots and tables for the manual."""
import argparse
import json
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PLOTS, TABLES, SCREENS = ROOT / "manual/assets/plots", ROOT / "manual/generated", ROOT / "manual/assets/screens"
SITES = {"RS03AXPS": "Axial Base", "RS01SBPS": "Slope Base", "CE04OSPS": "Oregon Offshore"}
SHIP, RAW, FIXED, BOTTLE, GREY = "#111111", "#a0672b", "#d62728", "#2e8b57", "#8a8a8a"            # the viewer's colours
FLAG = {0: ("no calibration", "#d9d9d9"), 1: ("no correction needed", "#7fb3d5"), 2: ("corrected", "#1f4e79"), 3: ("withheld", "#f0b27a"), 4: ("OOI annotation", "#9b59b6"),
        6: ("conductivity drop", "#c0392b"), 7: ("nitrate drift", "#d4ac0d"), 8: ("sensor failed until recovery", "#5d4037")}
EXAMPLE = {"salinity": "2025-RS01SBPS", "oxygen": "2025", "nitrate": "2017-CE04OSPS"}
VAR = {"salinity": ("offset to add (PSU)", 0.0, "salinity_resolution_psu", "{:+.3f}"), "oxygen": ("gain to multiply by", 1.0, "oxygen_resolution_gain", "{:.3f}"),
       "nitrate": ("offset to add (µmol/L)", 0.0, None, "{:+.2f}")}
plt.rcParams.update({"figure.dpi": 100, "savefig.dpi": 170, "font.size": 10, "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
                     "grid.color": "#e6e6e6", "grid.linewidth": 0.7, "axes.axisbelow": True, "legend.frameon": False, "font.family": "DejaVu Sans"})


def site_of(run: str) -> str:
    return run.split("-")[1] if "-" in run else "RS03AXPS"


def folder(run: str, variable: str) -> Path:
    return ROOT / "outputs" / run / ("" if variable == "salinity" else variable)


def record(run: str, variable: str) -> dict:
    return json.loads((folder(run, variable) / "calibration_record.json").read_text(encoding="utf8"))


def band(variable: str, cfg: dict) -> float:
    return cfg["nitrate"]["accuracy_um"] if variable == "nitrate" else cfg["deployments"][VAR[variable][2]]


def save(fig, name: str) -> None:
    fig.savefig(PLOTS / f"{name}.png", bbox_inches="tight", facecolor="white")
    plt.close(fig)


def table(name: str, d: pd.DataFrame) -> None:
    """markdown table, numbers as text."""
    cell = lambda x: "" if x is None or (isinstance(x, float) and np.isnan(x)) else str(x).replace("|", "\\|")  # noqa: E731
    rows = [list(d.columns), ["---"] * len(d.columns), *d.to_numpy(object).tolist()]
    (TABLES / f"{name}.md").write_text("\n".join("| " + " | ".join(map(cell, r)) + " |" for r in rows) + "\n", encoding="utf8", newline="\n")


# ---------------------------------------------------------------- plots

def all_runs(cal: pd.DataFrame, variable: str, cfg: dict) -> None:
    """every calibration value by year, site."""
    label, zero, _, _ = VAR[variable]
    fig, axes = plt.subplots(1, 3, figsize=(11, 3.6), sharey=True, sharex=True, layout="constrained")
    c, w = cal[cal["variable"] == variable], band(variable, cfg)
    for ax, (site, name) in zip(axes, SITES.items()):
        d = c[c["run"].map(site_of) == site]
        ax.axhspan(zero - w, zero + w, color="#e8f3ec", zorder=0, label="no correction needed")
        ax.axhline(zero, color=GREY, lw=0.8)
        used = d["decision"].isin(["valid", "valid in a window"])
        for sel, fc, text in ((used & d["correction_needed"], FIXED, "correction applied"), (used & ~d["correction_needed"], SHIP, "used, no correction needed"),
                              (d["decision"] == "withheld", "white", "withheld"), (d["decision"].str.startswith("end"), "#bbbbbb", "end of deployment")):
            if sel.any() or site == "RS03AXPS":
                ax.scatter(d.loc[sel, "run"].str[:4].astype(int), d.loc[sel, "value"], s=46, facecolor=fc, edgecolor=GREY if fc == "white" else fc, linewidth=1.5, label=text, zorder=3)
        ax.set_title(name, loc="left", fontweight="bold", fontsize=10)
        ax.set_xticks(range(2015, 2026, 2))
    axes[0].set_ylabel(label)
    handles, names = axes[0].get_legend_handles_labels()
    keep = [i for i, n in enumerate(names) if n != "end of deployment" or variable == "nitrate"]
    fig.legend([handles[i] for i in keep], [names[i] for i in keep], loc="outside lower center", ncol=3)
    save(fig, f"{variable}_all_runs")


def example_profile(variable: str, units: str) -> None:
    """salinity or oxygen profiles of one run."""
    run = EXAMPLE[variable]
    f, rec = folder(run, variable), record(run, variable)
    primary = rec["rca:primaryVariant"]
    b = pd.read_csv(f / "binned_profiles.csv", low_memory=False).query("variant_id == @primary")
    fixed = "offset_corrected" if variable == "salinity" else "corrected"
    if variable == "salinity":
        s = pd.read_csv(f / "reference_ctd_profile.csv").query("in_downcast_reference")
        s = s.rename(columns={"depSM": "z", "sal00": "x", "t090C": "t"})
        k = pd.read_csv(f / "bottle_check.csv").query("sensor == 'sal00'").rename(columns={"DepSM": "z", "bottle_salinity": "x"})
        k = k[~k["outlier"].astype(bool) & ~k["excluded_by_flag"].fillna(False).astype(bool)]
    else:
        s = pd.read_csv(f / "ctd_o2_profiles.csv", low_memory=False).query("variant_id == @primary").rename(columns={"depth_m": "z", "o2_ctd_calibrated_umolkg": "x", "temperature_c": "t"})
        k = pd.read_csv(f / "winkler_check.csv").query("variant_id == @primary").rename(columns={"winkler_depth_m": "z", "o2_winkler_umolkg": "x"})
    deepest = b.loc[b["raw"].notna(), "depth_bin_m"].max()
    full, s, k, used = s, s[s["z"] <= deepest + 5], k[k["z"] <= deepest + 5], b.dropna(subset=["raw", "reference"])
    top = used["depth_bin_m"].min()
    ship = "ship CTD" if variable == "salinity" else "ship CTD, Winkler-calibrated"
    fig, ax = plt.subplots(1, 3, figsize=(11, 4.6), layout="constrained", width_ratios=[1, 1, 0.9])
    ax[0].axhspan(top, deepest, color="#f3f3f3", zorder=0)
    ax[0].plot(s["x"], s["z"], color=SHIP, lw=1.5, label=ship)
    ax[0].plot(b["raw"], b["depth_bin_m"], color=RAW, lw=1.5, ls="--", label="profiler, raw")
    ax[0].plot(b[fixed], b["depth_bin_m"], color=FIXED, lw=1.5, label="profiler, corrected")
    if len(k):
        ax[0].scatter(k["x"], k["z"], marker="s", color=BOTTLE, s=32, zorder=4, label="bottles")
    ax[0].set(ylim=(deepest + 5, 0), xlabel=units, ylabel="depth (m)")
    spec = rec["rca:parameters"]["global"]["temperature_match"][variable]            # ship ctd water the method uses
    deep = full[full["z"].between(spec["min_depth_m"] - spec["reference_margin_m"], deepest + spec["reference_margin_m"])]
    ax[1].scatter(deep["x"], deep["t"], s=3, color=SHIP)
    ax[1].scatter(used["raw"], used["temperature_c"], s=16, color=RAW)
    ax[1].scatter(used[fixed], used["temperature_c"], s=16, color=FIXED)
    edge = 0.1 * np.ptp(used["temperature_c"])
    ax[1].set(xlabel=units, ylabel="temperature (°C)", ylim=(used["temperature_c"].min() - edge, used["temperature_c"].max() + edge))
    ax[2].axvline(0, color=GREY, lw=1)
    ax[2].plot(used["raw"] - used["reference"], used["depth_bin_m"], "o", ms=3, color=RAW, label="raw")
    ax[2].plot(used[fixed] - used["reference"], used["depth_bin_m"], "o", ms=3, color=FIXED, label="corrected")
    ax[2].set(ylim=(deepest + 5, top - 5), xlabel=f"profiler − ship ({units.split('(')[-1]}", ylabel="depth (m)")
    for a, t in zip(ax, ("By depth (grey: depths compared)", "Same water, by temperature", "Difference at equal temperature")):
        a.set_title(t, loc="left", fontsize=10, fontweight="bold")
    fig.legend(*ax[0].get_legend_handles_labels(), loc="outside lower center", ncol=4)
    save(fig, f"{variable}_example")


def example_nitrate() -> None:
    run = EXAMPLE["nitrate"]
    f, rec = folder(run, "nitrate"), record(run, "nitrate")
    primary = rec["rca:primaryVariant"]
    off = next(v for v in rec["rca:variants"] if v["variant_id"] == primary)["offset_um"]
    s = pd.read_csv(f / "sensor_profiles.csv").query("variant_id == @primary")
    m = pd.read_csv(f / "bottle_matchups.csv").query("variant_id == @primary").dropna(subset=["nitrate_bottle", "sensor_nitrate"])
    good = m[~m["outlier"].astype(bool)]
    fig, ax = plt.subplots(1, 3, figsize=(11, 4.4), layout="constrained", width_ratios=[1, 1, 0.9])
    for a, x, y in ((ax[0], "depth", "depth_m"), (ax[1], "temperature", "temperature")):
        q = s.sort_values(x)
        a.plot(q["nitrate"], q[x], color=RAW, lw=1.5, ls="--", label="SUNA, raw")
        a.plot(q["nitrate"] + off, q[x], color=FIXED, lw=1.5, label="SUNA, corrected")
        a.scatter(m["nitrate_bottle"], m[y], marker="s", color=BOTTLE, s=34, zorder=4, label="bottles")
        a.set_xlabel("nitrate (µmol/L)")
    ax[0].set(ylabel="depth (m)", ylim=(s["depth"].max() + 8, 0))
    ax[1].set_ylabel("temperature (°C)")
    acc = tomllib.loads((ROOT / "config/cruises.toml").read_text(encoding="utf8"))["nitrate"]["accuracy_um"]
    ax[2].axvspan(-acc, acc, color="#e8f3ec", zorder=0, label=f"±{acc:g} µmol/L")
    ax[2].scatter(good["nitrate_bottle"] - good["sensor_nitrate"], good["depth_m"], marker="s", color=BOTTLE, s=34)
    ax[2].axvline(off, color=FIXED, lw=1.5, label=f"median {off:+.2f}")
    ax[2].set(xlabel="bottle − SUNA (µmol/L)", ylabel="bottle depth (m)", ylim=(s["depth"].max() + 8, 0))
    ax[2].legend(loc="lower left", fontsize=8)
    for a, t in zip(ax, ("By depth", "By temperature (used)", "Difference per bottle")):
        a.set_title(t, loc="left", fontsize=10, fontweight="bold")
    fig.legend(*ax[0].get_legend_handles_labels(), loc="outside lower center", ncol=3)
    save(fig, "nitrate_example")


def autosal(cal: pd.DataFrame) -> None:
    d = cal[(cal["variable"] == "salinity") & cal["ship_ctd_minus_autosal_psu"].notna()]
    fig, axes = plt.subplots(1, 3, figsize=(11, 3.1), sharey=True, sharex=True, layout="constrained")
    for ax, (site, name) in zip(axes, SITES.items()):
        q = d[d["run"].map(site_of) == site]
        sure = q["autosal_note"].isna()
        ax.axhspan(-0.01, 0.01, color="#e8f3ec", zorder=0, label="±0.01 PSU")
        ax.axhline(0, color=GREY, lw=0.8)
        ax.scatter(q.loc[sure, "run"].str[:4].astype(int), q.loc[sure, "ship_ctd_minus_autosal_psu"], color=SHIP, s=44, zorder=3, label="median of accepted bottles")
        ax.scatter(q.loc[~sure, "run"].str[:4].astype(int), q.loc[~sure, "ship_ctd_minus_autosal_psu"], facecolor="white", edgecolor=SHIP, s=44, zorder=3, label="every bottle an outlier")
        ax.set_title(name, loc="left", fontweight="bold", fontsize=10)
        ax.set_xticks(range(2015, 2026, 2))
    axes[0].set_ylabel("ship CTD − Autosal (PSU)")
    fig.legend(*axes[0].get_legend_handles_labels(), loc="outside lower center", ncol=3)
    save(fig, "salinity_autosal")


def conductivity_drop() -> None:
    d = pd.read_csv(ROOT / "data_package/cube_check/deep_daily.csv", parse_dates=["day"]).query("site == 'RS01SBPS' and deployment == 14")
    d = d[d["day"] < "2025-12-01"]
    pkg = tomllib.loads((ROOT / "config/package.toml").read_text(encoding="utf8"))
    w = next(x for x in pkg["windows"] if x["run"] == "2025-RS01SBPS")
    cast = pd.Timestamp(record("2025-RS01SBPS", "salinity")["rca:cruise"]["cast_time_utc"]).tz_convert(None)
    fig, ax = plt.subplots(figsize=(11, 3.2), layout="constrained")
    ax.axvspan(*(pd.Timestamp(w[k]).tz_convert(None) for k in ("start", "stop")), color="#fbe3d6", zorder=0, label="correction applies here only")
    ax.axhline(0, color=GREY, lw=0.8)
    ax.plot(d["day"], d["anomaly_psu"], color=RAW, marker="o", ms=3, lw=1.2, label="daily median salinity anomaly, 175–215 dbar")
    ax.axvline(cast, color=SHIP, lw=1.5, label="ship cast")
    ax.set_ylabel("anomaly (PSU)")
    ax.set_ylim(-0.6, 0.2)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d %b %Y"))
    ax.legend(loc="lower left", fontsize=9)
    save(fig, "salinity_conductivity_drop")


def winkler_step() -> None:
    """winkler step of the example run."""
    run = EXAMPLE["oxygen"]
    rec = record(run, "oxygen")
    primary = rec["rca:primaryVariant"]
    w = pd.read_csv(folder(run, "oxygen") / "winkler_check.csv").query("variant_id == @primary").dropna(subset=["ratio_winkler_over_ctd"])
    g = next(v for v in rec["rca:variants"] if v["variant_id"] == primary)["ctd_gain"]
    fig, ax = plt.subplots(1, 2, figsize=(9, 3.6), layout="constrained")
    ax[0].scatter(w["o2_ctd_at_winkler_umolkg"], w["o2_winkler_umolkg"], marker="s", color=BOTTLE, s=40, zorder=3, label="bottles")
    lim = np.array([0, max(w["o2_winkler_umolkg"].max(), w["o2_ctd_at_winkler_umolkg"].max()) * 1.05])
    ax[0].plot(lim, lim, color=GREY, ls=":", label="1:1")
    ax[0].plot(lim, g * lim, color=FIXED, label=f"gain {g:.3f}")
    ax[0].set(xlabel="ship CTD oxygen (µmol/kg)", ylabel="Winkler oxygen (µmol/kg)", xlim=lim, ylim=lim)
    ax[0].legend()
    ax[1].scatter(w["ratio_winkler_over_ctd"], w["winkler_depth_m"], marker="s", color=BOTTLE, s=40, zorder=3)
    ax[1].axvline(g, color=FIXED)
    ax[1].set(xlabel="Winkler ÷ ship CTD", ylabel="depth (m)")
    ax[1].invert_yaxis()
    save(fig, "oxygen_winkler_step")


def corrections(cal: pd.DataFrame, seg: pd.DataFrame, variable: str, cfg: dict) -> None:
    """applied correction of every deployment period."""
    label, zero, _, _ = VAR[variable]
    zarr_variable = cal.loc[cal["variable"] == variable, "zarr_variable"].iloc[0]
    value = cal.set_index("record_id")["value"]
    s = seg[seg["zarr_variable"] == zarr_variable].copy()
    for c in ("start_utc", "stop_utc"):
        s[c] = pd.to_datetime(s[c], utc=True, format="ISO8601").dt.tz_convert(None)
    s["measured"] = s["record_id"].map(value)
    w = band(variable, cfg)
    fig, axes = plt.subplots(3, 1, figsize=(11, 7.6), sharex=True, sharey=True, layout="constrained")
    for ax, (site, name) in zip(axes, SITES.items()):
        d = s[s["store"].str[:8] == site]
        ax.axhspan(zero - w, zero + w, color="#e8f3ec", zorder=0)
        ax.axhline(zero, color=GREY, lw=0.8)
        for r in d.itertuples():
            if np.isnan(r.measured):
                ax.axvspan(r.start_utc, r.stop_utc, color=FLAG[r.flag][1], alpha=0.5, lw=0, zorder=1)
            else:
                ax.plot([r.start_utc, r.stop_utc], [r.measured] * 2, color=FLAG[r.flag][1], lw=4 if r.flag == 2 else 3, solid_capstyle="butt", zorder=3)
        last, down = pd.Timestamp(0), 0
        for dep, g in d.groupby("deployment"):
            start = g["start_utc"].min()
            down = down + 9 if start - last < pd.Timedelta(days=120) else 0  # stagger crowded labels
            last = start
            ax.axvline(start, color=GREY, lw=0.6, ls=":", zorder=2)
            ax.annotate(str(dep), (start, 1), xycoords=("data", "axes fraction"), xytext=(2, -2 - down), textcoords="offset points",
                        fontsize=7, color=GREY, va="top")
        ax.set_title(name, loc="left", fontweight="bold", fontsize=10)
        ax.set_ylabel(label)
    ax.xaxis.set_major_locator(mdates.YearLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    handles = [plt.Rectangle((0, 0), 1, 1, color="#e8f3ec", label="no correction needed")]
    handles += [plt.Line2D([], [], lw=4, color=c, label=f"{k}: {t}") for k, (t, c) in FLAG.items() if k in set(s["flag"])]
    fig.legend(handles=handles, loc="outside lower center", ncol=len(handles))
    save(fig, f"{variable}_corrections")


def validity(seg: pd.DataFrame) -> None:
    names = {"sea_water_practical_salinity": "Salinity", "corrected_dissolved_oxygen": "Oxygen", "salinity_corrected_nitrate": "Nitrate"}
    fig, ax = plt.subplots(figsize=(11, 4.2), layout="constrained")
    ticks = []
    for i, (site, name) in enumerate(SITES.items()):
        for j, (v, short) in enumerate(names.items()):
            y = -(i * 3.6 + j)
            ticks.append((y, f"{name} · {short}"))
            for r in seg[(seg["store"].str[:8] == site) & (seg["zarr_variable"] == v)].itertuples():
                a, b = (mdates.date2num(pd.Timestamp(t).tz_convert(None)) for t in (r.start_utc, r.stop_utc))
                ax.barh(y, b - a, left=a, height=0.72, color=FLAG[r.flag][1])
    ax.xaxis_date()
    ax.set_yticks([t[0] for t in ticks], [t[1] for t in ticks])
    ax.grid(axis="y", visible=False)
    fig.legend([plt.Rectangle((0, 0), 1, 1, color=c) for _, c in FLAG.values()], [f"{k}: {t}" for k, (t, _) in FLAG.items()], loc="outside lower center", ncol=3)
    save(fig, "validity")


# ---------------------------------------------------------------- every calibration

SITE_MARK = {"Axial Base": ("#2a78d6", "o"), "Oregon Offshore": ("#eb6834", "s"), "Slope Base": ("#1baf7a", "^")}            # as in the viewer
UNITS = {"salinity": "PSU", "oxygen": "µmol/kg", "nitrate": "µmol/L"}
NARROW = {"salinity": 0.1, "oxygen": 60, "nitrate": 6}                     # smallest half width of panels
RESULT = {"withheld": "withheld", "end point, listed only": "end point"}


def matched(run: str, variable: str) -> pd.DataFrame:
    """sensor and reference pairs, primary variant."""
    primary = record(run, variable)["rca:primaryVariant"]
    if variable == "nitrate":
        d = pd.read_csv(folder(run, variable) / "bottle_matchups.csv").rename(columns={"nitrate_bottle": "reference", "sensor_nitrate": "raw", "sensor_corrected": "fixed", "depth_m": "z"})
    else:
        d = pd.read_csv(folder(run, variable) / "binned_profiles.csv", low_memory=False)
        d = d.rename(columns={"offset_corrected" if variable == "salinity" else "corrected": "fixed", "depth_bin_m": "z"}).assign(outlier=False)
    return d[d["variant_id"] == primary].dropna(subset=["raw", "reference"])


def applied(c) -> bool:
    return bool(c.correction_needed) and c.decision in ("valid", "valid in a window")


def result(c) -> str:
    return RESULT.get(c.decision, "corrected" if applied(c) else "no correction needed")


def panels(cal: pd.DataFrame, variable: str, site: str, height: float, square: bool = False):
    """one panel per year of site."""
    fig, axes = plt.subplots(2, 6, figsize=(13, height), layout="constrained")
    c = cal[(cal["variable"] == variable) & (cal["run"].map(site_of) == site)]
    by_year, years = {int(r.run[:4]): r for r in c.itertuples()}, range(2015, 2026)
    for ax, year in zip(axes.flat, years):
        r = by_year.get(year)
        if r is None:
            ax.set_title(f"{year}\nno calibration", loc="left", fontsize=8.5, color=GREY)
            ax.set(xticks=[], yticks=[], box_aspect=1 if square else None)
            ax.spines[:].set_visible(False)
            continue
        ax.set_title(f"{year}  {VAR[variable][3].format(r.value)}\n{result(r)}", loc="left", fontsize=8.5, fontweight="bold" if applied(r) else "normal")
        ax.tick_params(labelsize=7.5)
        yield fig, ax, r
    axes.flat[-1].axis("off")


def finish(fig, legend, name: str, x: str, y: str) -> None:
    fig.supxlabel(x, fontsize=10)
    fig.supylabel(y, fontsize=10)
    fig.axes[-1].legend(handles=legend, loc="center left", fontsize=9)
    save(fig, name)


def dot(color: str, label: str, marker: str = "o", **kw):
    return plt.Line2D([], [], ls="", marker=marker, color=color, label=label, **kw)


def differences(cal: pd.DataFrame, variable: str, cfg: dict) -> None:
    """sensor minus reference before, after."""
    w, reference = band(variable, cfg), "bottle" if variable == "nitrate" else "ship"
    legend = [dot(RAW, "as measured"), dot(FIXED, "corrected")] + ([plt.Rectangle((0, 0), 1, 1, color="#e8f3ec", label="no correction needed")] if variable != "oxygen" else [])
    for site in SITES:
        for fig, ax, r in panels(cal, variable, site, 6.2):
            d = matched(r.run, variable)
            half = max(NARROW[variable], 1.1 * np.percentile(np.abs(d["raw"] - d["reference"]), 95))
            if variable != "oxygen":
                ax.axvspan(-w, w, color="#e8f3ec", zorder=0)
            ax.axvline(0, color=GREY, lw=0.8)
            ax.plot(d["raw"] - d["reference"], d["z"], "o", ms=4 if variable == "nitrate" else 2.2, color=RAW)
            if applied(r):
                ax.plot(d["fixed"] - d["reference"], d["z"], "o", ms=4 if variable == "nitrate" else 2.2, color=FIXED)
            ax.set(xlim=(-half, half), ylim=(205, 0 if variable == "nitrate" else 55 if variable == "oxygen" else 135))
        sensor = "SUNA" if variable == "nitrate" else "profiler"
        finish(fig, legend, f"{variable}_differences_{site}", f"{sensor} − {reference} ({UNITS[variable]})", "depth (m)")


def regressions(cal: pd.DataFrame, variable: str) -> None:
    """sensor against reference, every calibration."""
    sensor, reference = ("SUNA", "bottle") if variable == "nitrate" else ("profiler", "ship CTD, Winkler-calibrated")
    legend = [dot(RAW, "as measured"), dot(FIXED, "corrected"), plt.Line2D([], [], color=GREY, ls="--", label="1:1")]
    for site in SITES:
        c = cal[(cal["variable"] == variable) & (cal["run"].map(site_of) == site)]
        d = pd.concat(matched(r, variable) for r in c["run"])
        lim = (min(0, d[["raw", "reference"]].min().min()) - 1, d[["raw", "fixed", "reference"]].max().max() * 1.04)
        for fig, ax, r in panels(cal, variable, site, 5.6, square=True):
            d = matched(r.run, variable)
            ok, size = ~d["outlier"].astype(bool), 20 if variable == "nitrate" else 5
            ax.plot(lim, lim, color=GREY, ls="--", lw=1)
            for col, color in ((("raw", RAW), ("fixed", FIXED)) if applied(r) else (("raw", RAW),)):
                ax.scatter(d.loc[ok, "reference"], d.loc[ok, col], s=size, color=color, zorder=3)
                ax.scatter(d.loc[~ok, "reference"], d.loc[~ok, col], s=size, facecolor="white", edgecolor=color, zorder=3)
            ax.set(xlim=lim, ylim=lim, aspect="equal")
        more = [dot(RAW, "large error, not used", markerfacecolor="white")] if variable == "nitrate" else []
        finish(fig, legend + more, f"{variable}_regressions_{site}", f"{reference} ({UNITS[variable]})", f"{sensor} ({UNITS[variable]})")


def nitrate_profiles(cal: pd.DataFrame) -> None:
    for site in SITES:
        for fig, ax, r in panels(cal, "nitrate", site, 6.2):
            primary, d = record(r.run, "nitrate")["rca:primaryVariant"], matched(r.run, "nitrate")
            s = pd.read_csv(folder(r.run, "nitrate") / "sensor_profiles.csv").query("variant_id == @primary").sort_values("depth")
            ax.plot(s["nitrate"], s["depth"], color=RAW, lw=1.3)
            if applied(r):
                ax.plot(s["nitrate"] + r.value, s["depth"], color=FIXED, lw=1.3)
            ax.scatter(d["reference"], d["z"], marker="s", s=18, color=BOTTLE, zorder=4)
            ax.set(xlim=(-3, 45), ylim=(205, 0))
        finish(fig, [plt.Line2D([], [], color=RAW, label="SUNA, as measured"), plt.Line2D([], [], color=FIXED, label="SUNA, corrected"), dot(BOTTLE, "bottles", "s")],
               f"nitrate_profiles_{site}", "nitrate (µmol/L)", "depth (m)")


def rmse(cal: pd.DataFrame, variable: str) -> None:
    """rmse before and after, applied corrections."""
    fig, axes = plt.subplots(1, 3, figsize=(11, 3.4), sharey=True, sharex=True, layout="constrained")
    for ax, (site, name) in zip(axes, SITES.items()):
        for r in cal[(cal["variable"] == variable) & (cal["run"].map(site_of) == site)].itertuples():
            year = int(r.run[:4])
            if applied(r):
                ax.plot([year, year], [r.rmse_before, r.rmse_after], color=GREY, lw=1.2, zorder=2)
                ax.scatter(year, r.rmse_after, color=FIXED, s=40, zorder=4)
            ax.scatter(year, r.rmse_before, facecolor=RAW if applied(r) else "white", edgecolor=RAW, s=40, zorder=3)
        ax.set_title(name, loc="left", fontweight="bold", fontsize=10)
        ax.set_xticks(range(2015, 2026, 2))
    if variable == "salinity":                                             # one offset dwarfs the rest
        axes[0].set_yscale("log")
        axes[0].yaxis.set_major_formatter("{x:g}")
    else:
        axes[0].set_ylim(bottom=0)
    axes[0].set_ylabel(f"RMSE ({UNITS[variable]}{', log scale' if variable == 'salinity' else ''})")
    fig.legend(handles=[dot(RAW, "before correction"), dot(FIXED, "after correction"), dot(RAW, "not corrected", markerfacecolor="white")], loc="outside lower center", ncol=3)
    save(fig, f"{variable}_rmse")


def deep_salinity(seg: pd.DataFrame) -> None:
    """daily deep salinity before and after."""
    daily = pd.read_csv(ROOT / "data_package/cube_check/deep_daily.csv", parse_dates=["day"])
    s = seg[seg["zarr_variable"] == "sea_water_practical_salinity"].copy()
    for c in ("start_utc", "stop_utc"):
        s[c] = pd.to_datetime(s[c], utc=True, format="ISO8601").dt.tz_convert(None)
    fig, axes = plt.subplots(3, 1, figsize=(11, 7.6), sharex=True, sharey=True, layout="constrained")
    for ax, (site, name) in zip(axes, SITES.items()):
        ax.axhline(0, color=GREY, lw=0.8)
        d, p = daily[daily["site"] == site], s[s["store"].str[:8] == site]
        ax.scatter(d["day"], d["anomaly_psu"], s=2.5, color=RAW, zorder=3)
        for r in p.itertuples():
            if r.flag == 2:
                q = d[(d["deployment"] == r.deployment) & (d["day"] >= r.start_utc.floor("D")) & (d["day"] < r.stop_utc)]
                ax.scatter(q["day"], q["anomaly_psu"] + r.value, s=2.5, color=FIXED, zorder=4)
            elif r.flag in (4, 6, 8):
                ax.axvspan(r.start_utc, r.stop_utc, color=FLAG[r.flag][1], alpha=0.18, lw=0, zorder=1)
        ax.set_title(name, loc="left", fontweight="bold", fontsize=10)
        ax.set(ylim=(-0.4, 0.4), ylabel="anomaly (PSU)")
    axes[-1].xaxis.set_major_locator(mdates.YearLocator())
    axes[-1].xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    shade = [plt.Rectangle((0, 0), 1, 1, color=FLAG[k][1], alpha=0.3, label=f"{k}: {FLAG[k][0]}") for k in (4, 6, 8)]
    fig.legend(handles=[dot(RAW, "as measured"), dot(FIXED, "corrected"), *shade], loc="outside lower center", ncol=5)
    save(fig, "salinity_deep_series")


def cruise_regressions(cfg: dict) -> None:
    """winkler against ship oxygen, every cruise."""
    sys.path.insert(0, str(ROOT))
    from rca_sal.oxygen import cruise_bottles, ctd_winkler_fit
    b = cruise_bottles(ROOT / "outputs", cfg)
    cruises = [(k, g, ctd_winkler_fit(g["ctd"], g["winkler"])) for k, g in b.groupby(["year", "cruise", "ship_cruise_id"])]
    low, high = b[["ctd", "winkler"]].min().min(), b[["ctd", "winkler"]].max().max()
    lim = np.array([low - 0.05 * (high - low), high + 0.05 * (high - low)])
    rows = -(-(len(cruises) + 1) // 4)
    fig, axes = plt.subplots(rows, 4, figsize=(13, 3.7 * rows), sharex=True, sharey=True, layout="constrained")
    for ax, ((year, cruise, ship), g, f) in zip(axes.flat, cruises):
        ax.plot(lim, lim, color=GREY, ls="--", lw=1)
        text = f"n = {f['n']} · offset {f['median_offset']:+.1f}"
        if np.isfinite(f["slope"]):
            ends = np.array([g["ctd"].min(), g["ctd"].max()])
            ax.plot(ends, f["intercept"] + f["slope"] * ends, color=SHIP, lw=1.6)
            text += f" · slope {f['slope']:.3f} · R² {f['r2']:.3f}"
        for site, h in g.groupby("site"):
            ax.scatter(h["ctd"], h["winkler"], color=SITE_MARK[site][0], marker=SITE_MARK[site][1], s=34, edgecolor="white", linewidth=0.6, zorder=3)
        ax.set_title(f"{cruise}  {ship} ({year})", loc="left", fontsize=10, fontweight="bold", pad=18)
        ax.text(0, 1.02, text, transform=ax.transAxes, fontsize=8.5)
        ax.set(xlim=lim, ylim=lim, aspect="equal")
        ax.tick_params(labelbottom=True)
    for ax in list(axes.flat)[len(cruises):]:
        ax.axis("off")
    fig.supxlabel("ship CTD oxygen before any gain (µmol/kg)", fontsize=10)
    fig.supylabel("Winkler oxygen (µmol/kg)", fontsize=10)
    marks = [dot(c, s, m, markersize=8) for s, (c, m) in SITE_MARK.items()]
    lines = [plt.Line2D([], [], color=SHIP, label="regression"), plt.Line2D([], [], color=GREY, ls="--", label="1:1")]
    axes.flat[-1].legend(handles=marks + lines, loc="center left", fontsize=11)
    save(fig, "oxygen_cruise_regressions")

    fig, ax = plt.subplots(figsize=(11, 3.4), layout="constrained")
    ax.axhline(0, color=GREY, lw=0.8)
    for n, (_, g, f) in enumerate(cruises):
        ax.plot([n - 0.22, n + 0.22], [f["median_offset"]] * 2, color=SHIP, lw=3)
        for (site, _), h in g.groupby(["site", "cast"]):
            ax.scatter(n, (h["ctd"] - h["winkler"]).median(), color=SITE_MARK[site][0], marker=SITE_MARK[site][1], s=44, edgecolor="white", linewidth=0.6, zorder=3)
    ax.set_xticks(range(len(cruises)), [f"{k[1]}\n{k[0]}" for k, _, _ in cruises], fontsize=8.5)
    ax.set_ylabel("ship CTD − Winkler (µmol/kg)")
    fig.legend(handles=[*marks, plt.Line2D([], [], color=SHIP, lw=3, label="median of the cruise")], loc="outside lower center", ncol=4)
    save(fig, "oxygen_cruise_offsets")


# ---------------------------------------------------------------- the released table

CHECK = {  # unit, what the value is
    "temperature_match_reliable": ("1 or 0", "1 when the sensor was matched to the ship by temperature, 0 when depth had to be used"),
    "far_cast_agreement": ("PSU; gain", "Only when cast and profiles are more than 48 h apart: difference between the temperature and the depth match"),
    "rmse_reduction_pct": ("%", "How much the correction lowers the RMSE; negative when it raises it"),
    "reference_median_abs_psu": ("PSU", "Ship CTD against Autosal bottles: size of the median difference"),
    "primary_minus_single_upcast_psu": ("PSU", "Difference between the offset used and the one from the single upcast nearest the cast"),
    "primary_minus_single_upcast_gain": ("gain", "Difference between the gain used and the one from the single upcast nearest the cast"),
    "iqr_psu": ("PSU", "Spread (IQR) of the differences over the depth bins"),
    "sensor_agreement_psu": ("PSU", "Difference between the offsets from the two ship salinity sensors"),
    "time_gap_h": ("h", "Hours between the cast and the profiles, without sign"),
    "chain_vs_direct_gain": ("gain", "Difference between the gain through the ship sensor and the gain straight from the bottles"),
    "gain_departure_from_one": ("gain", "Distance of the gain from 1"),
    "winkler_bottles_used": ("bottles", "Winkler bottles that set the ship gain"),
    "gain_iqr": ("gain", "Spread (IQR) of the gain over the depth bins"),
    "matchups_used": ("bottles", "Bottles matched to the SUNA profile"),
    "offset_abs_um": ("µmol/L", "Size of the offset"),
    "fit_r2": ("R²", "R² of the line through SUNA against bottles"),
    "fit_slope_departure": ("slope", "Distance of that line's slope from 1"),
    "temperature_vs_depth_offset_um": ("µmol/L", "Difference between the temperature and the depth match"),
    "profile_offset_range_um": ("µmol/L", "Range of the offsets from the SUNA profiles around the cast"),
    "full_profile": ("", "Listed only when the profiler was parked, so just one depth could be compared; always *fail*, never a value"),
}


def segment_tables(seg: pd.DataFrame, cfg: dict) -> None:
    """flags and checks as released."""
    names = {"sea_water_practical_salinity": "Salinity", "corrected_dissolved_oxygen": "Oxygen", "salinity_corrected_nitrate": "Nitrate"}
    n = seg.groupby(["flag", "zarr_variable"]).size().unstack(fill_value=0)
    table("segment_flags", pd.DataFrame([{"Flag": k, "Meaning": t, **{s: int(n.loc[k, v]) if k in n.index else 0 for v, s in names.items()}} for k, (t, _) in FLAG.items()]))
    rows = []
    for name, (unit, text) in CHECK.items():
        for v in VAR:
            if x := cfg["deployments"][v].get(name):
                sign = (">= ", "> ") if x.get("better") == "higher" else ("<= ", "<= ")
                rows.append({"Column": f"`check_{name}`", "Variable": v.capitalize(), "The value": text, "Unit": unit.split("; ")[0 if v == "salinity" else -1], "Severity": x["severity"],
                             "Pass": f"{sign[0]}{x['target']:g}" if unit else "", "Fail unless": f"{sign[1]}{x['limit']:g}" if unit else ""})
    assert {r["Column"][7:-1] for r in rows} == {k for v in VAR for k in cfg["deployments"][v]}
    table("segment_checks", pd.DataFrame(rows))
    (TABLES / "segment_size.md").write_text(f"This version has **{len(seg)} rows** and **{seg.shape[1]} columns**; {int(seg['record_id'].nunique())} calibrations are behind it. "
                                            f"{int((seg['flag'] == 2).sum())} rows are corrected.\n", encoding="utf8", newline="\n")


# ---------------------------------------------------------------- tables

def tables(cal: pd.DataFrame, seg: pd.DataFrame, cfg: dict) -> None:
    result = {True: "correct", False: "none needed"}
    for v, (_, _, _, fmt) in VAR.items():
        c = cal[cal["variable"] == v].copy()
        c["site"] = c["run"].map(site_of)
        c = c.sort_values(["site", "run"], key=lambda s: s.map({k: i for i, k in enumerate(SITES)}) if s.name == "site" else s)
        hours = (pd.to_datetime(c["sensor_time_utc"], format="ISO8601") - pd.to_datetime(c["cast_time_utc"], format="ISO8601")).dt.total_seconds() / 3600
        out = pd.DataFrame({"Site": c["site"].map(SITES), "Year": c["run"].str[:4], "Dep.": c["deployment"], "Cruise": c["ship_cruise_id"], "Cast": c["cast"], "Hours from cast": hours.map("{:+.0f}".format),
                            "Match": c["match_by"], VAR[v][0][0].upper() + VAR[v][0][1:]: c["value"].map(fmt.format)})
        out["RMSE before → after"] = [f"{a:.3f} → {b:.3f}" if v == "salinity" else f"{a:.1f} → {b:.1f}" for a, b in zip(c["rmse_before"], c["rmse_after"])]
        out["Bins" if v != "nitrate" else "Bottles"] = c["n_compared"]
        if v == "salinity":
            out["Ship CTD − Autosal"] = [f"{x:+.3f}{'*' if isinstance(n, str) else ''}" for x, n in zip(c["ship_ctd_minus_autosal_psu"], c["autosal_note"])]
        out["Status"] = c["level"]
        out["Result"] = [{"withheld": "**withheld**", "valid in a window": "correct, in a window only"}.get(d, "end point, " + result[n] if d.startswith("end") else result[n]) for d, n in zip(c["decision"], c["correction_needed"])]
        table(f"{v}_results", out)
        held = c[c["decision"] == "withheld"]
        table(f"{v}_withheld", pd.DataFrame({"Site": held["site"].map(SITES), "Year": held["run"].str[:4], "Value": held["value"].map(fmt.format), "Reason": held["reason"]}))
        table(f"{v}_checks", pd.DataFrame([{"Check": f"`{k}`", "Severity": x["severity"], "Target": x["target"], "Limit": x["limit"], "Better": x.get("better", "lower")} for k, x in cfg["deployments"][v].items()]))
    count = cal.assign(d=cal["decision"].str.split(",").str[0]).pivot_table(index="variable", columns="d", values="run", aggfunc="count", fill_value=0).reindex(list(VAR))
    need = cal[cal["decision"].isin(["valid", "valid in a window"]) & cal["correction_needed"]].groupby("variable").size()
    table("summary", pd.DataFrame({"Variable": [v.capitalize() for v in VAR], "Calibrations": [int((cal["variable"] == v).sum()) for v in VAR], "Used, corrected": [int(need.get(v, 0)) for v in VAR],
                                   "Used, no correction needed": [int(count.loc[v].get("valid", 0) + count.loc[v].get("valid in a window", 0) - need.get(v, 0)) for v in VAR],
                                   "Withheld": [int(count.loc[v].get("withheld", 0)) for v in VAR], "End of deployment, listed only": [int(count.loc[v].get("end point", 0)) for v in VAR]}))
    s = {k: cfg["sites"][k] for k in SITES}
    table("sites", pd.DataFrame({"Site": [x["name"] for x in s.values()], **{t: [f"`{x[f'{k}_reference_designator']}`" for x in s.values()] for t, k in (("CTD (salinity)", "profiler"), ("Oxygen", "oxygen"), ("Nitrate", "nitrate"))}}))
    table("severity", pd.DataFrame([{"Severity": k, "Marginal gives level": x["marginal"], "Fail gives level": x["fail"]} for k, x in cfg["deployments"]["severity_levels"].items()]))
    m = cfg["parameters"]["temperature_match"]
    rows = {"min_depth_m": "Compare only below (m)", "temperature_bin_c": "Temperature bin (°C)", "max_reference_spread": "Largest spread of the ship values in a bin (PSU; µmol/kg)", "min_bins": "Fewest matched 1 m depth bins",
            "max_iqr": "Largest IQR over the bins (PSU; gain)", "max_upcast_sd": "Largest spread between upcasts (PSU; gain)"}
    table("temperature_match", pd.DataFrame([{"Setting": t, "Salinity": m["salinity"][k], "Oxygen": m["oxygen"][k]} for k, t in rows.items()]))
    k = pd.read_csv(ROOT / "data_package/cube_check/sample_match.csv").groupby("variable", sort=False).agg(files=("file", "count"), n=("n_file_samples", "sum"), found=("n_in_store", "sum"), worst=("max_abs_difference", "max"))
    unit = {"sea_water_practical_salinity": "PSU", "salinity_corrected_nitrate": "µmol/L", "corrected_dissolved_oxygen": "µmol/kg"}
    table("cube_match", pd.DataFrame([{"Variable": f"`{v}`", "Files": int(r.files), "Samples": f"{int(r.n):,}", "Not in the store": f"{int(r.n - r.found):,}", "Largest difference": f"{r.worst:.1g} {unit[v]}"} for v, r in k.iterrows()]))
    d = pd.read_csv(ROOT / "data_package/cube_check/conductivity_drops.csv")
    table("conductivity_drops", pd.DataFrame({"Site": d["site"].map(SITES), "Deployment": d["deployment"], "From": d["start"].str[:10], "To": d["stop"].str[:10], "Median anomaly (PSU)": d["median_psu"].map("{:+.2f}".format)}))
    drift = [(g["site"], x) for g in json.loads((ROOT / "outputs/deployments.json").read_text(encoding="utf8"))["instruments"] if g["variable"] == "nitrate" for x in g["drift"]]
    table("nitrate_drift", pd.DataFrame([{"Site": SITES[s], "Deployment": x["deployment"], "Offset at the start": f"{x['start']['value']:+.2f}", "At the end": f"{x['end']['value']:+.2f}",
                                          "Change": f"{x['change']:+.2f}", "Days": round(x["days"])} for s, x in drift]))


# --- the 2021 ship oxygen fault ---

FAULT = {"2021": "CTD-001", "2021-RS01SBPS": "CTD-005"}                    # calibrations that use an affected cast
FAULT_DIR = "CruiseData/Cabled-12_TN393_2021-07-30/CTD Data"


def without_fix() -> dict:
    """primary results as if unfaulted."""
    text, tmp = (ROOT / "config/cruises.toml").read_text(encoding="utf8"), ROOT / "config/without_2021_fix.tmp.toml"
    key = "oxygen.ctd_o2_offset_reference"
    assert text.count("\n" + key) == len(FAULT)
    tmp.write_text(text.replace("\n" + key, "\n# " + key), encoding="utf8")
    out = {}
    try:
        with tempfile.TemporaryDirectory() as d:
            for run in FAULT:
                site = ["--site", site_of(run)] if "-" in run else []
                subprocess.run([sys.executable, "scripts/run_year.py", "--year", run[:4], *site, "--variable", "oxygen", "--config", str(tmp), "--out", d], cwd=ROOT, check=True, capture_output=True)
                rec = json.loads((Path(d) / run / "oxygen/calibration_record.json").read_text(encoding="utf8"))
                assert "rca:ctdO2AnalogOffset" not in rec
                out[run] = next(v for v in rec["rca:variants"] if v["variant_id"] == rec["rca:primaryVariant"])
    finally:
        tmp.unlink()
    return out


def fault_2021(cfg: dict) -> None:
    sys.path.insert(0, str(ROOT))
    from rca_sal import eos80, github_data, oxygen, seabird
    source = github_data.sources_from_config(cfg, ROOT)[None]
    get = lambda name: source.fetch(f"github:{FAULT_DIR}/{name}")[0]  # noqa: E731
    sensors = seabird.read_xmlcon_sensors(get("TN393_COR.XMLCON"))
    channel = {s["type"]: s["voltage_channel"] for s in sensors if s["voltage_channel"] is not None and s["type"] != "OxygenSensor"}
    volts = {k: seabird.read_hex_voltages(get(f"TN393_CTD-00{k}.hex")) for k in range(1, 8)}
    show = {"NotInUse": "Unused channel", "FluoroWetlabECO_AFL_FL_Sensor": "Fluorometer", "PAR_BiosphericalLicorChelseaSensor": "Light sensor (PAR), darkest 5 %", "WET_LabsCStar": "Transmissometer"}
    rows = [{"Cast": f"CTD-00{k}", **{n: f"{np.percentile(v[channel[c]], 5 if c.startswith('PAR') else 50):.2f}" for c, n in show.items()}} for k, v in volts.items()]
    table("fault_channels", pd.DataFrame(rows))

    fig, ax = plt.subplots(figsize=(8, 3), layout="constrained")
    v = [np.median(x[channel["NotInUse"]]) for x in volts.values()]
    ax.bar([f"CTD-00{k}" for k in volts], v, color=[FIXED if x > 0.1 else BOTTLE for x in v], width=0.6)
    for n, x in enumerate(v):
        ax.annotate(f"{x:.2f} V", (n, x), xytext=(0, 3), textcoords="offset points", ha="center", fontsize=9)
    ax.set(ylabel="unused channel (V)", ylim=(0, 1.9))
    ax.grid(axis="x", visible=False)
    save(fig, "fault_unused_channel")

    naive, fig, axes = without_fix(), *plt.subplots(1, 2, figsize=(11, 5), layout="constrained", sharey=True)
    rows, startup = [], cfg["parameters"]["oxygen"]["startup"]
    for ax, (run, cast) in zip(axes, FAULT.items()):
        raw, head = seabird.read_cnv(get(f"TN393_{cast}.cnv"))
        fixed, _ = oxygen.remove_analog_offset(raw, volts[int(cast[-1])], sensors)
        rec = record(run, "oxygen")
        p = next(x for x in rec["rca:variants"] if x["variant_id"] == rec["rca:primaryVariant"])
        w = pd.read_csv(folder(run, "oxygen") / "winkler_check.csv").query("variant_id == @p['variant_id']")
        for d, gain, c, ls, text in ((raw, 1, RAW, "--", "ship sensor as recorded"), (fixed, 1, "#1f77b4", "-", "offset removed"), (fixed, p["ctd_gain"], SHIP, "-", "offset removed, then Winkler gain")):
            q = seabird.downcast(oxygen.drop_startup(d, head["interval_s"], startup)[0])
            q = q[q["depSM"] <= 230]
            ax.plot(gain * eos80.oxygen_mll_to_umolkg(q[oxygen.CTD_O2_MLL], q["sal00"], q["t090C"], q["prDM"]), q["depSM"], color=c, ls=ls, lw=1.4, label=text)
        ax.scatter(w["o2_winkler_umolkg"], w["winkler_depth_m"], marker="s", color=BOTTLE, s=36, zorder=4, label="Winkler bottles")
        ax.set(xlabel="oxygen (µmol/kg)", xlim=(0, 520))
        ax.set_title(f"{SITES[site_of(run)]}, {cast}", loc="left", fontsize=10, fontweight="bold")
        n = naive[run]
        for label, x in (("as recorded", n), ("fault removed", p)):
            rows.append({"Site": SITES[site_of(run)], "Ship oxygen": label, "Step 1: ship gain": f"{x['ctd_gain']:.3f}", "Step 2: profiler gain": f"{x['dofsta_gain']:.3f}",
                         "Direct gain, bottles only": f"{x['dofsta_vs_winkler_direct_gain']:.3f}", "RMSE after (µmol/kg)": f"{x['rmse_after_umolkg']:.1f}", "IQR of the gain": f"{x['dofsta_gain_iqr']:.2f}"})
    axes[0].set(ylabel="depth (m)", ylim=(230, 0))
    fig.legend(*axes[0].get_legend_handles_labels(), loc="outside lower center", ncol=4)
    save(fig, "fault_profiles")
    table("fault_effect", pd.DataFrame(rows))


# ---------------------------------------------------------------- viewer pictures

SHOTS = [("deployments", "deployments", "2025-RS01SBPS", 1000), ("autosal", "", "2025-RS01SBPS", 1500), ("profiler", "profiler", "2025-RS01SBPS", 1500),
         ("winkler", "oxygen_winkler", "2025", 1500), ("dofsta", "oxygen_dofsta", "2025", 1700), ("oxygen_cruises", "oxygen_cruises", "2025", 1500),
         ("nitrate", "nitrate", "2017-CE04OSPS", 1500), ("upload", "upload", "2025", 1300), ("provenance", "provenance", "2025", 1300)]      # name, page, run, height


def screenshots(url: str) -> None:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 1440, "height": 1000}, color_scheme="light")
        for name, path, run, height in SHOTS:
            page.set_viewport_size({"width": 1440, "height": height})
            page.goto(f"{url}/{path}?year={run}")
            page.wait_for_selector("h1", timeout=90000)
            page.wait_for_function("() => !document.querySelector('[data-testid=\"stStatusWidget\"]') && !document.querySelector('[data-testid=\"stSkeleton\"]')", timeout=90000)
            page.wait_for_timeout(3500)
            page.screenshot(path=SCREENS / f"{name}.png")
            print("screenshot", name)
        browser.close()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--screenshots", action="store_true")
    ap.add_argument("--without-raw", action="store_true", help="skip the 2021 fault page, which reads raw cruise files")
    ap.add_argument("--url", default="http://localhost:8501")
    a = ap.parse_args()
    for d in (PLOTS, TABLES, SCREENS):
        d.mkdir(parents=True, exist_ok=True)
    cfg = tomllib.loads((ROOT / "config/cruises.toml").read_text(encoding="utf8"))
    cal, seg = pd.read_csv(ROOT / "data_package/calibrations.csv", dtype={"run": str}), pd.read_csv(ROOT / "data_package/segments.csv")
    for v in VAR:
        all_runs(cal, v, cfg)
        corrections(cal, seg, v, cfg)
        differences(cal, v, cfg)
        rmse(cal, v)
    example_profile("salinity", "salinity (PSU)")
    example_profile("oxygen", "oxygen (µmol/kg)")
    example_nitrate()
    autosal(cal)
    conductivity_drop()
    winkler_step()
    validity(seg)
    regressions(cal, "oxygen")
    regressions(cal, "nitrate")
    nitrate_profiles(cal)
    deep_salinity(seg)
    cruise_regressions(cfg)
    tables(cal, seg, cfg)
    segment_tables(seg, cfg)
    version = json.loads((ROOT / "data_package/manifest.json").read_text(encoding="utf8"))["version"]
    (TABLES / "version.md").write_text(f"The figures and tables show version **{version}** of the calibrations.\n", encoding="utf8", newline="\n")
    if not a.without_raw:
        fault_2021(cfg)
    if a.screenshots:
        screenshots(a.url.rstrip("/"))


if __name__ == "__main__":
    main()
