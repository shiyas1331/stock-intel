# Reference paper, positioning, and viva preparation

Prepared for the review presentation. Everything here is traceable to `PROJECT.md`, the
code, or the cited papers — no claim in this document is unsupported.

---

## 1. The reference paper

**Primary reference**

> Halder, S. (2022). *FinBERT-LSTM: Deep Learning based stock price prediction using News
> Sentiment Analysis.* arXiv:2211.07392 [q-fin.ST].

Describe it as an **arXiv preprint**, not a journal paper — it has no venue, and saying so
first makes you look careful rather than caught out.

**Be exact about what this paper was to the project, because the dates are checkable.**
The design — FinBERT for sentiment, a PyTorch LSTM for direction — was fixed in the
objectives and the decisions log on 19 October. `ml/train_lstm.py` was written on 10
November. The paper first appears in this repository on 24 November. **The system was not
built from it.** Say so plainly:

> "I designed the system from my objectives and built it. I then selected this paper as the
> closest published work to compare my approach against — it pairs the same two models for
> the same task. I did not build from it, and I want to be clear about that."

That is an ordinary and defensible position for an engineering project, and far safer than
claiming to have extended a paper you read at the end. What the paper did contribute is
real, and worth naming (see 3.1 and 3.4): it supplied a concrete published claim to test,
and that test became this project's strongest result.

**Supporting references** (one per component — cite these for the parts the primary paper
does not cover):

| Component | Reference |
|---|---|
| Sentiment model | Araci, D. (2019). *FinBERT: Financial Sentiment Analysis with Pre-trained Language Models.* arXiv:1908.10063 |
| Anomaly detection | Liu, F.T., Ting, K.M., Zhou, Z.-H. (2008). *Isolation Forest.* IEEE ICDM 2008 |
| Stream processing | Armbrust, M. et al. (2018). *Structured Streaming: A Declarative API for Real-Time Applications in Apache Spark.* ACM SIGMOD 2018 |
| Message log | Kreps, J., Narkhede, N., Rao, J. (2011). *Kafka: a Distributed Messaging System for Log Processing.* NetDB 2011 |

---

## 2. What the paper does, and what this project does

| | FinBERT-LSTM (Halder 2022) | This project |
|---|---|---|
| Prediction target | Next-day closing **price** (regression) | **Direction** UP/DOWN, 15 min ahead (classification) |
| Instrument | NASDAQ-100 **index**, one series | **19 NSE stocks**, per-symbol |
| Data granularity | Daily closes, 504 sessions | 5-minute bars, 58,356 windows over 75 days |
| News source | NYT API, "up to 10 articles/day" | Google News RSS per company + ET / BS / LiveMint |
| Model | 3 LSTM layers (70/30/10), 11 inputs | 5,153-parameter LSTM, 24-bar windows |
| Baselines | MLP, vanilla LSTM | majority class, repeat-last-move, logistic regression |
| Significance testing | **None** | McNemar exact test on every comparison |
| Metric | MAE, MAPE, "accuracy" = 1 − MAPE | Accuracy, **AUC**, with class balance reported |
| Deployment | Offline notebook; latency not discussed | Kafka → Spark Structured Streaming → PostgreSQL → FastAPI → React Native |
| Anomaly detection | Not addressed | Isolation Forest scoring inside Spark micro-batches |
| Latency | Not measured | 280.5 s p50 / 310.4 s p95, measured leg by leg |

---

## 3. What this project does beyond the paper

This is the question you will definitely be asked. There are six answers, strongest first.

### 3.1 It shows the paper's headline metric cannot detect skill

The paper reports FinBERT-LSTM at MAE 174.94, MAPE 0.01410, "accuracy" 98.59%, and claims
it "outperform[s] all other models".

Reconstructing their setup — NASDAQ-100 daily closes, 01/10/2020–30/09/2022, chronological
85/15 split — a **persistence predictor ("tomorrow = today")** scores:

| model | MAE | MAPE | 1 − MAPE |
|---|---|---|---|
| MLP (paper) | 218.33 | 0.01767 | 0.98233 |
| LSTM (paper) | 180.58 | 0.01457 | 0.98543 |
| FinBERT-LSTM (paper) | 174.94 | 0.01410 | 0.98590 |
| **tomorrow = today** | **173.08** | **0.01418** | **0.98582** |

