"""Check the FinBERT-LSTM paper's metric against a zero-parameter baseline.

Halder (2022), arXiv:2211.07392, reports MAE 174.94 / MAPE 0.01410 / "accuracy" 0.98590 on
next-day NASDAQ-100 closes, and concludes the model "outperform[s] all other models". The
paper compares against an MLP and a vanilla LSTM, reports no persistence baseline, and runs
no significance test.

This script supplies the missing baseline: predict tomorrow's close as today's close, no
parameters and no news. It scores within a rounding error of the paper's best model, and
beats it on MAE. The cause is structural — the index moves ~1.4% a day, so 1 - MAPE is
near 0.986 for any predictor that is not broken, and the metric has almost no dynamic range.

The split is reconstructed as chronological 85/15, which the paper does not state. The
conclusion does not depend on that choice; it depends on the size of a daily move.

    python -m tools.persistence_check
"""
from __future__ import annotations

import warnings

import numpy as np

warnings.filterwarnings("ignore")

# The paper's window, written dd/mm/yyyy there: 01/10/2020 to 30/09/2022.
START, END = "2020-10-01", "2022-10-01"
TEST_FRACTION = 0.15

PAPER = [
    ("MLP (paper)", 218.32973474, 0.01767204122),
    ("LSTM (paper)", 180.58083886, 0.01456811176),
    ("FinBERT-LSTM (paper)", 174.94284259, 0.01409574846),
]


def main() -> None:
    import yfinance as yf

    close = (yf.download("^NDX", start=START, end=END, progress=False,
                         auto_adjust=False)["Close"].squeeze().dropna())
    print(f"NASDAQ-100 daily closes: {len(close)} sessions, "
          f"{close.index[0].date()} to {close.index[-1].date()}")

    n_test = int(round(len(close) * TEST_FRACTION))
    actual = close.iloc[-n_test:].values
    # Yesterday's close, aligned to each test day: the persistence forecast.
    predicted = close.iloc[-n_test - 1:-1].values

    mae = float(np.mean(np.abs(actual - predicted)))
    mape = float(np.mean(np.abs((actual - predicted) / actual)))

    print(f"Test set: last {n_test} sessions "
          f"({close.index[-n_test].date()} to {close.index[-1].date()})\n")
    head = f"{'model':<22} {'MAE':>10} {'MAPE':>13} {'1 - MAPE':>11}"
    print(head)
    print("-" * len(head))
    for name, p_mae, p_mape in PAPER:
        print(f"{name:<22} {p_mae:>10.2f} {p_mape:>13.8f} {1 - p_mape:>11.8f}")
    print(f"{'tomorrow = today':<22} {mae:>10.2f} {mape:>13.8f} {1 - mape:>11.8f}"
          "   <- no parameters")

    best_mae = min(p for _, p, _ in PAPER)
    print(f"\nMean absolute daily move across the test window: {100 * mape:.2f}%")
    if mae < best_mae:
        print(f"The persistence baseline beats every model in the paper on MAE "
              f"({mae:.2f} < {best_mae:.2f}).")
    print("1 - MAPE cannot separate these models: the index does not move enough for it to.")


if __name__ == "__main__":
    main()
