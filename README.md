# Binance Withdraw Bot

A small Windows desktop app for controlled Binance withdrawals from a plain `.txt` address list.

> Live crypto withdrawals are irreversible. Use this only with your own Binance account, trusted addresses, and an API key restricted by IP.

## Download

### 👉 [Download BinanceWithdrawBot.exe for Windows](https://github.com/YuraValkiv/binance_withdraw_bot/releases/latest/download/BinanceWithdrawBot.exe)

Release links:

- Latest release page: [https://github.com/YuraValkiv/binance_withdraw_bot/releases/latest](https://github.com/YuraValkiv/binance_withdraw_bot/releases/latest)

Alternative links:

- Repository file: [`dist/BinanceWithdrawBot.exe`](dist/BinanceWithdrawBot.exe)
- Landing page source: [`docs/index.html`](docs/index.html)
- SHA256 checksum: [`dist/CHECKSUMS.txt`](dist/CHECKSUMS.txt)

## What it does

- Loads addresses from a `.txt` file, one address per line.
- Sends withdrawals in queue order with configurable delay.
- Uses Binance signed API requests for withdrawals.
- Loads supported withdrawal networks from Binance, so the network is selected from a dropdown instead of typed manually.
- Saves Binance settings locally with Windows DPAPI encryption.
- Runs as a local desktop WebView app, not a hosted web service.

## Safety design

- API key and secret are stored locally only, encrypted for the current Windows user via DPAPI.
- The local control server binds to `127.0.0.1` only.
- POST actions require a random per-launch app token to reduce localhost CSRF risk.
- API key/secret are masked in the UI state and not written to logs.
- Before the first withdrawal, the app checks Binance account access and whether the selected network is available for the coin.

## Address file format

```txt
address1
address2
address3
```

Empty lines and lines starting with `#` are ignored.

## Recommended Binance API setup

1. Create a dedicated API key only for this bot.
2. Enable withdrawals only if you really need live withdrawals.
3. Restrict the key to trusted IP addresses.
4. Use Binance withdrawal address whitelist if available.
5. Disable or delete the API key when you are done.

## Run from source

```powershell
py -3 -m pip install -r requirements.txt
py -3 run.py
```

## Build exe

```powershell
py -3 -m PyInstaller .\BinanceWithdrawBot.spec --noconfirm
```

The packaged file is created at `dist/BinanceWithdrawBot.exe`.

## Security

See [`SECURITY.md`](SECURITY.md) before sharing the app with other people.


