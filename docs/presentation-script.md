# Presentation script — what to say, slide by slide

**The slides live here:** https://claude.ai/artifact/5EYJ6JyzV3Xn7XsWS84b37

Every slide in that deck already carries these words as its speaker notes, so Presenter
view shows them while you talk. This file is the same text in one place, for revising from.

Simple spoken English. Short sentences. Read it aloud two or three times before the
session, then speak from the slide, not from this page.

Total speaking time: about 15 minutes across 15 slides. A 5-minute short version is at
the end.

## The deck's order

| # | Slide | Roughly |
|---|---|---|
| 1 | Title | 30 s |
| 2 | The problem | 45 s |
| 3 | Five objectives | 45 s |
| 4 | Reference paper | 1 min |
| 5 | Architecture — two paths | 1 min 30 s |
| 6 | What Spark does | 1 min 15 s |
| 7 | **The paper's metric fails** | 2 min |
| 8 | **My own null result** | 1 min 30 s |
| 9 | Anomaly detection | 1 min 15 s |
| 10 | News sentiment | 1 min 15 s |
| 11 | Live measurement | 1 min 15 s |
| 12 | App — the watchlist | 1 min |
| 13 | App — detail and outlook | 1 min 15 s |
| 14 | App — adding a stock | 1 min |
| 15 | Conclusion | 1 min 15 s |

Slides 7 and 8 are the pair everything else supports. Slow down there.

**The slides are deliberately sparse.** Each one is a prompt, not a transcript — the words
you say are in the speaker notes, not on the screen. Do not read the slide aloud; say the
note and let the slide sit there.

**Typeface:** Roboto throughout — 400 for text, 500 for headings, 700 for figures. One
family, and it embeds into a .pptx, so it travels. Measured in a browser with Roboto
loaded, every slide fits and fills 72-97% of the canvas. The tightest are `architecture`
(97% full), `trap` (95%) and `objectives` (94%); worth opening those three on the machine
you present from, in case it substitutes a font and the text reflows.

Marks like **[pause]** mean stop for one second. That is where people absorb a number.

---

## Slide 1 — Title (30 seconds)

> Good morning sir. Good morning everyone.
>
> I am Mohamed Shiyas, roll number M25DE1032, from the School of AI and Data Science.
>
> My project is "Real-Time Stock Market Intelligence Platform".
>
> In this project I have built a complete system. It takes live stock market data, passes
> it through three machine learning models, and shows the output in a mobile application.
>
> I will explain the problem first, then the design, then the results. **[pause]**

---

## Slide 2 — Problem (45 seconds)

> Let me start with the problem.
>
> Today, if a retail investor wants to follow the market, he has to look at three
> different places. One app for prices. News websites for headlines. And some other tool
> to know if a stock is behaving unusually.
>
> These are not connected. And most of them are not real time.
>
> So my aim was to bring all three into one place. Prices, news sentiment, and unusual
> activity. All updating automatically, without the user pressing refresh.

---

## Slide 3 — Objectives (45 seconds)

> These are my five objectives.
>
> First, a real-time data pipeline. Data should flow from the source, through Kafka, into
> Spark, and finally into the database.
>
> Second, anomaly detection. The system should find unusual price or volume behaviour.
>
> Third, news sentiment. It should read financial headlines and understand if the news is
> positive or negative.
>
> Fourth, price direction forecast. A deep learning model which predicts whether the price
> will go up or down.
>
> And fifth, a mobile application to show all of this.
>
> All five are implemented. I will show the results for each one.

---

## Slide 4 — Reference paper (1 minute)

> Now, which paper did I refer to.
>
> My main reference is this paper — "FinBERT-LSTM", by Shayan Halder, published on arXiv
> in 2022.
>
> I selected this paper because it is the closest to my work. It also combines two things:
> FinBERT, which is a language model for financial text, and LSTM, which is a deep learning
> model for time series.
>
> In that paper, the authors take the NASDAQ-100 index. They take ten days of closing
> prices, they add that day's news sentiment as one extra input, and they predict the next
> day's closing price.
>
> They report an accuracy of 98.59 percent. **[pause]**
>
> That is a very high number. So I implemented the same idea, and I tried to check this
> number. I will come to what I found in slide 7.

---

## Slide 5 — Architecture (1 minute 30 seconds)

> This is the architecture of my system. Let me explain from left to right.
>
> On the left is the producer. This is a Python program. It collects stock prices and
> publishes them as messages.
>
> These messages go into Kafka. Kafka is a message queue. It stores the messages safely, so
> even if the next stage stops working, no data is lost. This point becomes important
> later.
>
> From Kafka, the data goes into Spark Structured Streaming. This is the main processing
> engine. It groups the incoming prices into one-minute and five-minute candles, and it
> calculates the indicators — moving average and volume z-score.
>
> Spark then writes everything into PostgreSQL.
>
> The three machine learning models are attached here. The anomaly model and the forecast
> model run inside Spark itself, on every small batch. The sentiment model runs separately,
> as a periodic job.
>
> On the right side, FastAPI reads from the database and gives the data as REST APIs. And
> the React Native mobile app shows it to the user.
>
> So the full path is: producer, Kafka, Spark, PostgreSQL, FastAPI, mobile app.

