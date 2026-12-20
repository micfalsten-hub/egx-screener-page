# EGX Screener

A single static page that lists every stock on the Egyptian Exchange (EGX) in one
table: five screening questions, a six-condition "state" column, price change over
today / 1 month / 3 months, quarterly earnings growth, and distance from the 52-week
high and low. Search, sorting and filters are built in.

The page is one self-contained `index.html`. There is no build step, no JavaScript
framework, no API key, and no server. Open the file and it works.

The page itself is in Arabic, because it is made for Egyptian retail investors.
This README is in English.

## What the page shows

* **All stocks:** about 298 tickers, everything listed on EGX, pulled from the
  TradingView Egypt scanner.
* **Five questions** for each stock, each coloured green (pass), red (fail) or grey
  (unknown). Click any cell to see the numbers behind it.
  1. What does the company do, and does it make money?
  2. Are the numbers improving? (EPS and net income growth, last quarter vs the same
     quarter a year earlier)
  3. Is the price cheap or expensive? (P/E against the sector median)
  4. Is there a reason to be interested right now? (price move and relative volume)
  5. How easy would it be to sell? (daily traded value)
* **Totals:** how many of the five questions passed, per stock, plus the counts of
  fail and unknown.
* **Price change:** today (last session in the data), 1 month, 3 months.
* **Earnings:** EPS growth for the latest quarter against the same quarter a year ago.
* **52-week range:** percentage distance from the 52-week high and from the 52-week low.
* **State column:** a six-condition screen, explained below.
* **State summary cards:** counts per state. Click a number to filter the table.
* **"Ready today" section:** the stocks that pass all six conditions. When there are
  none, it shows the closest names and which condition stopped each one.
* **Filters:** text search, sector, state, "3 / 4 / 5 or more questions passed", and
  "down 20%+ with improving earnings".
* **Sorting:** click any column header. Empty values always sort last.

## The state column (six conditions)

`ready` means all of these hold:

| # | Condition | Source field | Rule |
|---|---|---|---|
| 1 | Q2 green: numbers improving | `net_income_yoy_growth_fq` + `earnings_per_share_diluted_yoy_growth_fq` | both positive and the gap between them is 20 points or less |
| 2 | Q3 green: cheaper than the sector | `price_earnings_ttm` vs sector median | P/E at or below the sector median |
| 3 | Down 20%+ in 3 months | `Perf.3M` | `<= -20.0` |
| 4 | Within 10% of the 52-week low | `close` vs `price_52_week_low` | `close <= low * 1.10` |
| 5 | Daily traded value of 20 million EGP or more | `close * volume` | `>= 20,000,000` |
| 6 | Price is turning | `close`, `SMA20`, `High.5D`, `relative_volume_10d_calc` | (`close > SMA20` or `close > High.5D`) and volume above the 10-day average |

The judgement order is fixed: the first condition that fails decides the state. There
is no scoring and no discretion.

| State | Meaning |
|---|---|
| ready | All six conditions hold. |
| candidate | Conditions 1 to 5 hold and the price is turning, but volume is not above the 10-day average, so the turn is not confirmed. |
| falling | Conditions 1 to 5 hold but the trend is still down (below the 20-day average and below the 5-session high), or the stock has broken to a new 52-week low. |
| unknown | The source does not publish a number the rule needs. |
| out | The stock is not in the setup at all: it did not fall 20%, or it is far from its 52-week low, or it is too illiquid, or Q2 / Q3 is red. |

## Refreshing without waiting for the daily job

The controls bar has a **تحديث الأسعار دلوقتي** (refresh prices now) button. Pressing it
fetches the same TradingView Egypt scanner response straight from the visitor's browser,
recomputes all five questions and the six-condition state in JavaScript, and repaints the
table, the state counts and the "ready today" section. No server, no key, no build step.

* The browser call works because the scanner answers cross-origin requests for a plain
  `text/plain` body. It rejects an `application/json` content type in its preflight, so the
  page posts the same JSON payload without that header.
* The numbers are last traded prices, and the feed updates during the session, so pressing
  the button while EGX is open shows the running prices rather than the previous close.
  Outside trading hours it shows that session's close. Delay is the same as the source,
  about 15 minutes.
* If the request fails (offline, source changed, CORS tightened) the table keeps the last
  good data and the reason appears next to the button.
* The JavaScript mirrors `egx_screen.py`. Both were run on the same snapshot and compared
  symbol by symbol: 298 stocks, identical state, identical pass/fail/unknown counts,
  identical results for all five questions.

## Data source and limits

* Source: the TradingView Egypt scanner endpoint, the same feed the site's own
  screener uses. Free, no login.
