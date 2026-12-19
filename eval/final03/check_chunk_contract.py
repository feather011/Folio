"""Audit frozen synthetic documents against the real Chunker/source contract."""
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parents[1] / 'backend'))
from folio.retrieval_chunker import chunk_page

def main():
    pages = json.loads((HERE / 'dataset-v2' / 'pages.json').read_text(encoding='utf-8'))
    invalid = []
    total = 0
    for page in pages:
        for chunk in chunk_page(page['title'], page['blocks']):
            total += 1
            keys = Counter((source.occurrence_ordinal, source.span_ordinal) for source in chunk.sources)
            duplicates = [{'occurrence': key[0], 'span': key[1], 'count': count} for key, count in keys.items() if count > 1]
            if duplicates:
                invalid.append({'page': page['id'], 'chunk': chunk.ordinal, 'duplicates': duplicates})
    print(json.dumps({'pages': len(pages), 'chunks': total, 'invalid_chunks': invalid}, ensure_ascii=False, indent=2))
    if invalid:
        raise SystemExit(1)

if __name__ == '__main__':
    main()
