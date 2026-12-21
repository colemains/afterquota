# Security

Keep credentials in your worker environment. Run a separate worker and database for each trusted account. Do not use a database from a shared or untrusted location. The queue retains chat content and provider responses in plaintext. Stop all workers before removing a database and its SQLite sidecar files.

The companion saves one chat URL and timestamp in the current browser profile. It has no content script. On a shared computer, another person may see the reopened tab.

Please use GitHub private vulnerability reporting when available. Otherwise open a minimal issue requesting a private contact channel. Do not post secrets, personal data or exploit details in public issues.
