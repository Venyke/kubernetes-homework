import os
import socket
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from flask import Flask, jsonify, request

APP_MODE = os.environ.get("APP_MODE", "server")
VERSION = os.environ.get("APP_VERSION", "2.0")
MAX_COMPUTE_SECONDS = 15
DEFAULT_COMPUTE_SECONDS = 5

app = Flask(__name__)


def hostname():
    # Inside a Pod this is the Pod name, so it differs per replica.
    return socket.gethostname()


@app.route("/api/message")
def message():
    return jsonify({
        "message": "Hello from Python v2.0!",
        "application": "Kubernetes homework",
    })


@app.route("/api/info")
def info():
    return jsonify({"hostname": hostname(), "version": VERSION})


def count_primes_for(duration):
    """Trial-division prime search that runs for `duration` seconds."""
    end = time.time() + duration
    n = 2
    found = 0
    while time.time() < end:
        is_prime = True
        i = 2
        while i * i <= n:
            if n % i == 0:
                is_prime = False
                break
            i += 1
        if is_prime:
            found += 1
        n += 1
    return found


@app.route("/api/compute")
def compute():
    try:
        seconds = float(request.args.get("seconds", DEFAULT_COMPUTE_SECONDS))
    except ValueError:
        seconds = DEFAULT_COMPUTE_SECONDS
    seconds = max(0.0, min(seconds, MAX_COMPUTE_SECONDS))

    start = time.time()
    result = count_primes_for(seconds)
    elapsed = time.time() - start

    return jsonify({
        "hostname": hostname(),
        "execution_time": round(elapsed, 2),
        "calculation": "prime numbers",
        "result": result,
    })


@app.route("/health")
def health():
    return jsonify({"status": "ok"}), 200


def run_server():
    app.run(host="0.0.0.0", port=5000, threaded=True)


def run_load_generator():
    import requests

    backend_url = os.environ["BACKEND_URL"].rstrip("/")
    interval = float(os.environ["REQUEST_INTERVAL"])
    duration = float(os.environ["COMPUTE_DURATION"])
    concurrency = int(os.environ["CONCURRENT_REQUESTS"])

    print(
        f"[load-generator] target={backend_url} interval={interval}s "
        f"compute_duration={duration}s concurrent_requests={concurrency}",
        flush=True,
    )

    def one_request(idx):
        url = f"{backend_url}/api/compute"
        try:
            r = requests.get(url, params={"seconds": duration}, timeout=duration + 30)
            data = r.json()
            print(
                f"[load-generator] req={idx} status={r.status_code} "
                f"backend={data.get('hostname')} time={data.get('execution_time')}s",
                flush=True,
            )
        except Exception as exc:
            print(f"[load-generator] req={idx} ERROR: {exc}", flush=True)

    batch = 0
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        while True:
            batch += 1
            print(f"[load-generator] batch {batch}: sending {concurrency} requests", flush=True)
            futures = [pool.submit(one_request, i) for i in range(concurrency)]
            for f in futures:
                f.result()
            time.sleep(interval)


if __name__ == "__main__":
    if APP_MODE == "load-generator":
        run_load_generator()
    elif APP_MODE == "server":
        run_server()
    else:
        print(f"Unknown APP_MODE '{APP_MODE}' (use 'server' or 'load-generator')", file=sys.stderr)
        sys.exit(1)
