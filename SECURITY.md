# Security

Keep credentials in your worker environment. Run a separate worker and database for each trusted account. Do not use a database from a shared or untrusted location. The queue retains chat content and provider responses in plaintext. Stop all workers before removing a database and its SQLite sidecar files.

The [reminder-only companion](extension/) saves one chat URL and timestamp in the current browser profile. It has no content script. On a shared computer, another person may see the reopened tab.

## Web extension

The [web extension](web/) uses the selected tab, scripting, alarms and local storage. Optional site access for chatgpt.com allows a scheduled send in a new tab. A browser restart, closing the original tab or changing that chat does not cancel a Queue job. Cancel pending jobs before switching accounts or profiles. Revoke optional site access in the browser when no longer needed.

A background send can consume quota, use a different model or trigger tools. Restrict testing to disposable plain text conversations. The extension checks the URL and message controls but cannot verify identity, intervening turns, quota availability or delivery. Check the chat before marking a job reviewed. Queue pause does not stop claimed jobs or independent tab timers.

Local records can include private conversation URLs, times, identifiers and attempt status. Do not share a profile or post a screenshot containing private identifiers. Review the [data retention details](web/README.md#background-jobs) before use.

Please use GitHub private vulnerability reporting when available. Otherwise open a minimal issue requesting a private contact channel. Do not post secrets, personal data or exploit details in public issues.
