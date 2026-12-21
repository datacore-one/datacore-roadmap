"""Fresh report checks challenge evidence selection, preservation and rendering."""
import hashlib
import sys

import pytest

import intent_outline
import intent_review
from intent_sources import IntentInputError
from test_intent_input_integrity import node, space, write


def test_partial_input_failure_cannot_replace_a_valid_review(tmp_path, monkeypatch):
    root = tmp_path / 'data'
    selected = space(root, 'alpha', 'alpha')
    state = tmp_path / 'state'
    monkeypatch.setenv('DATACORE_STATE', str(state))
    monkeypatch.setattr(sys, 'argv', ['intent_review', '--root', str(root), '--date', '2026-09-13'])
    intent_review.main()
    target = state / 'intent-reviews' / hashlib.sha256(str(root).encode()).hexdigest() / 'Intent-Graph-Review.md'
    before = target.read_bytes()
    (selected / 'org/next_actions.org').write_bytes(b'\xff')
    with pytest.raises(IntentInputError):
        intent_review.main()
    assert target.read_bytes() == before


def test_outline_has_one_private_publication_path_and_includes_root_graph(tmp_path, monkeypatch, capsys):
    root = tmp_path / 'data'
    space(root, 'alpha', 'alpha')
    write(root / '.datacore/intents.org', node('root', 'Root strategy'))
    monkeypatch.setenv('DATACORE_STATE', str(tmp_path / 'state'))
    monkeypatch.setattr(sys, 'argv', ['intent_outline', '--root', str(root)])
    assert intent_outline.main() == 0
    assert 'Root strategy' in capsys.readouterr().out
    shared = write(tmp_path / 'shared.md', 'preserve')
    sys.argv += ['--out', str(shared)]
    with pytest.raises(ValueError):
        intent_outline.main()
    assert shared.read_text() == 'preserve'
    sys.argv[-1] = 'Outline.md'
    intent_outline.main()
    outputs = list((tmp_path / 'state').rglob('Outline.md'))
    assert len(outputs) == 1
    assert outputs[0].stat().st_mode & 0o077 == 0


def test_outline_source_is_literal(tmp_path):
    from priority_score import IntentGraph
    write(tmp_path / '.datacore/intents.org', node('root', '<img src="private"> **bold**'))
    result = '\n'.join(intent_outline.outline(IntentGraph.load(tmp_path), ''))
    assert '<img' not in result
    assert '**bold**' not in result
