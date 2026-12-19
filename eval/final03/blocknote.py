"""Convert the benchmark's bounded JSON schema to Folio BlockNote payloads."""

def to_blocknote(block):
    kind = block['type']
    if kind == 'table':
        rows = block['rows']
        if not rows or any(not isinstance(row, list) or not row for row in rows):
            raise ValueError('Table must have nonempty rows')
        content = {'type': 'tableContent', 'rows': [
            {'cells': [[{'type': 'text', 'text': cell, 'styles': {}}] for cell in row]}
            for row in rows
        ]}
        return {'id': block['id'], 'type': 'table', 'props': {}, 'children': [], 'content': content}
    if kind not in {'paragraph', 'codeBlock'}:
        raise ValueError('Unsupported benchmark block type')
    return {'id': block['id'], 'type': kind, 'props': {'language': 'python'} if kind == 'codeBlock' else {},
            'children': [], 'content': [{'type': 'text', 'text': block['text'], 'styles': {}}]}
