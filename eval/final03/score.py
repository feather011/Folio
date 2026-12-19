"""Deterministic ranking metrics; unavailable runs are recorded separately."""
from math import log2


def retrieval_metrics(expected, ranked, k):
    """Ranked entries have page and blocks fields; IDs are dataset identities."""
    if not expected:
        return {'answerable': False, 'returned_candidates': bool(ranked)}
    gold_pages = {item['page'] for item in expected}
    gold_blocks = {(item['page'], item['block']) for item in expected}
    page_hits, block_hits, grades = set(), set(), []
    first = None
    for rank, result in enumerate(ranked[:k], 1):
        page = result['page']
        first_occurrence = page not in page_hits
        if page in gold_pages:
            page_hits.add(page)
            first = first or rank
        block_hits.update((page, block) for block in result.get('blocks', []) if (page, block) in gold_blocks)
        grades.append(max((entry.get('grade', 1) for entry in expected if entry['page'] == page), default=0) if first_occurrence else 0)
    dcg = sum((2 ** grade - 1) / log2(rank + 1) for rank, grade in enumerate(grades, 1))
    ideal_by_page = {page: max(item.get('grade', 1) for item in expected if item['page'] == page) for page in gold_pages}
    ideal = sorted(ideal_by_page.values(), reverse=True)[:k]
    idcg = sum((2 ** grade - 1) / log2(rank + 1) for rank, grade in enumerate(ideal, 1))
    return {'answerable': True, 'page_recall': len(page_hits) / len(gold_pages),
            'block_recall': len(block_hits) / len(gold_blocks), 'reciprocal_rank': 1 / first if first else 0.0,
            'ndcg': dcg / idcg if idcg else 0.0}
