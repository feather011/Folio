"""Create one isolated PostgreSQL schema and index the frozen candidate data.

The caller supplies an explicitly named test database through FINAL03_PG_DSN.
No schema/database/volume is removed by this script, including on failure.
"""
import hashlib
import json
import os
import sys
from pathlib import Path
from uuid import uuid4

HERE = Path(__file__).parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema
from tests.db import migrate
from folio.knowledge_tree import KnowledgeTreeService, NodeCreate, PageEdit, PageRevisionRow
from folio.retrieval_worker import RetrievalWorker
from folio.retrieval_models import PageIndexState
from folio.workspaces import WorkspaceService

DATASET_NAME = os.environ.get('FINAL03_DATASET', 'dataset-v2')
if DATASET_NAME not in {'dataset-v2', 'independent-v1'}:
    raise SystemExit('Unknown frozen FINAL03 dataset')
DATA = HERE / DATASET_NAME

def check_dataset():
    manifest = json.loads((DATA / 'manifest.json').read_text(encoding='utf-8'))
    for name, expected in manifest['hashes'].items():
        file = HERE / name if name in {'RUBRIC.md', 'build_dataset_v2.py'} else DATA / name
        if hashlib.sha256(file.read_bytes()).hexdigest() != expected:
            raise RuntimeError('Frozen dataset hash mismatch: ' + name)
    if DATASET_NAME == 'independent-v1':
        if (hashlib.sha256((HERE / 'build_independent_v1.py').read_bytes()).hexdigest() != manifest['generator_sha256']
                or hashlib.sha256((HERE / 'RUBRIC.md').read_bytes()).hexdigest() != manifest['rubric_sha256']):
            raise RuntimeError('Frozen independent corpus generator or rubric changed')
    return manifest

def verify_seed_state(state, manifest):
    # 数据集版本号相同仍可能指向不同内容；只能在完全匹配冻结 Hash 的索引上评测。
    if state.get('dataset_version') != manifest['version'] or state.get('dataset_hashes') != manifest['hashes']:
        raise ValueError('The isolated schema and frozen dataset do not match.')

def main():
    manifest = check_dataset()
    raw = os.environ.get('FINAL03_PG_DSN', '')
    url = make_url(raw)
    if url.drivername != 'postgresql+psycopg' or url.host not in {'127.0.0.1', 'localhost'} or url.database not in {'folio_test', 'folio_final03'}:
        raise SystemExit('FINAL03_PG_DSN must target a local explicitly named test database.')
    stamp = uuid4().hex
    schema = 'folio_final03_' + stamp
    out = ROOT / '.local' / 'final03' / stamp
    out.mkdir(parents=True, exist_ok=False)
    (out / 'status.json').write_text(json.dumps({'schema': schema, 'state': 'creating'}, indent=2), encoding='utf-8')
    admin = create_engine(url, connect_args={'connect_timeout': 5}, hide_parameters=True)
    with admin.begin() as db:
        db.execute(CreateSchema(schema))
    schema_url = url.update_query_dict({'options': f'-csearch_path={schema},public'})
    dsn = schema_url.render_as_string(hide_password=False)
    migrate(dsn)
    engine = create_engine(schema_url, hide_parameters=True)
    pages = json.loads((DATA / 'pages.json').read_text(encoding='utf-8'))
    owners = {'alpha': uuid4(), 'beta': uuid4()}
    spaces = {k: WorkspaceService(engine).ensure_default(v).id for k, v in owners.items()}
    tree = KnowledgeTreeService(engine)
    folders, identities, nodes = {}, {}, {}
    for page in pages:
        group = page['workspace']; owner = owners[group]; workspace = spaces[group]
        folder_key = (group, page['folder'])
        if folder_key not in folders:
            folders[folder_key] = tree.create_node(owner, workspace, NodeCreate(kind='folder', title=page['folder'])).id
        node = tree.create_node(owner, workspace, NodeCreate(kind='page', title=page['title'], parent_id=folders[folder_key]))
        nodes[page['id']] = node.id
    def resolve_links(value):
        if isinstance(value, list):
            return [resolve_links(item) for item in value]
        if isinstance(value, dict):
            value = {key: resolve_links(item) for key, item in value.items()}
            if value.get('type') == 'folioPageLink':
                source_id = value['props']['pageId']
                if source_id not in nodes:
                    raise ValueError('Unknown synthetic link target')
                value['props']['pageId'] = str(nodes[source_id])
            return value
        return value
    for page in pages:
        group = page['workspace']; owner = owners[group]; workspace = spaces[group]
        node_id = nodes[page['id']]
        tree.save_page(owner, workspace, node_id, PageEdit(version=1, blocks=resolve_links(page['blocks'])))
        with Session(engine) as db:
            revision_id = db.scalar(select(PageRevisionRow.revision_id).where(PageRevisionRow.page_id == node_id, PageRevisionRow.revision == 2))
        if revision_id is None:
            raise RuntimeError('Saved page has no immutable revision')
        identities[page['id']] = {'page_id': str(node_id), 'revision_id': str(revision_id), 'revision': 2, 'workspace': group}
    with engine.begin() as db:
        db.execute(text("UPDATE index_jobs SET not_before=clock_timestamp() WHERE status='queued'"))
    worker = RetrievalWorker(engine, worker_id='final03-baseline')
    outcomes = []
    for _ in range(len(pages) * 4):
        value = worker.run_once()
        outcomes.append(value)
        if value is None or value == 'idle':
            break
    with Session(engine) as db:
        ready = db.scalar(select(__import__('sqlalchemy').func.count()).select_from(PageIndexState).where(PageIndexState.active_generation_id.is_not(None)))
    metadata = {'schema': schema, 'state': 'seeded' if ready == len(pages) else 'incomplete', 'dataset_version': manifest['version'],
                'dataset_hashes': manifest['hashes'], 'owners': {k: str(v) for k,v in owners.items()},
                'workspaces': {k: str(v) for k,v in spaces.items()}, 'pages': identities,
                'index_outcomes': outcomes, 'ready_count': ready}
    (out / 'status.json').write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'run_dir': str(out), 'schema': schema, 'pages': len(pages), 'ready': ready, 'state': metadata['state']}))
    engine.dispose(); admin.dispose()

if __name__ == '__main__':
    main()
