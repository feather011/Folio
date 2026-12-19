"""Integrity and protocol checks for the separately authored held-out corpus."""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
import pytest

HERE = Path(__file__).parent
DATA = HERE / 'independent-v1'


def test_frozen_corpus_and_gold_references_are_independent_and_valid():
    manifest = json.loads((DATA / 'manifest.json').read_text(encoding='utf8'))
    review_lock = json.loads((HERE / 'review-guide.lock.json').read_text(encoding='utf8'))
    for name, digest in review_lock['sha256'].items():
        assert hashlib.sha256((HERE / name).read_bytes()).hexdigest() == digest
    assert manifest['split'] == 'holdout_only'
    assert manifest['rubric_sha256'] == hashlib.sha256((HERE / 'RUBRIC.md').read_bytes()).hexdigest()
    for name, digest in manifest['hashes'].items():
        assert hashlib.sha256((DATA / name).read_bytes()).hexdigest() == digest
    pages = json.loads((DATA / 'pages.json').read_text(encoding='utf8'))
    questions = json.loads((DATA / 'retrieval.json').read_text(encoding='utf8'))
    tasks = json.loads((DATA / 'agent_tasks.json').read_text(encoding='utf8'))
    assert len(pages) == 15 and len(questions) == 16 and len(tasks) == 24
    assert {t['mode'] for t in tasks} == {'research', 'editing', 'curator'}
    assert all(sum(t['mode'] == mode for t in tasks) == 8 for mode in ('research','editing','curator'))
    assert all(item['split'] == 'holdout' for item in questions + tasks)
    alpha = {page['id']: page for page in pages if page['workspace'] == 'alpha'}
    for question in questions:
        assert question['answerable'] == bool(question['relevant'])
        for item in question['relevant']:
            assert item['page'] in alpha
            assert item['block'] in {block['id'] for block in alpha[item['page']]['blocks']}
    for task in tasks:
        assert set(task['expected_pages']) <= set(alpha)
        if task.get('target_page'):
            assert task['target_page'] in alpha and task['mode'] == 'editing'
    assert sum(not item['answerable'] for item in questions) == 4


def test_dataset_selection_checks_generator_and_does_not_replace_original():
    env = os.environ.copy()
    env['FINAL03_DATASET'] = 'independent-v1'
    result = subprocess.run([sys.executable, '-c',
        'from seed_isolated import check_dataset; print(check_dataset()["version"])'],
        cwd=HERE, env=env, text=True, capture_output=True, check=True)
    assert result.stdout.strip() == 'folio-final03-independent-garden-v1'


def test_seed_state_rejects_same_version_with_different_frozen_data():
    from seed_isolated import verify_seed_state
    manifest = {'version': 'v1', 'hashes': {'pages.json': 'expected'}}
    verify_seed_state({'dataset_version': 'v1', 'dataset_hashes': {'pages.json': 'expected'}}, manifest)
    with pytest.raises(ValueError):
        verify_seed_state({'dataset_version': 'v1', 'dataset_hashes': {'pages.json': 'different'}}, manifest)
