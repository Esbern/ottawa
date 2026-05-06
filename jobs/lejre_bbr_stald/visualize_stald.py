#!/usr/bin/env python3
"""Visualize BBR stalbygninger for Lejre Kommune.

Produces two outputs in data/edits/:
  1. lejre_stald_kort.png     — map of all stald building points on OSM basemap,
                                 coloured by use_code type
  2. lejre_stald_fordeling.png — size distribution panel:
                                 histogram of footprint_sqm + box plots per type

Workflow purpose (GIS-domain):
    Provides a quick overview of where stald buildings are located across Lejre
    Kommune and how their built footprint areas are distributed by BBR type code.

Key logic:
    - `make_map()` — reads GeoJSON, reprojects to EPSG:3857 for contextily basemap,
      plots coloured points, adds legend and north arrow.
    - `make_distribution()` — histogram of footprint_sqm (log scale), box plots
      per use_code, summary table in terminal.

Usage:
    python jobs/lejre_bbr_stald/visualize_stald.py
    python jobs/lejre_bbr_stald/visualize_stald.py --log-level DEBUG
"""

from __future__ import annotations

import argparse
import logging
import os
from pathlib import Path

import contextily as ctx
import geopandas as gpd
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parent.parent.parent

INPUT_GEOJSON = ROOT / "data/raw/lejre_bbr_stald_buildings.geojson"
OUTPUT_MAP = ROOT / "data/edits/lejre_stald_kort.png"
OUTPUT_DIST = ROOT / "data/edits/lejre_stald_fordeling.png"

STALD_CODE_LABELS: dict[str, str] = {
    "220": "Stald til svin",
    "221": "Stald til kvæg / malkestald",
    "222": "Stald til fjerkræ",
    "223": "Stald til får, geder, heste",
    "224": "Ridehal",
    "229": "Anden stald",
}

# Colour palette — one per code, consistent across both figures
PALETTE: dict[str, str] = {
    "220": "#e41a1c",
    "221": "#377eb8",
    "222": "#ff7f00",
    "223": "#4daf4a",
    "224": "#984ea3",
    "229": "#a65628",
}

log = logging.getLogger("visualize_stald")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Visualize BBR stalbygninger Lejre")
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
    )
    return parser.parse_args()


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s  %(levelname)-8s  %(message)s",
        datefmt="%H:%M:%S",
    )


# ---------------------------------------------------------------------------
# Map
# ---------------------------------------------------------------------------


def make_map(gdf: gpd.GeoDataFrame) -> None:
    log.info("Rendering map …")

    gdf_web = gdf.to_crs(epsg=3857)

    fig, ax = plt.subplots(figsize=(12, 10))

    codes_present = sorted(gdf["use_code"].unique())

    for code in codes_present:
        subset = gdf_web[gdf_web["use_code"] == code]
        subset.plot(
            ax=ax,
            color=PALETTE.get(code, "#999999"),
            markersize=5,
            alpha=0.75,
            label=f"{code} – {STALD_CODE_LABELS.get(code, code)} (n={len(subset)})",
            zorder=3,
        )

    try:
        ctx.add_basemap(
            ax,
            source=ctx.providers.CartoDB.Positron,
            zoom="auto",
        )
        log.debug("Basemap added (CartoDB Positron)")
    except Exception as exc:
        log.warning("Basemap unavailable (%s) — rendering without.", exc)

    ax.set_axis_off()
    ax.set_title(
        "Stalbygninger i Lejre Kommune\n(BBR byg021BygningensAnvendelse 220–224, 229)",
        fontsize=14,
        pad=12,
    )

    legend = ax.legend(
        title="BBR anvendelseskode",
        loc="lower left",
        fontsize=8,
        title_fontsize=9,
        framealpha=0.9,
        markerscale=1.8,
    )

    # Count label
    ax.text(
        0.01, 0.99,
        f"Antal stalbygninger: {len(gdf_web)}",
        transform=ax.transAxes,
        fontsize=9,
        va="top",
        ha="left",
        bbox=dict(facecolor="white", alpha=0.7, edgecolor="none", pad=3),
    )

    OUTPUT_MAP.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUTPUT_MAP, dpi=150, bbox_inches="tight")
    plt.close(fig)
    log.info("Map saved: %s", OUTPUT_MAP)


# ---------------------------------------------------------------------------
# Size distribution
# ---------------------------------------------------------------------------


