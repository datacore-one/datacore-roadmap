import roadmap_validate as V


def test_done_requires_named_evidence_even_on_later_horizon():
    item = {'id': 'example', 'status': 'done', 'horizon': 'later', 'shipped': None}
    errors = V.validate({'items': [item]}, set())
    assert any('done_when' in e for e in errors)
    assert any('shipped' in e for e in errors)


def test_explicit_nothing_shipped_remains_valid():
    item = {'id': 'example', 'status': 'done', 'horizon': 'later', 'shipped': False,
            'done_when': {'condition': 'retired', 'evidence': 'test', 'verify': 'check-retired'}}
    errors = V.validate({'items': [item]}, set())
    assert not any('done_when' in e or 'shipped' in e for e in errors)
