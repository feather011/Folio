"""Read-only keyword ranking probe on frozen development + separate negative questions."""
import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4

import psycopg
from sqlalchemy.engine import make_url

HERE = Path(__file__).parent
ROOT = HERE.parents[1]


def main():
    state_path = Path(os.environ['FINAL03_STATE']).resolve()
    if not state_path.is_relative_to((ROOT / '.local' / 'final03').resolve()):
        raise SystemExit('State must be in the isolated FINAL03 directory.')
    state = json.loads(state_path.read_text(encoding='utf-8'))
    if not state['schema'].startswith('folio_final03_') or state['state'] != 'seeded':
        raise SystemExit('A fully seeded isolated FINAL03 schema is required.')
    url = make_url(os.environ['FINAL03_PG_DSN'])
    if url.host not in {'127.0.0.1', 'localhost'} or url.database not in {'folio_test', 'folio_final03'}:
        raise SystemExit('An isolated local test database is required.')
    from psycopg import sql
    questions = [q for q in json.loads((HERE / 'dataset-v2' / 'retrieval.json').read_text(encoding='utf-8'))
                 if q['split'] == 'development']
    negatives_path = HERE / 'dev_negative_v1.json'
    negatives = json.loads(negatives_path.read_text(encoding='utf-8'))
    if len(questions) != 16 or len(negatives) != 8 or any(q['relevant'] for q in negatives):
        raise SystemExit('Development or negative set shape changed.')
    reverse = {value['page_id']: name for name, value in state['pages'].items()}
    query = sql.SQL('''SELECT g.page_id::text, MAX(word_similarity(%s, c.body)) AS score
        FROM {}.index_chunks c JOIN {}.index_generations g ON g.id=c.generation_id
        WHERE g.workspace_id=%s AND g.status='active'
        GROUP BY g.page_id ORDER BY score DESC, g.page_id LIMIT 10''').format(
            sql.Identifier(state['schema']), sql.Identifier(state['schema']))
    output = ROOT / '.local' / 'final03' / ('keyword-dev-' + uuid4().hex + '.json')
    result = {'dataset_version': state['dataset_version'], 'schema': state['schema'],
              'negative_sha256': hashlib.sha256(negatives_path.read_bytes()).hexdigest(),
              'method': 'max_pg_word_similarity_unfiltered', 'rows': []}
    with psycopg.connect(host=url.host, port=url.port, dbname=url.database, user=url.username,
                         password=url.password, options=f'-csearch_path={state["schema"]},public') as db:
        db.execute('SET TRANSACTION READ ONLY')
        for question in questions + negatives:
            rows = db.execute(query, (question['question'], state['workspaces']['alpha'])).fetchall()
            ranked = [{'page': reverse.get(page_id, 'unknown'), 'score': float(score)} for page_id, score in rows]
            expected = sorted({item['page'] for item in question['relevant']})
            result['rows'].append({'id': question['id'], 'expected': expected, 'ranked': ranked})
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('Recorded', len(result['rows']), 'development/negative queries to', output)


if __name__ == '__main__':
    main()
