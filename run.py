from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes
import hashlib
import hmac
import json
import mimetypes
import os
import random
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from dataclasses import asdict, dataclass, field
from decimal import Decimal, ROUND_DOWN
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any


APP_DIR = Path(__file__).resolve().parent
RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))
VENDOR_DIR = APP_DIR / "_vendor"
if VENDOR_DIR.exists():
    sys.path.insert(0, str(VENDOR_DIR))

import requests

STATIC_DIR = RESOURCE_DIR / "static"
BINANCE_BASE_URL = "https://api.binance.com"
WITHDRAW_ENDPOINT = "/sapi/v1/capital/withdraw/apply"
ACCOUNT_ENDPOINT = "/api/v3/account"
CAPITAL_CONFIG_ENDPOINT = "/sapi/v1/capital/config/getall"
CONFIG_DIR = Path(os.environ.get("APPDATA", APP_DIR)) / "BinanceWithdrawBot"
CONFIG_FILE = CONFIG_DIR / "settings.dpapi.json"
APP_TOKEN = secrets.token_urlsafe(32)

FALLBACK_NETWORKS = {
    "USDT": [
        {"network": "BSC", "name": "BNB Smart Chain (BEP20)"},
        {"network": "ETH", "name": "Ethereum (ERC20)"},
        {"network": "TRX", "name": "TRON (TRC20)"},
        {"network": "ARBITRUM", "name": "Arbitrum One"},
        {"network": "OPTIMISM", "name": "Optimism"},
        {"network": "MATIC", "name": "Polygon"},
        {"network": "AVAXC", "name": "Avalanche C-Chain"},
        {"network": "SOL", "name": "Solana"},
        {"network": "TON", "name": "TON"},
    ],
}


@dataclass
class BotSettings:
    api_key: str = ""
    api_secret: str = ""
    coin: str = "USDT"
    network: str = "BSC"
    amount_min: str = "110"
    amount_max: str = "130"
    amount_decimals: int = 2
    delay_min: int = 500
    delay_max: int = 2000
    delay_unit: str = "seconds"
    address_mode: str = "sequential"
    dry_run: bool = False


@dataclass
class BotState:
    settings: BotSettings = field(default_factory=BotSettings)
    addresses: list[str] = field(default_factory=list)
    running: bool = False
    stop_requested: bool = False
    processed: int = 0
    logs: list[str] = field(default_factory=list)


