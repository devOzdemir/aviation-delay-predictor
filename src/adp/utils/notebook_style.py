"""Shared visual identity for all PoC notebooks.

Every notebook calls ``apply()`` in its first code cell so plots look identical
across the laboratory: same palette, font sizes, grid style. Single source of
truth — change here, propagates to every notebook on next re-run.
"""

from __future__ import annotations

ADP_PALETTE: list[str] = [
    "#9B1B30",  # primary — deep red
    "#1F4E79",  # secondary — deep blue
    "#3E8E41",  # tertiary — runway green
    "#D97706",  # warning — amber (delays)
    "#6B7280",  # neutral grey
    "#7C3AED",  # accent — purple (weather)
    "#0EA5E9",  # sky blue
    "#14B8A6",  # teal
]


def apply(figsize: tuple[float, float] = (10, 6), dpi: int = 110) -> None:
    """Apply the ADP plotting theme.

    Run this in every notebook's first code cell. Idempotent — safe to call
    multiple times during a session.
    """
    import matplotlib.pyplot as plt
    import seaborn as sns

    sns.set_theme(
        context="notebook",
        style="whitegrid",
        palette=ADP_PALETTE,
        font="DejaVu Sans",
        font_scale=1.0,
    )
    plt.rcParams.update(
        {
            "figure.figsize": figsize,
            "figure.dpi": dpi,
            "axes.titlesize": 13,
            "axes.titleweight": "bold",
            "axes.labelsize": 11,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.grid": True,
            "grid.alpha": 0.25,
            "legend.frameon": False,
            "savefig.bbox": "tight",
            "savefig.dpi": 130,
        }
    )


def palette() -> list[str]:
    """Return the project palette as a list of hex strings."""
    return list(ADP_PALETTE)
