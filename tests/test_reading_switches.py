"""Tests for the reading-book switch flow and location cards.

The single-desk cases pin the HTTP contract (status codes, exact bodies,
replay and conflict rules).  The two-desk case drives the documented workday
through the same loopback link harness used by ``examples.switch_lab``:
a cut handoff answer, a disconnected verification direction, a touring-desk
restart and the final 核回.
"""

from contextlib import closing
from http.client import HTTPConnection, RemoteDisconnected
import json
import sqlite3
import tempfile
from pathlib import Path
from unittest import TestCase

from examples.switch_lab import prepare_desks, running_link, run_switch_lab
from reading.handoff import HANDOFF_PATH
from reading.station import StationConfig
from tests.support import (
    ArchiveTestCase,
    LEFT,
    RIGHT,
    LocalArchive,
    segment,
)


NEW_LEFT = '石阶通向旧渡口。'


class SwitchCardContractTests(ArchiveTestCase):
    def publish_v1(self):
        self.prepare()
        proof = self.approve(self.submit_full())
        edition_id = self.publish('L1', proof)['edition_id']
        return proof, self.get(f'/editions/{edition_id}')

    def approve_new_left(self, text=NEW_LEFT, *, source='T3', contribution='丙',
                         left_window=(0, 1000)):
        start, end = left_window
        self.transcript(source, start, end, text, contribution=contribution)
        submission = self.submit(
            segment(start, end, source, text),
            segment(1000, 2000, 'T2', RIGHT),
        )
        return self.approve(submission)

    def test_cards_on_fixed_edition_before_any_switch(self):
        _, reading = self.publish_v1()
        card = self.post('/reading-cards', {'book_id': 'B1', 'card_id': 'C-full'})
        self.assertEqual(set(card), {'book_id', 'card_id', 'basis', 'edition_id',
                                     'segments', 'text'})
        self.assertEqual((card['book_id'], card['card_id'], card['basis'],
                          card['edition_id']), ('B1', 'C-full', 'edition', 'E1'))
        self.assertEqual([s['citation']['transcript_id'] for s in card['segments']],
                         ['T1', 'T2'])
        self.assertEqual(card['text'], LEFT + '\n' + RIGHT)
        self.assertEqual(card['segments'][0]['citation'],
                         dict(transcript_id='T1', recording_id='R', contribution_id='甲',
                               start_ms=0, end_ms=1000))
        # The card segments carry only the card wire fields (no internal ids).
        self.assertEqual(set(card['segments'][0]),
                         {'start_ms', 'end_ms', 'text', 'citation'})

        tide = self.post('/reading-cards',
                         {'book_id': 'B1', 'card_id': 'C-tide',
                          'start_ms': 1000, 'end_ms': 1500})
        self.assertEqual(tide['basis'], 'edition')
        self.assertEqual(tide['edition_id'], 'E1')
        self.assertEqual([(s['start_ms'], s['end_ms']) for s in tide['segments']],
                         [(1000, 2000)])
        self.assertEqual(tide['segments'][0]['citation']['transcript_id'], 'T2')

        empty = self.post('/reading-cards',
                          {'book_id': 'B1', 'card_id': 'C-empty',
                           'start_ms': 2000, 'end_ms': 2500})
        self.assertEqual((empty['basis'], empty['edition_id'], empty['segments'],
                          empty['text']), ('edition', 'E1', [], ''))
        # The ordinary readback is unchanged and still serves the same draft.
        self.assertEqual(self.get('/editions/current')['edition_id'], reading['edition_id'])

    def test_card_window_and_field_validation(self):
        self.publish_v1()
        bad_bodies = [
            {'book_id': 'B1', 'card_id': 'CX', 'start_ms': 1},
            {'book_id': 'B1', 'card_id': 'CX', 'end_ms': 2},
            {'book_id': 'B1', 'card_id': 'CX', 'start_ms': '1', 'end_ms': 2},
            {'book_id': 'B1', 'card_id': 'CX', 'start_ms': 1.0, 'end_ms': 2},
            {'book_id': 'B1', 'card_id': 'CX', 'start_ms': None, 'end_ms': 2},
            {'book_id': 'B1', 'card_id': 'CX', 'start_ms': True, 'end_ms': 2},
            {'book_id': 'B1', 'card_id': 'CX', 'start_ms': 2, 'end_ms': 1},
            {'book_id': 'B1', 'card_id': 'CX', 'start_ms': 0, 'end_ms': 0},
            {'book_id': 'B1', 'card_id': 'CX', 'start_ms': -1, 'end_ms': 2},
            {'book_id': 1, 'card_id': 'CX'},
            {'book_id': 'B1', 'card_id': None},
            {'book_id': 'B1', 'card_id': '  '},
            {'book_id': '   ', 'card_id': 'CX'},
        ]
        for body in bad_bodies:
            with self.subTest(body=body):
                self.post('/reading-cards', body, 422)
        # No successful card number was occupied by the rejected requests.
        self.assertEqual(self.sql('SELECT count(*) FROM reading_cards'), [(0,)])

    def test_card_same_number_same_params_replays_exactly(self):
        self.publish_v1()
        body = {'book_id': 'B1', 'card_id': 'C2', 'start_ms': 1000, 'end_ms': 1500}
        first = self.post('/reading-cards', body)
        second = self.post('/reading-cards', body)
        self.assertEqual(second, first)
        self.assertEqual(self.sql('SELECT count(*) FROM reading_cards'), [(1,)])
        # Changed window on the same card number -> 409, stored card untouched.
        conflict = self.post('/reading-cards',
                             {'book_id': 'B1', 'card_id': 'C2',
                              'start_ms': 1000, 'end_ms': 1600}, 409)
        self.assertIn('error', conflict)
        # Changed book parameter -> 409 as well.
        self.post('/reading-cards',
                  {'book_id': 'B2', 'card_id': 'C2', 'start_ms': 1000, 'end_ms': 1500}, 409)
        replay = self.post('/reading-cards', body)
        self.assertEqual(replay, first)

    def test_switch_standalone_lifecycle_conflicts_and_query(self):
        _, v1 = self.publish_v1()
        p2 = self.approve_new_left()
        switch_body = {'book_id': 'B1', 'switch_id': 'W1', 'proof_id': p2}

        accepted = self.post('/reading-switches', switch_body)
        self.assertEqual(accepted, {'switch_id': 'W1', 'status': 'effective',
                                    'edition_id': 'E2'})
        self.assertEqual(self.get('/reading-switches/W1'), accepted)
        self.get('/reading-switches/W9', 404)
        # Same id and parameters resume / re-fetch the same official result.
        self.assertEqual(self.post('/reading-switches', switch_body), accepted)
        # Same switch id with changed parameters -> 409.
        self.post('/reading-switches',
                  {'book_id': 'B1', 'switch_id': 'W1', 'proof_id': 'P1'}, 409)
        # A second switch number for the same book -> 409 (book switches once).
        self.post('/reading-switches',
                  {'book_id': 'B1', 'switch_id': 'W2', 'proof_id': p2}, 409)
        # Unknown proof for a fresh book/switch -> 404.
        self.post('/reading-switches',
                  {'book_id': 'B9', 'switch_id': 'WX', 'proof_id': 'P999'}, 404)
        # Invalid business fields -> 422.
        for bad in [
            {'book_id': '', 'switch_id': 'W3', 'proof_id': p2},
            {'book_id': 'B1', 'switch_id': '  ', 'proof_id': p2},
            {'book_id': 'B1', 'switch_id': 'W3', 'proof_id': None},
            {'book_id': 7, 'switch_id': 'W3', 'proof_id': p2},
        ]:
            with self.subTest(bad=bad):
                self.post('/reading-switches', bad, 422)

        # The authority desk now issues cards on the confirmed E2 draft.
        card = self.post('/reading-cards',
                         {'book_id': 'B1', 'card_id': 'C1',
                          'start_ms': 999, 'end_ms': 1001})
        self.assertEqual((card['basis'], card['edition_id']), ('edition', 'E2'))
        self.assertEqual([s['citation']['transcript_id'] for s in card['segments']],
                         ['T3', 'T2'])
        self.assertEqual(card['text'], NEW_LEFT + '\n' + RIGHT)

        # Restart persists the switch query and the issued card.
        self.archive.restart()
        self.assertEqual(self.get('/reading-switches/W1'), accepted)
        replayed = self.post('/reading-cards',
                             {'book_id': 'B1', 'card_id': 'C1',
                              'start_ms': 999, 'end_ms': 1001})
        self.assertEqual(replayed, card)
        # Ordinary current pointer stays on E1: book switch is separate.
        self.assertEqual(self.get('/editions/current')['edition_id'], v1['edition_id'])

    def test_switch_requires_same_recording_and_window(self):
        self.publish_v1()
        # A valid approved proof on a different recording, same [0,2000) window.
        self.post('/recordings', {'recording_id': 'R2', 'duration_ms': 2000})
        self.transcript('T4', 0, 1000, '另一条录音的左段。', contribution='丁',
                        recording='R2')
        self.transcript('T5', 1000, 2000, RIGHT, contribution='乙', recording='R2')
        self.post('/manuscripts', {'manuscript_id': 'M2', 'recording_id': 'R2',
                                   'start_ms': 0, 'end_ms': 2000})
        other_recording = self.approve(self.submit(
            segment(0, 1000, 'T4', '另一条录音的左段。'),
            segment(1000, 2000, 'T5', RIGHT), manuscript='M2'))
        self.post('/reading-switches',
                  {'book_id': 'B1', 'switch_id': 'WR', 'proof_id': other_recording}, 422)
        self.get('/reading-switches/WR', 404)

        # A valid approved proof inside the same recording but a shorter window.
        self.post('/manuscripts', {'manuscript_id': 'M3', 'recording_id': 'R',
                                   'start_ms': 500, 'end_ms': 1500})
        shorter = self.approve(self.submit(
            segment(500, 1000, 'T1', LEFT),
            segment(1000, 1500, 'T2', RIGHT), manuscript='M3'))
        self.post('/reading-switches',
                  {'book_id': 'B1', 'switch_id': 'WW', 'proof_id': shorter}, 422)
        self.get('/reading-switches/WW', 404)
        self.assertEqual(self.sql('SELECT count(*) FROM reading_switch_records'), [(0,)])

    def test_pending_agreement_and_divergence_with_unreachable_peer(self):
        """A desk holding E1 plus an unconfirmed E2 compares the two drafts."""
        with tempfile.TemporaryDirectory() as directory:
            archive = LocalArchive(Path(directory) / 'pending.sqlite',
                                   station=StationConfig('B1', 'E1',
                                                        'http://127.0.0.1:1'))
            archive.__enter__()
            try:
                def call(method, path, body=None):
                    return archive.call(method, path, body)

                # V1 fixed draft on this desk.
                call('POST', '/recordings', {'recording_id': 'R', 'duration_ms': 2000})
                call('POST', '/transcripts', {'transcript_id': 'T1', 'recording_id': 'R',
                                              'contribution_id': '甲', 'start_ms': 0,
                                              'end_ms': 1000, 'text': LEFT})
                call('POST', '/transcripts', {'transcript_id': 'T2', 'recording_id': 'R',
                                              'contribution_id': '乙', 'start_ms': 1000,
                                              'end_ms': 2000, 'text': RIGHT})
                call('POST', '/manuscripts', {'manuscript_id': 'M', 'recording_id': 'R',
                                              'start_ms': 0, 'end_ms': 2000})
                s1 = call('POST', '/manuscripts/M/submissions', {'segments': [
                    segment(1000, 2000, 'T2', RIGHT), segment(0, 1000, 'T1', LEFT)]})[1]['submission_id']
                p1 = call('POST', f'/submissions/{s1}/review',
                          {'decision': 'approve'})[1]['proof_id']
                call('POST', '/editions', {'request_id': 'L1', 'proof_id': p1})

                # New draft: same timecodes and even the same left text, but a
                # different named source T4 -> the citations do not agree.
                call('POST', '/transcripts', {'transcript_id': 'T4', 'recording_id': 'R',
                                              'contribution_id': '丙', 'start_ms': 0,
                                              'end_ms': 1000, 'text': LEFT})
                s2 = call('POST', '/manuscripts/M/submissions', {'segments': [
                    segment(0, 1000, 'T4', LEFT), segment(1000, 2000, 'T2', RIGHT)]})[1]['submission_id']
                p2 = call('POST', f'/submissions/{s2}/review',
                          {'decision': 'approve'})[1]['proof_id']

                # The peer is unreachable, so the switch stays pending.
                status, switch = call('POST', '/reading-switches',
                                      {'book_id': 'B1', 'switch_id': 'W1', 'proof_id': p2})
                self.assertEqual(status, 202)
                self.assertEqual(switch, {'switch_id': 'W1', 'status': 'pending'})
                status, query = call('GET', '/reading-switches/W1')
                self.assertEqual((status, query), (202, {'switch_id': 'W1',
                                                          'status': 'pending'}))

                # Left window: text/timecodes equal but named source differs -> 202.
                status, left = call('POST', '/reading-cards',
                                    {'book_id': 'B1', 'card_id': 'CL',
                                     'start_ms': 0, 'end_ms': 1000})
                self.assertEqual((status, left), (202, {'book_id': 'B1', 'card_id': 'CL',
                                                        'status': 'pending'}))
                # Cross-seam and full text also differ somewhere -> 202.
                for card_id, window in [('CC', (999, 1001)), ('CF', None)]:
                    body = {'book_id': 'B1', 'card_id': card_id}
                    if window is not None:
                        body.update(start_ms=window[0], end_ms=window[1])
                    status, response = call('POST', '/reading-cards', body)
                    self.assertEqual(status, 202, response)
                    self.assertEqual(response['status'], 'pending')

                # The unchanged tide segment is identical in both drafts.
                status, tide = call('POST', '/reading-cards',
                                    {'book_id': 'B1', 'card_id': 'C2',
                                     'start_ms': 1000, 'end_ms': 1500})
                self.assertEqual(status, 200)
                self.assertEqual(tide['basis'], 'agreement')
                self.assertIsNone(tide['edition_id'])
                self.assertEqual(len(tide['segments']), 1)
                self.assertEqual(tide['segments'][0]['citation']['transcript_id'], 'T2')

                # No intersecting segment -> empty agreement card.
                status, empty = call('POST', '/reading-cards',
                                     {'book_id': 'B1', 'card_id': 'C3',
                                      'start_ms': 2000, 'end_ms': 2500})
                self.assertEqual(status, 200)
                self.assertEqual((empty['basis'], empty['edition_id'],
                                  empty['segments'], empty['text']),
                                 ('agreement', None, [], ''))
                # Pending 202 cards never occupy a successful card number.
                with closing(sqlite3.connect(archive.database)) as db, db:
                    card_count = db.execute(
                        'SELECT count(*) FROM reading_cards').fetchone()[0]
                self.assertEqual(card_count, 2)
                # The issued agreement card replays identically.
                status, replay = call('POST', '/reading-cards',
                                      {'book_id': 'B1', 'card_id': 'C2',
                                       'start_ms': 1000, 'end_ms': 1500})
                self.assertEqual(status, 200)
                self.assertEqual(replay, tide)
            finally:
                archive.__exit__()


