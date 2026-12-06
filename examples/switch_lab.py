import argparse
from contextlib import closing, contextmanager
from http.client import HTTPConnection, HTTPException, RemoteDisconnected
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock, Thread

from examples.day import _send, _source_ids
from reading.server import make_server
from tests.support import LocalArchive, emit_scenario


class LinkHandler(BaseHTTPRequestHandler):
    def forward(self):
        link = self.server
        with link.guard:
            port = link.target_port
        if port is None:
            self.close_connection = True
            return
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length) if length else None
        headers = {"Content-Type": self.headers.get("Content-Type", "application/json")}
        try:
            with closing(HTTPConnection("127.0.0.1", port, timeout=5)) as peer:
                peer.request(self.command, self.path, body=body, headers=headers)
                result = peer.getresponse()
                status = result.status
                content_type = result.getheader("Content-Type", "application/json")
                content = result.read()
        except (OSError, HTTPException):
            self.close_connection = True
            return
        with link.guard:
            if link.cut == (self.command, self.path):
                link.cut = None
                link.target_port = None
                link.dropped_status = status
                self.close_connection = True
                return
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    do_GET = forward
    do_POST = forward


class LoopbackLink(ThreadingHTTPServer):
    def __init__(self, target_port, listen_port=0):
        self.guard = Lock()
        self.target_port = target_port
        self.cut = None
        self.dropped_status = None
        super().__init__(("127.0.0.1", listen_port), LinkHandler)

    def connect(self, target_port):
        with self.guard:
            self.target_port = target_port

    def disconnect(self):
        self.connect(None)

    def cut_after_response(self, method, path):
        with self.guard:
            self.cut = (method, path)
            self.dropped_status = None


@contextmanager
def running_link(target_port, listen_port=0):
    with LoopbackLink(target_port, listen_port) as link:
        worker = Thread(target=link.serve_forever, kwargs={"poll_interval": 0.02})
        worker.start()
        try:
            yield link
        finally:
            link.shutdown()
            worker.join()


def prepare_desks(hall, tour):
    script = json.loads(Path(__file__).with_name("day.json").read_text(encoding="utf-8"))
    requests = script["before_restart"]
    names = [step[0] for step in requests]
    split = names.index("selected") + 1
    end = names.index("new_review") + 1
    _send(hall, requests[:end])
    _send(tour, requests[:split])


def reading_sources(archive, path):
    status, result = archive.call("GET", path)
    if status != 200:
        raise RuntimeError(f"GET {path} returned {status}: {result!r}")
    return _source_ids(result)


def run_lab():
    with TemporaryDirectory() as directory:
        base = Path(directory)
        with LocalArchive(base / "hall.sqlite") as hall, LocalArchive(base / "tour.sqlite") as tour:
            prepare_desks(hall, tour)
            release = {"request_id": "L2", "proof_id": "P2"}
            with running_link(hall.server.server_port) as link:
                link.cut_after_response("POST", "/editions")
                with closing(HTTPConnection("127.0.0.1", link.server_port, timeout=5)) as client:
                    client.request("POST", "/editions", json.dumps(release),
                                   {"Content-Type": "application/json"})
                    try:
                        client.getresponse()
                    except RemoteDisconnected:
                        if link.dropped_status != 200:
                            raise RuntimeError("link closed before an ordinary release response")
                    else:
                        raise RuntimeError("ordinary release response unexpectedly reached client")
                tour.restart()
                right = "/editions/current?start_ms=1000&end_ms=1500"
                actual = {
                    "hall_current": reading_sources(hall, "/editions/current"),
                    "tour_current": reading_sources(tour, "/editions/current"),
                    "hall_right": reading_sources(hall, right),
                    "tour_right": reading_sources(tour, right),
                    "hall_fixed": reading_sources(hall, "/editions/E1"),
                }
                link.connect(hall.server.server_port)
                with closing(HTTPConnection("127.0.0.1", link.server_port, timeout=5)) as client:
                    client.request("POST", "/editions", json.dumps(release),
                                   {"Content-Type": "application/json"})
                    response = client.getresponse()
                    replay = {"status": response.status, "body": json.load(response)}
    expected = {
        "hall_current": ["T3", "T2"], "tour_current": ["T1", "T2"],
        "hall_right": ["T2"], "tour_right": ["T2"], "hall_fixed": ["T1", "T2"],
    }
    expected_replay = {"status": 200, "body": {"edition_id": "E2"}}
    if actual != expected or replay != expected_replay:
        raise RuntimeError(f"ordinary release or replay differed: {actual!r}, {replay!r}")
    emit_scenario("ordinary-two-desks", {"release": release, "reopen": "tour"},
                  expected, actual, expected_replay, replay,
                  ["publication/release.py", "reading/routes.py"],
                  "A normal release moves only the receiving archive current edition.")


def serve(database, port):
    with make_server(database, port) as server:
        original_handler = server.RequestHandlerClass

        class ReadyHandler(original_handler):
            def do_GET(self):
                if self.path == "/healthz":
                    self.send_response(200)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                super().do_GET()

        server.RequestHandlerClass = ReadyHandler
        print(f"Listening on http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


def main():
    parser = argparse.ArgumentParser(description="Run or demonstrate the local archive")
    subparsers = parser.add_subparsers(dest="command")
    service = subparsers.add_parser("serve")
    service.add_argument("--host", choices=["127.0.0.1"], default="127.0.0.1")
    service.add_argument("--port", type=int, default=0)
    service.add_argument("--db", type=Path)
    args = parser.parse_args()
    if args.command != "serve":
        run_lab()
    elif not 0 <= args.port <= 65535:
        service.error("--port must be between 0 and 65535")
    elif args.db is not None:
        serve(args.db, args.port)
    else:
        with TemporaryDirectory() as directory:
            serve(Path(directory) / "archive.sqlite", args.port)


if __name__ == "__main__":
    main()
