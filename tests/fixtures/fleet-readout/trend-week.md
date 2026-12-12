## Usage by week, 2026-11-24 to 2026-12-11

![Claude Code usage by week from 2026-11-24 to 2026-12-11: 5,850 requests, estimated list-price cost $358 (not a charge). Cache reads are 98% of tokens but 53% of estimated cost. The most expensive week began 2026-11-30. The table in the readout carries every value.](trend-week.svg)

Cache reads are 98% of the range's tokens and 53% of its estimated list-price cost; output is 0.3% of tokens and 16% of the cost.

```text
cache read   ▆█▅  11-24 to 12-11, peak 548M
cache write  ▆█▅  11-24 to 12-11, peak 8.6M
output       ▆█▅  11-24 to 12-11, peak 1.6M
est. cost    ▆█▅  11-24 to 12-11, peak $158
```

| Period | Requests | Cache read | Cache write | Output | Input | Cost: fresh input | Cost: output | Cost: cache read | Cost: cache write | Est. list cost |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2026-11-23 (partial) | 1,790 | 384M | 6.2M | 1.1M | 3.5k | $0.01 | $17.33 | $59.66 | $34.34 | $111 |
| 2026-11-30 | 2,630 | 548M | 8.6M | 1.6M | 5.2k | $0.02 | $24.73 | $84.02 | $49.18 | $158 |
| 2026-12-07 (partial) | 1,430 | 308M | 5.0M | 0.9M | 2.8k | $0.01 | $13.78 | $47.52 | $27.28 | $88.58 |
| **Total** | **5,850** | **1,240M** | **19.6M** | **3.6M** | **11.3k** | **$0.04** | **$55.84** | **$191** | **$111** | **$358** |

Notes:

- Cost is an estimate at API list price, not a charge: the plan is flat-rate. Prices are the public per-model list prices (platform.claude.com/docs/en/about-claude/pricing, read 2026-12-12). A bucket's four cost columns sum to its estimated cost.
- Cost assumptions: the report counts cache writes by lifetime (5-minute or 1-hour) for each day and each model. Each day is priced by its own models, each model's writes at their own lifetime; where the report gave none, main sessions are priced at the 1-hour rate and subagents at the 5-minute rate, as measured on one week of transcripts. Haiku is priced at its row for prompts up to 100,000 tokens; the page has a higher row for longer prompts, which the report cannot see per request.
- The series is bounded by transcript retention (90 days), so a month-by-month view reaches back about 3 months at most until a stored dataset exists.
- Only this machine's transcripts are counted; other machines are not in the series.
- Weeks start on Monday, because the limit history gave no reset; days are local calendar days.
- (partial): the bucket is cut by the start or end of the range.
