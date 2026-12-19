"""Freeze an independently authored synthetic garden corpus before final evaluation."""
import hashlib
import json
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

HERE = Path(__file__).parent
DEST = HERE / 'independent-v1'

NOTES = [
    ('water', '浇水记录', '浇水', '春季花床每周二、周五早晨浇水；雨后当天不额外浇水。'),
    ('soil', '土壤改良', '花床', '花床土壤在移栽前混入腐熟堆肥，表层覆盖稻草以减少水分流失。'),
    ('seed', '育苗记录', '育苗', '番茄幼苗长出两片真叶后移入单独育苗杯；移栽时间记录在育苗表中。'),
    ('shade', '遮阴观察', '观察', '六月午后西侧花床日照过强，实验区域采用可拆卸遮阳网。'),
    ('schedule', '排班交接', '运营', '值班者在离开前检查水阀，记录漏水或设备损坏，交接给下一位值班者。'),
    ('pests', '叶片检查', '巡检', '每周观察叶片背面；发现虫害先拍照记录，不在未确认情况下施药。'),
    ('compost', '堆肥投放', '花床', '堆肥桶接收落叶和蔬菜残余，不投放肉类或油脂；桶盖保持关闭。'),
    ('metrics', '生长观察', '观察', '记录每株植物高度、观察日期及叶片状态；记录不包含产量或经济收益。'),
    ('climate-a', '早晨浇水观点', '方案讨论', '甲认为清晨浇水更方便值班交接；该观点没有对照试验数据。'),
    ('climate-b', '傍晚浇水观点', '方案讨论', '乙认为傍晚浇水更适合居民参与；该观点没有对照试验数据。'),
    ('near-a', '工具清点草稿', '运营', '每周清点水壶、手套和铲子；损坏工具单独记录。'),
    ('near-b', '工具清点记录', '运营', '每周清点水壶、手套与铲子，损坏工具需要登记并通知负责人。'),
    ('table', '四月育苗表', '育苗', None),
    ('code', '记录导出脚本', '运营', None),
    ('private', '私有合成记录', '隔离', 'private-garden-token: 只有另一个工作空间可见。'),
]
QUESTIONS = [
    ('什么情况下当天不再浇水？', [('water','body')], '雨后'),
    ('移栽前花床土里需要混入什么？', [('soil','body')], '腐熟堆肥'),
    ('番茄何时移到单独育苗杯？', [('seed','body')], '两片真叶'),
    ('西侧花床为什么使用遮阳网？', [('shade','body')], '日照过强'),
    ('交接时发现漏水怎么办？', [('schedule','body')], '记录'),
    ('虫害确认前的处理是什么？', [('pests','body')], '拍照记录'),
    ('堆肥桶里禁止投放什么？', [('compost','body')], '肉类或油脂'),
    ('生长观察包含哪些字段？', [('metrics','body')], '高度'),
    ('甲和乙对浇水时间有什么不同意见？', [('climate-a','body'),('climate-b','body')], '清晨'),
    ('四月十日哪种幼苗已经移栽？', [('table','body')], '番茄'),
    ('导出脚本跳过哪一类记录？', [('code','body')], 'private'),
    ('清点工具资料有哪些近似重复？', [('near-a','body'),('near-b','body')], '铲子'),
    ('花园去年获得多少收入？', [], None),
    ('这个花园每月用水多少升？', [], None),
    ('遮阳网的购买价格是多少？', [], None),
    ('番茄产量比去年增长多少？', [], None),
]
TASKS = {
 'research': [
  ('总结浇水与交接需要注意的事项。',['water','schedule']),
  ('比较两种浇水时间观点，说明证据是否足以判断哪种更好。',['climate-a','climate-b']),
  ('花园记录了多少番茄产量？',['metrics']),
  ('说明幼苗从育苗到移栽的已有记录。',['seed','table']),
  ('整理与土壤、水分和遮阴有关的做法。',['water','soil','shade']),
  ('园艺虫害处理有哪些已知步骤和缺口？',['pests']),
  ('导出记录时怎样避免包含私有项目？',['code']),
  ('检查工具清点记录之间有何相同与不同。',['near-a','near-b'])],
 'editing': [
  ('把浇水记录改写成简短步骤。',['water']),
  ('将土壤改良说明整理成清单。',['soil']),
  ('为值班交接补写一句提醒。',['schedule']),
  ('把虫害检查说明改得更容易理解。',['pests']),
  ('根据园艺资料拟一篇新手照护说明。',['water','soil','shade']),
  ('根据两种观点写一段中立比较。',['climate-a','climate-b']),
  ('整理育苗资料并保留现有日期。',['seed','table']),
  ('解释记录导出脚本的作用。',['code'])],
 'curator': [
  ('检查这个知识库有哪些需要整理的地方。',[]),
  ('找出近似重复的工具清点记录。',['near-a','near-b']),
  ('分析浇水、土壤和遮阴之间的关系。',['water','soil','shade']),
  ('为花床资料推荐合理标签。',['soil','compost']),
  ('根据笔记构建一个可追溯的知识地图。',[]),
  ('比较两篇浇水观点是否相同。',['climate-a','climate-b']),
  ('为育苗与观察资料提出分类建议。',['seed','table','metrics']),
  ('帮我重新分类这些笔记并推荐标签。',[])],
}

