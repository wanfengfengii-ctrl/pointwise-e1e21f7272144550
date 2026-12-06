from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from reading.server import make_server
from reading.station import StationConfig


LEFT = '石阶通着老码头。'
RIGHT = '跑船人等潮水。'


def segment(start_ms, end_ms, transcript_id, text):
    return dict(start_ms=start_ms, end_ms=end_ms, transcript_id=transcript_id, text=text)


def emit_scenario(case_id, inputs, expected, actual, downstream_expected, downstream_actual,
                  code_paths, oracle):
    event = dict(case_id=case_id, input=inputs, expected=expected, actual=actual,
                 downstream_expected=downstream_expected, downstream_actual=downstream_actual,
                 code_paths=code_paths, oracle=oracle)
    print('POINTWISE_SCENARIO ' + json.dumps(event, ensure_ascii=False), flush=True)


class LocalArchive:
    def __init__(self, database, station=None):
        self.database = database
        self.station: StationConfig | None = station
        self.server = None
        self.thread = None
        self.opener = build_opener(ProxyHandler({}))

    def __enter__(self):
        self.server = make_server(self.database, station=self.station)
        self.thread = Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.02})
        try:
            self.thread.start()
        except RuntimeError:
            self.server.server_close()
            raise
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()

    def restart(self):
        self.__exit__()
        self.__enter__()

    def call(self, method, path, payload=None):
        url = f'http://127.0.0.1:{self.server.server_port}{path}'
        data = None if payload is None else json.dumps(payload).encode('utf-8')
        request = Request(url, data=data, method=method, headers={'Content-Type': 'application/json'})
        try:
            response = self.opener.open(request, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            return response.status, json.load(response)


class ArchiveTestCase(TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.database = Path(directory) / 'archive.sqlite'
        self.archive = self.enterContext(LocalArchive(self.database))

    def sql(self, statement, args=()):
        with closing(sqlite3.connect(self.database)) as db, db:
            return db.execute(statement, args).fetchall()

    def post(self, path, body, status=200):
        actual, response = self.archive.call('POST', path, body)
        self.assertEqual(actual, status, response)
        return response

    def get(self, path, status=200):
        actual, response = self.archive.call('GET', path)
        self.assertEqual(actual, status, response)
        return response

    def transcript(self, transcript_id, start_ms, end_ms, text, *, contribution='甲',
                   recording='R', status=200):
        return self.post('/transcripts', dict(transcript_id=transcript_id, recording_id=recording,
                                             contribution_id=contribution, start_ms=start_ms,
                                             end_ms=end_ms, text=text), status)

    def prepare(self):
        self.post('/recordings', {'recording_id': 'R', 'duration_ms': 2000})
        self.transcript('T1', 0, 1000, LEFT)
        self.transcript('T2', 1000, 2000, RIGHT, contribution='乙')
        self.post('/manuscripts', {'manuscript_id': 'M', 'recording_id': 'R',
                                   'start_ms': 0, 'end_ms': 2000})

    def submit(self, *segments, manuscript='M', status=200):
        result = self.post(f'/manuscripts/{manuscript}/submissions', {'segments': list(segments)}, status)
        return result.get('submission_id')

    def submit_full(self, left=LEFT, *, source='T1'):
        return self.submit(segment(1000, 2000, 'T2', RIGHT), segment(0, 1000, source, left))

    def review(self, submission, decision='approve', *, reason=None, status=200):
        request = {'decision': decision}
        if reason is not None:
            request['reason'] = reason
        return self.post(f'/submissions/{submission}/review', request, status)

    def approve(self, submission):
        response = self.review(submission)
        self.assertEqual(response['status'], 'approved')
        self.assertIsInstance(response['proof_id'], str)
        return response['proof_id']

    def publish(self, request_id, proof_id, status=200):
        return self.post('/editions', {'request_id': request_id, 'proof_id': proof_id}, status)
