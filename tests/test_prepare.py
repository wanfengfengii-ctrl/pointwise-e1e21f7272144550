from tests.support import ArchiveTestCase, LEFT, RIGHT, segment


class PrepareTests(ArchiveTestCase):
    def test_register_and_submit(self):
        self.prepare()
        submission = self.submit_full()
        self.assertEqual(submission, 'S1')
        self.assertEqual(self.sql('SELECT recording_id, duration_ms FROM recordings'), [('R', '2000')])
        self.assertEqual(self.sql('SELECT manuscript_id, status FROM submissions'), [('M', 'pending')])
        self.assertEqual(self.sql('SELECT current_submission_number FROM manuscripts'), [(1,)])
        rows = self.sql('''SELECT t.position, t.transcript_id, r.contribution_id, p.start_ms, p.end_ms, t.text
            FROM submitted_texts AS t JOIN transcripts AS r USING (transcript_id)
            JOIN passages AS p ON p.number = t.passage_number ORDER BY t.position''')
        self.assertEqual(rows, [(0, 'T2', '乙', '1000', '2000', RIGHT),
                                (1, 'T1', '甲', '0', '1000', LEFT)])

    def test_reject_out_of_bounds(self):
        self.post('/recordings', {'recording_id': 'R', 'duration_ms': 2000})
        self.transcript('T', 1000, 2001, RIGHT, status=422)
        self.assertEqual(self.sql('SELECT transcript_id FROM transcripts'), [])
        self.assertEqual(self.transcript('T', 1000, 2000, RIGHT), {'transcript_id': 'T'})
        self.assertEqual(self.sql('SELECT end_ms FROM transcripts'), [('2000',)])

    def test_recording_replay(self):
        registration = {'recording_id': 'R', 'duration_ms': 2000}
        first = self.post('/recordings', registration)
        self.assertEqual(self.post('/recordings', registration), first)
        self.post('/recordings', dict(registration, duration_ms=2001), 409)
        self.transcript('T', 1000, 2001, RIGHT, status=422)
        self.assertEqual(self.sql('SELECT duration_ms FROM recordings'), [('2000',)])

    def test_transcript_replay(self):
        self.prepare()
        self.assertEqual(self.transcript('T1', 0, 1000, LEFT), {'transcript_id': 'T1'})
        self.transcript('T1', 0, 1000, LEFT, contribution='乙', status=409)
        proof = self.approve(self.submit_full())
        self.publish('L1', proof)
        first = self.get('/editions/current')['segments'][0]['citation']
        self.assertEqual(first, dict(transcript_id='T1', recording_id='R', contribution_id='甲',
                                     start_ms=0, end_ms=1000))

    def test_manuscript_window(self):
        self.prepare()
        self.post('/manuscripts', {'manuscript_id': 'inner', 'recording_id': 'R',
                                   'start_ms': 500, 'end_ms': 1500})
        self.submit(segment(500, 1000, 'T1', LEFT), segment(400, 500, 'T1', LEFT),
                    manuscript='inner', status=422)
        self.assertEqual(self.sql('SELECT number FROM submissions'), [])
        self.assertEqual(self.sql('SELECT number FROM passages'), [])
        legal = self.submit(segment(500, 1000, 'T1', LEFT), segment(1000, 1500, 'T2', RIGHT),
                            manuscript='inner')
        self.assertEqual(self.approve(legal), 'P1')

    def test_unknown_objects_leave_previous_submission_intact(self):
        self.transcript('T0', 0, 1000, LEFT, status=404)
        self.prepare()
        self.submit_full()
        self.submit(segment(0, 1000, 'T1', LEFT), manuscript='unknown', status=404)
        self.submit(segment(0, 900, 'T1', LEFT), segment(900, 2000, 'unknown', RIGHT), status=404)
        self.assertEqual(self.sql('SELECT number FROM submissions'), [(1,)])
        self.assertEqual(self.sql('SELECT current_submission_number FROM manuscripts'), [(1,)])
        self.assertEqual(self.sql('SELECT count(*) FROM passages'), [(2,)])
        self.assertEqual(self.sql('SELECT count(*) FROM submitted_texts'), [(2,)])

    def test_integer_times_and_verbatim_text(self):
        for value in (True, 2000.0, None, 0):
            with self.subTest(value=value):
                self.post('/recordings', {'recording_id': 'bad', 'duration_ms': value}, 422)
        self.post('/recordings', {'recording_id': 'bad'}, 422)
        self.prepare()
        for value in (False, 1000.0, None):
            with self.subTest(value=value):
                self.transcript('bad', 0, value, '', status=422)
        for value in (None, 12):
            self.transcript('bad', 0, 1000, value, status=422)
        self.post('/transcripts', dict(transcript_id='bad', recording_id='R', contribution_id='甲',
                                       start_ms=0, end_ms=1000), 422)
        self.transcript('empty', 0, 1000, '')
        self.assertEqual(self.sql("SELECT text FROM transcripts WHERE transcript_id = 'empty'"), [('',)])
        self.transcript('spaces', 1000, 2000, ' 原文\n ', contribution='乙')
        proof = self.approve(self.submit(segment(0, 1000, 'empty', ''),
                                         segment(1000, 2000, 'spaces', ' 校对\n ')))
        self.publish('L1', proof)
        self.assertEqual(self.get('/editions/current')['text'], '\n 校对\n ')

    def test_large_integer_time_round_trip(self):
        end = 2 ** 80
        self.post('/recordings', {'recording_id': 'R', 'duration_ms': end})
        self.transcript('T1', end - 2, end, LEFT)
        self.post('/manuscripts', {'manuscript_id': 'M', 'recording_id': 'R',
                                   'start_ms': end - 2, 'end_ms': end})
        proof = self.approve(self.submit(segment(end - 2, end, 'T1', LEFT)))
        self.publish('L1', proof)
        result = self.get(f'/editions/current?start_ms={end - 1}&end_ms={end}')
        self.assertEqual(result['segments'][0]['start_ms'], end - 2)
        self.assertEqual(result['segments'][0]['citation']['end_ms'], end)