class TwoDeskWorkdayTests(TestCase):
    def test_documented_workday_with_cuts_restart_and_recovery(self):
        report = run_switch_lab()
        self.assertTrue(report['switch_first_status'] == 202)
        self.assertEqual(report['c1_pending'],
                         {'book_id': 'B1', 'card_id': 'C1', 'status': 'pending'})
        self.assertEqual(report['c2']['basis'], 'agreement')
        self.assertIsNone(report['c2']['edition_id'])
        self.assertEqual(report['c2_sources'], ['T2'])
        self.assertEqual(report['c3'], {'basis': 'agreement', 'edition_id': None,
                                         'segments': [], 'text': ''})
        self.assertTrue(report['c2_replay_after_restart'])
        self.assertEqual(report['switch_resume'],
                         {'switch_id': 'W1', 'status': 'effective', 'edition_id': 'E2'})
        self.assertEqual(report['c1_after']['basis'], 'edition')
        self.assertEqual(report['c1_after']['edition_id'], 'E2')
        self.assertEqual(report['c1_sources'], ['T3', 'T2'])
        self.assertEqual(report['c2_after_recovery'], report['c2'])
        self.assertEqual(report['tour_query_after'],
                         {'switch_id': 'W1', 'status': 'effective', 'edition_id': 'E2'})
        self.assertEqual(report['hall_card_sources'], ['T2'])


