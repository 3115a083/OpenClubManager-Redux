# Security

This is a beta, not a production security attestation. Report vulnerabilities
privately through GitHub if available; do not paste member data or credentials in
issues.

- Update image tags deliberately and check the published digest before deploying.
- Production uses MFA, a non-root app, a restricted PostgreSQL role, HTTPS behind
  a trusted reverse proxy, no public database ports and private receipt paths.
- Financial transactions are append-only in the application, not immutable against
  a database administrator. Role and club membership are checked on each API call.
- Secrets belong in a private environment file. Rotate API tokens and disable
  unused connectors. Telegram is restricted to a configured private chat.
- The API has limited read projections and all external financial writes require
  an authenticated web confirmation. Optional services are disabled by default.
- Outbound URLs are administrator configuration; do not point them at untrusted
  services. Use TLS outside trusted local networks. No HTTP redirects are followed.
- Dependencies: sqlparse upgraded to 0.6.1 for CVE-2026-112307; MCP updated to 1.30.0 and PyJWT to 2.15.0. The repeated local full dependency scan reported only the Pillow advisory. Pillow
  CVE-2026-137940 had no fix at the time of the local scan. It requires ImageMath
  division/modulo on signed 32-bit image pixels; Redux does not use ImageMath.
  Upload parsing is restricted to explicitly allowed PNG/JPEG formats (club logos
  also allow WEBP). The narrowly identified advisory is documented in CI, still
  reported by the unfiltered audit, and must be revisited when fixed.
- Production review must include real PostgreSQL concurrency, backup/restore,
  proxy forwarding, optional integrations, third-party packages, supported images
  and registry visibility. No independent review has been performed yet.
