"""Measure ten sequential HTTP downloads using only the Python standard library."""

import argparse
import math
import sys
from dataclasses import dataclass
from http.client import HTTPException
from time import perf_counter
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

REQUEST_COUNT = 10
CHUNK_SIZE = 64 * 1024


@dataclass(frozen=True)
class Measurement:
    count: int
    total_bytes: int
    total_seconds: float

    @property
    def average_seconds(self):
        return self.total_seconds / self.count

    @property
    def bytes_per_second(self):
        return self.total_bytes / self.total_seconds


def http_url(value):
    try:
        parsed = urlsplit(value)
        port = parsed.port  # Validate a port if one is present.
        valid = parsed.scheme in {"http", "https"} and bool(parsed.hostname)
        credentials = parsed.username is not None or parsed.password is not None
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Invalid HTTP(S) URL") from exc
    if not valid or credentials:
        raise argparse.ArgumentTypeError("Use an HTTP(S) URL without credentials")
    return value


def positive_timeout(value):
    try:
        number = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Timeout must be a positive finite number") from exc
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("Timeout must be a positive finite number")
    return number


def measure(url, timeout=30.0):
    """Return statistics only after all ten complete, successful responses."""
    total_bytes = 0
    total_seconds = 0.0
    request = Request(url, headers={
        "User-Agent": "download-speed-cli/1.0",
        "Accept-Encoding": "identity",
    })
    for _ in range(REQUEST_COUNT):
        started = perf_counter()
        with urlopen(request, timeout=timeout) as response:
            if not 200 <= response.status < 300:
                raise ValueError(f"Unexpected HTTP status: {response.status}")
            received = 0
            while chunk := response.read(CHUNK_SIZE):
                received += len(chunk)
            length = response.headers.get("Content-Length")
            if length is not None and not response.headers.get("Transfer-Encoding"):
                expected = int(length)
                if expected < 0 or received != expected:
                    raise ValueError("Incomplete response: Content-Length does not match")
        elapsed = perf_counter() - started
        if elapsed <= 0:
            raise ValueError("Measured duration is zero; try a larger resource")
        total_bytes += received
        total_seconds += elapsed
    return Measurement(REQUEST_COUNT, total_bytes, total_seconds)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", type=http_url, help="HTTP(S) resource to download ten times")
    parser.add_argument("--timeout", type=positive_timeout, default=30.0,
                        help="Timeout for blocking socket operations in seconds (default: 30)")
    args = parser.parse_args(argv)
    try:
        result = measure(args.url, args.timeout)
    except (OSError, ValueError, HTTPException) as exc:
        print(f"Measurement failed: {exc}", file=sys.stderr)
        return 1
    print(f"Requests: {result.count}")
    print(f"Average request time: {result.average_seconds:.6f} s")
    print(f"Downloaded: {result.total_bytes} bytes")
    print(f"Total measured time: {result.total_seconds:.6f} s")
    print(f"Download speed: {result.bytes_per_second / (1024 ** 2):.6f} MiB/s "
          f"({result.bytes_per_second * 8 / 1_000_000:.6f} Mbit/s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