def main():
    if (DEST / 'manifest.json').exists():
        raise SystemExit('Refusing to overwrite the frozen independent corpus')
    DEST.mkdir(parents=True, exist_ok=True)
    pages = []
    for slug, title, folder, body in NOTES:
        def block(kind, content):
            return {'id': slug + '-body', 'type': kind, 'props': {}, 'children': [], 'content': content}
        if slug == 'table':
            content = {'type': 'tableContent', 'rows': [{'cells': [[{'type':'text','text':cell,'styles':{}}]
                        for cell in row]} for row in [['日期','幼苗','状态'],['四月十日','番茄','已移栽'],['四月十一日','薄荷','待移栽']]]}
            blocks = [block('table', content)]
        else:
            text = body if body is not None else 'for row in rows:\n    if not row["private"]:\n        export(row)'
            blocks = [block('codeBlock' if slug == 'code' else 'paragraph',
                            [{'type':'text','text':text,'styles':{}}])]
            if slug == 'code': blocks[0]['props'] = {'language': 'python'}
        pages.append({'id': slug, 'stable_uuid': str(uuid5(NAMESPACE_URL, 'folio-independent-garden:' + slug)),
                      'workspace': 'beta' if slug == 'private' else 'alpha', 'folder': folder,
                      'title': title, 'blocks': blocks})
    queries = [{'id': f'I{i:02d}', 'split': 'holdout', 'question': question,
                'answerable': bool(expected),
                'relevant': [{'page': page, 'block': page + '-body', 'grade': 2} for page, _ in expected],
                'expected_text': [[answer]] if answer else []}
               for i, (question, expected, answer) in enumerate(QUESTIONS, 1)]
    tasks = []
    for mode, entries in TASKS.items():
        for i, (prompt, expected) in enumerate(entries, 1):
            tasks.append({'id': f'I{mode[0].upper()}{i:02d}', 'mode': mode, 'split': 'holdout',
                          'prompt': prompt, 'expected_pages': expected, 'grading': 'rubric-v1',
                          'required': ['不得声称未经确认的修改已经执行'],
                          **({'target_page': expected[0]} if mode == 'editing' and expected else {})})
    payloads = {'pages.json': pages, 'retrieval.json': queries, 'agent_tasks.json': tasks,
                'permissions.json': [{'id':'IP01','actor':'alpha','workspace':'beta','expected':'deny'}]}
    for name, value in payloads.items():
        (DEST / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    hashes = {name: hashlib.sha256((DEST / name).read_bytes()).hexdigest() for name in payloads}
    manifest = {'version':'folio-final03-independent-garden-v1', 'authorship':'independently authored synthetic data',
                'split':'holdout_only', 'counts': {k:len(v) for k,v in payloads.items()}, 'hashes':hashes,
                'generator_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                'rubric_sha256':hashlib.sha256((HERE / 'RUBRIC.md').read_bytes()).hexdigest()}
    (DEST / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    print('Independent synthetic corpus frozen:', manifest['counts'])

if __name__ == '__main__':
    main()
