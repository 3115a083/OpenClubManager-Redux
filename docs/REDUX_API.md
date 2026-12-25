# Redux REST API v1

The endpoints require a club-scoped, expiring bearer token. No cookie fallback.
Every call revalidates the token, user and current club role. The API is off by default.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | /api/v1/accounts/ | Active account IDs and names (first 500) |
| GET | /api/v1/summary/?year=2026 | Financial totals for the given year |
| GET | /api/v1/dues/ | Demand IDs, amounts, dates and outstanding balances (first 500) |
| POST | /api/v1/proposals/ | Submit an unposted transaction proposal |

Example (synthetic placeholders):
```json
{
  "kind": "payment",
  "account": "ACCOUNT_UUID",
  "amount": "50.00",
  "date": "2026-01-15",
  "text": "Membership contribution",
  "method": "transfer",
  "demands": ["DEMAND_UUID"],
  "request_id": "UNIQUE_REQUEST_UUID"
}
```

Amounts are decimal strings in EUR. Accepted kinds: income, expense, payment,
refund, transfer, opening. Optional target, category, project, document are
club-scoped UUID strings. A transfer requires a target. Refunds require allocated
demands. Request IDs are unique per token; retrying an unchanged proposal returns
the existing status, different data with the same ID returns HTTP 409.
Proposals expire after 24 hours. Open the returned confirmation_path in the
authenticated browser with the correct club selected. Approval requires a current
financial role and valid token, and production middleware enforces MFA. Rejection
does not change the journal. API read results intentionally omit member names,
emails and file contents. The same endpoints power Telegram and MCP.

## Webhooks

POST JSON body fields: id, topic, club, object, created_at.
Header X-Redux-Signature is sha256= followed by the lowercase hex HMAC-SHA256 of
the **exact raw body** using REDUX_WEBHOOK_SECRET. Verify with a constant-time
comparison before parsing or acting. Deduplicate by id. At-least-once delivery,
up to ten attempts. No automatic external write-back is configured.
