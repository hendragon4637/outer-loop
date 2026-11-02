"""Allowlisting HTTPS CONNECT proxy for the probe runner (stdlib only).

The isolated agent user can only talk to loopback (firewall, see isolation/setup_isolation.sh); this proxy is
the only way out, and it only tunnels to allowed hosts on port 443. Plain HTTP and every other host get 403.
DNS is resolved here, not by the agent. Counters are returned so a run records what was blocked.
"""
from __future__ import annotations

import select
import socket
import socketserver
import threading


class AllowlistProxy:
    def __init__(self, allowed_hosts: list[str], port: int = 0):
        self.allowed = {h.lower() for h in allowed_hosts}
        self.stats = {"allowed": 0, "denied": 0, "denied_hosts": []}
        self._lock = threading.Lock()
        outer = self

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                outer._handle(self.request)

        class Server(socketserver.ThreadingMixIn, socketserver.TCPServer):
            daemon_threads = True
            allow_reuse_address = True

        self._server = Server(("127.0.0.1", port), Handler)
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def start(self) -> "AllowlistProxy":
        self._thread.start()
        return self

    def stop(self) -> dict:
        self._server.shutdown()
        self._server.server_close()
        return self.stats

    def _deny(self, sock: socket.socket, host: str) -> None:
        with self._lock:
            self.stats["denied"] += 1
            if host not in self.stats["denied_hosts"] and len(self.stats["denied_hosts"]) < 20:
                self.stats["denied_hosts"].append(host)
        try:
            sock.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        except OSError:
            pass

    def _handle(self, client: socket.socket) -> None:
        client.settimeout(15)
        try:
            data = b""
            while b"\r\n\r\n" not in data and len(data) < 8192:
                chunk = client.recv(4096)
                if not chunk:
                    return
                data += chunk
            parts = data.split(b"\r\n", 1)[0].decode("latin-1").split()
            if len(parts) < 2 or parts[0].upper() != "CONNECT":
                return self._deny(client, "(non-CONNECT)")
            host, _, port = parts[1].rpartition(":")
            host = host.lower()
            if host not in self.allowed or port != "443":
                return self._deny(client, f"{host}:{port}")
            upstream = socket.create_connection((host, 443), timeout=15)
        except (OSError, ValueError):
            return self._deny(client, "(error)")
        with self._lock:
            self.stats["allowed"] += 1
        client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        client.settimeout(None)
        socks = [client, upstream]
        try:
            while True:
                readable, _, _ = select.select(socks, [], [], 300)
                if not readable:
                    break
                for s in readable:
                    buf = s.recv(65536)
                    if not buf:
                        return
                    (upstream if s is client else client).sendall(buf)
        except OSError:
            pass
        finally:
            upstream.close()
