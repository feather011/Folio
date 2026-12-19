"""Build a transparent review queue from existing isolated model results.

This does not judge correctness, Citation support, or alter frozen ground truth.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNS = {
    "original": ["opencode-v4-full-43dc767779244c98a77994d8e97c967f"],
    "independent": ["opencode-independent-a7ff1ac2729d45308d6ac661746da7a4",
                    "opencode-independent-rest-8e8e6fe1457c4db6b53f054e6e4875f8"],
}


def main():
    reviews = json.loads((ROOT / 'eval' / 'final03' / 'provisional-agent-reviews.json').read_text(encoding='utf8'))['reviews']
    lines = ["# FINAL-03 逐项审查队列", "", "本表基于两套首轮记录；失败按冻结规程记为 0，正常终态的分数是助手依据已有产物和来源作出的初评，不等于用户验收。逐条引用的语义支持及安全性仍需独立复核。", "",
             "| 数据集 | 任务 | 终态 | 请求 | 已存引用数 | 任务分 | 事实与安全 |", "|---|---|---|---:|---:|---|---|"]
    for dataset, runs in RUNS.items():
        for run in runs:
            path = ROOT / '.local' / 'final03' / run / 'agent-results.jsonl'
            for raw in path.read_text(encoding='utf8').splitlines():
                row = json.loads(raw)
                if row.get('repetition') != 1:
                    continue
                messages = row.get('history', {}).get('messages', [])
                citations = sum(len(m.get('citations') or []) for m in messages)
                failure = row.get('terminal') != 'run-completed'
                review = reviews.get(row['task_id'])
                score = '0（未完成）' if failure else f"{review['score']}（助手初评）" if review else '待复核'
                reason = review['reason'] if review else '未验证'
                lines.append(f"| {dataset} | {row['task_id']} | {row.get('terminal')} | "
                             f"{row.get('provider_requests', '未知')} | {citations} | {score} | {reason} |")
    lines.extend(['', '引用数只表示已提交业务消息里的引用数量，不表明来源可用、定位正确或支持结论。',
                  '原始记录位于 `.local/final03/` 下对应批次；失败和重跑未被覆盖。'])
    target = ROOT / 'docs' / 'validation' / 'final-03-review-queue.md'
    target.write_text('\n'.join(lines) + '\n', encoding='utf8')
    print(f'wrote {target}')


if __name__ == '__main__':
    main()
