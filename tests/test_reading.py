from tests.support import ArchiveTestCase, LEFT, RIGHT, emit_scenario


class ReadingTests(ArchiveTestCase):
    def test_order_and_window(self):
        self.prepare()
        submission = self.submit_full()
        self.assertEqual(self.sql('SELECT transcript_id FROM submitted_texts ORDER BY position'),
                         [('T2',), ('T1',)])
        self.publish('L1', self.approve(submission))
        reading = self.get('/editions/current')
        expected = {'windows': [[0, 1000], [1000, 2000]], 'text': LEFT + '\n' + RIGHT,
                    'sources': ['T1', 'T2']}
        actual = {'windows': [[item['start_ms'], item['end_ms']] for item in reading['segments']],
                  'text': reading['text'],
                  'sources': [item['citation']['transcript_id'] for item in reading['segments']]}
        self.assertEqual(actual, expected)
        selected = self.get('/editions/E1?start_ms=1000&end_ms=1500')
        self.assertEqual(selected['edition_id'], 'E1')
        self.assertEqual(selected['segments'], [reading['segments'][1]])
        downstream = {'text': selected['text'], 'citations': [p['citation'] for p in selected['segments']]}
        expected_window = {'text': RIGHT, 'citations': [dict(transcript_id='T2', recording_id='R',
                                                            contribution_id='乙', start_ms=1000, end_ms=2000)]}
        self.assertEqual(downstream, expected_window)
        emit_scenario('v5', {'submitted_windows': [[1000, 2000], [0, 1000]], 'query_window': [1000, 1500]},
                      expected, actual, expected_window, downstream,
                      ['publication/assemble.py', 'reading/windows.py', 'reading/citations.py',
                       'reading/routes.py'], 'The zero-start segment comes first and ends exactly at the query start.')
        opposite = self.get('/editions/E1?start_ms=500&end_ms=1000')
        self.assertEqual(opposite['segments'], [reading['segments'][0]])

    def test_empty_or_invalid_window(self):
        self.prepare()
        edition = self.publish('L1', self.approve(self.submit_full()))['edition_id']
        path = f'/editions/{edition}'
        result = self.get(path + '?start_ms=2000&end_ms=2500')
        self.assertEqual((result['edition_id'], result['segments'], result['text']), (edition, [], ''))
        for query in ('start_ms=1', 'end_ms=1', 'start_ms=&end_ms=1', 'start_ms=null&end_ms=1',
                      'start_ms=1000&end_ms=500', 'start_ms=0&end_ms=0', 'start_ms=-1&end_ms=1',
                      'start_ms=0.0&end_ms=1', 'start_ms=0&start_ms=1&end_ms=2'):
            with self.subTest(query=query):
                self.get(path + '?' + query, 422)

    def test_unknown_edition(self):
        self.get('/editions/current', 404)
        self.get('/editions/E1', 404)
        self.prepare()
        self.publish('L1', self.approve(self.submit_full()))
        self.get('/editions/E01', 404)
        self.get('/editions/E99', 404)
