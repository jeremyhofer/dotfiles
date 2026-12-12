## Usage by month, 2026-11-24 to 2026-12-11

![Claude Code usage by month from 2026-11-24 to 2026-12-11: 5,850 requests, estimated list-price cost $422 (not a charge). Cache reads are 98% of tokens but 53% of estimated cost. The most expensive month began 2026-12-01. The table in the readout carries every value.](trend-month.svg)

Cache reads are 98% of the range's tokens and 53% of its estimated list-price cost; output is 0.3% of tokens and 16% of the cost.

```text
cache read   ▅█  11-24 to 12-11, peak 796M
cache write  ▅█  11-24 to 12-11, peak 13M
output       ▅█  11-24 to 12-11, peak 2.3M
est. cost    ▅█  11-24 to 12-11, peak $272
```

| Period | Requests | Cache read | Cache write | Output | Input | Cost: fresh input | Cost: output | Cost: cache read | Cost: cache write | Est. list cost |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2026-11 (partial) | 2,090 | 444M | 7.0M | 1.3M | 4.0k | $0.02 | $23.53 | $80.43 | $46.44 | $150 |
| 2026-12 (partial) | 3,760 | 796M | 12.6M | 2.3M | 7.3k | $0.03 | $42.49 | $145 | $83.95 | $272 |
| **Total** | **5,850** | **1,240M** | **19.6M** | **3.6M** | **11.3k** | **$0.04** | **$66.01** | **$225** | **$130** | **$422** |

Notes:

- Cost is an estimate at API list price, not a charge: the plan is flat-rate. Prices are the public per-model list prices (platform.claude.com/docs/en/about-claude/pricing, read 2026-12-12). A bucket's four cost columns sum to its estimated cost.
- Cost assumptions: the report counts cache writes by lifetime (5-minute or 1-hour) for each day and keeps no model per day. Each day's writes are priced at their own lifetime; where the report gave none, main sessions are priced at the 1-hour rate and subagents at the 5-minute rate, as measured on one week of transcripts. Main-session tokens are priced by each model's share of the range's main-session requests, and subagent tokens by each model's share of the range's subagent tokens of the same type.
- The series is bounded by transcript retention (90 days), so a month-by-month view reaches back about 3 months at most until a stored dataset exists.
- Only this machine's transcripts are counted; other machines are not in the series.
- Days are local calendar days.
- (partial): the bucket is cut by the start or end of the range.
