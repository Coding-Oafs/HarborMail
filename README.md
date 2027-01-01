# Harbor Mail

A private, local Windows email workspace with a unified inbox for Gmail, iCloud Mail, Outlook, and Proton Mail through Bridge. Harbor Mail runs on your own computer and opens in your normal browser. It is not a hosted webmail service.

## Job correspondence

Open **Jobs** for likely applications, recruiter conversations, interviews and offers across recent synced mail, including Sent and Archive. Select a stage or **Follow-up due**. Open a message and choose **Track job**, or use the pencil to edit a suggestion without marking it read. Save a role, stage, notes and optional follow-up date. Due items rise to the top and the Jobs button counts them. Dates use the viewing device's local calendar. Reminders appear inside the app only.

Use **Jobs** or **Applications** for a searchable board, including due, upcoming, and unscheduled applications. **Review job mail** shows the individual messages. Select an existing application while tracking an email, or use the same company and role across accounts. Matching names ignore case and extra spaces. Use distinct names for separate postings. The stage and follow-up date are shared, while notes stay with each message. Clearing a date keeps the stage. Closing an application clears its date. Draft reply checks the latest available incoming message's reply address and opens a composer for review. Always check the recipient and wording before sending.

Use **Filters** to combine sender, earliest date, starred status and attachments with text search. Related messages are suggestions from recent mail with the same account, participant and subject after common reply prefixes are removed.

Tracking records are stored per message. Suggestions can be wrong. Dismiss an incorrect suggestion or restore it under Ignored. Stop tracking removes the saved record and its notes. The original email may still be suggested. Saved summaries remain searchable after a message leaves the recent sync window. Opening an older saved summary opens its tracking details. Disconnecting an account removes its saved tracking records.

## Optional phone access

