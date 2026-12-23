"""The options of "python server.py", read and checked before anything opens the data folder.

  --port N   another port than 8080
  --local    for this computer only (127.0.0.1); without it every device in the network can open the dashboard
"""

import argparse
import os
import socket
import sys

PORT = 8080


def _port(text: str) -> int:
    n = int(text) if text.isascii() and text.isdigit() else 0
    if not 1 <= n <= 65535:
        raise argparse.ArgumentTypeError(f"{text}: a number from 1 to 65535")
    return n


def problem(host: str, port: int) -> str:
    """Why the port cannot be used, "" if it can."""
    try:                            # asked first: Windows and macOS let two programs share a port
        socket.create_connection(("127.0.0.1", port), 0.5).close()
        return "another program uses it (perhaps the dashboard is running already)"
    except OSError:
        pass
    with socket.socket() as s:
        if os.name != "nt":         # a port just given back by a restart is free
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
        except OSError as e:
            return e.strerror or str(e)
    return ""


def read(argv=None, local=False) -> tuple[str, int]:
    """(host, port); ends the program with a message if they cannot be used. local: as with --local."""
    p = argparse.ArgumentParser(prog="server.py", description="The FermentiMcFermentiFace dashboard.")
    p.add_argument("--port", type=_port, default=PORT, metavar="N", help=f"port of the web page (default: {PORT})")
    p.add_argument("--local", action="store_true", default=local, help="for this computer only, not for the network")
    o = p.parse_args(argv)
    host = "127.0.0.1" if o.local else "0.0.0.0"
    why = problem(host, o.port)
    if why:
        sys.exit(f"[server] port {o.port} cannot be used: {why}. Another one: --port {o.port + 1 if o.port < 65535 else PORT}")
    return host, o.port


def address(host: str, port: int) -> str:
    here = f"http://localhost:{port}"
    return f"{here} (this computer only)" if host == "127.0.0.1" else f"{here}, from other devices http://<this computer's IP>:{port}"