def make_distribution(gdf: gpd.GeoDataFrame) -> None:
    log.info("Rendering size distribution …")

    df = gdf[["use_code", "footprint_sqm"]].copy()
    df = df[df["footprint_sqm"].notna() & (df["footprint_sqm"] > 0)]

    codes_present = sorted(df["use_code"].unique())
    n_codes = len(codes_present)

    fig = plt.figure(figsize=(14, 10))
    fig.suptitle(
        "Størrelsesfordeling af stalbygninger i Lejre Kommune\n(BBR byg041BebyggetAreal — bebygget areal m²)",
        fontsize=13,
        y=0.99,
    )

    # --- Top panel: overall histogram ---
    ax_hist = fig.add_subplot(2, 1, 1)
    bins = np.logspace(
        np.log10(max(df["footprint_sqm"].min(), 1)),
        np.log10(df["footprint_sqm"].max()),
        50,
    )
    for code in codes_present:
        subset = df[df["use_code"] == code]["footprint_sqm"]
        ax_hist.hist(
            subset,
            bins=bins,
            color=PALETTE.get(code, "#999999"),
            alpha=0.65,
            label=f"{code} – {STALD_CODE_LABELS.get(code, code)}",
        )
    ax_hist.set_xscale("log")
    ax_hist.set_xlabel("Bebygget areal (m²) — log-skala", fontsize=10)
    ax_hist.set_ylabel("Antal bygninger", fontsize=10)
    ax_hist.set_title("Histogram (alle staldtyper)", fontsize=11)
    ax_hist.legend(fontsize=8, title="BBR kode", title_fontsize=9)
    ax_hist.xaxis.set_major_formatter(
        ticker.FuncFormatter(lambda x, _: f"{x:,.0f}")
    )
    ax_hist.grid(axis="y", alpha=0.3)

    # --- Bottom panel: box plots per type ---
    ax_box = fig.add_subplot(2, 1, 2)
    box_data = [
        df[df["use_code"] == code]["footprint_sqm"].values
        for code in codes_present
    ]
    bp = ax_box.boxplot(
        box_data,
        vert=True,
        patch_artist=True,
        showfliers=True,
        flierprops=dict(marker=".", markersize=3, alpha=0.4),
        medianprops=dict(color="black", linewidth=1.5),
    )
    for patch, code in zip(bp["boxes"], codes_present):
        patch.set_facecolor(PALETTE.get(code, "#999999"))
        patch.set_alpha(0.7)

    ax_box.set_yscale("log")
    ax_box.set_ylabel("Bebygget areal (m²) — log-skala", fontsize=10)
    ax_box.set_title("Boksplot per staldtype", fontsize=11)
    ax_box.set_xticks(range(1, n_codes + 1))
    ax_box.set_xticklabels(
        [f"{c}\n{STALD_CODE_LABELS.get(c, c)}" for c in codes_present],
        fontsize=8,
    )
    ax_box.yaxis.set_major_formatter(
        ticker.FuncFormatter(lambda x, _: f"{x:,.0f}")
    )
    ax_box.grid(axis="y", alpha=0.3)

    plt.tight_layout(rect=[0, 0, 1, 0.97])
    OUTPUT_DIST.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUTPUT_DIST, dpi=150, bbox_inches="tight")
    plt.close(fig)
    log.info("Distribution saved: %s", OUTPUT_DIST)


# ---------------------------------------------------------------------------
# Summary table
# ---------------------------------------------------------------------------


def print_summary(gdf: gpd.GeoDataFrame) -> None:
    df = gdf[["use_code", "footprint_sqm"]].copy()
    df_valid = df[df["footprint_sqm"].notna() & (df["footprint_sqm"] > 0)]

    rows = []
    for code in sorted(df["use_code"].unique()):
        sub = df_valid[df_valid["use_code"] == code]["footprint_sqm"]
        total = len(df[df["use_code"] == code])
        rows.append(
            {
                "Kode": code,
                "Type": STALD_CODE_LABELS.get(code, code),
                "Antal": total,
                "Min m²": f"{sub.min():.0f}" if len(sub) else "–",
                "Median m²": f"{sub.median():.0f}" if len(sub) else "–",
                "Maks m²": f"{sub.max():.0f}" if len(sub) else "–",
                "Gns m²": f"{sub.mean():.0f}" if len(sub) else "–",
            }
        )

    summary = pd.DataFrame(rows)
    print("\n" + "=" * 70)
    print("STØRRELSESFORDELING — Stalbygninger i Lejre Kommune")
    print("=" * 70)
    print(summary.to_string(index=False))
    print(f"\nTotal antal stalbygninger: {len(gdf)}")
    print("=" * 70)


# ---------------------------------------------------------------------------
# Stage checkpoint
# ---------------------------------------------------------------------------


def print_checkpoint() -> None:
    print("\n" + "=" * 60)
    print("STAGE CHECKPOINT — visualize_stald")
    print("=" * 60)
    print(f"  stage_name          : visualize_stald")
    print(f"  status              : completed")
    print(f"  outputs             :")
    print(f"    - {OUTPUT_MAP}")
    print(f"    - {OUTPUT_DIST}")
    print(f"  sanity_metrics      : se størrelsestabel ovenfor")
    print(f"  next_expected_input : bruger-validering af kortene")
    print(f"  notes_for_user_validation :")
    print(f"    Åbn lejre_stald_kort.png og tjek at punkterne falder")
    print(f"    indenfor Lejre Kommune.")
    print(f"    Åbn lejre_stald_fordeling.png og tjek størrelsesintervaller.")
    print("=" * 60)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> None:
    args = parse_args()
    configure_logging(args.log_level)

    log.info("Reading %s …", INPUT_GEOJSON)
    gdf = gpd.read_file(INPUT_GEOJSON)
    log.info("Loaded %d features", len(gdf))

    make_map(gdf)
    make_distribution(gdf)
    print_summary(gdf)
    print_checkpoint()


if __name__ == "__main__":
    main()
