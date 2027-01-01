# Harbor Mail Privacy Policy

**Effective date: December 31, 2026**

Harbor Mail is a locally installed email client maintained by the Coding-Oafs project. This policy describes how Harbor Mail handles information when you connect and manage email accounts. The application runs on your own Windows computer; the project does not operate a hosted mailbox service.

## Information processed

When you choose to connect an account, Harbor Mail processes your email address, account label, provider configuration, and the app-specific credentials or OAuth tokens necessary to connect to your chosen mail provider. It processes message information, including senders, recipients, subjects, timestamps, flags, folders, and previews, to display and organize your mailbox. Message bodies and attachments are retrieved when needed. Messages and attachments you choose to send are transmitted to your mail provider for delivery.

## Microsoft accounts and permissions

Harbor Mail uses Microsoft Graph and delegated OAuth authorization for Outlook and Microsoft accounts. It requests `User.Read` to verify the connected account's identity, `Mail.ReadWrite` to retrieve and manage messages and drafts, `Mail.Send` to send messages you choose to send, and `offline_access` to refresh authorization without repeated sign-ins. It does not request application-wide mailbox access or require your Microsoft account password. Authorization is granted to the app through Microsoft's sign-in and consent process.

## How information is used and stored

Information is used to authenticate accounts, synchronize and display mail, search and organize recent messages, carry out mailbox actions you request, and send mail when you direct the application to do so. Account credentials, tokens, configuration, and cached message summaries are stored locally in an encrypted vault protected by Windows Data Protection API (DPAPI) under your Windows user account. Browser storage may retain appearance preferences and a local session token. The application listens on your computer's loopback interface and uses encrypted connections to external mail providers. Proton Mail is accessed through the locally running Proton Mail Bridge.

Recently opened formatted messages may be retained temporarily in browser memory to make switching between messages faster. This short-lived cache is not saved in persistent browser storage or uploaded to any service.

Harbor Mail does not include advertising, tracking analytics, or developer-operated cloud storage for your mailbox. The project does not sell your personal information or use your messages for advertising or AI training. Mail and credentials are not uploaded to the project's GitHub repository by the application. Smart views use local, rule-based classification of message summaries and available provider metadata. The classification does not send messages to an external AI or analytics service. The browser may also retain your message-sort preference.

## Job tracking and optional phone access

Job suggestions are computed on the viewing device from recent mail. When you save or dismiss a message in Job search, Harbor Mail retains a message summary, stage, and any role, notes or follow-up date in the Windows vault. These records can remain after the summary leaves the ordinary sync window. Stop tracking, restore a dismissed suggestion, or disconnect the account to remove the associated record.

Optional phone mode lets devices with the same Tailscale identity and the current pairing key access the mailbox through Tailscale Serve. Tailscale processes network and device information under its own privacy practices. The private browser stores a pairing key locally. Forget this device clears the saved key in that browser. By default, launching phone mode creates a new key. Optional Windows sign-in startup remembers the pairing key in the Windows-encrypted vault for the same Tailscale identity and host. Launch with Phone in regular mode to invalidate the remembered key after Tailscale connects. The GitHub Pages launcher processes the private address in the browser for navigation. It does not request a pairing key or email credentials. Mail content is served by your PC.

## Sharing with other services

Harbor Mail communicates directly with the providers you connect, including Microsoft, Google, Apple, and Proton Mail Bridge, to authenticate and perform the email functions you select. When you send an email, its contents are shared with the sending provider and intended recipients, and may pass through their mail systems. These providers handle data under their own privacy policies. The public documentation site, repository, and any support interactions on GitHub are subject to [GitHub's privacy practices](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement). The policy webpage itself contains no advertising or third-party analytics scripts.

Formatted email is sanitized and displayed in an isolated viewer. Embedded raster images are received from your mail provider. External HTTPS images remain blocked by default; if you explicitly choose to show them in a message, your browser requests them directly from the servers specified in that email. Those servers may receive your IP address, browser information, and image-specific identifiers that allow the sender to determine when you opened the message. Clicking links can also take you to third-party sites with their own privacy practices.

## Retention, access, and deletion

Saved account information and recent message summaries remain on your device until removed or replaced. Disconnecting an account in Harbor Mail removes its locally saved configuration, credentials, and cached summaries; it does not delete the provider mailbox. You can revoke OAuth access or app passwords separately through the relevant provider's account-security settings. To remove all locally stored Harbor Mail data, close the application and remove its configured local data directory (by default `.maildata`). Files you downloaded, browser preferences, provider-held emails, and any independent backups may need to be removed separately.

You control access to your mailbox and the information stored on your computer. Keep your device and Windows account secure. No security method can guarantee absolute protection.

## Support and changes

For privacy questions or general support, contact the project maintainer through the [Harbor Mail GitHub repository](https://github.com/Coding-Oafs/HarborMail). GitHub issues are public: do not post passwords, tokens, message contents, or other confidential information. Information you voluntarily provide for support is used to address your request.

This policy may be updated as the application changes. The current version and effective date will be available in the project repository.
