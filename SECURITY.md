# Security Notes

This project automates real Binance withdrawals. Treat it like financial software.

## Current safety checks

- Local-only server: binds to `127.0.0.1`.
- Per-launch app token: POST endpoints require `X-App-Token` from the app page.
- Local encrypted settings: API credentials are saved with Windows DPAPI for the current Windows user.
- Masked credentials: API key and secret are not exposed through `/api/state` and are not logged.
- Binance preflight checks: account access and coin/network availability are checked before the first live withdrawal.
- No bundled user config: `settings.dpapi.json`, `config.json`, logs, cache, vendor packages, and build folders are ignored.

## Risks that remain

- Anyone with access to the unlocked Windows user session can potentially operate the app.
- A malicious local program running as the same user could still attack local files/processes.
- DPAPI protects at rest, not against malware running inside the same Windows account.
- The executable is not code-signed, so Windows/antivirus may warn users.
- Binance API withdrawals are irreversible after Binance accepts the request.

## Recommended user setup

- Create a separate Binance API key for this app.
- Enable IP whitelist on Binance API settings.
- Use withdrawal address whitelist where possible.
- Keep only the minimum required permissions enabled.
- Test with a tiny amount first.
- Delete the API key after the job is finished.

## Reporting issues

Do not post real API keys, secrets, addresses, or private logs in public issues.
