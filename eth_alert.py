import os
import json
import time
import base64
import urllib.request
import urllib.parse
from datetime import datetime, timezone

BASE = "https://api.india.delta.exchange"
SYMBOL = "ETHUSD"
TIMEFRAME = 3600
BUFFER = 1.0

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
GITHUB_TOKEN = os.environ["GH_TOKEN"]
REPO = os.environ["GITHUB_REPOSITORY"]
BRANCH = os.environ.get("GITHUB_REF_NAME", "main")

STATE_FILE = "last_alerted_candle.txt"


def request_json(url, data=None, headers=None):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.loads(response.read().decode())


# 1. Fetch historical candles
now = int(time.time())

params = urllib.parse.urlencode({
    "symbol": SYMBOL,
    "resolution": "1h",
    "start": now - 200 * TIMEFRAME,
    "end": now
})

url = f"{BASE}/v2/history/candles?{params}"
data = request_json(url)

if not data.get("success"):
    raise RuntimeError(f"Delta API error: {data}")

candles = sorted(data["result"], key=lambda x: int(x["time"]))

# 2. Keep only fully closed candles
closed = [
    c for c in candles
    if int(c["time"]) + TIMEFRAME <= now
]

if len(closed) < 5:
    raise RuntimeError("Not enough closed candles")

# 3. Calculate EMA 5
alpha = 2 / (5 + 1)

ema = sum(float(c["close"]) for c in closed[:5]) / 5

for candle in closed[5:]:
    close = float(candle["close"])
    ema = alpha * close + (1 - alpha) * ema

last = closed[-1]
last_time = str(int(last["time"]))
last_low = float(last["low"])

print("Candle time:", last_time)
print("Low:", last_low)
print("EMA5:", ema)

# 4. Read previous alerted candle from GitHub
api_url = (
    f"https://api.github.com/repos/{REPO}/contents/{STATE_FILE}"
)

gh_headers = {
    "Authorization": f"Bearer {GITHUB_TOKEN}",
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28"
}

try:
    state = request_json(
        f"{api_url}?ref={BRANCH}",
        headers=gh_headers
    )
    old_sha = state["sha"]
    previous_time = base64.b64decode(
        state["content"]
    ).decode().strip()
except Exception:
    old_sha = None
    previous_time = ""

# 5. Check signal and duplicate protection
if last_low > ema + BUFFER and last_time != previous_time:

    # Save candle timestamp in GitHub
    content = base64.b64encode(
        last_time.encode()
    ).decode()

    payload = {
        "message": "Save last alerted ETH candle",
        "content": content,
        "branch": BRANCH
    }

    if old_sha:
        payload["sha"] = old_sha

    request_json(
        api_url,
        data=json.dumps(payload).encode(),
        headers={
            **gh_headers,
            "Content-Type": "application/json"
        }
    )

    # Send Telegram alert
    message = (
        "ETHUSD EMA5 ALERT\n\n"
        f"Candle: {datetime.fromtimestamp(int(last_time), timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}\n"
        f"LOW: {last_low}\n"
        f"EMA5: {ema:.2f}\n"
        f"Buffer: 1 point\n\n"
        "Condition: LOW > EMA5 + 1"
    )

    telegram_url = (
        f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    )

    telegram_data = urllib.parse.urlencode({
        "chat_id": CHAT_ID,
        "text": message
    }).encode()

    request_json(telegram_url, data=telegram_data)

    print("Telegram alert sent!")

else:
    print("No new signal.")
