"""Deterministic unit tests and an end-to-end loopback HTTP test."""

import argparse
import contextlib
import io
from pathlib import Path
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.error import URLError

import speedtest


class Response(io.BytesIO):
    def __init__(self, body, headers=None, status=200):
        super().__init__(body)
        self.headers = headers or {}
        self.status = status


class MeasurementTests(unittest.TestCase):
    def test_reads_all_chunks_and_aggregates_ten_requests(self):
        body = b"x" * (speedtest.CHUNK_SIZE + 7)
        times = [value for i in range(10) for value in (float(i), i + 0.25)]
        with patch("speedtest.urlopen", side_effect=lambda *a, **k: Response(body)) as opener:
            with patch("speedtest.perf_counter", side_effect=times):
                result = speedtest.measure("https://example.test/data", timeout=7)
        self.assertEqual(opener.call_count, 10)
        self.assertEqual(result.count, 10)
        self.assertEqual(result.total_bytes, len(body) * 10)
        self.assertEqual(result.total_seconds, 2.5)
        self.assertEqual(result.average_seconds, 0.25)
        self.assertEqual(result.bytes_per_second, len(body) * 4)
        self.assertEqual(opener.call_args.kwargs["timeout"], 7)

    def test_truncated_body_is_not_counted_as_success(self):
        with patch("speedtest.urlopen", return_value=Response(b"abc", {"Content-Length": "10"})):
            with self.assertRaisesRegex(ValueError, "Incomplete response"):
                speedtest.measure("https://example.test/data")

    def test_empty_responses_have_zero_speed(self):
        times = [value for i in range(10) for value in (float(i), i + 0.5)]
        with patch("speedtest.urlopen", side_effect=lambda *a, **k: Response(b"", {"Content-Length": "0"})):
            with patch("speedtest.perf_counter", side_effect=times):
                result = speedtest.measure("https://example.test/data")
        self.assertEqual(result.total_bytes, 0)
        self.assertEqual(result.bytes_per_second, 0)

    def test_zero_duration_fails_clearly(self):
        with patch("speedtest.urlopen", return_value=Response(b"abc")):
            with patch("speedtest.perf_counter", return_value=0):
                with self.assertRaisesRegex(ValueError, "duration is zero"):
                    speedtest.measure("https://example.test/data")

    def test_network_failure_has_nonzero_exit_and_no_success_statistics(self):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch("speedtest.urlopen", side_effect=URLError("connection failed")):
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = speedtest.main(["https://example.test/data"])
        self.assertEqual(code, 1)
        self.assertEqual(stdout.getvalue(), "")
        self.assertIn("Measurement failed", stderr.getvalue())

    def test_invalid_cli_inputs(self):
        for value in ("file:///etc/hosts", "ftp://example.test/data", "https:///data",
                      "https://user:secret@example.test/data", "http://example.test:bad/data"):
            with self.subTest(url=value), self.assertRaises(argparse.ArgumentTypeError):
                speedtest.http_url(value)
        for value in ("0", "-1", "nan", "inf", "invalid"):
            with self.subTest(timeout=value), self.assertRaises(argparse.ArgumentTypeError):
                speedtest.positive_timeout(value)
        self.assertEqual(speedtest.http_url("https://example.test/data"), "https://example.test/data")
        self.assertEqual(speedtest.positive_timeout("2.5"), 2.5)

    def test_real_http_server_and_cli(self):
        body = bytes(range(256)) * 17
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(self.path)
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/payload"
            completed = subprocess.run(
                [sys.executable, str(Path(__file__).with_name("speedtest.py")), url, "--timeout", "2"],
                text=True, capture_output=True, timeout=10,
            )
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=2)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(requests, ["/payload"] * 10)
        self.assertIn("Requests: 10", completed.stdout)
        self.assertIn(f"Downloaded: {len(body) * 10} bytes", completed.stdout)
        self.assertIn("MiB/s", completed.stdout)
        self.assertIn("Mbit/s", completed.stdout)


if __name__ == "__main__":
    unittest.main()
