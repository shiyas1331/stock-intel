# Presentation script

Real-Time Stock Market Intelligence Platform · Mohamed Shiyas · M25DE1032

Read this out as it is. **[pause]** means stop for one second.

About 8 minutes, 16 slides. Four parts — what I built, the paper and what I did
differently, what went well and wrong, future scope. Slides 13 and 14 matter most.

**The slides carry the exact figures.** Say only the numbers written here. The panel can
read the rest off the screen, and reciting them makes you sound like you are reading.

Live copies: the [script](https://claude.ai/artifact/FUj6e5UDQM6pdViXxzGq6y) and the
[slides](https://claude.ai/artifact/5EYJ6JyzV3Xn7XsWS84b37). This file is a snapshot of
the script for printing — if you edit the live one, re-export rather than editing here.

---

## Part one — what I built

## 1 · Title

Good morning sir. Good morning everyone.

I am Mohamed Shiyas, roll number M25DE1032, from the School of AI and Data Science.

My project is the Real-Time Stock Market Intelligence Platform. It is one system that
takes live market data, runs it through three machine learning models, and shows
everything in a mobile app.

I will cover what I built, the paper I compared with, what went well and what went wrong,
and the future scope.

---

## 2 · The problem

To follow the market today you need three things open. An app for the price. A news site
for headlines. And something else to tell you if a stock is doing something unusual.

They do not talk to each other, and most of them are not live.

My idea was to put all three on one screen, updating by itself.

---

## 3 · Five objectives

Five objectives.

One, a real-time pipeline — source, Kafka, Spark, database.

Two, anomaly detection. Three, news sentiment. Four, a direction forecast. Five, a mobile
app.

All five are working. I will take them one by one.

---

## 4 · Architecture

Two kinds of data, coming by two separate roads.

The price road. Every minute the producer asks Yahoo Finance what happened, and puts it
into Kafka as one message. Kafka is like a post box — if the next part stops working,
nothing is lost. Spark picks it up, builds the candles, calculates the indicators, and
runs two of the three models.

The news road. Every fifteen minutes the fetcher collects headlines, and FinBERT marks
each one positive, negative or neutral.

Both roads end in PostgreSQL. That is the only place they meet. After that FastAPI serves
the data and the app shows it.

One point worth saying — Spark never talks to the app. That is why I can restart one side
without disturbing the other.

---

## 5 · What Spark does

The hard part in streaming is that data does not arrive in order. A price can reach us
after a later one. So Spark uses each message's own market time, not the time it arrived.
A late message still lands in the correct candle.

I also wait two minutes for late data before closing a candle. That is my choice — it adds
delay, but nothing is dropped.

Five one-minute candles make one five-minute candle exactly — first open, highest high,
lowest low, last close, volumes added.

And my writes are idempotent. **[pause]** The same data twice just overwrites the same
row. I tested it by replaying, and the output matched bar for bar. That is why restarting
is safe.

---

## 6 · Anomaly detection

I used Isolation Forest, because I have no labels. Nobody has marked which bars are
unusual. It simply finds the points that stand apart from the rest.

I made a mistake here, and I want to share it. I was calculating the twenty-bar average
straight across the overnight gap. So in the morning it was still describing yesterday
evening, and the normal overnight gap looked like a big anomaly.

The first bar of the day was giving far more high alerts than it should — about fifty-five
times more. **[pause]** My model had become a market-open detector.

I fixed it by calculating the windows separately for each day. That brought it down to
about four times.

I also added a cooldown, because one event was firing several alerts in a row. Nearly half
of all alerts were just repeats.

---

## 7 · News sentiment

FinBERT reads a headline and says positive, negative or neutral.

One problem. Google News also returns related news, so headlines were being saved under
the wrong stock. Only about half were actually about their own company. I added a filter
that checks the company name first.

The paper I will show you feeds sentiment into the LSTM. I could not. Google News gives
only current headlines, so almost every headline I have falls on just seven days.
**[pause]**

Against seventy-five trading days, the feature would be empty or old for nearly all of the
training data. The model would learn what happened on two days, not whether sentiment
predicts the price. So I did not run it, and I wrote down why.

---

## 8 · The app — watchlist

React Native, running on a real Android phone.

The watchlist. Each row has the symbol, a small chart, the price and the percentage
change.

The dot is news sentiment. When the score is weak I keep it grey, because FinBERT is
really saying neutral there, and a colour would claim more than the model said.

The badge is how many alerts that stock has raised today, coloured by the worst one. Amber
means nothing serious; red means a high-severity moment. It counts only today on purpose —
a lifetime total turned every badge red and told the user nothing.

And the alerts are written in plain words, not as a score. So the user can judge them
himself.

---

## 9 · The app — detail and outlook

The detail screen. The price chart with both moving averages, and the alert markers
sitting on the exact bar that caused them.

Two decisions here. The probability bar grows from the middle, not from the left. Fifty
percent means the model knows nothing, so a weak forecast must look weak.

And the app prints its own accuracy on the screen, and says plainly that it is not
significantly better than always saying DOWN. **[pause]** The honest number is in the
product, not only in the report.

---

## 10 · The app — adding a stock

Adding a stock runs the whole pipeline by itself. The row appears at once, the chart in
under a minute, and the alerts and forecast about a minute after that.

Headlines take longer — up to half an hour — because two jobs run on fifteen-minute
cycles. So in a demo, please do not wait for the headlines.

I tested this properly on a new stock. It pulled the history and scored all its alerts and
forecasts with nobody touching anything.

Removing a stock is a soft delete — it leaves the watchlist, but the history stays,
because the LSTM is trained on it.

---

## 11 · Live measurement

One full NSE session. From a candle closing to it showing in the app is about two hundred
and eighty seconds.

Most of that is not my pipeline. Yahoo takes about eighty seconds to publish the candle,
and my own watermark waits two minutes. Spark's actual work is only a few seconds.

Two honest points. My uptime was about seventy percent, because the laptop went to sleep.
And my first latency report was wrong — it counted four outages as slowness, which made
the delay look much worse and hid the outages completely. I found that myself.

---

## Part two — the paper, and what I did differently

## 12 · Reference paper

FinBERT-LSTM, by Shayan Halder, on arXiv in 2022. A preprint, not a journal paper.

I designed the system from my own objectives, and then looked for the closest published
work to compare against. So I compared with it. I did not build from it.

They take the NASDAQ-100 index — ten days of closing prices plus that day's sentiment into
an LSTM, predicting tomorrow's close. They report almost ninety-nine percent accuracy,
which they define as a hundred minus the error.

Four things I did differently. A harder target — direction, not price. A running system,
with the delay measured. Proper baselines, with a statistical test on each. And an anomaly
layer, which they do not have.

---

## 13 · Their metric fails — KEY SLIDE

Sir, this is the most important slide in my project. **[pause]**

Their accuracy is just a hundred minus the error. So I tried the simplest thing I could —
tomorrow's price is the same as today's. **[pause]** No model, no news, not one parameter.

Please look at the last row. That simple guess has a lower error than their best model,
and the same accuracy to two decimal places. **[pause]**

The reason is easy. The index only moves about one and a half percent in a day. So
anything sensible is already about ninety-nine percent right. The measure cannot tell a
good model from a useless one.

They never compared against this, and they ran no statistical test.

One honest note — the paper does not say whether their split is by date, so this is a
reconstruction. But the conclusion rests on how little the index moves, not on the split.

---

## 14 · My own null result — KEY SLIDE

I used the same check on my own model.

My model gives fifty-one point eight percent. Always saying DOWN gives fifty-one point
one. The statistical test gives a p-value of nought point four eight. **[pause]** The
difference is not real.

Then I ran it on more stocks, and suddenly it looked significant. But the model had not
changed at all. The test period happened to be a rising market, so always saying DOWN
became much worse. My model won by standing still.

And the check that settles it — on that same period, always saying UP beats my model.

The AUC is just above the half mark that means no information. So for fifteen-minute
direction there is no reliable signal, and I am saying it clearly.

---

## Part three — what went well, what went wrong

## 15 · Both sides, honestly

What went well. All five objectives built and running on real NSE data. Restarts lose
nothing — proved, not assumed. The delay is explained, not just stated. Two baseline traps
caught, one in a published paper and one in my own work. And the app shows its own
accuracy.

What went wrong. The forecast has no reliable signal. My news archive covers only seven
days, so sentiment could never become a feature — the most expensive mistake here. The
uptime was poor, because a laptop is not a server. My own latency report was wrong at
first. And push notifications and WebSocket are designed but not built.

---

## Part four — future scope

## 16 · What I would do next

In the order I think matters most.

One, collect the news from day one. That alone makes the sentiment experiment possible.

Two, predict only the bigger moves, so the model is not chasing noise.

Three, finish push notifications and WebSocket.

Four, a paid feed, to remove the delay the free source adds.

Five, a small always-on server instead of a laptop.

Six, per-stock models, or models that know the market condition.

Thank you sir. I am happy to take questions.

---

## If they cut you short — 3 minutes

Keep slides 1, 3, 4, 13 and 16.

Good morning sir. I am Mohamed Shiyas, M25DE1032. My project is the Real-Time Stock Market
Intelligence Platform.

Prices flow from a producer into Kafka, into Spark, into PostgreSQL. Three models sit on it
— Isolation Forest for unusual activity, FinBERT for news sentiment, and an LSTM for
direction. FastAPI serves it and a React Native app shows it. All five objectives are
working.

I compared against a 2022 paper which reports almost ninety-nine percent accuracy on
next-day prices. Their accuracy is just a hundred minus the error, so I tried the simplest
guess — tomorrow equals today, no parameters at all. It matched their accuracy and had a
lower error. **[pause]** The index barely moves in a day, so that measure cannot tell a
good model from a useless one.

I used the same check on mine. Fifty-one point eight percent against a fifty-one point one
baseline, and the test says that difference is not real. So I report it as a null result,
and I consider establishing that properly to be my main contribution.

Thank you sir.

---

## Small things that help

- Only the numbers in this script are worth saying. The slide carries the rest.
- Say the ones you do use slowly. "Fifty one point eight percent", not "51.83".
- Slide 13 is your strongest. Slow right down.
- Forgot a number? Say "about fifty two percent" and keep going. Do not stop.
- Asked something you do not know: "Sir, I have not tested that. My guess is ___, but I
  would need to check before confirming."
- Never say "only 51 percent" apologetically. Say it as a finding.
