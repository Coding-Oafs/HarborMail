# Harbor Mail – development and verification plan

## Product objective

Build a simple, responsive local-first email client for Windows that aggregates four major providers without relying on a hosted backend. Prioritize a readable three-pane workflow, obvious sending identity, clear connection/sync state, and secure local account setup.

## Release 0.1 scope

| Area | Implementation target |
| --- | --- |
| Unified inbox | Aggregate recent mail, scope by account, search messages, filter unread/starred, navigate sent/archive/trash |
| Reading | Plain-text message view, explicit selection, attachment download, safe rendering of untrusted mail |
| Writing | Compose and reply, choose sender, recipients and CC, subject, body, file attachments, confirmation and error feedback |
| Appearance | Several readable color schemes including a dark theme, responsive pane layout, usable controls |
| Gmail | TLS IMAP/SMTP with an app password or user-created desktop OAuth credentials |
| iCloud | TLS IMAP/SMTP with generated Apple app-specific credentials |
| Outlook | Microsoft Graph, device-code OAuth with a registered public client |
| Proton | Local TLS connection through official Proton Mail Bridge; verification using a trusted public certificate |
| Sync | Poll roughly every 45 seconds; fetch recent messages with provider results and errors shown separately |
| Security | Localhost-only HTTP server, generated session token, Windows DPAPI-backed local vault; no external analytics, hosted mail service, or secrets in Git |
| Backup | Local Git source repository and authorized source-only GitHub remote; private recommended; do not commit live data |
| Demonstration | Clearly identified optional fixture data, without any actual mailbox access or outbound send |

## Verification checklist

- [ ] Launch via Windows script; open the interface in browser.
- [x] Verify the service binds only to 127.0.0.1, token-protected API rejects missing/incorrect tokens, and demo mode cannot invoke real account actions.
- [ ] Verify account setup, validation, and friendly provider-specific instructions.
- [ ] Verify demo folder views, search, reading, compose UI, error handling, reply, theme persistence, and responsive panes.
- [x] Verify safe message parsing and escaping, attachment handling, provider adapters, token refresh, TLS verification, and tests (16 offline tests; provider APIs mocked).
- [ ] Verify periodic refresh and last sync/error display.
- [x] Verify local vault is DPAPI protected and runtime/test/credential locations are ignored by source control.
- [ ] Connect each real account with authorized user credentials; verify successful mail retrieval and mailbox action (mark read/star and restore).
- [ ] Intentionally send a test message to a user-approved recipient, verify sent folder and receipt/reply threading, and test attachments with non-sensitive fixtures.
- [ ] Check the intended Git repository visibility and accessibility, and ensure no credentials or live local cache are tracked.

Tests that need real mail authorization must remain pending until the account owner adds the appropriate credentials. Never silently send a real message as part of a test.

## Next improvements after live verification

1. Improve provider-specific folder discovery, pagination, and selective history synchronization if needed.
2. Add local persistent drafts, keyboard shortcuts, configurable notification settings, and richer account management.
3. Add deduplication and threaded conversation display as provider behavior is validated.
4. Offer optional Windows app packaging and startup integration, without changing security or startup settings without consent.
5. Provide explicit export/import of non-sensitive preferences only; keep credentials and mailbox cache out of source control and ordinary backups.
