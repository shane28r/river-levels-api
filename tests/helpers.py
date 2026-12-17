"""Small helpers shared by unit and integration tests."""

import socket

# Stands in for a database password; it must never appear in errors, logs or reprs.
SENSITIVE = "hunter2-xyz"


def closed_local_port() -> int:
    """Return a local port that nothing is listening on."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
    return port
