from reading.server import initialize_database
from tests.support import ArchiveTestCase, LEFT, RIGHT


class PublicationTests(ArchiveTestCase):
    def first_release(self):
        self.prepare()
        proof = self.approve(self.submit_full())
        self.assertEqual(self.publish('L1', proof), {'edition_id': 'E1'})
        return proof, self.get('/editions/current')

    def test_reject_unapproved(self):
        _, original = self.first_release()
        pending = self.submit_full('待审文字')
        self.publish('L2', pending, 409)
        self.assertEqual(self.get('/editions/current'), original)
        self.assertEqual(self.sql('SELECT number FROM editions'), [(1,)])
        self.assertEqual(self.sql('SELECT request_id FROM release_requests'), [('L1',)])
        self.assertEqual(self.publish('L2', self.approve(pending)), {'edition_id': 'E2'})

    def test_unknown_proof(self):
        _, original = self.first_release()
        self.publish('unknown', 'P404', 404)
        self.assertEqual(self.get('/editions/current'), original)
        self.assertEqual(self.sql('SELECT count(*) FROM editions'), [(1,)])
        self.assertEqual(self.sql('SELECT count(*) FROM release_requests'), [(1,)])

    def test_republish_and_read_old(self):
        _, original = self.first_release()
        self.transcript('T3', 0, 1000, '石阶通向旧渡口。', contribution='丙')
        returned = self.submit_full('待核文字', source='T3')
        self.review(returned, 'return', reason='核对旧渡口名称')
        second = self.approve(self.submit_full('石阶通向旧渡口。', source='T3'))
        self.assertEqual(self.publish('L2', second), {'edition_id': 'E2'})
        self.archive.restart()
        current = self.get('/editions/current')
        self.assertEqual(current['edition_id'], 'E2')
        self.assertEqual(current['text'], '石阶通向旧渡口。\n' + RIGHT)
        self.assertEqual(current['segments'][0]['citation']['transcript_id'], 'T3')
        old = self.get('/editions/E1')
        self.assertEqual(old, original)
        self.assertEqual(old['text'], LEFT + '\n' + RIGHT)
        self.assertEqual([s['citation']['transcript_id'] for s in old['segments']], ['T1', 'T2'])

    def test_release_replay(self):
        first, original = self.first_release()
        self.assertEqual(self.publish('L1', first), {'edition_id': 'E1'})
        second = self.approve(self.submit_full('普通更正'))
        self.assertEqual(self.publish('L2', second), {'edition_id': 'E2'})
        self.archive.restart()
        self.assertEqual(self.publish('L1', first), {'edition_id': 'E1'})
        self.publish('L1', second, 409)
        self.assertEqual(self.get('/editions/current')['edition_id'], 'E2')
        self.assertEqual(self.get('/editions/E1'), original)
        self.assertEqual(self.sql('SELECT number FROM editions ORDER BY number'), [(1,), (2,)])
        self.assertEqual(self.sql('SELECT request_id, proof_id FROM release_requests ORDER BY request_id'),
                         [('L1', first), ('L2', second)])

    def test_atomic_release(self):
        _, original = self.first_release()
        second = self.approve(self.submit_full('第二版'))
        self.sql('''CREATE TRIGGER reject_switch BEFORE UPDATE ON current_edition
            BEGIN SELECT RAISE(ABORT, 'test publication write failure'); END''')
        self.publish('L2', second, 500)
        self.assertEqual(self.get('/editions/current'), original)
        self.get('/editions/E2', 404)
        self.assertEqual(self.sql('SELECT number FROM editions'), [(1,)])
        self.assertEqual(self.sql('SELECT DISTINCT edition_number FROM edition_passages'), [(1,)])
        self.assertEqual(self.sql('SELECT request_id FROM release_requests'), [('L1',)])
        self.assertEqual(self.sql('SELECT edition_number FROM current_edition'), [(1,)])
        self.sql('DROP TRIGGER reject_switch')
        self.assertEqual(self.publish('L2', second), {'edition_id': 'E2'})
        self.archive.restart()
        self.assertEqual(self.get('/editions/current')['text'], '第二版\n' + RIGHT)
        self.assertEqual(self.publish('L2', second), {'edition_id': 'E2'})
        self.assertEqual(self.sql('SELECT count(*) FROM editions'), [(2,)])

    def test_repeat_initialize(self):
        _, old = self.first_release()
        second_submission = self.submit_full('第二份核准文字')
        second_proof = self.approve(second_submission)
        self.publish('L2', second_proof)
        current = self.get('/editions/current')
        for _ in range(2):
            initialize_database(self.database)
        self.archive.restart()
        self.assertEqual(self.sql('SELECT recording_id, duration_ms FROM recordings'), [('R', '2000')])
        self.assertEqual(self.sql('SELECT count(*) FROM transcripts'), [(2,)])
        self.assertEqual(self.sql('SELECT current_submission_number FROM manuscripts'), [(2,)])
        self.assertEqual(self.review(second_submission)['proof_id'], second_proof)
        self.assertEqual(self.get('/editions/current'), current)
        self.assertEqual(self.get('/editions/E1'), old)