---

## Slide 6 — Implementation (1 minute 15 seconds)

> Now a few important points about the implementation.
>
> In streaming, the biggest difficulty is that data does not always arrive in order. A
> price for 10:05 may reach us after the price for 10:06.
>
> To handle this, Spark uses event time, not arrival time. Every message carries its own
> market timestamp. So even if a message comes late, it goes into the correct candle.
>
> I have also set a watermark of two minutes. This means Spark waits two minutes for late
> data before closing a candle. This waiting is a choice I made. It increases the delay,
> but it makes sure we do not lose late messages.
>
> One more important point. My database writes are idempotent. **[pause]** This means if
> the same data is processed twice, it will overwrite the same row. It will not create a
> duplicate. I tested this by replaying the same data again, and the output matched
> exactly, bar by bar.
>
> This is why restarting the system is safe.

---

## Slide 7 — The main finding (2 minutes 30 seconds)

> Sir, this slide is the most important part of my project. **[pause]**
>
> As I mentioned, the reference paper reports 98.59 percent accuracy.
>
> But I checked how they calculated this accuracy. They measured the percentage error, and
> then subtracted it from 100. So accuracy means 100 minus error percentage.
>
> Now, I wanted to test this properly. So I made the simplest possible prediction. I said:
> tomorrow's price will be the same as today's price. **[pause]** No model. No news. No
> LSTM. Not even one parameter.
>
> Please see this table.
>
> Their best model got an error of 174.94 rupees-equivalent, and accuracy 98.59 percent.
>
> My simple guess got an error of 173.08, and accuracy 98.58 percent.
>
> So this very simple guess is actually better than their model on error, and almost equal
> on accuracy. **[pause]**
>
> The reason is simple. The NASDAQ index moves only around 1.4 percent in a day. So if you
> guess today's price for tomorrow, you are already 98.6 percent correct. The metric itself
> cannot show the difference between a good model and a useless model.
>
> The paper did not compare with this simple guess, and it did not do any statistical test.
>
> Now, the important part. I applied the same checking to my own model also.
>
> My LSTM gives 51.83 percent accuracy. The simple baseline gives 51.10 percent. I ran a
> statistical test called McNemar test, and the p-value is 0.48. **[pause]** This means the
> difference is not real. It is just chance.
>
> So my honest conclusion is: for 15-minute direction prediction, my model does not have
> reliable signal. And I am reporting this clearly, instead of hiding it.

---

## Slide 8 — Anomaly detection (1 minute 15 seconds)

> Coming to anomaly detection.
>
> I used Isolation Forest for this. The reason is simple. We do not have labelled data. Nobody
> has marked which bars are unusual. Isolation Forest does not need labels. It finds points
> which are easy to separate from the rest, and marks them as unusual.
>
> But I found one problem here, and I want to share it.
>
> In the beginning, my model was calculating the 20-bar average across the overnight gap.
> So at 9:16 in the morning, the average was still describing yesterday evening. Because of
> this, the overnight price gap looked like a huge anomaly.
>
> The result was: the first bar of the day was only 0.3 percent of all rows, but it was
> giving 16.5 percent of all high-severity alerts. That is 55 times more than expected.
> **[pause]** My model had become a market-open detector, not an anomaly detector.
>
> I fixed this by calculating the windows separately for each session. After the fix it came
> down from 55 times to 4.4 times.
>
> I also added a 15-minute cooldown per stock. Without it, one single event was firing 3 to
> 5 alerts. I measured this — 47 percent of all alerts were such repeats.

---

## Slide 9 — News sentiment (1 minute 15 seconds)

> Next is news sentiment.
>
> I used FinBERT. This is a BERT model which is already trained on financial text. It reads
> a headline and tells whether it is positive, negative or neutral.
>
> One problem I faced here. When I search Google News for one company, it also returns
> related news. So unrelated headlines were getting stored under the wrong stock. For
> example, a dollar-rupee exchange rate news came under both Reliance and TCS. Only 54
> percent of the headlines were actually about their own company. So I added a filter which
> checks the company name and its aliases before saving.
>
> Now, the reference paper feeds this sentiment into the LSTM as an extra input. I tried to
> do the same. But I could not, and I want to explain why.
>
> Google News RSS gives only current headlines. We cannot download old news. So I have 711
> headlines, but 710 of them are from only seven calendar days. **[pause]**
>
> Against 75 trading days, each stock has news on only 2 to 7 days. If I add sentiment as a
> feature, it will be missing or old for around 95 percent of the training data.
>
> So the model would not learn whether sentiment predicts price. It would only learn what
> happened on two particular days. The accuracy would look like a result, but it would not
> be one.
>
> My learning from this: a news pipeline must start collecting from day one, along with
> prices. Otherwise the two can never be joined properly later.

