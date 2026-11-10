"""Day 7: train the price-direction LSTM and measure it against baselines.

    python -m ml.train_lstm                    # train, evaluate, save
    python -m ml.train_lstm --dry-run          # report only
    python -m ml.train_lstm --epochs 40

Predicts whether the close 3 bars (15 minutes) ahead is above the current close, from a
24-bar window of the features in ml/features.py.

The baselines are the point of this script, not decoration. A directional classifier on
intraday price history is working against a near-coin-flip, so an accuracy figure alone
says nothing: 52% sounds like skill until you notice the majority class is 52%. Three
reference points are reported beside the model on identical data:

  * majority class  — predict whichever direction was commoner in training. The real floor.
  * repeat last move — predict that the next move continues the last one. The naive
    momentum story, and the baseline the project brief names.
  * logistic regression — the same inputs, flattened, with no sequence structure. This is
    what isolates the LSTM's contribution: if it does not beat this, the recurrence is
    not earning its place and the honest finding is that it is not.

Both scaling and model selection use training and validation data only; test is touched
once, at the end.
"""
import argparse
import json
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
from scipy.stats import binomtest
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, roc_auc_score

from ml.features import FEATURES
from ml.sequences import HORIZON, SEQ_LEN, build_dataset, load_history, split_by_date

DEFAULT_OUT = "models/forecast_lstm.pt"


class DirectionLSTM(nn.Module):
    """Deliberately small: 36k overlapping windows of noisy data punish capacity."""

    def __init__(self, n_features: int, hidden: int = 32, layers: int = 1,
                 dropout: float = 0.2):
        super().__init__()
        self.lstm = nn.LSTM(n_features, hidden, layers, batch_first=True)
        self.drop = nn.Dropout(dropout)
        self.head = nn.Linear(hidden, 1)

    def forward(self, x):
        out, _ = self.lstm(x)
        # The last step has seen the whole window, so it carries the state we want.
        return self.head(self.drop(out[:, -1])).squeeze(-1)


def standardize(train_x, *others):
    """Per-feature mean/std from TRAIN only, applied to every split."""
    flat = train_x.reshape(-1, train_x.shape[-1])
    mean = flat.mean(axis=0)
    std = flat.std(axis=0)
    std[std == 0] = 1.0  # a constant feature would divide to inf
    return (((train_x - mean) / std).astype(np.float32),
            *[((o - mean) / std).astype(np.float32) for o in others],
            mean, std)


def report(name: str, y_true, pred, score=None) -> dict:
    acc = accuracy_score(y_true, pred) * 100
    auc = roc_auc_score(y_true, score) if score is not None else float("nan")
    up_rate = pred.mean() * 100
    print(f"  {name:<22s} accuracy {acc:5.2f}%   "
          f"AUC {auc:.3f}   " if score is not None else
          f"  {name:<22s} accuracy {acc:5.2f}%   AUC    -    ", end="")
    print(f"predicts UP {up_rate:5.1f}% of the time")
    return {"name": name, "accuracy": round(acc, 2),
            "auc": None if np.isnan(auc) else round(float(auc), 4),
            "predicts_up_pct": round(float(up_rate), 1)}