**The paper's best model is beaten on MAE by a predictor with no parameters**, and matches
it on "accuracy" to three decimals. The reason is structural: the index moves 1.42% per
day on average, so `1 − MAPE` sits near 98.6% for any predictor that is not broken. The
metric has almost no dynamic range, and the paper reports no persistence baseline and no
significance test that would have exposed this.

*Reproduce with:* `python -m tools.persistence_check` (committed with this document).

**Caveat to state yourself, before anyone asks:** the paper does not say whether its split
is chronological, so this is a reconstruction, not an exact replication. The conclusion
does not depend on the split — the 1.42% daily move does.

### 3.2 It applies the same scepticism to its own result, and reports a null

The project's LSTM reaches **51.83%** directional accuracy against a **51.10%**
majority-class baseline. McNemar gives **p = 0.48** — not significant. AUC is **0.5167**,
a hair above the 0.5 that means no information.

Re-running on more data (19 symbols, 75 days) appeared to make it significant (p < 0.001),
and the project investigated rather than reporting it:

- The LSTM was unchanged: 51.83% → 51.71%.
- The test window was an **upward** period, 53.86% UP.
- The always-DOWN baseline therefore collapsed from 51.10% to **46.14%**.
- A constant **UP** predictor scores **53.86%** — beating the model's 51.71%.

So the "significance" measured a baseline failing, not skill. **This is the same error
class as 3.1, caught in our own work.** That symmetry is the single most defensible thing
in the project: the method is applied to self and source alike.

### Numbers that may not match what is on screen

The watchlist can be added to while the system runs, so the app may show more stocks than
the recorded results used. Keep the two apart and say which is which:

- **Evaluation figures** (51.83%, AUC 0.5167, McNemar p = 0.48) come from **19 symbols** over
  75 trading days. That set is fixed; it is what the model was trained and tested on.
- **The Day 12 latency run** covers **20 symbols** — the 19 plus AIRTAC, whose Taipei session
  overlaps ours.
- **The live watchlist** is **23 symbols** and may be larger by the time you present, because
  adding a stock is a feature and each new one downloads its own history and gets scored.

If someone counts the rows and the number differs from a slide, the answer is that the
evaluation set is frozen so the results stay reproducible, while the watchlist is live.
That is the right design, not an inconsistency — but only if you say it before they ask.

### 3.3 A harder prediction target

The paper predicts a price level, where autocorrelation does most of the work. This
project predicts **direction**, where the naive baseline is ~50% and there is nowhere to
hide. Volunteer this: it explains why our 51.83% and their 98.59% are not comparable, and
that ours is the honest end of that comparison.

### 3.4 It tested the paper's central claim and found the data cannot support it

The obvious next step was to feed FinBERT polarity into the LSTM as a feature, exactly as
the paper does. The project did not, and recorded why:

Of 711 usable headlines, 710 fell on **seven calendar days**, because Google News RSS
returns only current headlines and a day not fetched is lost permanently. Against 75
trading days, each symbol carries news on **2–7 distinct days**. A sentiment feature would
be absent or stale for ~95% of training windows, and the held-out period draws nearly all
its headlines from its final two days.

> "A model trained on that would not learn whether sentiment predicts direction. It would
> learn what happened on 9 and 10 November."

**This is a direct, evidenced limitation of the reference paper's design**, not a gap in
our effort: the paper never reports news arrival frequency, and with "up to 10 articles
per day" on a single index it would not have surfaced. The architectural lesson — a
sentiment pipeline must collect its news archive from day one, in parallel with prices, or
the two can never be joined — is a genuine contribution.

### 3.5 A real streaming system, measured

The paper is an offline experiment. This project is a running pipeline, and the latency
was measured leg by leg rather than asserted:

| leg | p50 | p95 |
|---|---|---|
| bar closes → producer sends it | 83.2 s | — |
| producer → Spark has processed it | 195.6 s | 201.2 s |
| **end to end, bar close → readable in the app** | **280.5 s** | **310.4 s** |

