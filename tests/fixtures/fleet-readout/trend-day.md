## Usage by day, 2026-11-24 to 2026-12-11

![Claude Code usage by day from 2026-11-24 to 2026-12-11: 5,850 requests, estimated list-price cost $422 (not a charge). Cache reads are 98% of tokens but 53% of estimated cost. The most expensive day began 2026-11-26. No requests in 3 days. The table in the readout carries every value.](trend-day.svg)

Cache reads are 98% of the range's tokens and 53% of its estimated list-price cost; output is 0.3% of tokens and 16% of the cost.

```text
cache read   ▂▅█·▇▂▄█▄▅▂▅▆▄▇··█  11-24 to 12-11, peak 140M
cache write  ▂▅█·▇▂▄█▄▅▂▅▆▄▇··█  11-24 to 12-11, peak 2.2M
output       ▂▅█·▇▂▄█▄▅▂▅▆▄▇··█  11-24 to 12-11, peak 0.4M
est. cost    ▂▅█·▇▂▄█▄▆▂▅▇▄▇··█  11-24 to 12-11, peak $46
```

| Period | Requests | Cache read | Cache write | Output | Input | Cost: fresh input | Cost: output | Cost: cache read | Cost: cache write | Est. list cost |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2026-11-24 | 100 | 20M | 0.3M | 0.1M | 0.2k | $0.00 | $1.20 | $4.00 | $2.40 | $7.60 |
| 2026-11-25 | 390 | 84M | 1.4M | 0.2M | 0.8k | $0.00 | $4.32 | $14.87 | $8.50 | $27.69 |
| 2026-11-26 | 650 | 140M | 2.2M | 0.4M | 1.2k | $0.00 | $7.20 | $24.78 | $14.17 | $46.16 |
| 2026-11-27 | none | - | - | - | - | - | - | - | - | - |
| 2026-11-28 | 520 | 112M | 1.8M | 0.3M | 1.0k | $0.00 | $5.76 | $19.82 | $11.34 | $36.93 |
| 2026-11-29 | 130 | 28M | 0.5M | 0.1M | 0.2k | $0.00 | $1.44 | $4.96 | $2.83 | $9.23 |
| 2026-11-30 | 300 | 60M | 0.9M | 0.2M | 0.6k | $0.00 | $3.60 | $12.00 | $7.20 | $22.80 |
| 2026-12-01 | 650 | 140M | 2.2M | 0.4M | 1.2k | $0.00 | $7.20 | $24.78 | $14.17 | $46.16 |
| 2026-12-02 | 260 | 56M | 0.9M | 0.2M | 0.5k | $0.00 | $2.88 | $9.91 | $5.67 | $18.46 |
| 2026-12-03 | 400 | 80M | 1.2M | 0.2M | 0.8k | $0.00 | $4.80 | $16.00 | $9.60 | $30.40 |
| 2026-12-04 | 130 | 28M | 0.5M | 0.1M | 0.2k | $0.00 | $1.44 | $4.96 | $2.83 | $9.23 |
| 2026-12-05 | 390 | 84M | 1.4M | 0.2M | 0.8k | $0.00 | $4.32 | $14.87 | $8.50 | $27.69 |
| 2026-12-06 | 500 | 100M | 1.5M | 0.3M | 1.0k | $0.00 | $6.00 | $20.00 | $12.00 | $38.00 |
| 2026-12-07 | 260 | 56M | 0.9M | 0.2M | 0.5k | $0.00 | $2.88 | $9.91 | $5.67 | $18.46 |
| 2026-12-08 | 520 | 112M | 1.8M | 0.3M | 1.0k | $0.00 | $5.76 | $19.82 | $11.34 | $36.93 |
| 2026-12-09 | none | - | - | - | - | - | - | - | - | - |
| 2026-12-10 | none | - | - | - | - | - | - | - | - | - |
| 2026-12-11 | 650 | 140M | 2.2M | 0.4M | 1.2k | $0.00 | $7.20 | $24.78 | $14.17 | $46.16 |
| **Total** | **5,850** | **1,240M** | **19.6M** | **3.6M** | **11.3k** | **$0.04** | **$66.01** | **$225** | **$130** | **$422** |

Notes:

- Cost is an estimate at API list price, not a charge: the plan is flat-rate. Prices are the public per-model list prices (platform.claude.com/docs/en/about-claude/pricing, read 2026-12-12). A bucket's four cost columns sum to its estimated cost.
- Cost assumptions: the report counts cache writes by lifetime (5-minute or 1-hour) for each day and keeps no model per day. Each day's writes are priced at their own lifetime; where the report gave none, main sessions are priced at the 1-hour rate and subagents at the 5-minute rate, as measured on one week of transcripts. Main-session tokens are priced by each model's share of the range's main-session requests, and subagent tokens by each model's share of the range's subagent tokens of the same type.
- The series is bounded by transcript retention (90 days), so a month-by-month view reaches back about 3 months at most until a stored dataset exists.
- Only this machine's transcripts are counted; other machines are not in the series.
- Days are local calendar days.
