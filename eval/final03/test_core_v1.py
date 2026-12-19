"""Protect the frozen minimum-acceptance corpus from accidental changes."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).parent / 'core-v1'


def test_core_scenarios_and_seed_match_frozen_manifest():
    manifest = json.loads((ROOT / 'manifest.json').read_text(encoding='utf8'))
    for name, digest in manifest['hashes'].items():
        assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == digest
    scenarios = json.loads((ROOT / 'scenarios.json').read_text(encoding='utf8'))
    pages = json.loads((ROOT / 'pages.json').read_text(encoding='utf8'))
    tasks = json.loads((ROOT / 'agent_tasks.json').read_text(encoding='utf8'))
    assert scenarios['repetitions_per_scenario'] == 3
    assert {item['mode'] for item in tasks} == {'research', 'editing', 'curator'}
    assert len(tasks) == len(scenarios['scenarios']) == 3
    assert len({page['id'] for page in pages}) == len(pages) == 3
    assert {item['target_page'] for item in tasks if 'target_page' in item} <= {p['id'] for p in pages}