With the decomposition understood: ~83 s is the yfinance publishing delay (the data
source, not the pipeline) and ~120 s is the deliberate watermark that tolerates late
arrivals. Both are trade-offs you chose, and you can say what you would change to tighten
them.

The measurement tool itself had to be corrected: it first reported a p95 of **1,003 s**,
which turned out to be four outages averaged in as though the job had run slowly. Latency
and availability are now reported separately — 280.5 s p50, and 69.9% uptime. **Volunteer
this.** "I found my own measurement was wrong and fixed it" is a strength; being caught
with a bad number is not.

### 3.6 Engineering properties the paper has no need for

Worth one slide, and good answers to implementation questions:

- **Idempotent replay.** `price_bars` and `alerts` upsert on `(symbol, ts)`, so replaying
  the same Kafka offsets rewrites identical rows. Verified: streaming output matches
  offline recompute bar for bar.
- **Per-session trailing windows.** Computing the 20-bar average across the overnight gap
  turned the anomaly model into a market-open detector — the first bar of a session was
  0.3% of rows but 16.5% of HIGH alerts, 55× over-represented. Recomputing per session cut
  that to 4.4×.
- **Alert cooldown.** One real event fired 3–5 alerts; measured 781 of 1,654 candidates
  (47%) were such repeats. A 15-minute per-symbol cooldown, overridden only when severity
  rises, fixed it.
- **Severity from training percentiles**, not `predict()` — Isolation Forest has no labels,
  so "anomalous" is only ever a rank within a distribution.
- **Headline relevance filtering.** Google News answers a quoted company query with related
  coverage too; only 54% of the first 491 rows named their own symbol, so headlines are
  matched against company aliases before storage.

---

## 4. Presentation structure

Twelve slides, for a 12–15 minute slot. Keep slide 7 — it is the one they will remember.

| # | Slide | Content |
|---|---|---|
| 1 | Title | Project, name, roll number, supervisor |
| 2 | Problem | Retail investors get price, sentiment and risk signals in separate places, none in real time |
| 3 | Objectives | The five objectives, as stated in the synopsis |
| 4 | Reference paper | FinBERT-LSTM (Halder 2022): what it does, its reported result |
| 5 | Architecture | The block diagram — producer → Kafka → Spark → PostgreSQL → FastAPI → React Native, with the three ML layers hanging off it |
| 6 | Implementation | Spark Structured Streaming: event-time windows, watermark, `foreachBatch`, idempotent upsert |
| 7 | **The baseline trap** | The persistence-predictor table from 3.1, then your own null result from 3.2 — the two side by side |
| 8 | Anomaly detection | Isolation Forest, per-session features, severity percentiles, cooldown; the market-open-detector finding |
| 9 | Sentiment | FinBERT, relevance filtering, and why it could not become a forecast feature (3.4) |
| 10 | Live measurement | The latency table, the leg decomposition, and uptime reported separately |
| 11 | The app | Two or three screenshots: prices with sparklines, alerts, symbol detail |
| 12 | Conclusions & future work | What held, what did not, what you would do differently |

**Framing for slide 12 — rehearse this.** Do not apologise for the model. Say:

> "The forecasting objective produced a null result, and I consider establishing that
> rigorously to be the project's main finding. Published work in this area reports
> accuracies in the high nineties using metrics that a zero-parameter baseline also
> satisfies. I built the pipeline, implemented the same approach, and measured honestly:
> on 15-minute direction, the model carries no reliable signal, and I can show the
> statistical test that establishes it."

---

## 5. Questions to expect, with answers

**"Which paper did you refer to, and what did you improve?"**
FinBERT-LSTM, Halder 2022 — and I should be precise: I compared against it rather than
built from it. My design was fixed before I read it. Three substantive differences: a
harder target (direction, not price), a real streaming deployment with measured latency
where the paper is offline, and an evaluation protocol with proper baselines and
significance tests — which is what let me show the paper's own metric cannot distinguish
its model from a zero-parameter predictor.

**"So what did you actually get from the paper?"**
Two things, and neither is architecture. First, it gave me a concrete published claim to
test, and testing it produced my strongest result — a paper is legitimately useful as a
hypothesis to check, not only as a foundation to build on. Second, it independently
corroborates the design: I arrived at FinBERT plus LSTM from the objectives, and published
work reached the same pairing for the same task, which says the choice was not eccentric.
What I could not take from it is its one real contribution — sentiment as an LSTM feature —
because of the news-archive limitation in 3.4.