class LinkHarnessSelfCheck(TestCase):
    """The shipped helpers must expose the cut path used by the lab."""

    def test_handOff_path_is_route(self):
        self.assertEqual(HANDOFF_PATH, '/internal/reading-handoff')

    def test_prepare_desks_reaches_p2_only_on_hall(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)

            def scalar(database, statement):
                with closing(sqlite3.connect(database)) as db, db:
                    return db.execute(statement).fetchall()

            with LocalArchive(base / 'hall.sqlite') as hall, \
                    LocalArchive(base / 'tour.sqlite') as tour:
                prepare_desks(hall, tour)
                self.assertEqual(scalar(hall.database, 'SELECT count(*) FROM proofs'), [(2,)])
                self.assertEqual(scalar(tour.database, 'SELECT count(*) FROM proofs'), [(1,)])
                self.assertEqual(
                    scalar(hall.database, 'SELECT number FROM editions ORDER BY number'), [(1,)])
                self.assertEqual(
                    scalar(tour.database, 'SELECT number FROM editions ORDER BY number'), [(1,)])
                with running_link(hall.server.server_port) as link:
                    link.cut_after_response('POST', HANDOFF_PATH)
                    self.assertEqual(link.cut, ('POST', HANDOFF_PATH))


def prepare_v1_and_new_left(archive):
    """Build the V1 fixed draft (E1) plus the approved 老码头->旧渡口 proof."""
    def call(method, path, body=None):
        status, response = archive.call(method, path, body)
        return status, response

    assert call('POST', '/recordings', {'recording_id': 'R', 'duration_ms': 2000})[0] == 200
    call('POST', '/transcripts', {'transcript_id': 'T1', 'recording_id': 'R',
                                  'contribution_id': '甲', 'start_ms': 0, 'end_ms': 1000,
                                  'text': LEFT})
    call('POST', '/transcripts', {'transcript_id': 'T2', 'recording_id': 'R',
                                  'contribution_id': '乙', 'start_ms': 1000, 'end_ms': 2000,
                                  'text': RIGHT})
    call('POST', '/manuscripts', {'manuscript_id': 'M', 'recording_id': 'R',
                                  'start_ms': 0, 'end_ms': 2000})
    s1 = call('POST', '/manuscripts/M/submissions', {'segments': [
        segment(1000, 2000, 'T2', RIGHT), segment(0, 1000, 'T1', LEFT)]})[1]['submission_id']
    p1 = call('POST', f'/submissions/{s1}/review', {'decision': 'approve'})[1]['proof_id']
    assert call('POST', '/editions', {'request_id': 'L1', 'proof_id': p1})[0] == 200

    call('POST', '/transcripts', {'transcript_id': 'T3', 'recording_id': 'R',
                                  'contribution_id': '丙', 'start_ms': 0, 'end_ms': 1000,
                                  'text': NEW_LEFT})
    s4 = call('POST', '/manuscripts/M/submissions', {'segments': [
        segment(0, 1000, 'T3', NEW_LEFT), segment(1000, 2000, 'T2', RIGHT)]})[1]['submission_id']
    p2 = call('POST', f'/submissions/{s4}/review', {'decision': 'approve'})[1]['proof_id']
    return p1, p2


