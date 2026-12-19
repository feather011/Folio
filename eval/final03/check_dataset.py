"""Verify the frozen manifest and all cross-references before evaluation."""
import hashlib
import json
import sys
from pathlib import Path

BASE = Path(__file__).parent
DATA = BASE / (sys.argv[1] if len(sys.argv) > 1 else 'dataset')

def load(name):
    return json.loads((DATA / name).read_text(encoding='utf-8'))

def check():
    manifest = load('manifest.json')
    for name, expected in manifest['hashes'].items():
        path = BASE / name if name in ('RUBRIC.md', 'build_dataset.py', 'build_dataset_v2.py') else DATA / name
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != expected:
            raise ValueError(f'Frozen content changed: {name}')
    pages = load('pages.json')
    queries = load('retrieval.json')
    tasks = load('agent_tasks.json')
    def blocks(items):
        for item in items:
            yield item['id']
            yield from blocks(item.get('children', []))
    identities = {p['id']: set(blocks(p['blocks'])) for p in pages}
    if len(identities) != len(pages) or len({q['id'] for q in queries}) != len(queries):
        raise ValueError('Duplicate page or question identity')
    for query in queries:
        if query['answerable'] != bool(query['relevant']):
            raise ValueError(f'Answerability mismatch: {query["id"]}')
        for source in query['relevant']:
            if source['block'] not in identities.get(source['page'], set()):
                raise ValueError(f'Invalid ground-truth source: {query["id"]}')
    if len(tasks) != 24 or any(len([t for t in tasks if t['mode'] == mode]) != 8 for mode in ('research', 'editing', 'curator')):
        raise ValueError('Agent task counts do not match the evaluation plan')
    print(f'Integrity OK: {len(pages)} pages, {len(queries)} queries, {len(tasks)} tasks')

if __name__ == '__main__':
    check()