---

## Slide 10 — Live measurement (1 minute 15 seconds)

> Now let me show the actual performance of the live system.
>
> I ran the full pipeline for one complete NSE trading session, with 20 symbols.
>
> The total delay, from a candle closing to it being visible in the mobile app, is around
> 280 seconds. That is about four and a half minutes.
>
> Now, four minutes may sound high. So let me break it up.
>
> Out of this, around 83 seconds is taken by the data source itself. Yahoo Finance publishes
> a candle only some time after it closes. That is not my pipeline; I cannot reduce it
> without a paid feed.
>
> Another 120 seconds is my own watermark — the waiting time for late data, which I
> explained in slide 6.
>
> Spark's own processing is only a few seconds.
>
> So the architecture is fast. The delay is mostly from two choices — the free data source,
> and the safety margin for late data.
>
> One more honest point. My uptime for that session was only 69.9 percent, because the
> laptop went to sleep during the session. **[pause]** But no data was lost, because Kafka
> keeps the messages and Spark remembers its position. The job now runs under a supervisor
> which restarts it automatically.

---

## Slide 11 — The application (45 seconds)

> This is the mobile application. It is built in React Native.
>
> The first screen shows the watchlist. Each row has the symbol, a small sparkline chart,
> the current price and the percentage change. The coloured dot shows news sentiment, and
> the badge shows how many alerts that stock has.
>
> This is the alerts screen, with severity filters.
>
> And this is the detail screen for one stock. It shows the price chart with moving average,
> the alert markers, the news headlines, and the forecast outlook.
>
> For the forecast, I have shown the probability bar growing from the centre, not from the
> left. This is intentional. 50 percent means no information. So the bar should start from
> 50, so that the user does not think a weak prediction is a strong one.

---

## Slide 12 — Conclusion (1 minute 15 seconds)

> To conclude.
>
> All five objectives are implemented and running. The pipeline is live, the three models
> are integrated, and the mobile app is working on a real device.
>
> The forecasting objective gave a null result. And sir, I consider this to be the main
> finding of my project. **[pause]**
>
> Published work in this area reports accuracy in the high nineties. But I have shown, with
> numbers, that those metrics can also be satisfied by a prediction with zero parameters.
> When I tested my own model with proper baselines and a statistical test, it did not show
> reliable signal. So I am reporting it honestly.
>
> I believe establishing this correctly is more valuable than showing a high accuracy which
> does not mean anything.
>
> For future work: push notifications and WebSocket streaming are designed but not yet
> built. And if I start again, I will collect news from day one, in parallel with prices.
>
> Thank you sir. I am happy to take questions.

---

## If they ask you to make it short (5 minutes)

Keep slides 1, 3, 5, 7, 10, 12 only. Script:

> Good morning sir. I am Mohamed Shiyas, M25DE1032. My project is "Real-Time Stock Market
> Intelligence Platform".
>
> I have built a pipeline where stock prices flow from a producer, into Kafka, into Spark
> Structured Streaming, and then into PostgreSQL. Three machine learning models are attached
> — Isolation Forest for anomalies, FinBERT for news sentiment, and an LSTM for price
> direction. FastAPI serves the data and a React Native app displays it. All five objectives
> are implemented.
>
> My reference paper is FinBERT-LSTM by Halder, 2022. They report 98.59 percent accuracy on
> next-day price prediction.
>
> I tested that number. Their accuracy is 100 minus error percentage. So I tried the simplest
> possible prediction — tomorrow's price equals today's price, with zero parameters. It got
> 98.58 percent, and a lower error than their model. **[pause]** The reason is that the index
> moves only 1.4 percent per day, so that metric cannot separate a good model from a useless
> one.
>
> I applied the same test to my own model. My LSTM gives 51.83 percent against a 51.10 percent
> baseline, and McNemar test gives p equal to 0.48 — not significant. So I report it as a null
> result.
>
> On the live run, end-to-end delay is 280 seconds, of which 83 seconds is the free data
> source and 120 seconds is my own watermark for late data. The pipeline itself is only a few
> seconds.
>
> My conclusion is that the system works end to end, and that establishing the null result
> correctly is the main contribution. Thank you sir.

---

## Small speaking tips

- Say numbers slowly. "Fifty one point eight three percent", not "51.83".
- When you reach slide 7, slow down. That is your strongest slide.
- If you forget a number, say "approximately fifty two percent" and move on. Do not stop.
- If asked something you do not know: "Sir, I have not tested that. My guess is ___, but I
  would need to check before confirming." This is a good answer. Guessing confidently is not.
- Never say "only 51 percent" in an apologetic tone. Say it as a finding.
