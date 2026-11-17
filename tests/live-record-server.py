"""Development-only HTTP FLV fixture; no Python dependency in liveRecord.

Usage from the repository root:
  python tests/live-record-server.py --fixture D:\\aa\\work\\wechat-channels\\merge-validation\\fixture.flv --port 18764

/live loops a valid FLV with monotonically shifted timestamps and wall-clock pacing.
/finite sends the fixture once at real time; /empty and /error exercise failure cleanup.
The process is started/stopped by the integrating agent, never by the aardio module.
"""
from __future__ import annotations
import argparse
import json
import socket
import struct
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


def parse_flv(data: bytes):
    if len(data) < 13 or data[:3] != b"FLV":
        raise ValueError("fixture must be a complete FLV file")
    offset = int.from_bytes(data[5:9], "big")
    if offset < 9 or offset + 4 > len(data):
        raise ValueError("invalid FLV header offset")
    header = data[:offset + 4]
    position = offset + 4
    tags = []
    while position + 15 <= len(data):
        payload = int.from_bytes(data[position + 1:position + 4], "big")
        end = position + 11 + payload + 4
        if end > len(data):
            raise ValueError("truncated FLV tag")
        previous = int.from_bytes(data[end - 4:end], "big")
        if previous != 11 + payload:
            raise ValueError("invalid FLV previous tag size")
        timestamp = int.from_bytes(data[position + 4:position + 7], "big") | (data[position + 7] << 24)
        tag = bytearray(data[position:end])
        tags.append((timestamp, data[position], tag))
        position = end
    if position != len(data) or not tags:
        raise ValueError("trailing FLV bytes or no tags")
    if not any(kind == 9 for _, kind, _ in tags) or not any(kind == 8 for _, kind, _ in tags):
        raise ValueError("fixture must have both video and audio")
    cycle_ms = max(timestamp for timestamp, _, _ in tags) + 40
    return header, tags, cycle_ms


def repeated_header_or_end(kind: int, tag: bytearray) -> bool:
    """Replay media, not a fresh FLV file's metadata/configuration/end markers."""
    if kind == 18:
        return True
    if len(tag) <= 12:
        return False
    if kind == 9 and (tag[11] & 0x0f) == 7:  # AVC
        return tag[12] in (0, 2)  # sequence header / end of sequence
    if kind == 8 and (tag[11] >> 4) == 10:  # AAC
        return tag[12] == 0  # AudioSpecificConfig
    return False


class FixtureServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def server_bind(self):
        # Windows SO_REUSEADDR can bind a second live listener to the same port.
        # Fail clearly while an older fixture instance still owns that endpoint.
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def __init__(self, address, fixture):
        self.fixture = fixture
        self.header, self.tags, self.cycle_ms = parse_flv(fixture)
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        # Request query parameters never go to the console, even for synthetic URLs.
        pass

    def write_chunk(self, value):
        self.wfile.write(f"{len(value):x}\r\n".encode("ascii"))
        self.wfile.write(value)
        self.wfile.write(b"\r\n")
        self.wfile.flush()

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/empty":
            self.send_response(200)
            self.send_header("Content-Type", "video/x-flv")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path == "/error":
            body = b"synthetic upstream error\n"
            self.send_response(503)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path not in ("/live", "/finite"):
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "video/x-flv")
        self.send_header("Transfer-Encoding", "chunked")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.write_chunk(self.server.header)
            started = time.monotonic()
            cycle = 0
            while True:
                for original_ms, kind, original_tag in self.server.tags:
                    # /live is continuous: an original file's AVC EOS is never replayed,
                    # including at the first loop boundary. /finite keeps its true EOF.
                    if path == "/live" and kind == 9 and len(original_tag) > 12 and (original_tag[11] & 0x0f) == 7 and original_tag[12] == 2:
                        continue
                    if cycle and repeated_header_or_end(kind, original_tag):
                        continue
                    timestamp = cycle * self.server.cycle_ms + original_ms
                    due = started + timestamp / 1000
                    remaining = due - time.monotonic()
                    while remaining > 0:
                        time.sleep(min(remaining, 0.05))
                        remaining = due - time.monotonic()
                    tag = bytearray(original_tag)
                    adjusted = timestamp & 0xffffffff
                    tag[4:7] = (adjusted & 0xffffff).to_bytes(3, "big")
                    tag[7] = (adjusted >> 24) & 0xff
                    self.write_chunk(tag)
                if path == "/finite":
                    self.wfile.write(b"0\r\n\r\n")
                    self.wfile.flush()
                    return
                cycle += 1
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # q / bounded -t closes only this request, which is the expected fixture behavior.
            return


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--port", type=int, default=18764)
    args = parser.parse_args()
    fixture = args.fixture.read_bytes()
    server = FixtureServer(("127.0.0.1", args.port), fixture)
    print(json.dumps({"baseUrl": f"http://127.0.0.1:{args.port}", "fixtureBytes": len(fixture), "cycleMilliseconds": server.cycle_ms, "endpoints": ["/live", "/finite", "/empty", "/error"]}), flush=True)
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