**"Your accuracy is only 51%. Isn't that a failure?"**
51.83% against a 51.10% baseline, p = 0.48, AUC 0.5167 — so no reliable signal, and I
report it as such. The reference paper reports 98.59%, but that is `1 − MAPE` on an index
that moves 1.42% a day; "tomorrow = today" scores 98.58% and beats it on MAE. A 51% honest
number is worth more than a 98% number that measures nothing. Published work on 15-minute
equity direction clusters close to chance, which is what efficient-market theory predicts.

**"Then why keep the LSTM at all?"**
Three reasons. It satisfies the objective and is live in the pipeline. It gives the system
a calibrated probability, which is why the app shows the outlook bar growing from the 50%
no-information point rather than a confident arrow. And the null result is only credible
because the model was actually built and tested.

**"Why Isolation Forest and not a supervised classifier?"**
There are no anomaly labels. Supervised training would need someone to mark every bar, and
"anomalous" would mean whatever the labeller thought. Isolation Forest needs no labels and
scores by how easily a point is isolated. The features are deliberately dimensionless, so
one model covers the whole watchlist rather than one per symbol on a week of data each.

**"Why Spark, when the data volume is small?"**
Honest answer: at this volume a plain Python consumer would serve. Spark is there for
event-time windowing with watermarks, which is the hard part to implement correctly, and
because the architecture should scale past one laptop. Say the quiet part — examiners
respect it more than a defensive answer.

**"Why does it take 280 seconds? That isn't real time."**
It isn't, and the breakdown says exactly where it goes: 83 s is yfinance publishing the
bar — the data source, not the pipeline — and 120 s is the watermark I chose so late bars
are not dropped. Spark's own processing is a few seconds. With a paid tick feed and a
shorter watermark this is seconds; the architecture does not change.

**"Your uptime was only 69.9%."**
On a development laptop that suspends, yes, and I report it rather than hiding it. The
cause is the JVM clock freezing through sleep, which no timeout can cover. Restarts are
lossless because Kafka retains the messages and Spark checkpoints the offsets, so the job
now runs under a supervisor that restarts it — verified with no gap in `price_bars`.

**"Why 15 minutes ahead? Why not next day?"**
A day-ahead target on daily bars gives ~250 samples a year per symbol, which is far too
few for a neural model. 5-minute bars at a 3-bar horizon gave 58,356 windows. The
trade-off is that intraday direction is closer to noise — which is part of why the result
is null.

**"What would you do differently?"**
Collect news from day one in parallel with prices — that single decision is why sentiment
could not become a forecast feature, and nothing downstream repairs it. I would also set a
latency budget before building rather than measuring after, and I would write the
evaluation harness with its baselines before the model, not after.

---

## 6. Weak points — know them before they are found

| Weak point | Honest answer |
|---|---|
| Push notifications not implemented | Objective 5 says "alerts (push)". Alerts are live and in the app; delivery is in-app, not push. State it as incomplete. |
| WebSocket not implemented; app polls | REST is complete and the app refreshes on an interval. WebSocket is designed, not built. |
| Not the full NIFTY 50 | yfinance 1-minute history is limited to 7 days, so breadth was traded for depth. The watchlist is 23 symbols today and stocks can be added at runtime; the recorded evaluation used the 19 that had history at the time. If the count on screen differs from the figures, that is why — say so first. |
| Single-machine deployment | `local[*]`, no cluster. The code is cluster-ready; it has not been run on one. |
| News archive only 7 days | The limitation in 3.4. Own it — it is also one of the project's findings. |
| Currency formatting | The app renders every price in rupees, so the one non-NSE symbol displays incorrectly. Known, trivial, not yet fixed. |

---

## 7. The one-sentence summary

If you remember nothing else:

> "I built the full real-time pipeline the objectives asked for, implemented the reference
> paper's sentiment-plus-LSTM approach on Indian equities, and found that neither its
> result nor mine survives a correct baseline — which I can demonstrate numerically for
> both."