1. Connect the PC and your phone to [Tailscale](https://tailscale.com/download) with the same personal account. Keep the PC awake and online. Use an untagged PC and enable HTTPS for Serve if prompted. Tailscale HTTPS certificates publish the device DNS name in public certificate transparency logs. Choose a non-sensitive name.
2. Close any running Harbor Mail terminal. Double-click **Launch with Phone.cmd**. The original launcher stays local-only. Phone mode uses Tailscale Serve in the foreground on HTTPS port 8443. It leaves existing mappings on that port alone. Never use Funnel or a public tunnel for this setup.
3. Wait for Serve to confirm the private URL. Open that URL directly in Safari, or use the [GitHub Pages launcher](https://coding-oafs.github.io/HarborMail/open/) to navigate there. Check the hostname against your PC. The public site accepts only the address.
4. From the private page, tap Share, Add to Home Screen, then Add. Open the icon and enter the 20-character pairing key from your PC. The private browser stores it until forgotten or cleared. The regular phone launcher creates a new key on each successful startup. Use **Forget this device** in the sidebar to clear the current browser's key.
5. Leave the terminal running. Manage account connections on the desktop. If access fails, check that both devices are online with the same Tailscale login, HTTPS and the port are allowed, and that Serve is still running. If Windows denies Tailscale access, open Tailscale on the PC and check its connection before launching again.

GitHub Pages hosts a static launcher and policy. Your PC serves the actual inbox. This setup does not provide offline mail or access while the PC sleeps.

## Recovery after restarting Windows

Run **Configure Phone Startup.cmd** and choose **1** to install a minimized shortcut in your own Startup folder. Choose Yes to start immediately if Harbor Mail is closed. Sign in to Windows after a restart. This mode remembers the pairing key in the encrypted vault for the same Tailscale login and host. Pair once after switching modes. Leave the minimized terminal running. Locking the PC is fine if it remains awake. This is a sign-in shortcut, not a system service.

Both phone modes retry when Tailscale is unavailable or the Serve process exits. Wait up to one minute once Tailscale reconnects. A conflicting route on port 8443 is left untouched. If you accidentally close the terminal, run the Harbor Mail Phone shortcut under shell:startup to preserve pairing. Choose **2** in the setup tool to remove the shortcut. To revoke existing keys, close Harbor Mail, then run **Launch with Phone.cmd** while connected and wait for Serve to start. If your phone is lost, also remove that device from Tailscale.

## Start Harbor Mail

1. Open the HarborMail folder.
2. Double-click **Launch Harbor Mail.cmd**.
3. Keep the terminal window open while using Harbor Mail. Your browser will open automatically, and closing the terminal stops mail synchronization.
4. For a first look, enable **Demo** in the app. Demo data is fictional and sending real mail is disabled in demo mode. Disable Demo before connecting real accounts.

Python 3.11 or later is recommended. Harbor Mail uses Python's standard library, so no package installation is necessary. The launcher checks the Windows Python launcher, your existing Anaconda installation, and Python on PATH. To start from a terminal:

```powershell
python app.py --data-dir .maildata
```

The server listens only on the local loopback address (127.0.0.1) using an available port and requires a freshly generated local session token. Do not expose the server to the internet or forward its port.

## Connect your accounts

In Harbor Mail, open the account/settings panel and choose the provider. Use only the appropriate credentials described below. **Do not send passwords, tokens, app secrets, or exported private keys over chat or email. Enter credentials directly into the local client.**

### Gmail

There are two options:

- **App password:** If available for your Google account, enable [2-Step Verification](https://myaccount.google.com/security), generate an [app password](https://myaccount.google.com/apppasswords), and use that app password with your Gmail address. Do not supply your ordinary account password. App passwords may be unavailable on managed or advanced-protection accounts.
- **Google OAuth:** For an OAuth-based setup, create your own Desktop application OAuth client in [Google Cloud Console](https://console.cloud.google.com/apis/credentials). Configure your consent screen, add your account as an allowed test user if required, and allow the Gmail IMAP/SMTP scope `https://mail.google.com/`. Enter your Desktop client ID and client secret into Harbor Mail, then complete Google's sign-in and consent page. Google testing-mode apps may require periodic reauthorization. Google’s [desktop OAuth instructions](https://developers.google.com/identity/protocols/oauth2/native-app) explain the loopback-based flow.

Harbor Mail uses Gmail's secure IMAP and SMTP endpoints; you do not need to enter server names manually.

**If Gmail rejects the IMAP login:** Restart Harbor Mail after an application update and use Refresh to retry. In Settings → Connected accounts, select **Reconnect** next to Gmail. Your account and cached messages remain in place. Check the active Google account at [App passwords](https://myaccount.google.com/apppasswords), generate a fresh password for that exact mailbox, and paste all 16 characters (copied spaces are accepted). Review [Recent security activity](https://myaccount.google.com/notifications) if prompted by Google; confirm only sign-in attempts you recognize. Personal Gmail accounts no longer need an IMAP enable switch. If a correctly generated new app password is still rejected, select Google OAuth in the reconnect dialog and follow the OAuth setup above. Harbor Mail pauses automatic retries after an authentication rejection; Refresh or Reconnect explicitly retries the login. It never displays or logs raw provider authentication responses or passwords.

### iCloud Mail

1. Sign in to [Apple Account](https://account.apple.com/).
2. Under Sign-In and Security, create an **app-specific password**. Two-factor authentication must be enabled.
3. Enter your iCloud Mail address and generated app-specific password in Harbor Mail. Do not enter your Apple Account password.
4. If Apple rejects the default IMAP login, retry with the optional IMAP username (typically the full iCloud address or its part before @).

See Apple's [iCloud Mail server settings](https://support.apple.com/102525) for reference.

### Outlook / Microsoft

Harbor Mail uses Microsoft Graph OAuth instead of a mailbox password. You need a public client application registration:

1. Sign in to [Microsoft Entra App Registrations](https://entra.microsoft.com/#view/Microsoft_AAD_RegisteredApps/ApplicationsListBlade).
2. Register an application (e.g., Harbor Mail). Choose an appropriate supported account type; use organizational and personal Microsoft accounts if you need both.
3. Under Authentication, enable **Allow public client flows** (for device-code sign-in).
4. Add the Microsoft Graph **delegated** permissions `User.Read`, `Mail.ReadWrite`, and `Mail.Send`. The app also requests `offline_access` for refresh tokens. Do not use application-wide mail permissions and do not create or enter a client secret for the public client.
5. Copy only the Application (client) ID to Harbor Mail, select Outlook, and start the authorization flow. Open Microsoft's verification link, enter the displayed device code, sign in to the correct mailbox, and consent.

For managed work or school accounts, an administrator may need to approve the application or enable public-client access. If your organization disallows custom applications or the device-code flow, contact your administrator. See Microsoft's [device code flow guidance](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-device-code).

### Proton Mail

Proton Mail's end-to-end encryption means typical remote IMAP login is not available. Harbor Mail connects instead to a locally running [Proton Mail Bridge](https://proton.me/mail/bridge), which requires a supported paid Proton plan.

1. Install and launch the official Proton Mail Bridge and sign into Proton.
2. Open its mailbox configuration and note the Bridge-generated username, password, IMAP/SMTP ports, and TLS mode. These are separate from your Proton account password.
3. Export the Bridge certificate in PEM format, if needed, and provide the **public certificate only** to Harbor Mail. Never copy the Bridge private key. The certificate is used to verify the local TLS connection. See [Bridge settings and certificate export](https://proton.me/support/comprehensive-guide-to-bridge-settings).
4. Enter your Proton Mail address, Bridge credentials, configured ports (often 1143 for IMAP and 1025 for SMTP), TLS mode, and exported certificate where requested. Harbor Mail connects only to 127.0.0.1 for Bridge, not to an externally accessible address.
5. Leave Bridge running while Harbor Mail is active.

## Mail behavior

- The unified inbox combines the connected accounts; select an individual account to narrow the view and choose the correct sending identity.
- Harbor Mail loads recent messages (up to 80 inbox, 60 sent, 60 archive, and 40 trash messages per account) and polls the providers roughly every 45 seconds while it is running. This is periodic live synchronization, not a complete historical mailbox import or a provider push-notification service.
- Use search, unread/starred views, sent/archive/trash, compose, and reply from the local interface.
- Formatted emails display in an isolated, script-free viewer with safe inline styles, tables and embedded PNG, JPEG, GIF and WebP images. Use **Plain text** if a message is difficult to read. External HTTPS images are blocked until you click **Show images** for that message; loading them can report that you opened the email. Complex styles, scripts, forms, SVGs and non-HTTPS remote images are intentionally unsupported.
- **Smart views** group recent inbox messages into Priority inbox, Action needed, Receipts & orders, Newsletters and With attachments. The **Priority first** sort ranks flagged, important, actionable and unread direct mail ahead of bulk messages. Category badges and counts update with synchronization. These are local, approximate suggestions based on message summaries and available provider headers; they do not move, delete or label mail on the provider. Attachment counts can include inline images on IMAP accounts.
- Message reads use a separate provider connection from background synchronization, with serialized OAuth refresh. Selecting another message cancels the previous browser request. Slow or failed downloads offer clear status and a retry button. Recently opened messages are cached briefly in browser memory only; unsuccessful partial content is not cached.
- For offline viewing, recently synchronized message summaries are cached. Internet access, successful authentication, and (for Proton) a running Bridge are needed for fresh sync, reading uncached bodies, and sending.
- Mail actions and sending that succeed on a real account make actual changes to its mailbox. Demo mode never sends a real message.

## Data and privacy

Read the [Harbor Mail Privacy Policy](PRIVACY_POLICY.md) for the application's data handling, Microsoft Graph permissions, and information removal instructions.

The privacy-policy website is built from the same Markdown document by running `python scripts/build_privacy.py`. The GitHub Pages publishing source is the `main` branch's `/docs` directory; only the documentation website is published there, not the locally running client.

Account credentials, OAuth tokens, and the local cache belong to this computer. Windows DPAPI is used for protected credential/data storage; the vault is tied to this Windows user account. Keep a separate copy of anything essential on the mail provider itself. A Git backup of Harbor Mail is a source-code backup, not an email or credential backup.

Local runtime data is stored in the ignored **.maildata** directory by default. The source repository deliberately excludes runtime data, certificates, keys, logs, .env files, and caches. Never force-add those files to Git. If you move the source folder to another PC, reconnect accounts there.

## Git source backup

A source backup must contain only the source and configuration templates, never real account data. A private repository is recommended for personal forks. Public repositories are suitable only for intentionally published, credential-free source. Once GitHub CLI is authorized on this computer, run these commands from the HarborMail folder if you are starting a new backup:

```powershell
git status --short
git ls-files

# Only if this folder is not already a Git repository:
git init -b main
git add .
git commit -m "Initial Harbor Mail client"

# Sign in only through GitHub's official login flow.
gh auth login

# Create a NEW private repository and push this local source:
gh repo create HarborMail-backup --private --source=. --remote=origin --push
```

For an existing backup, inspect its URL, visibility, and branch history before pushing. Fetch the verified remote and reconcile its history with your local branch without replacing other changes. Never force-push or upload the mail cache. Making source public is a separate deliberate decision, not a requirement for local use.

## Validation status

The app is intended for local, dependency-free execution. The Windows DPAPI vault, local HTTP API, sample inbox and mock mail-provider actions, TLS pinning, MIME parsing, OAuth PKCE state/refresh, outgoing message construction, Gmail app-password handling and in-place reconnect passed automated tests. JavaScript syntax and HTML element references were checked. The local HTTP server started, but the available sandbox could not run a graphical browser for a complete visual test. Real provider authentication and send/receive verification are only possible after you connect your own accounts and intentionally send a test message. See DEV_PLAN.md for scope.

Run the offline tests from the HarborMail folder using Python 3.11 or later:

```powershell
python -m unittest discover -s tests -v
node tests/test_smart.js
node tests/test_reader.js
node tests/test_jobs.js
node tests/test_organize.js
node tests/test_board.js
```
