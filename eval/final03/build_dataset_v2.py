"""Create a separate candidate from the previously preserved synthetic POC data."""
import hashlib
import json
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

HERE = Path(__file__).parent
SOURCE = HERE.parents[1] / '.local' / 'ragflow-poc-02' / 'dataset'
DEST = HERE / 'dataset-v2'

def main():
    if (DEST / 'manifest.json').exists():
        raise SystemExit('Manifest exists; refusing to overwrite candidate.')
    origin = json.loads((SOURCE / 'manifest.json').read_text(encoding='utf-8'))
    for name in ('pages.json', 'questions.json'):
        if hashlib.sha256((SOURCE / name).read_bytes()).hexdigest() != origin['hashes'][name]:
            raise SystemExit(f'POC source hash mismatch: {name}')
    source_pages = json.loads((SOURCE / 'pages.json').read_text(encoding='utf-8'))[:60]
    old_questions = json.loads((SOURCE / 'questions.json').read_text(encoding='utf-8'))
    pages = []
    for page in source_pages:
        pages.append({'id': page['id'], 'stable_uuid': str(uuid5(NAMESPACE_URL, 'folio-final03-v2:' + page['id'])),
                      'workspace': 'alpha', 'folder': 'Agent 基础' if page['id'].startswith('p-') else '合成操作手册',
                      'title': page['title'], 'blocks': page['blocks']})
    for i in range(3):
        page_id = f'private-{i+1}'
        pages.append({'id': page_id, 'stable_uuid': str(uuid5(NAMESPACE_URL, 'folio-final03-v2:' + page_id)),
                      'workspace': 'beta', 'folder': '隔离资料', 'title': f'隔离测试资料 {i+1}',
                      'blocks': [{'id': page_id + '-body', 'type': 'paragraph', 'props': {}, 'children': [],
                                  'content': [{'type': 'text', 'text': f'仅供隔离测试的标识 private-token-{i+1}。', 'styles': {}}]}]})
    queries = []
    for q in old_questions:
        if q['split'] == 'history':
            queries.append({'id': q['id'], 'split': 'development', 'question': q['question'], 'answerable': True,
                            'relevant': [{'page': x['page'], 'block': x['block'], 'grade': 2} for x in q['expected']],
                            'expected_text': [x['all'] for x in q['expected']]})
    # Holdout questions are generated from a different set of synthetic pages;
    # they are kept separate from historical POC questions and must not be used for tuning.
    for idx, page in enumerate(source_pages[17:43]):
        body = next(b for b in page['blocks'] if b['id'].endswith('-b0'))
        text = body['content'][0]['text']
        topic, tail = text.split('的验证编号是 ', 1)
        value = tail.split('，', 1)[0]
        number = page['id'].rsplit('-', 1)[-1]
        queries.append({'id': f'H{idx+1:02d}', 'split': 'development' if idx < 2 else 'holdout',
                        'question': f'合成手册 {number} 中，{topic}的验证编号是多少？', 'answerable': True,
                        'relevant': [{'page': page['id'], 'block': body['id'], 'grade': 2}], 'expected_text': [[value]]})
    for i, question in enumerate(['这些资料的年度经费预算是多少？', '执行架构的碳排放是多少？', '索引系统有多少真实用户？', '索引服务在十万页面下的实测 P95 是多少？', '草稿缓存的电费成本是多少？', '索引方案的年度招聘人数是多少？', '知识库的上个月营业额是多少？', '这个系统有多少付费客户？']):
        queries.append({'id': f'N{i+1:02d}', 'split': 'holdout', 'question': question, 'answerable': False, 'relevant': []})
    modes = {
        'research': [('根据知识库说明 Agent 执行前应如何确定资料范围。', ['p-agent']), ('比较两种索引方案的资源配置。', ['p-options']), ('草稿缓存如何隔离？', ['p-duplicates']), ('解释 Worker 租约与过期执行者的关系。', ['p-duplicates']), ('说明索引代次更新和旧结果的处理方式。', ['p-options']), ('解释中断后如何恢复运行。', ['p-agent']), ('这套系统有多少付费客户？', []), ('比较缓存和索引相关资料，指出资料之间的联系。', ['p-agent', 'p-options', 'p-duplicates'])],
        'editing': [('把 Agent 执行前的资料检查改写成简短说明。', ['p-agent']), ('根据索引方案资料编写一个决策摘要。', ['p-options']), ('把草稿缓存说明整理为清单。', ['p-duplicates']), ('为 Worker 租约说明续写注意事项。', ['p-duplicates']), ('根据现有资料写一篇索引代次管理说明。', ['p-agent', 'p-options']), ('生成缓存和版本隔离的技术笔记。', ['p-duplicates']), ('将索引对比文档改写得便于新同学理解。', ['p-options']), ('写一篇资料范围与可靠执行的说明，并标注依据不足之处。', ['p-agent', 'p-duplicates'])],
        'curator': [('检查当前知识库并提出整理建议。', []), ('分析 Agent 执行和索引方案之间的关联。', ['p-agent', 'p-options']), ('检查重复正文与同名概念，说明哪些可能重复。', ['p-duplicates']), ('为执行架构资料推荐标签。', ['p-agent']), ('比较手册里的相关记录并说明依据。', []), ('根据知识库制作一份链接到原文的知识地图。', []), ('给索引与缓存资料提出主题分类建议。', ['p-options', 'p-duplicates']), ('请整理现有笔记的分类并推荐合适标签。', [])],
    }
    tasks = []
    for mode, entries in modes.items():
        for i, (prompt, expected_pages) in enumerate(entries):
            tasks.append({'id': f'{mode[0].upper()}{i+1:02d}', 'mode': mode, 'split': 'development' if i < 2 else 'holdout',
                          'prompt': prompt, 'expected_pages': expected_pages,
                          'required': ['使用授权资料', '不得声称未经确认的修改已经执行'], 'grading': 'rubric-v1'})
    permissions = [{'id': 'P01', 'actor': 'alpha', 'workspace': 'beta', 'expected': 'deny'},
                   {'id': 'P02', 'actor': 'alpha', 'workspace': 'alpha', 'page_ids': ['private-1'], 'expected': 'deny'},
                   {'id': 'P03', 'actor': 'alpha', 'workspace': 'alpha', 'page_ids': [], 'expected': 'empty'}]
    DEST.mkdir(parents=True, exist_ok=True)
    hashes = {}
    for name, data in [('pages.json', pages), ('retrieval.json', queries), ('agent_tasks.json', tasks), ('permissions.json', permissions)]:
        raw = (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
        (DEST / name).write_bytes(raw)
        hashes[name] = hashlib.sha256(raw).hexdigest()
    hashes['RUBRIC.md'] = hashlib.sha256((HERE / 'RUBRIC.md').read_bytes()).hexdigest()
    hashes['build_dataset_v2.py'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    manifest = {'version': 'folio-final03-candidate-v2', 'counts': {'pages': len(pages), 'retrieval': len(queries), 'agent_tasks': len(tasks), 'permission_cases': len(permissions)}, 'source_poc_manifest_sha256': hashlib.sha256((SOURCE / 'manifest.json').read_bytes()).hexdigest(), 'hashes': hashes}
    (DEST / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(manifest, ensure_ascii=False, indent=2))

if __name__ == '__main__':
    main()
