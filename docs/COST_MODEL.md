# Cost model

Prices read on 28 December 2026. Check them before relying on this.

- GitHub: standard runners are free for public repositories. In a private repository a 2-core Linux runner costs $0.006 per minute. ([GitHub](https://docs.github.com/en/enterprise-server@3.23/billing/reference/actions-runner-pricing))
- Netlify: 300 free credits a month; 20 credits per GB of bandwidth, 10 per GB-hour of compute, 15 per production deploy. ([Netlify](https://docs.netlify.com/manage/billing/billing-for-credit-based-plans/how-credits-work/)) Accounts made before September 2025 may have an older plan.

**Assumptions, not measurements:** 25 runner minutes and 20 MB of uploads per audit, the local model, 0.5 credits per audit at Netlify.

| Audits per month | Public service (today) | The same work on private runners | What limits it |
|---|---|---|---|
| 10 | $0 | about $1.50 | nothing |
| 100 | $0 | about $15 | reviewer time |
| 1,000 | $0 to $9 (Netlify credits) | about $150 | review; Git repository size |
| 10,000 | about $20 to $40 (Netlify) | about $1,500 | not suitable for free public runners; needs its own queue, storage and compute |

A Claude key adds its own cost per audit, which has not been measured. Usage (calls, characters, seconds) is recorded in each `audit.json`. Private review would also need a database, storage and login service, which are not priced here.

Limits in force: 100 MB per upload, 5 minutes for the authors' code, 5 for the AI, 5 audits at a time, 20 estimates read from a PDF.
