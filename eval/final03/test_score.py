import unittest
from score import retrieval_metrics


class RankingMetricsTest(unittest.TestCase):
    def test_partial_multisource_and_missing_block(self):
        gold = [{'page': 'p1', 'block': 'a', 'grade': 2}, {'page': 'p2', 'block': 'b', 'grade': 2}]
        measured = retrieval_metrics(gold, [{'page': 'x', 'blocks': []}, {'page': 'p1', 'blocks': ['a']}], 5)
        self.assertEqual(measured['page_recall'], .5)
        self.assertEqual(measured['block_recall'], .5)
        self.assertEqual(measured['reciprocal_rank'], .5)
        self.assertGreater(measured['ndcg'], 0)
        self.assertLess(measured['ndcg'], 1)

    def test_no_answer_is_not_credited_as_recall(self):
        self.assertEqual(retrieval_metrics([], [{'page': 'x'}], 5), {'answerable': False, 'returned_candidates': True})
        self.assertEqual(retrieval_metrics([], [], 5), {'answerable': False, 'returned_candidates': False})

    def test_repeated_page_cannot_inflate_ndcg(self):
        gold = [{'page': 'p1', 'block': 'a', 'grade': 2}]
        measured = retrieval_metrics(gold, [{'page': 'p1', 'blocks': ['a']}, {'page': 'p1', 'blocks': ['a']}], 5)
        self.assertEqual(measured['page_recall'], 1)
        self.assertEqual(measured['ndcg'], 1)


if __name__ == '__main__':
    unittest.main()
