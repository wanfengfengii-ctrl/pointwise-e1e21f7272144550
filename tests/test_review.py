from tests.support import ArchiveTestCase, LEFT, RIGHT, emit_scenario, segment


class ReviewTests(ArchiveTestCase):
    def setUp(self):
        super().setUp()
        self.prepare()

    def test_gap_and_resubmit(self):
        wrong = [segment(1001, 2000, 'T2', RIGHT), segment(0, 1000, 'T1', LEFT)]
        old = self.submit(*wrong)
        result = self.review(old, status=422)
        actual = {key: result[key] for key in ('status', 'code', 'reason', 'proof_id')}
        expected = {'status': 'returned', 'code': 'coverage', 'reason': 'gap [1000,1001)', 'proof_id': None}
        self.assertEqual(actual, expected)
        self.assertEqual(self.sql('SELECT number FROM proofs'), [])
        self.assertEqual(self.sql('SELECT status FROM submissions'), [('returned',)])
        self.assertEqual(self.review(old, status=422), result)
        new = self.submit_full()
        self.assertNotEqual(new, old)
        self.publish('L1', self.approve(new))
        reading = self.get('/editions/current')
        downstream = {'windows': [[p['start_ms'], p['end_ms']] for p in reading['segments']],
                      'text': reading['text']}
        downstream_expected = {'windows': [[0, 1000], [1000, 2000]], 'text': LEFT + '\n' + RIGHT}
        self.assertEqual(downstream, downstream_expected)
        emit_scenario('v3', {'target': [0, 2000], 'submitted': wrong}, expected, actual,
                      downstream_expected, downstream,
                      ['review/coverage.py', 'review/decisions.py', 'publication/assemble.py',
                       'reading/routes.py'],
                      'The first input leaves millisecond 1000 uncovered. The corrected right segment begins at 1000.')

    def test_coverage_edges(self):
        cases = [(
            [(0, 1001), (1000, 2000)], 'overlap [1000,1001)'
        ), ([(1, 1000), (1000, 2000)], 'gap [0,1)'),
            ([(0, 1000), (1000, 1999)], 'gap [1999,2000)'),
            ([(0, 1000), (0, 1000), (1000, 2000)], 'overlap [0,1000)'),
            ([], 'gap [0,2000)')]
        for windows, reason in cases:
            with self.subTest(windows=windows):
                submission = self.submit(*(segment(start, end, 'T1', LEFT) for start, end in windows))
                result = self.review(submission, status=422)
                self.assertEqual(result['status'], 'returned')
                self.assertEqual(result['reason'], reason)
                self.assertIsNone(result['proof_id'])
        self.assertEqual(self.sql('SELECT count(*) FROM proofs'), [(0,)])
        self.assertEqual(self.approve(self.submit_full()), 'P1')

    def test_submission_snapshot(self):
        first = self.submit_full('首轮核订')
        second = self.submit(segment(0, 1000, 'T1', '次轮核订'), segment(1001, 2000, 'T2', RIGHT))
        proof = self.approve(first)
        self.assertEqual(self.review(second, status=422)['reason'], 'gap [1000,1001)')
        self.publish('L1', proof)
        self.assertEqual(self.get('/editions/current')['text'], '首轮核订\n' + RIGHT)
        self.assertEqual(self.sql('SELECT submission_number FROM proofs'), [(1,)])

    def test_reject_other_recording(self):
        self.post('/recordings', {'recording_id': 'other', 'duration_ms': 2000})
        self.transcript('foreign', 0, 1000, LEFT, recording='other')
        submission = self.submit_full(source='foreign')
        result = self.review(submission, status=422)
        self.assertEqual(result['code'], 'provenance')
        self.assertIn('transcript foreign', result['reason'])
        self.assertIsNone(result['proof_id'])
        self.assertEqual(self.sql('SELECT number FROM proofs'), [])
        self.assertEqual(self.approve(self.submit_full()), 'P1')

    def test_same_recording_sources(self):
        self.transcript('same-words', 0, 1000, LEFT, contribution='丙')
        submission = self.submit_full(source='same-words')
        proof = self.approve(submission)
        self.assertEqual(self.sql('SELECT transcript_id, contribution_id FROM proof_passages ORDER BY position'),
                         [('T2', '乙'), ('same-words', '丙')])
        self.publish('L1', proof)
        left, right = self.get('/editions/current')['segments']
        self.assertEqual((left['citation']['transcript_id'], right['citation']['transcript_id']),
                         ('same-words', 'T2'))

    def test_return_resubmit(self):
        old = self.submit_full('未核地名')
        result = self.review(old, 'return', reason='核对地名')
        self.assertEqual(result, dict(submission_id=old, status='returned', reason='核对地名',
                                      proof_id=None, code=None))
        current = self.submit_full('已核地名')
        self.assertNotEqual(old, current)
        self.assertEqual(self.approve(current), 'P1')
        self.assertEqual(self.review(old), result)
        self.assertEqual(self.sql('SELECT status FROM submissions ORDER BY number'),
                         [('returned',), ('approved',)])
        self.assertEqual(self.sql('''SELECT text FROM submitted_texts
            WHERE position = 1 ORDER BY submission_number'''), [('未核地名',), ('已核地名',)])

    def test_approved_new_submission(self):
        first = self.approve(self.submit_full())
        second = self.approve(self.submit_full('更正后的左段'))
        self.publish('L1', first)
        self.publish('L2', second)
        old = self.get('/editions/E1')['segments'][0]
        new = self.get('/editions/E2')['segments'][0]
        self.assertEqual((old['text'], new['text']), (LEFT, '更正后的左段'))
        self.assertEqual(old['passage_id'], new['passage_id'])
        self.assertNotEqual(old['text_id'], new['text_id'])

    def test_proof_replay(self):
        submission = self.submit_full()
        first = self.review(submission)
        self.submit_full('待审核的新文字')
        self.assertEqual(self.review(submission), first)
        self.assertEqual(self.sql('SELECT number, submission_number FROM proofs'), [(1, 1)])
        self.publish('L1', first['proof_id'])
        self.assertEqual(self.get('/editions/current')['text'], LEFT + '\n' + RIGHT)

    def test_failed_approval_write_leaves_pending(self):
        submission = self.submit_full()
        self.sql('''CREATE TRIGGER reject_review BEFORE UPDATE OF status ON submissions
            BEGIN SELECT RAISE(ABORT, 'test approval write failure'); END''')
        self.review(submission, status=500)
        self.assertEqual(self.sql('SELECT status FROM submissions'), [('pending',)])
        self.assertEqual(self.sql('SELECT number FROM proofs'), [])
        self.assertEqual(self.sql('SELECT proof_number FROM proof_passages'), [])
        self.assertEqual(self.sql('SELECT submission_number FROM review_decisions'), [])
        self.sql('DROP TRIGGER reject_review')
        self.assertEqual(self.approve(submission), 'P1')
        self.review('S404', status=404)