* Prices are **delayed by about 15 minutes**. Annual and quarterly figures lag
  company announcements.
* The page always prints the date of the last close in the data at the top. On a
  Friday or Saturday that is Thursday's close, because EGX trades Sunday to Thursday.
* P/E is published for about 78 of the 298 stocks, so question 3 is "unknown" for
  many names. That is intended: the tool does not invent numbers.
* The source's sector labels are coarse. `Finance` mixes banks, real estate and
  holding companies (88 stocks), so question 3 is reported as unknown there.
* `High.5D` is the highest **high** of the last five sessions, not the highest close.
  The rule uses it as-is, which is slightly stricter than "highest close".
* Numbers in the source are occasionally wrong. Check anything you rely on.
* The scanner endpoint is not a documented public API and can change without notice.
  When it does, the daily job fails instead of publishing a broken page.

## Not investment advice

This is a screening and comparison tool. It is not investment advice, not a
recommendation to buy or sell, and not a valuation. It places no orders with any
broker. The data is delayed, and the rules behind the state column are mechanical
filters that know nothing about a company's news, management or prospects. Do your
own work, and treat anything here as a starting point for reading, not a signal.

## Run it locally

Requires Python 3.8 or newer. Standard library only, nothing to install.

```
python egx_screen.py --open
```

That fetches the market, writes `index.html` next to the script, and opens it. Options:

| Option | What it does |
|---|---|
| `--out PATH` | where to write the page (default `index.html`) |
| `--from-json PATH` | build from a saved snapshot instead of the network, same shape as the scanner rows |
| `--expect-date YYYY-MM-DD` | refuse to write the page unless the last close in the data is that date |
| `--min-rows N` | refuse to write the page if fewer than N stocks came back (default 200) |
| `--retries N` | fetch attempts before giving up (default 3) |
| `--timeout N` | per-request timeout in seconds (default 30) |
| `--open` | open the page in a browser after writing it |

Exit codes: `0` page written, `3` fetch failed, `4` data incomplete, `5` data older
than `--expect-date`. On any non-zero exit no file is written, so a failed run can
never replace a good page.

## Automatic updates (GitHub Actions)

`.github/workflows/update-page.yml` runs the screener and commits the regenerated
page back to the repository:

* **When:** `30 13 * * 0-4` UTC, which is 15:30 Cairo in winter and 16:30 Cairo while
  Egypt is on daylight saving. Sunday to Thursday only, matching the EGX week.
* **What it does:** checks out the repo, runs `python egx_screen.py` with
  `--expect-date <today in Cairo>`, checks the output (file size, row count, embedded
  data present), commits `index.html` if it changed, and pushes. GitHub Pages then
  republishes the site.
* **It fails loudly instead of committing a bad page.** A fetch failure, a suspiciously
  small result, or data whose last close is not today's date stops the job with a
  non-zero exit and no commit. You get a failed-run email and the live page keeps
  serving the last good version.
* **Market holidays:** on a day EGX is closed there is no new close, so the scheduled
  run fails on the date check by design. That is the signal that the page was not
  refreshed. Re-running by hand from the Actions tab skips the date check.
* **Cost:** free. Public repositories have unlimited Actions minutes, and the job uses
  a stock `ubuntu-latest` runner with preinstalled Python for about 30 seconds.
* **Manual run:** Actions tab, "Update screener page", "Run workflow".

## Publish it on GitHub Pages

1. Create a public repository and push these files to `main`.
2. Repository Settings, Pages, Source: **Deploy from a branch**, Branch: `main`,
   folder: `/ (root)`. Save.
3. The site appears at `https://<your-github-username>.github.io/<repo-name>/`.
   `index.html` in the repository root is the site index, so nothing else is needed.

Notes for Pages:

* Pages caches for a few minutes, so a fresh commit can take a minute or two to show.
* The workflow needs Actions enabled for the repository and a token that may push to
  `main`. The workflow declares `permissions: contents: write`. If a branch protection
  rule blocks direct pushes, the job fails at `git push` and the page stops updating.
* GitHub disables scheduled workflows after 60 days without repository activity. The
  bot's own commits count as activity, so a working job keeps itself alive; a job that
  fails every day for 60 days will be switched off.

## Files

| File | What it is |
|---|---|
| `egx_screen.py` | the screener: fetches the market, computes the questions and the state, writes the page |
| `index.html` | the generated page, committed by the daily job and served by GitHub Pages |
| `.github/workflows/update-page.yml` | the scheduled rebuild and commit |
| `README.md` | this file |

## Personal data

There is none. The page and the code contain public market data only. The script keeps
no state between runs, reads no local files, and its only input is the TradingView
scanner response, so anyone can run it and get the same page.