class WithdrawBot:
    def __init__(self) -> None:
        self.state = BotState()
        self.lock = threading.RLock()
        self.worker: threading.Thread | None = None
        saved_settings = load_saved_settings()
        if saved_settings:
            self.state.settings = saved_settings
            self.log("Saved settings loaded.")

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            data = asdict(self.state)
            data["settings"]["api_secret"] = "********" if self.state.settings.api_secret else ""
            data["settings"]["api_key"] = mask_key(self.state.settings.api_key)
            return data

    def log(self, message: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        with self.lock:
            self.state.logs.append(f"[{stamp}] {message}")
            self.state.logs = self.state.logs[-300:]

    def load_addresses(self, text: str) -> dict[str, Any]:
        addresses = []
        seen = set()
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line in seen:
                continue
            seen.add(line)
            addresses.append(line)

        with self.lock:
            self.state.addresses = addresses
            self.state.processed = 0

        self.log(f"Loaded {len(addresses)} address(es).")
        return {"count": len(addresses)}

    def update_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            current_secret = self.state.settings.api_secret
            current_key = self.state.settings.api_key
            data = asdict(self.state.settings)
            data.update(payload)
            if payload.get("api_secret") == "********":
                data["api_secret"] = current_secret
            payload_key = str(payload.get("api_key", ""))
            if "..." in payload_key and len(payload_key) <= 12:
                data["api_key"] = current_key
            settings = BotSettings(**coerce_settings(data))
            validate_settings(settings, allow_missing_keys=True)
            self.state.settings = settings
            save_settings(settings)
        self.log("Settings updated and saved.")
        return {"ok": True}

    def start(self) -> dict[str, Any]:
        with self.lock:
            if self.state.running:
                return {"ok": False, "error": "Bot is already running."}
            if not self.state.addresses:
                return {"ok": False, "error": "Load a txt file with addresses first."}
            validate_settings(self.state.settings, allow_missing_keys=self.state.settings.dry_run)
            self.state.running = True
            self.state.stop_requested = False
            self.state.processed = 0

        self.worker = threading.Thread(target=self._run, name="withdraw-worker", daemon=True)
        self.worker.start()
        self.log("Bot started.")
        return {"ok": True}

    def stop(self) -> dict[str, Any]:
        with self.lock:
            self.state.stop_requested = True
        self.log("Stop requested.")
        return {"ok": True}

    def networks_for_coin(self, coin: str) -> dict[str, Any]:
        with self.lock:
            settings = self.state.settings
        networks = supported_networks_for_coin(settings, coin)
        return {"ok": True, "coin": coin.upper(), "networks": networks}

    def _run(self) -> None:
        try:
            settings = self.state.settings
            addresses = self._ordered_addresses(settings.address_mode)
            for index, address in enumerate(addresses, start=1):
                with self.lock:
                    if self.state.stop_requested:
                        self.log("Stopped before next withdrawal.")
                        break

                amount = random_amount(settings.amount_min, settings.amount_max, settings.amount_decimals)
                label = f"{settings.coin} {amount} via {settings.network} -> {address}"

                if settings.dry_run:
                    self.log(f"DRY RUN: {label}")
                else:
                    if index == 1:
                        verify_network_supported(settings)
                        self.log("Binance network check passed.")
                        verify_api_access(settings)
                        self.log("Binance account check passed.")
                    response = submit_withdrawal(settings, address, amount)
                    withdraw_id = response.get("id") or response.get("withdrawOrderId") or "accepted"
                    self.log(f"LIVE: {label} | Binance response: {withdraw_id}")

                with self.lock:
                    self.state.processed = index
                    if self.state.stop_requested:
                        self.log("Stopped after current withdrawal.")
                        break

                if index < len(addresses):
                    delay = random_delay_seconds(settings.delay_min, settings.delay_max, settings.delay_unit)
                    self.log(f"Waiting {delay} second(s).")
                    self._sleep_interruptible(delay)
        except Exception as exc:
            self.log(f"ERROR: {exc}")
        finally:
            with self.lock:
                self.state.running = False
                self.state.stop_requested = False
            self.log("Bot finished.")

    def _ordered_addresses(self, mode: str) -> list[str]:
        with self.lock:
            addresses = list(self.state.addresses)
        if mode == "random":
            random.shuffle(addresses)
        return addresses

    def _sleep_interruptible(self, delay: int) -> None:
        end_time = time.monotonic() + delay
        while time.monotonic() < end_time:
            with self.lock:
                if self.state.stop_requested:
                    return
            time.sleep(min(1.0, end_time - time.monotonic()))


def mask_key(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "********"
    return value[:4] + "..." + value[-4:]


def coerce_settings(data: dict[str, Any]) -> dict[str, Any]:
    return {
        "api_key": str(data.get("api_key", "")).strip(),
        "api_secret": str(data.get("api_secret", "")).strip(),
        "coin": str(data.get("coin", "USDT")).strip().upper(),
        "network": str(data.get("network", "BSC")).strip().upper(),
        "amount_min": str(data.get("amount_min", "110")).strip(),
        "amount_max": str(data.get("amount_max", "130")).strip(),
        "amount_decimals": int(data.get("amount_decimals", 2)),
        "delay_min": int(data.get("delay_min", 500)),
        "delay_max": int(data.get("delay_max", 2000)),
        "delay_unit": str(data.get("delay_unit", "seconds")).strip(),
        "address_mode": str(data.get("address_mode", "sequential")).strip(),
        "dry_run": bool(data.get("dry_run", False)),
    }


def validate_settings(settings: BotSettings, allow_missing_keys: bool) -> None:
    if not settings.coin:
        raise ValueError("Coin is required.")
    if not settings.network:
        raise ValueError("Network is required.")
    if settings.address_mode not in {"random", "sequential"}:
        raise ValueError("Address mode must be random or sequential.")
    if settings.delay_unit not in {"seconds", "minutes"}:
        raise ValueError("Delay unit must be seconds or minutes.")
    if settings.delay_min < 0 or settings.delay_max < 0:
        raise ValueError("Delay cannot be negative.")
    if settings.delay_min > settings.delay_max:
        raise ValueError("Delay min cannot be bigger than delay max.")
    if settings.amount_decimals < 0 or settings.amount_decimals > 8:
        raise ValueError("Amount decimals must be from 0 to 8.")

    amount_min = Decimal(settings.amount_min)
    amount_max = Decimal(settings.amount_max)
    if amount_min <= 0 or amount_max <= 0:
        raise ValueError("Amounts must be positive.")
    if amount_min > amount_max:
        raise ValueError("Amount min cannot be bigger than amount max.")
    if not allow_missing_keys and (not settings.api_key or not settings.api_secret):
        raise ValueError("API key and secret are required for live withdrawals.")


class DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def dpapi_protect(data: bytes) -> bytes:
    if os.name != "nt":
        return data
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buffer = ctypes.create_string_buffer(data)
    blob_in = DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    blob_out = DataBlob()
    if not crypt32.CryptProtectData(
        ctypes.byref(blob_in),
        None,
        None,
        None,
        None,
        0,
        ctypes.byref(blob_out),
    ):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def dpapi_unprotect(data: bytes) -> bytes:
    if os.name != "nt":
        return data
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buffer = ctypes.create_string_buffer(data)
    blob_in = DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    blob_out = DataBlob()
    if not crypt32.CryptUnprotectData(
        ctypes.byref(blob_in),
        None,
        None,
        None,
        None,
        0,
        ctypes.byref(blob_out),
    ):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def save_settings(settings: BotSettings) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(asdict(settings), ensure_ascii=False).encode("utf-8")
    payload = {
        "version": 1,
        "protected": base64.b64encode(dpapi_protect(raw)).decode("ascii"),
    }
    CONFIG_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def load_saved_settings() -> BotSettings | None:
    if not CONFIG_FILE.exists():
        return None
    try:
        payload = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        if isinstance(payload, dict) and "protected" in payload:
            raw = dpapi_unprotect(base64.b64decode(str(payload["protected"])))
            data = json.loads(raw.decode("utf-8"))
        else:
            data = payload
        return BotSettings(**coerce_settings(data))
    except Exception:
        return None


def random_amount(min_value: str, max_value: str, decimals: int) -> str:
    low = Decimal(min_value)
    high = Decimal(max_value)
    scale = Decimal(10) ** decimals
    low_i = int((low * scale).to_integral_value(rounding=ROUND_DOWN))
    high_i = int((high * scale).to_integral_value(rounding=ROUND_DOWN))
    picked = Decimal(random.randint(low_i, high_i)) / scale
    quant = Decimal("1") if decimals == 0 else Decimal("1").scaleb(-decimals)
    return str(picked.quantize(quant))


def random_delay_seconds(min_value: int, max_value: int, unit: str) -> int:
    delay = random.randint(min_value, max_value)
    if unit == "minutes":
        delay *= 60
    return delay


def signed_request(method: str, endpoint: str, settings: BotSettings, params: dict[str, str]) -> Any:
    payload = dict(params)
    payload["timestamp"] = str(int(time.time() * 1000))
    payload["recvWindow"] = "5000"
    query = urllib.parse.urlencode(payload)
    payload["signature"] = hmac.new(
        settings.api_secret.encode("utf-8"),
        query.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    headers = {
        "X-MBX-APIKEY": settings.api_key,
        "Content-Type": "application/x-www-form-urlencoded",
    }
    url = f"{BINANCE_BASE_URL}{endpoint}"
    if method == "GET":
        response = requests.get(url, headers=headers, params=payload, timeout=30)
    else:
        response = requests.post(url, headers=headers, data=payload, timeout=30)
    if response.status_code >= 400:
        raise RuntimeError(f"{endpoint}: {format_binance_error(response.status_code, response.text)}")
    return response.json()


def verify_api_access(settings: BotSettings) -> None:
    signed_request("GET", ACCOUNT_ENDPOINT, settings, {})


def supported_networks_for_coin(settings: BotSettings, coin: str) -> list[dict[str, Any]]:
    coin = coin.strip().upper() or settings.coin
    if not settings.api_key or not settings.api_secret:
        return fallback_networks(coin)

    try:
        coins = signed_request("GET", CAPITAL_CONFIG_ENDPOINT, settings, {})
    except Exception:
        return fallback_networks(coin)

    if not isinstance(coins, list):
        return fallback_networks(coin)

    for item in coins:
        if str(item.get("coin", "")).upper() != coin:
            continue
        networks = []
        for network_item in item.get("networkList", []):
            if network_item.get("withdrawEnable") is False:
                continue
            code = str(network_item.get("network", "")).strip().upper()
            if not code:
                continue
            networks.append({
                "network": code,
                "name": str(network_item.get("name") or code),
            })
        return networks or fallback_networks(coin)

    return fallback_networks(coin)


def fallback_networks(coin: str) -> list[dict[str, Any]]:
    return list(FALLBACK_NETWORKS.get(coin.upper(), []))


def verify_network_supported(settings: BotSettings) -> None:
    networks = supported_networks_for_coin(settings, settings.coin)
    available = {item["network"] for item in networks}
    if settings.network not in available:
        joined = ", ".join(sorted(available)) or "none"
        raise RuntimeError(
            f"Network {settings.network} is not available for {settings.coin} withdrawals. "
            f"Choose one of: {joined}"
        )


def submit_withdrawal(settings: BotSettings, address: str, amount: str) -> dict[str, Any]:
    return signed_request("POST", WITHDRAW_ENDPOINT, settings, {
        "coin": settings.coin,
        "address": address,
        "amount": amount,
        "network": settings.network,
    })


def format_binance_error(status_code: int, text: str) -> str:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return f"Binance error {status_code}: {text}"

    code = payload.get("code")
    message = payload.get("msg", text)
    if status_code == 401 and code == -1002:
        hint = (
            "API key is not authorized for withdrawals. Check Binance API key permissions: "
            "Enable Withdrawals, trusted IP whitelist, correct key/secret, and no extra spaces."
        )
        return f"Binance error {status_code} ({code}): {message} | {hint}"
    return f"Binance error {status_code} ({code}): {message}"


bot = WithdrawBot()


class AppHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/":
            self.serve_index()
        elif parsed.path == "/api/state":
            self.send_json(bot.snapshot())
        elif parsed.path == "/api/networks":
            params = urllib.parse.parse_qs(parsed.query)
            coin = str((params.get("coin") or ["USDT"])[0])
            self.send_json(bot.networks_for_coin(coin))
        elif parsed.path.startswith("/static/"):
            relative = parsed.path.removeprefix("/static/")
            target = (STATIC_DIR / relative).resolve()
            if STATIC_DIR.resolve() not in target.parents and target != STATIC_DIR.resolve():
                self.send_error(403)
                return
            content_type = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
            self.serve_file(target, content_type)
        else:
            self.send_error(404)

    def do_POST(self) -> None:
        routes = {
            "/api/load-addresses": self.handle_load_addresses,
            "/api/settings": self.handle_settings,
            "/api/start": self.handle_start,
            "/api/stop": self.handle_stop,
        }
        parsed = urllib.parse.urlparse(self.path)
        handler = routes.get(parsed.path)
        if handler is None:
            self.send_error(404)
            return
        try:
            self.require_app_token()
            handler()
        except Exception as exc:
            self.send_json({"ok": False, "error": str(exc)}, status=400)

    def require_app_token(self) -> None:
        if self.headers.get("X-App-Token") != APP_TOKEN:
            raise PermissionError("Invalid app token.")

    def read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length).decode("utf-8") if length else "{}"
        return json.loads(body or "{}")

    def handle_load_addresses(self) -> None:
        payload = self.read_json()
        result = bot.load_addresses(str(payload.get("content", "")))
        self.send_json({"ok": True, **result})

    def handle_settings(self) -> None:
        payload = self.read_json()
        self.send_json(bot.update_settings(payload))

    def handle_start(self) -> None:
        self.send_json(bot.start())

    def handle_stop(self) -> None:
        self.send_json(bot.stop())

    def serve_file(self, path: Path, content_type: str) -> None:
        if not path.exists() or not path.is_file():
            self.send_error(404)
            return
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def serve_index(self) -> None:
        path = STATIC_DIR / "index.html"
        if not path.exists() or not path.is_file():
            self.send_error(404)
            return
        html = path.read_text(encoding="utf-8").replace("__APP_TOKEN__", APP_TOKEN)
        data = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, payload: dict[str, Any], status: int = 200) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: Any) -> None:
        return


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def open_window(url: str) -> bool:
    try:
        import webview  # type: ignore

        webview.create_window("Binance Withdraw Bot", url, width=850, height=530, min_size=(760, 500))
        webview.start()
        return True
    except ImportError:
        pass

    edge = find_edge()
    if edge:
        subprocess.Popen([edge, f"--app={url}", "--new-window"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return False

    webbrowser.open(url)
    return False


def find_edge() -> str | None:
    candidates = [
        os.environ.get("PROGRAMFILES", "") + r"\Microsoft\Edge\Application\msedge.exe",
        os.environ.get("PROGRAMFILES(X86)", "") + r"\Microsoft\Edge\Application\msedge.exe",
        os.environ.get("LOCALAPPDATA", "") + r"\Microsoft\Edge\Application\msedge.exe",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return candidate
    return None


def main() -> None:
    port = int(os.environ.get("PORT") or find_free_port())
    server = ThreadingHTTPServer(("127.0.0.1", port), AppHandler)
    url = f"http://127.0.0.1:{port}"
    print(f"Binance Withdraw Bot: {url}")

    server_thread = threading.Thread(target=server.serve_forever, name="http-server", daemon=True)
    server_thread.start()
    if os.environ.get("NO_WINDOW") == "1":
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            server.shutdown()
            server.server_close()
        return

    embedded = open_window(url)

    if embedded:
        server.shutdown()
        server.server_close()
        return

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()





