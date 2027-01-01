"""Lets the editor tell the background player that something changed."""
import hashlib
import socket

from gifcooler_helper_scripts.paths import DATA_DIR

# Every signed-in account shares the port, so a message says which data folder it is about
TAG = hashlib.sha1(str(DATA_DIR).lower().encode()).hexdigest()[:12]


def unwrap(data, tag=TAG):
    """The message, or None if it was meant for another account's player."""
    head, _, message = data.partition("|")
    return message if head == tag else None


def notify_runner(message, port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=2) as connection:
            connection.sendall(f"{TAG}|{message}".encode())
        return True
    except OSError:
        return False
