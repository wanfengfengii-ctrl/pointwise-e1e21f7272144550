import json
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.support import LocalArchive, emit_scenario


def _send(archive, requests):
    responses = {}
    for name, method, path, body, expected_status, expected_fields in requests:
        status, response = archive.call(method, path, body)
        if status != expected_status or any(response.get(k) != v for k, v in expected_fields.items()):
            raise RuntimeError(f'{name}: {method} {path} returned {status} {response!r}')
        responses[name] = status, response
    return responses


def _source_ids(reading):
    return [item['citation']['transcript_id'] for item in reading['segments']]


def run_workday():
    script = json.loads(Path(__file__).with_suffix('.json').read_text(encoding='utf-8'))
    with TemporaryDirectory() as directory, LocalArchive(Path(directory) / 'archive.sqlite') as archive:
        before = _send(archive, script['before_restart'])
        archive.restart()
        after = _send(archive, script['after_restart'])
    return {
        'gap': before['gap_review'][1]['reason'],
        'selected_sources': _source_ids(before['selected'][1]),
        'current': after['current'][1]['edition_id'],
        'current_sources': _source_ids(after['current'][1]),
        'current_text': after['current'][1]['text'],
        'fixed': after['fixed'][1]['edition_id'],
        'fixed_sources': _source_ids(after['fixed'][1]),
        'fixed_text': after['fixed'][1]['text'],
        'replayed': after['replay'][1]['edition_id'],
        'release_conflict': after['conflict'][0],
        'current_after_replay': after['current_after_replay'][1]['edition_id'],
    }


def main():
    report = run_workday()
    expected = {
        'current': 'E2', 'current_sources': ['T3', 'T2'],
        'current_text': '石阶通向旧渡口。\n跑船人等潮水。',
        'fixed': 'E1', 'fixed_sources': ['T1', 'T2'],
        'fixed_text': '石阶通着老码头。\n跑船人等潮水。',
    }
    downstream_expected = {'replayed': 'E1', 'release_conflict': 409, 'current_after_replay': 'E2'}
    actual = {key: report[key] for key in expected}
    downstream = {key: report[key] for key in downstream_expected}
    if actual != expected or downstream != downstream_expected or report['selected_sources'] != ['T2']:
        raise RuntimeError(f'unexpected workday results: {report!r}')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    emit_scenario('v7', {'release_order': ['L1/P1', 'L2/P2'], 'reopen': True, 'replay': 'L1/P1'},
                  expected, actual, downstream_expected, downstream,
                  ['publication/release.py', 'publication/current.py', 'publication/editions.py',
                   'reading/editions.py'],
                  'The two releases chose different left sources. The first receipt still points to the first release.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
