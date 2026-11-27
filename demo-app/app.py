import logging
import os
import random
import socket
import threading
import time

from flask import Flask, jsonify, request
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

app = Flask(__name__)
logger = logging.getLogger(__name__)

APP_VERSION = os.environ.get("APP_VERSION", "v1")
DB_HOST = os.environ.get("DB_HOST", "payment-db")
MAX_INFLIGHT = max(1, int(os.environ.get("MAX_INFLIGHT", "1")))
WORK_MS = max(0, int(os.environ.get("WORK_MS", "300")))

REQUEST_COUNT = Counter(
    "payment_service_requests_total",
    "Total HTTP requests handled by the payment service.",
    ["status", "version"],
)
REQUEST_LATENCY = Histogram(
    "payment_service_request_duration_seconds",
    "HTTP request latency in seconds.",
    ["version"],
)

_inflight_lock = threading.Lock()
_inflight = 0
_memory_leak = []


@app.before_request
def start_request_timer():
    if request.path not in ("/metrics", "/health"):
        request.request_start_time = time.perf_counter()

    if request.path == "/":
        database_error = _check_database()
        if database_error is not None:
            request.inflight_slot_acquired = False
            return database_error
        global _inflight
        with _inflight_lock:
            if _inflight >= MAX_INFLIGHT:
                logger.warning("request queue full: shedding load")
                request.inflight_slot_acquired = False
                return jsonify({"error": "request queue full"}), 500
            _inflight += 1
            request.inflight_slot_acquired = True


@app.after_request
def record_request_metrics(response):
    if request.path not in ("/metrics", "/health"):
        REQUEST_COUNT.labels(str(response.status_code), APP_VERSION).inc()
        REQUEST_LATENCY.labels(APP_VERSION).observe(
            time.perf_counter() - request.request_start_time
        )

    if getattr(request, "inflight_slot_acquired", False):
        global _inflight
        with _inflight_lock:
            _inflight -= 1
    return response


def _check_database():
    try:
        with socket.create_connection((DB_HOST, 5432), timeout=1):
            return None
    except OSError as error:
        logger.error("%s: %s (%s:5432)", type(error).__name__, error, DB_HOST)
        return jsonify({"error": "payment database unavailable"}), 500


def _hold_healthy_slot():
    if WORK_MS:
        time.sleep(WORK_MS / 1000)


@app.route("/")
def index():
    if APP_VERSION == "v2" and random.random() < 0.30:
        time.sleep(2.5)
        logger.error("database connection timeout")
        return jsonify({"error": "database connection timeout"}), 500

    if APP_VERSION == "v3" and random.random() < 0.30:
        try:
            raise RuntimeError("simulated unhandled payment handler exception")
        except RuntimeError:
            logger.exception("unhandled payment handler exception")
            raise

    if APP_VERSION == "v4" and random.random() < 0.50:
        try:
            os.environ["PAYMENT_GATEWAY_URL"]
        except KeyError:
            logger.exception(
                "configuration error: required setting PAYMENT_GATEWAY_URL is missing"
            )
            return jsonify({"error": "required payment gateway setting is missing"}), 500

    if APP_VERSION == "v5":
        time.sleep(random.uniform(3.0, 5.0))
    elif APP_VERSION == "v6":
        _memory_leak.append(bytearray(4 * 1024 * 1024))
        _hold_healthy_slot()
    else:
        _hold_healthy_slot()

    return jsonify({"status": "ok", "version": APP_VERSION})


@app.route("/health")
def health():
    return jsonify({"status": "healthy", "version": APP_VERSION})


@app.route("/metrics")
def metrics():
    return generate_latest(), 200, {"Content-Type": CONTENT_TYPE_LATEST}


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, threaded=True, use_reloader=False)
