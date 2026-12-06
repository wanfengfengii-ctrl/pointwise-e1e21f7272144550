import argparse
from contextlib import closing, contextmanager
from http.client import HTTPConnection, HTTPException, RemoteDisconnected
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock, Thread

from examples.day import _send, _source_ids
from reading.handoff import HANDOFF_PATH
from reading.server import make_server
from reading.station import StationConfig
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


def run_switch_lab():
    """Reproduce the READING_SWITCHES workday on two independent desks.

    The hall accepts switch W1/P2 and hands the E2 draft to the tour through a
    link whose handoff answer is cut.  The verification direction is then
    disconnected, so the tour cannot confirm the switch: the cross-seam card
    is pending while the unchanged tide segment is issued on the agreement
    basis.  After restarting the tour and restoring both links, the original
    switch POST resumes the hall and the next C1 request verifies the official
    E2 draft.  The earlier C2 card is returned byte-for-byte from storage.
    """
    report = {}
    with TemporaryDirectory() as directory:
        base = Path(directory)
        with LocalArchive(base / "hall.sqlite") as hall, \
                LocalArchive(base / "tour.sqlite") as tour:
            prepare_desks(hall, tour)
            with running_link(hall.server.server_port) as link_hall, \
                    running_link(tour.server.server_port) as link_tour:
                hall_station = StationConfig(
                    "B1", "E1", f"http://127.0.0.1:{link_tour.server_port}")
                tour_station = StationConfig(
                    "B1", "E1", f"http://127.0.0.1:{link_hall.server_port}")
                hall.station = hall_station
                hall.server.station = hall_station
                tour.station = tour_station
                tour.server.station = tour_station

                link_tour.cut_after_response("POST", HANDOFF_PATH)
                status, switch_first = hall.call(
                    "POST", "/reading-switches",
                    {"book_id": "B1", "switch_id": "W1", "proof_id": "P2"})
                report["switch_first_status"] = status
                report["switch_first"] = switch_first
                if status != 202 or switch_first != {"switch_id": "W1", "status": "pending"}:
                    raise RuntimeError(f"first switch should be pending: {status} {switch_first!r}")
                status, hall_query = hall.call("GET", "/reading-switches/W1")
                if (status, hall_query) != (202, {"switch_id": "W1", "status": "pending"}):
                    raise RuntimeError(f"hall query after cut differed: {status} {hall_query!r}")

                link_hall.disconnect()

                status, c1_pending = tour.call(
                    "POST", "/reading-cards",
                    {"book_id": "B1", "card_id": "C1", "start_ms": 999, "end_ms": 1001})
                report["c1_pending"] = c1_pending
                if status != 202 or c1_pending != {
                        "book_id": "B1", "card_id": "C1", "status": "pending"}:
                    raise RuntimeError(f"cross-seam card should be 202: {status} {c1_pending!r}")
                for card_id, window in (("CL", (0, 1000)), ("CF", None)):
                    body = {"book_id": "B1", "card_id": card_id}
                    if window is not None:
                        body.update(start_ms=window[0], end_ms=window[1])
                    status, response = tour.call("POST", "/reading-cards", body)
                    if status != 202:
                        raise RuntimeError(f"{card_id} should be pending: {status} {response!r}")

                status, c2 = tour.call(
                    "POST", "/reading-cards",
                    {"book_id": "B1", "card_id": "C2", "start_ms": 1000, "end_ms": 1500})
                report["c2"] = c2
                report["c2_sources"] = _source_ids(c2)
                if status != 200 or c2["basis"] != "agreement" or c2["edition_id"] is not None:
                    raise RuntimeError(f"tide card should be agreement: {status} {c2!r}")
                if report["c2_sources"] != ["T2"] or c2["text"] == "":
                    raise RuntimeError(f"tide card content wrong: {c2!r}")
                expected_c2_segment = {
                    "start_ms": 1000, "end_ms": 2000, "text": "跑船人等潮水。",
                    "citation": {"transcript_id": "T2", "recording_id": "R",
                                  "contribution_id": "乙", "start_ms": 1000, "end_ms": 2000}}
                if len(c2["segments"]) != 1 or c2["segments"][0] != expected_c2_segment:
                    raise RuntimeError(f"tide segment wrong: {c2['segments']!r}")

                status, c3 = tour.call(
                    "POST", "/reading-cards",
                    {"book_id": "B1", "card_id": "C3", "start_ms": 2000, "end_ms": 2500})
                report["c3"] = {key: c3[key] for key in ("basis", "edition_id", "segments", "text")}
                if status != 200 or report["c3"] != {
                        "basis": "agreement", "edition_id": None, "segments": [], "text": ""}:
                    raise RuntimeError(f"empty card wrong: {status} {c3!r}")

                tour.restart()
                status, c2_replay = tour.call(
                    "POST", "/reading-cards",
                    {"book_id": "B1", "card_id": "C2", "start_ms": 1000, "end_ms": 1500})
                report["c2_replay_after_restart"] = (status == 200 and c2_replay == c2)
                if not report["c2_replay_after_restart"]:
                    raise RuntimeError("C2 did not replay identically after tour restart")

                link_tour.connect(tour.server.server_port)
                link_hall.connect(hall.server.server_port)

                status, switch_resume = hall.call(
                    "POST", "/reading-switches",
                    {"book_id": "B1", "switch_id": "W1", "proof_id": "P2"})
                report["switch_resume"] = switch_resume
                if status != 200 or switch_resume != {
                        "switch_id": "W1", "status": "effective", "edition_id": "E2"}:
                    raise RuntimeError(f"switch resume should be effective E2: "
                                       f"{status} {switch_resume!r}")
                status, hall_query = hall.call("GET", "/reading-switches/W1")
                if status != 200 or hall_query != switch_resume:
                    raise RuntimeError(f"hall query after resume differed: {status} {hall_query!r}")

                status, c1_after = tour.call(
                    "POST", "/reading-cards",
                    {"book_id": "B1", "card_id": "C1", "start_ms": 999, "end_ms": 1001})
                report["c1_after"] = c1_after
                report["c1_sources"] = _source_ids(c1_after)
                if status != 200 or c1_after["basis"] != "edition" \
                        or c1_after["edition_id"] != "E2":
                    raise RuntimeError(f"C1 after recovery should be edition E2: "
                                       f"{status} {c1_after!r}")
                if report["c1_sources"] != ["T3", "T2"]:
                    raise RuntimeError(f"C1 sources wrong: {report['c1_sources']!r}")
                if c1_after["text"] != "石阶通向旧渡口。\n跑船人等潮水。":
                    raise RuntimeError(f"C1 text wrong: {c1_after['text']!r}")

                status, c2_after = tour.call(
                    "POST", "/reading-cards",
                    {"book_id": "B1", "card_id": "C2", "start_ms": 1000, "end_ms": 1500})
                report["c2_after_recovery"] = c2_after
                if status != 200 or c2_after != c2:
                    raise RuntimeError("previously issued C2 changed after switch recovery")
                status, c1_replay = tour.call(
                    "POST", "/reading-cards",
                    {"book_id": "B1", "card_id": "C1", "start_ms": 999, "end_ms": 1001})
                if c1_replay != c1_after:
                    raise RuntimeError("issued C1 did not replay identically")

                status, tour_query = tour.call("GET", "/reading-switches/W1")
                report["tour_query_after"] = tour_query
                if (status, tour_query) != (200, switch_resume):
                    raise RuntimeError(f"tour query should show the unique official draft: "
                                       f"{status} {tour_query!r}")

                status, hall_card = hall.call(
                    "POST", "/reading-cards",
                    {"book_id": "B1", "card_id": "CH", "start_ms": 1000, "end_ms": 1500})
                report["hall_card_sources"] = _source_ids(hall_card)
                if status != 200 or hall_card["basis"] != "edition" \
                        or hall_card["edition_id"] != "E2" \
                        or report["hall_card_sources"] != ["T2"]:
                    raise RuntimeError(f"hall new card should follow E2: {status} {hall_card!r}")

    expected = {
        "switch_first": {"switch_id": "W1", "status": "pending"},
        "c1_pending": {"book_id": "B1", "card_id": "C1", "status": "pending"},
        "c2_basis": "agreement", "c2_sources": ["T2"], "c3_basis": "agreement",
        "switch_resume": {"switch_id": "W1", "status": "effective", "edition_id": "E2"},
        "c1_basis": "edition", "c1_edition": "E2", "c1_sources": ["T3", "T2"],
        "tour_query_after": {"switch_id": "W1", "status": "effective", "edition_id": "E2"},
        "hall_card_sources": ["T2"],
    }
    actual = {
        "switch_first": report["switch_first"],
        "c1_pending": report["c1_pending"],
        "c2_basis": report["c2"]["basis"],
        "c2_sources": report["c2_sources"],
        "c3_basis": report["c3"]["basis"],
        "switch_resume": report["switch_resume"],
        "c1_basis": report["c1_after"]["basis"],
        "c1_edition": report["c1_after"]["edition_id"],
        "c1_sources": report["c1_sources"],
        "tour_query_after": report["tour_query_after"],
        "hall_card_sources": report["hall_card_sources"],
    }
    emit_scenario(
        "reading-switch-workday",
        {"book_id": "B1", "switch_id": "W1", "proof_id": "P2",
         "links": ["cut handoff response", "disconnect verify direction"],
         "restart": "tour"},
        expected, actual,
        {"c2_kept": True, "c2_replay_after_restart": True},
        {"c2_kept": report["c2_after_recovery"] == report["c2"],
         "c2_replay_after_restart": report["c2_replay_after_restart"]},
        ["reading/bookstore.py", "reading/server.py", "reading/handoff.py",
         "examples/switch_lab.py"],
        "Pending windows compare both drafts; identical tide segment is an "
        "agreement card; recovery binds every new card to the unique E2 draft.",
    )
    return report


def serve(database, port):
    station = StationConfig.from_env()
    with make_server(database, port, station=station) as server:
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
        run_switch_lab()
    elif not 0 <= args.port <= 65535:
        service.error("--port must be between 0 and 65535")
    elif args.db is not None:
        serve(args.db, args.port)
    else:
        with TemporaryDirectory() as directory:
            serve(Path(directory) / "archive.sqlite", args.port)


if __name__ == "__main__":
    main()
