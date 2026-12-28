# Data retention

| Data | Kept for | Removed by |
|---|---|---|
| Uploaded files | until the audit fetches them | `fetch` job |
| Uploads of a form that was never sent | **no automatic limit yet** | by hand in Netlify Blobs |
| Encrypted materials | 1 day | GitHub |
| Result artifact | 7 days | GitHub |
| Queue entry (title, status) | no limit | by hand |
| Request issue, audit folder | permanent public record | on request; Git history keeps earlier versions |

To delete a request, write to sfnu1@jh.edu. Removing something from Git history needs a rewrite, which is done only for personal data or legal reasons.
