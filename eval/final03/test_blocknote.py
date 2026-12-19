import unittest
from blocknote import to_blocknote


class BlockConversionTest(unittest.TestCase):
    def test_table_preserves_cell_text_and_identity(self):
        block = to_blocknote({'id': 't', 'type': 'table', 'rows': [['项目', '值'], ['温度', '92°C']]})
        self.assertEqual(block['id'], 't')
        self.assertEqual(block['content']['rows'][1]['cells'][1][0]['text'], '92°C')

    def test_unknown_type_fails_closed(self):
        with self.assertRaises(ValueError):
            to_blocknote({'id': 'x', 'type': 'unknown', 'text': 'x'})


if __name__ == '__main__':
    unittest.main()