def wilson_ci(correct: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% interval for an accuracy. Wilson rather than the normal approximation, which
    is the usual choice near p=0.5 and does not run off the end of [0, 1]."""
    p = correct / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (centre - half) * 100, (centre + half) * 100


def mcnemar(y_true, pred_a, pred_b) -> tuple[int, int, float]:
    """Exact McNemar test: is A's edge over B more than noise?

    Comparing two accuracies with separate confidence intervals is the wrong test — the
    models are scored on the *same* windows, so the comparison is paired. McNemar looks
    only at the windows where they disagree and asks whether the wins split evenly.
    """
    a_right = pred_a == y_true
    b_right = pred_b == y_true
    a_only = int((a_right & ~b_right).sum())
    b_only = int((~a_right & b_right).sum())
    if a_only + b_only == 0:
        return a_only, b_only, 1.0
    return a_only, b_only, float(
        binomtest(a_only, a_only + b_only, 0.5, alternative="two-sided").pvalue)


def significance(y_true, predictions: dict) -> list[dict]:
    """Accuracy intervals, then each baseline against the model on the same windows."""
    n = len(y_true)
    print("\n=== is any of this better than chance? ===")
    print(f"  test windows: {n}")
    for name, pred in predictions.items():
        correct = int((pred == y_true).sum())
        lo, hi = wilson_ci(correct, n)
        print(f"  {name:<22s} {correct / n * 100:5.2f}%   95% CI [{lo:5.2f}, {hi:5.2f}]")

    rows = []
    model_name = "LSTM"
    model_pred = predictions[model_name]
    print("\n  paired comparison (McNemar, exact):")
    for name, pred in predictions.items():
        if name == model_name:
            continue
        wins, losses, p = mcnemar(y_true, model_pred, pred)
        verdict = "significant" if p < 0.05 else "NOT significant"
        print(f"    LSTM vs {name:<22s} wins {wins:4d}  losses {losses:4d}  "
              f"p = {p:.3f}  -> {verdict}")
        rows.append({"against": name, "lstm_wins": wins, "lstm_losses": losses,
                     "p_value": round(p, 4), "significant": bool(p < 0.05)})
    return rows


def train_lstm(xtr, ytr, xva, yva, args, device) -> tuple[DirectionLSTM, int]:
    torch.manual_seed(args.seed)
    model = DirectionLSTM(len(FEATURES), args.hidden, args.layers, args.dropout).to(device)
    opt = torch.optim.Adam(model.parameters(), lr=args.lr)
    # Slight class imbalance (DOWN is commoner); weight the positive class so the model is
    # not rewarded for simply learning the majority.
    pos_weight = torch.tensor([(ytr == 0).sum() / max((ytr == 1).sum(), 1)],
                              dtype=torch.float32, device=device)
    loss_fn = nn.BCEWithLogitsLoss(pos_weight=pos_weight)

    xtr_t = torch.from_numpy(xtr).to(device)
    ytr_t = torch.from_numpy(ytr.astype(np.float32)).to(device)
    xva_t = torch.from_numpy(xva).to(device)

    best_auc, best_state, best_epoch, stale = -1.0, None, 0, 0
    n = len(xtr_t)
    for epoch in range(1, args.epochs + 1):
        model.train()
        order = torch.randperm(n, device=device)
        total = 0.0
        for i in range(0, n, args.batch_size):
            idx = order[i:i + args.batch_size]
            opt.zero_grad()
            loss = loss_fn(model(xtr_t[idx]), ytr_t[idx])
            loss.backward()
            # These are noisy gradients on a near-random target; clipping keeps one bad
            # batch from throwing the run.
            nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            total += float(loss) * len(idx)

        model.eval()
        with torch.no_grad():
            va_score = torch.sigmoid(model(xva_t)).cpu().numpy()
        auc = roc_auc_score(yva, va_score)
        acc = accuracy_score(yva, (va_score > 0.5).astype(int)) * 100
        flag = ""
        if auc > best_auc:
            best_auc, best_epoch, stale = auc, epoch, 0
            best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
            flag = "  <- best"
        else:
            stale += 1
        print(f"    epoch {epoch:3d}  loss {total / n:.4f}  "
              f"val AUC {auc:.4f}  val acc {acc:5.2f}%{flag}", flush=True)
        # Selection is on validation AUC, not accuracy: at these odds accuracy flips on a
        # handful of borderline windows and would pick a model by luck.
        if stale >= args.patience:
            print(f"    no val improvement in {args.patience} epochs — stopping")
            break

    model.load_state_dict(best_state)
    return model, best_epoch


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--interval", default="5m")
    ap.add_argument("--seq-len", type=int, default=SEQ_LEN)
    ap.add_argument("--horizon", type=int, default=HORIZON)
    ap.add_argument("--hidden", type=int, default=32)
    ap.add_argument("--layers", type=int, default=1)
    ap.add_argument("--dropout", type=float, default=0.2)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--batch-size", type=int, default=256)
    ap.add_argument("--epochs", type=int, default=30)
    ap.add_argument("--patience", type=int, default=6)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    device = torch.device("cpu")  # this model is far too small for a GPU to pay off

    bars = load_history(args.interval)
    window_minutes = int(args.interval.rstrip("m"))
    X, y, meta, stats = build_dataset(bars, window_minutes, args.seq_len, args.horizon)
    print(f"{len(bars)} bars -> {len(X)} windows of {args.seq_len} x {len(FEATURES)} "
          f"features, predicting {args.horizon} bars "
          f"({args.horizon * window_minutes} min) ahead")
    print(f"dropped {stats['ties']} flat windows and {stats['ragged']} with a time gap")

    tr, va, te = split_by_date(meta)
    xtr, xva, xte, mean, std = standardize(X[tr], X[va], X[te])
    ytr, yva, yte = y[tr], y[va], y[te]
    for name, mask, yy in (("train", tr, ytr), ("val", va, yva), ("test", te, yte)):
        d = meta.loc[mask, "date"]
        print(f"  {name:5s} {mask.sum():6d} windows  {d.nunique():2d} days  "
              f"{d.min()} -> {d.max()}  UP {yy.mean() * 100:.2f}%")

    results = []
    print("\n=== baselines (test set) ===")
    majority = int(ytr.mean() >= 0.5)
    results.append(report(f"majority class ({'UP' if majority else 'DOWN'})",
                          yte, np.full_like(yte, majority)))

    # ret_1 of the window's final bar, before scaling: the last observed move.
    last_ret = X[te][:, -1, FEATURES.index("ret_1")]
    results.append(report("repeat last move", yte, (last_ret > 0).astype(int), last_ret))

    flat_tr = xtr.reshape(len(xtr), -1)
    flat_te = xte.reshape(len(xte), -1)
    logit = LogisticRegression(max_iter=2000, C=0.1, random_state=args.seed)
    logit.fit(flat_tr, ytr)
    results.append(report("logistic regression", yte, logit.predict(flat_te),
                          logit.predict_proba(flat_te)[:, 1]))

    print("\n=== training LSTM ===")
    model, best_epoch = train_lstm(xtr, ytr, xva, yva, args, device)

    model.eval()
    with torch.no_grad():
        te_score = torch.sigmoid(model(torch.from_numpy(xte).to(device))).cpu().numpy()
    print("\n=== model (test set) ===")
    lstm_result = report(f"LSTM (epoch {best_epoch})", yte, (te_score > 0.5).astype(int),
                         te_score)
    results.append(lstm_result)

    comparisons = significance(yte, {
        f"majority ({'UP' if majority else 'DOWN'})": np.full_like(yte, majority),
        "repeat last move": (last_ret > 0).astype(int),
        "logistic regression": logit.predict(flat_te),
        "LSTM": (te_score > 0.5).astype(int),
    })

    best = max(results, key=lambda r: r["accuracy"])
    print(f"\nBest on test: {best['name']} at {best['accuracy']:.2f}%")
    if best["name"] != lstm_result["name"]:
        print("The LSTM did not win. Reported as measured.")

    if args.dry_run:
        print("\n--dry-run: nothing written.")
        return

    torch.save({
        "state_dict": model.state_dict(),
        "features": FEATURES,
        "seq_len": args.seq_len,
        "horizon": args.horizon,
        "window_minutes": window_minutes,
        "hidden": args.hidden, "layers": args.layers, "dropout": args.dropout,
        "scaler_mean": mean, "scaler_std": std,
        "results": results,
        "comparisons": comparisons,
        "best_epoch": best_epoch,
        "seed": args.seed,
        "torch_version": torch.__version__,
    }, args.out)
    # Sidecar so the API can state the model's measured accuracy without importing torch
    # to read a 5k-parameter checkpoint. Kept beside the artifact and written together, so
    # the two cannot describe different models.
    sidecar = Path(args.out).with_suffix(".json")
    sidecar.write_text(json.dumps({
        "version": f"lstm-{args.seq_len}x{len(FEATURES)}-h{args.horizon}-e{best_epoch}",
        "horizon_min": args.horizon * window_minutes,
        "window_minutes": window_minutes,
        "test_windows": int(te.sum()),
        "results": results,
        "comparisons": comparisons,
    }, indent=2) + "\n")

    print(f"\nSaved {args.out} and {sidecar}")
    print(json.dumps({"results": results, "comparisons": comparisons}, indent=2))


if __name__ == "__main__":
    main()