class ConnectedTwoDeskTests(TestCase):
    def test_connected_handoff_and_verification_resolve_cards(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            with LocalArchive(base / 'hall.sqlite') as hall, \
                    LocalArchive(base / 'tour.sqlite') as tour:
                hall.server.station = StationConfig(
                    'B1', 'E1', f'http://127.0.0.1:{tour.server.server_port}')
                tour.server.station = StationConfig(
                    'B1', 'E1', f'http://127.0.0.1:{hall.server.server_port}')
                prepare_desks(hall, tour)

                status, switch = hall.call(
                    'POST', '/reading-switches',
                    {'book_id': 'B1', 'switch_id': 'W1', 'proof_id': 'P2'})
                self.assertEqual((status, switch),
                                 (200, {'switch_id': 'W1', 'status': 'effective',
                                        'edition_id': 'E2'}))

                # The tour received the candidate; its first card verifies with
                # the hall and is issued on the confirmed official draft.
                status, tide = tour.call(
                    'POST', '/reading-cards',
                    {'book_id': 'B1', 'card_id': 'C2', 'start_ms': 1000, 'end_ms': 1500})
                self.assertEqual(status, 200)
                self.assertEqual((tide['basis'], tide['edition_id']), ('edition', 'E2'))
                self.assertEqual([s['citation']['transcript_id'] for s in tide['segments']],
                                 ['T2'])

                status, seam = tour.call(
                    'POST', '/reading-cards',
                    {'book_id': 'B1', 'card_id': 'C1', 'start_ms': 999, 'end_ms': 1001})
                self.assertEqual(status, 200)
                self.assertEqual((seam['basis'], seam['edition_id']), ('edition', 'E2'))
                self.assertEqual([s['citation']['transcript_id'] for s in seam['segments']],
                                 ['T3', 'T2'])

                status, query = tour.call('GET', '/reading-switches/W1')
                self.assertEqual((status, query),
                                 (200, {'switch_id': 'W1', 'status': 'effective',
                                        'edition_id': 'E2'}))

                # The book switch never moves the ordinary release current or
                # edition tables on either independent database.
                for archive in (hall, tour):
                    with closing(sqlite3.connect(archive.database)) as db, db:
                        editions = db.execute('SELECT number FROM editions ORDER BY number').fetchall()
                        current = db.execute('SELECT edition_number FROM current_edition').fetchone()
                    self.assertEqual(editions, [(1,)])
                    self.assertEqual(current[0], 1)


class LostSwitchAnswerTests(TestCase):
    def test_dropped_public_answer_is_recovered_by_same_params_replay(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / 'cut.sqlite'
            with LocalArchive(database) as archive, \
                    running_link(archive.server.server_port) as link:
                _p1, p2 = prepare_v1_and_new_left(archive)

                link.cut_after_response('POST', '/reading-switches')
                with closing(HTTPConnection('127.0.0.1', link.server_port, timeout=5)) as client:
                    client.request('POST', '/reading-switches',
                                   json.dumps({'book_id': 'B1', 'switch_id': 'W1',
                                               'proof_id': p2}),
                                   {'Content-Type': 'application/json'})
                    try:
                        client.getresponse()
                        self.fail('the cut link should drop the switch response')
                    except RemoteDisconnected:
                        self.assertEqual(link.dropped_status, 200)

                # The authority committed the effective result before the drop.
                status, query = archive.call('GET', '/reading-switches/W1')
                self.assertEqual((status, query),
                                 (200, {'switch_id': 'W1', 'status': 'effective',
                                        'edition_id': 'E2'}))

                link.connect(archive.server.server_port)
                status, replay = archive.call(
                    'POST', '/reading-switches',
                    {'book_id': 'B1', 'switch_id': 'W1', 'proof_id': p2})
                self.assertEqual(status, 200)
                self.assertEqual(replay, query)
                with closing(sqlite3.connect(database)) as db, db:
                    switch_count = db.execute(
                        'SELECT count(*) FROM reading_switch_records').fetchone()[0]
                self.assertEqual(switch_count, 1)
