"""Pure-Python Minecraft Source RCON TCP client (Windows/Linux safe, zero SIGALRM issues).
Provides sub-2ms TCP_NODELAY command dispatch and connection latency health checks for the IDE."""
import socket
import struct
import time

SERVERDATA_AUTH = 3
SERVERDATA_EXECCOMMAND = 2


class RconError(Exception):
    pass


class RconClient:
    def __init__(self, host='127.0.0.1', password='craftc123', port=25575, timeout=10.0):
        # Minecraft Vanilla RCON binds IPv4 0.0.0.0:25575; mapping localhost -> 127.0.0.1 avoids Windows 2s IPv6 delay
        self.host = '127.0.0.1' if host == 'localhost' else host
        self.password = password
        self.port = int(port)
        self.timeout = timeout
        self.sock = None
        self._req_id = 0

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.disconnect()

    def connect(self):
        self.disconnect()
        s = socket.create_connection((self.host, self.port), timeout=self.timeout)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.sock = s
        resp_id, _ = self._send_packet(SERVERDATA_AUTH, self.password)
        if resp_id == -1:
            self.disconnect()
            raise RconError('RCON authentication failed (check rcon.password in server.properties)')

    def disconnect(self):
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None

    def command(self, cmd):
        if self.sock is None:
            self.connect()
        _, payload = self._send_packet(SERVERDATA_EXECCOMMAND, cmd)
        return payload

    def _recv_exact(self, n):
        buf = bytearray()
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise RconError('RCON connection closed by server')
            buf.extend(chunk)
        return bytes(buf)

    def _send_packet(self, pkt_type, body_text):
        self._req_id = (self._req_id + 1) & 0x7FFFFFFF
        req_id = self._req_id
        body = body_text.encode('utf-8') + b'\x00\x00'
        header = struct.pack('<iii', 8 + len(body), req_id, pkt_type)
        self.sock.sendall(header + body)

        raw_len = self._recv_exact(4)
        (pkt_len,) = struct.unpack('<i', raw_len)
        pkt = self._recv_exact(pkt_len)
        resp_id, _ = struct.unpack('<ii', pkt[:8])
        payload = pkt[8:-2].decode('utf-8', errors='replace')
        return resp_id, payload


def ping_rcon(host='localhost', port=25575, password='craftc123', timeout=0.6):
    """Fast health check for IDE footer. Returns (ok: bool, latency_ms: float, detail: str)."""
    t0 = time.perf_counter()
    try:
        with RconClient(host=host, password=password, port=port, timeout=timeout):
            ms = (time.perf_counter() - t0) * 1000.0
            return True, ms, f'{host}:{port}'
    except Exception as e:
        return False, 0.0, str(e)
