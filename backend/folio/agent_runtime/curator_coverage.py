"""Run-local delivery accounting; never stores source bodies or infers understanding."""
from dataclasses import dataclass, field
import hashlib
import json

from pydantic_ai.messages import ToolReturnPart


def _fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()


def decode_curator_counters(counters):
    keys = ('curator_coverage_version', 'curator_structural_pages', 'curator_scope_pages',
            'curator_unavailable_pages', 'curator_structural_status', 'curator_structural_stop',
            'curator_excerpt_pages', 'curator_full_pages', 'curator_candidate_actions',
            'curator_candidate_targets')
    if not isinstance(counters, dict) or any(type(counters.get(k)) is not int for k in keys):
        return None
    values = {k: counters[k] for k in keys}
    if values['curator_coverage_version'] != 1 or values['curator_structural_status'] not in range(4) \
            or values['curator_structural_stop'] not in range(7):
        return None
    if any(values[k] < 0 for k in ('curator_excerpt_pages', 'curator_full_pages',
                                    'curator_candidate_actions', 'curator_candidate_targets')):
        return None
    if values['curator_candidate_targets'] > values['curator_candidate_actions']:
        return None
    structural = values['curator_structural_pages']
    scope = values['curator_scope_pages']
    unavailable = values['curator_unavailable_pages']
    if values['curator_structural_status'] == 0:
        if (structural, scope, unavailable) != (-1, -1, -1):
            return None
    elif min(structural, scope, unavailable) < 0 or structural > scope or unavailable > scope:
        return None
    elif values['curator_structural_status'] == 1 and (
            structural != scope or unavailable != 0 or values['curator_structural_stop'] != 0):
        return None
    elif values['curator_structural_status'] == 2 and values['curator_structural_stop'] == 0:
        return None
    return values


@dataclass
class CuratorRunCoverage:
    ledger: object
    pending: dict = field(default_factory=dict)
    delivered: set = field(default_factory=set)
    excerpts: set = field(default_factory=set)
    full: set = field(default_factory=set)
    structural_sources: set = field(default_factory=set)
    pending_inspections: dict = field(default_factory=dict)
    structural: dict | None = None

    def prepare(self, tool, call_id, value):
        # 只暂记摘要；工具成功返回不等于模型已收到内容。
        if call_id and isinstance(value, dict):
            self.pending[call_id] = (tool, _fingerprint(value))

    def prepare_inspection(self, call_id, identities):
        if call_id:
            self.pending_inspections[call_id] = tuple(identities)

    def observe(self, messages):
        # 仅对本 Run 的调用、预算整理后完整保留的工具结果计数。
        for message in messages:
            for part in getattr(message, 'parts', ()):
                if not isinstance(part, ToolReturnPart) or part.tool_call_id in self.delivered:
                    continue
                expected = self.pending.get(part.tool_call_id)
                if not expected or expected != (part.tool_name, _fingerprint(part.content)):
                    continue
                value = part.content
                if part.tool_name == 'inspect_knowledge':
                    self.structural = dict(value['coverage'])
                    self.structural_sources.update(self.pending_inspections.get(part.tool_call_id, ()))
                elif part.tool_name in {'read_page', 'compare_pages'}:
                    rows = ([value] if part.tool_name == 'read_page' else
                            value.get('pages', []))
                    for row in rows:
                        try:
                            entry = self.ledger.entry(self.ledger.resolve_reference(row['source_id']))
                        except (KeyError, ValueError, TypeError):
                            continue
                        if not entry.evidence_eligible or entry.metadata_only:
                            continue
                        identity = (entry.page_id, entry.revision_id)
                        if part.tool_name == 'read_page' and isinstance(row.get('blocks'), list):
                            self.full.add(identity)
                        elif row.get('excerpt') and part.tool_name in {'read_page', 'compare_pages'}:
                            self.excerpts.add(identity)
                self.delivered.add(part.tool_call_id)

    def snapshot(self):
        return {'structural_pages': (len(self.structural_sources) if self.structural else None),
                'scope_pages': (self.structural['scope_page_count'] if self.structural else None),
                'structural_status': (self.structural['status'] if self.structural else 'not_inspected'),
                'structural_stop': (self.structural['stop_reason'] if self.structural else None),
                'unavailable_pages': (self.structural['unavailable_page_count'] if self.structural else None),
                'excerpt_pages': len(self.excerpts), 'full_pages': len(self.full)}

    def counters(self, plan=None):
        state = self.snapshot()
        stops = {None: 0, 'none': 0, 'page_limit': 1, 'finding_limit': 2, 'time_budget': 3,
                 'token_budget': 4, 'authorization_changed': 5, 'service_failure': 6}
        statuses = {'not_inspected': 0, 'complete': 1, 'partial': 2, 'unavailable': 3}
        return {'curator_coverage_version': 1,
                'curator_structural_pages': state['structural_pages'] if state['structural_pages'] is not None else -1,
                'curator_scope_pages': state['scope_pages'] if state['scope_pages'] is not None else -1,
                'curator_unavailable_pages': state['unavailable_pages'] if state['unavailable_pages'] is not None else -1,
                'curator_structural_status': statuses[state['structural_status']],
                'curator_structural_stop': stops.get(state['structural_stop'], 6),
                'curator_excerpt_pages': state['excerpt_pages'], 'curator_full_pages': state['full_pages'],
                'curator_candidate_actions': len(plan.actions) if plan else 0,
                'curator_candidate_targets': len({a.target_id for a in plan.actions}) if plan else 0}
