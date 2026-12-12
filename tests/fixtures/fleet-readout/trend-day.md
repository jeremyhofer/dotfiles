## Usage by day, 2026-11-24 to 2026-12-11

![Claude Code usage by day from 2026-11-24 to 2026-12-11: 5,850 requests, estimated list-price cost $358 (not a charge). Cache reads are 98% of tokens but 53% of estimated cost. The most expensive day began 2026-11-26. No requests in 3 days. The table in the readout carries every value.](trend-day.svg)

Cache reads are 98% of the range's tokens and 53% of its estimated list-price cost; output is 0.3% of tokens and 16% of the cost.

```text
cache read   ▂▅█·▇▂▄█▄▅▂▅▆▄▇··█  11-24 to 12-11, peak 140M
cache write  ▂▅█·▇▂▄█▄▅▂▅▆▄▇··█  11-24 to 12-11, peak 2.2M
output       ▂▅█·▇▂▄█▄▅▂▅▆▄▇··█  11-24 to 12-11, peak 0.4M
est. cost    ▂▅█·▇▂▄█▄▄▃▅▇▄▇··█  11-24 to 12-11, peak $40
```

| Period | Requests | Cache read | Cache write | Output | Input | Cost: fresh input | Cost: output | Cost: cache read | Cost: cache write | Est. list cost |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2026-11-24 | 100 | 20M | 0.3M | 0.1M | 0.2k | $0.00 | $1.05 | $3.50 | $2.10 | $6.65 |
| 2026-11-25 | 390 | 84M | 1.4M | 0.2M | 0.8k | $0.00 | $3.76 | $12.96 | $7.44 | $24.16 |
| 2026-11-26 | 650 | 140M | 2.2M | 0.4M | 1.2k | $0.00 | $6.26 | $21.60 | $12.40 | $40.26 |
| 2026-11-27 | none | - | - | - | - | - | - | - | - | - |
| 2026-11-28 | 520 | 112M | 1.8M | 0.3M | 1.0k | $0.00 | $5.01 | $17.28 | $9.92 | $32.21 |
| 2026-11-29 | 130 | 28M | 0.5M | 0.1M | 0.2k | $0.00 | $1.25 | $4.32 | $2.48 | $8.05 |
| 2026-11-30 | 300 | 60M | 0.9M | 0.2M | 0.6k | $0.00 | $3.15 | $10.50 | $6.30 | $19.95 |
| 2026-12-01 | 650 | 140M | 2.2M | 0.4M | 1.2k | $0.00 | $6.26 | $21.60 | $12.40 | $40.26 |
| 2026-12-02 | 260 | 56M | 0.9M | 0.2M | 0.5k | $0.00 | $2.50 | $8.64 | $4.96 | $16.11 |
| 2026-12-03 | 400 | 80M | 1.2M | 0.2M | 0.8k | $0.00 | $2.40 | $8.00 | $4.80 | $15.20 |
| 2026-12-04 | 130 | 28M | 0.5M | 0.1M | 0.2k | $0.00 | $1.40 | $4.82 | $2.78 | $9.00 |
| 2026-12-05 | 390 | 84M | 1.4M | 0.2M | 0.8k | $0.00 | $3.76 | $12.96 | $7.44 | $24.16 |
| 2026-12-06 | 500 | 100M | 1.5M | 0.3M | 1.0k | $0.00 | $5.25 | $17.50 | $10.50 | $33.25 |
| 2026-12-07 | 260 | 56M | 0.9M | 0.2M | 0.5k | $0.00 | $2.50 | $8.64 | $4.96 | $16.11 |
| 2026-12-08 | 520 | 112M | 1.8M | 0.3M | 1.0k | $0.00 | $5.01 | $17.28 | $9.92 | $32.21 |
| 2026-12-09 | none | - | - | - | - | - | - | - | - | - |
| 2026-12-10 | none | - | - | - | - | - | - | - | - | - |
| 2026-12-11 | 650 | 140M | 2.2M | 0.4M | 1.2k | $0.00 | $6.26 | $21.60 | $12.40 | $40.26 |
| **Total** | **5,850** | **1,240M** | **19.6M** | **3.6M** | **11.3k** | **$0.04** | **$55.84** | **$191** | **$111** | **$358** |

Notes:

- Cost is an estimate at API list price, not a charge: the plan is flat-rate. Prices are the public per-model list prices (platform.claude.com/docs/en/about-claude/pricing, read 2026-12-12). A bucket's four cost columns sum to its estimated cost.
- Cost assumptions: the report counts cache writes by lifetime (5-minute or 1-hour) for each day and each model. Each day is priced by its own models, each model's writes at their own lifetime; where the report gave none, main sessions are priced at the 1-hour rate and subagents at the 5-minute rate, as measured on one week of transcripts. Haiku is priced at its row for prompts up to 100,000 tokens; the page has a higher row for longer prompts, which the report cannot see per request.
- The series is bounded by transcript retention (90 days), so a month-by-month view reaches back about 3 months at most until a stored dataset exists.
- Only this machine's transcripts are counted; other machines are not in the series.
- Days are local calendar days.
