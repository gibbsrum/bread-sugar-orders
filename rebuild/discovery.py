"""LAN discovery advertises only the source address; trust comes from pinned TLS."""
import socket
import threading
import time

QUESTION = b'BreadSugar:find:1'
ANSWER = b'BreadSugar:host:1'


def announce(port):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(('', port))
    def respond():
        with sock:
            while True:
                data, peer = sock.recvfrom(128)
                if data == QUESTION:
                    sock.sendto(ANSWER, peer)
    threading.Thread(target=respond, daemon=True).start()


def candidates(port):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for _ in range(2):
            sock.sendto(QUESTION, ('255.255.255.255', port))
            end = time.monotonic() + 1.5
            while time.monotonic() < end:
                sock.settimeout(max(.01, end-time.monotonic()))
                try:
                    reply, peer = sock.recvfrom(128)
                except TimeoutError:
                    break
                if reply == ANSWER and peer[1] == port:
                    yield peer[0]
