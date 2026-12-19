"""Deterministic native Core model for actual-domain Research strategy integration."""

from uuid import UUID

from pydantic_ai.messages import ModelResponse, ToolCallPart, ToolReturnPart, UserPromptPart
from pydantic_ai.models.test import TestModel


def research_model(*, variant='sufficient', query='索引', calls=None, report_text=None,
                   plan_decision='plan', semantic_probe=False, deep=False, model_name='folio-research-testmodel'):
    calls = calls if calls is not None else []

    def respond(messages, info):
        output = info.output_tools[0]
        if 'decision' in output.parameters_json_schema.get('properties', {}):
            return ModelResponse([ToolCallPart(output.name, {'decision': plan_decision, 'plan': {
                'goal': '研究索引可靠性', 'dimensions': [{'id': 'main', 'objective': '可靠性'}],
                'deliverable': '简报'}})])
        start = max((i for i, m in enumerate(messages) if any(isinstance(p, UserPromptPart) for p in m.parts)), default=0)
        returns = [p for m in messages[start:] for p in m.parts if isinstance(p, ToolReturnPart)]
        names = [p.tool_name for p in returns]
        def call(name, args):
            calls.append((name, args))
            return ModelResponse([ToolCallPart(name, args)])
        properties = output.parameters_json_schema.get('properties', {})
        if not deep and 'external_quotes' in properties and 'citations' not in properties and 'outcome' not in properties:
            # 普通研究的测试模型选择真实工具返回的别名，不提交深度维度或人工 Citation ID。
            if 'search_keywords' not in names:
                return call('search_keywords', {'query': query})
            search = next(part.content for part in returns if part.tool_name == 'search_keywords')
            if not search.get('candidates'):
                return ModelResponse([ToolCallPart(output.name, {'text': '当前资料没有找到所需证据。'})])
            if 'read_page' not in names:
                return call('read_page', {'page_id': search['candidates'][0]['page_id']})
            read = next(part.content for part in returns if part.tool_name == 'read_page')
            suffix = '如需深入比较，可选择深度研究。' if variant == 'suggestion' else ''
            return ModelResponse([ToolCallPart(output.name, {'text':
                '索引通过事务意图和完整代次原子激活保持一致性。[[cite:' + read['source_id'] + ']]' + suffix})])
        if (semantic_probe or variant == 'browse_missing') and 'browse_knowledge_tree' not in names:
            return call('browse_knowledge_tree', {})
        if 'search_keywords' not in names:
            return call('search_keywords', {'query': query, 'dimension_id': 'main'})
        if semantic_probe and 'search_semantic' not in names and any(t.name == 'search_semantic' for t in info.function_tools):
            return call('search_semantic', {'query': query, 'dimension_id': 'main'})
        searches = [p.content for p in returns if p.tool_name == 'search_keywords']
        if variant == 'discovery' and 'discover_research_dimension' not in names:
            return call('discover_research_dimension', {'parent_id': 'main', 'relevance': '索引可靠性中的事务边界',
                'dimension': {'id': 'transaction', 'objective': '同库事务边界', 'required': True}})
        extra_results = [r for r in searches if isinstance(r, dict) and r.get('research_dimension_id') == 'transaction']
        if variant == 'discovery' and not extra_results:
            return call('search_keywords', {'query': '事务', 'dimension_id': 'transaction'})
        candidates = [c for result in searches if isinstance(result, dict) for c in result['candidates']]
        if not candidates:
            if len(searches) == 1:
                return call('search_keywords', {'query': query + ' 未覆盖的成本指标', 'dimension_id': 'main'})
            if 'assess_research_dimension' not in names:
                return call('assess_research_dimension', {
                    'dimension_id': 'main', 'status': 'unsupported', 'source_ids': [],
                    'relevance': '两次真实检索均没有所需资料', 'quality': '不足', 'consistency': '未知',
                    'gap': '知识库没有所需证据', 'conflict_sources': []})
            if 'finish_research' not in names:
                return call('finish_research', {'reason': 'no_new_sources'})
            return ModelResponse([ToolCallPart(output.name, {
                'text': report_text or '资料不足：知识库没有所需证据。'})])
        if 'read_page' not in names:
            return call('read_page', {'page_id': candidates[0]['page_id'], 'dimension_id': 'main'})
        read = next(p.content for p in returns if p.tool_name == 'read_page')
        if semantic_probe and 'create_evidence_candidate' not in names:
            return call('create_evidence_candidate', {'source_id': read['source_id'], 'retention_basis': 'cited'})
        source_ids = [read['source_id']]
        if variant == 'conflict':
            source_ids += [c['source_id'] for c in candidates if c['page_id'] != read['page_id']][:1]
        if 'assess_research_dimension' not in names:
            return call('assess_research_dimension', {
                'dimension_id': 'main', 'status': 'conflicted' if variant == 'conflict' else 'covered',
                'source_ids': source_ids, 'relevance': '实际正文覆盖所问的索引可靠性',
                'quality': '确切版本的合成技术资料', 'consistency': '存在相反观点' if variant == 'conflict' else '一致',
                'gap': '', 'conflict_sources': source_ids if variant == 'conflict' else []})
        if variant == 'discovery':
            extra_sources = [c['source_id'] for c in extra_results[0]['candidates']]
            source_ids += extra_sources
            if names.count('assess_research_dimension') == 1:
                return call('assess_research_dimension', {
                    'dimension_id': 'transaction', 'status': 'covered', 'source_ids': extra_sources,
                    'relevance': '真实资料解释同库事务', 'quality': '确切版本正文片段', 'consistency': '一致'})
        if 'finish_research' not in names:
            return call('finish_research', {'reason': 'sufficient_evidence'})
        text = '资料对于索引是否同步阻塞写入存在冲突，应保留双方依据。' if variant == 'conflict' else '索引通过事务意图和完整代次原子激活保持一致性。'
        text = report_text or text
        return ModelResponse([ToolCallPart(output.name, {'text': text + ''.join(
            '[[cite:' + source_id + ']]' for source_id in source_ids)})])

    class ResearchTestModel(TestModel):
        def __init__(self):
            super().__init__(model_name=model_name)

        def _request(self, messages, model_settings, model_request_parameters):
            return respond(messages, model_request_parameters)

    return ResearchTestModel()


def web_research_model(*, quote='RSA02_EXTERNAL_READ_QUOTE', deep=False, model_name='folio-e2e-testmodel'):
    """Deterministic Core model that performs real Runtime web tools against test providers."""
    class WebResearchTestModel(TestModel):
        def __init__(self):
            super().__init__(model_name=model_name)
            self.safe_outcomes = []
            self.candidate_id = None
            self.source_id = None

        def _request(self, messages, model_settings, parameters):
            output = parameters.output_tools[0]
            properties = output.parameters_json_schema.get('properties', {})
            if 'decision' in properties:
                return ModelResponse([ToolCallPart(output.name, {'decision': 'direct', 'plan': {
                    'goal': '验证公开网页来源',
                    'dimensions': [{'id': 'main', 'objective': '网页资料能否支持结论'}],
                    'deliverable': '带原文引用的简报',
                }})])
            start = max((i for i, message in enumerate(messages)
                         if any(isinstance(part, UserPromptPart) and not str(part.content).startswith('<system>')
                                for part in message.parts)), default=0)
            returns = [part for message in messages[start:] for part in message.parts
                       if isinstance(part, ToolReturnPart)]
            self.safe_outcomes.append(('request', tuple(
                (part.tool_name, part.content.get('status') if isinstance(part.content, dict) else None)
                for part in returns)))
            by_name = {part.tool_name: part.content for part in returns}
            searches = [part.content for part in returns if part.tool_name == 'web_search']
            if not searches:
                return ModelResponse([ToolCallPart('web_search', {
                    'query': 'Folio public knowledge workspace research sources', 'dimension_id': 'main'})])
            if searches:
                search = next((item for item in reversed(searches)
                               if item.get('status') == 'ok' and item.get('candidates')), searches[-1])
                self.safe_outcomes.append(('web_search', search.get('status'), search.get('reason_code')))
                if search.get('status') == 'ok' and search.get('candidates'):
                    self.candidate_id = search['candidates'][0]['candidate_id']
                elif self.candidate_id is None:
                    raise AssertionError('Deterministic free search fixture did not return a lead: '
                                         f"status={search.get('status')} code={search.get('reason_code')}")
            elif self.candidate_id is None:
                return ModelResponse([ToolCallPart('web_search', {
                    'query': 'Folio public knowledge workspace research sources', 'dimension_id': 'main'})])
            reads = [part.content for part in returns if part.tool_name == 'web_read']
            if reads:
                latest_read = reads[-1]
                self.safe_outcomes.append(('web_read', latest_read.get('status') if isinstance(latest_read, dict)
                                           else type(latest_read).__name__,
                                           latest_read.get('reason_code') if isinstance(latest_read, dict) else None))
                if isinstance(latest_read, dict) and latest_read.get('status') == 'read':
                    self.source_id = latest_read['source_id']
            if self.source_id is None:
                return ModelResponse([ToolCallPart('web_read', {
                    'target': self.candidate_id, 'dimension_id': 'main'})])
            source_id = self.source_id
            if not deep and 'external_quotes' in properties and 'citations' not in properties:
                return ModelResponse([ToolCallPart(output.name, {
                    'text': '公开页面支持该研究结论。[[cite:' + source_id + ']]',
                    'external_quotes': [{'source_id': source_id, 'quote': quote}],
                })])
            if 'assess_research_dimension' not in by_name:
                return ModelResponse([ToolCallPart('assess_research_dimension', {
                    'dimension_id': 'main', 'status': 'covered', 'source_ids': [source_id],
                    'relevance': '公开网页直接解释了问题', 'quality': '已由 Web Read 读取的正文',
                    'consistency': '当前只有一个来源', 'gap': '', 'limitations': [],
                    'conflict_sources': [],
                })])
            if 'finish_research' not in by_name:
                return ModelResponse([ToolCallPart('finish_research', {'reason': 'sufficient_evidence'})])
            text = '公开页面支持该研究结论。'
            return ModelResponse([ToolCallPart(output.name, {'text': text + '[[cite:' + source_id + ']]',
                'external_quotes': [{'source_id': source_id, 'quote': quote}]})])

    return WebResearchTestModel()


def editing_handoff_model(target_page_id, *, model_name='folio-e2e-testmodel'):
    class EditingTestModel(TestModel):
        def __init__(self):
            super().__init__(model_name=model_name)

        def _request(self, messages, model_settings, parameters):
            start = max((i for i, m in enumerate(messages) if any(isinstance(p, UserPromptPart) for p in m.parts)), default=0)
            returns = [p for m in messages[start:] for p in m.parts if isinstance(p, ToolReturnPart)]
            if not any(p.tool_name == 'search_keywords' for p in returns):
                return ModelResponse([ToolCallPart('search_keywords', {'query': '索引可靠性'})])
            reads = [p.content for p in returns if p.tool_name == 'read_page']
            if not reads:
                return ModelResponse([ToolCallPart('read_page', {'page_id': str(target_page_id)})])
            if not any(p.tool_name == 'create_page_proposal_candidate' for p in returns):
                return ModelResponse([ToolCallPart('create_page_proposal_candidate', {
                    'markdown': 'RTM 自动化提案候选正文：索引研究简报',
                    'rationale': '用户主动保存研究报告',
                })])
            return ModelResponse([ToolCallPart(parameters.output_tools[0].name, {
                'text': '研究简报提案已准备，等待审核。',
                'citations': [{'anchor_key': 'target', 'offset_cp': 0, 'source_ids': [reads[-1]['source_id']]}]})])
    return EditingTestModel()


def curator_read_model(target_page_id, *, model_name='folio-e2e-testmodel'):
    """仅用于浏览器回归：按当前工具契约顺序调用，不自动请求所有 Curator 工具。"""
    class CuratorTestModel(TestModel):
        def __init__(self):
            super().__init__(model_name=model_name)

        def _request(self, messages, model_settings, parameters):
            start = max((i for i, m in enumerate(messages)
                         if any(isinstance(p, UserPromptPart) for p in m.parts)), default=0)
            returns = [p for m in messages[start:] for p in m.parts if isinstance(p, ToolReturnPart)]
            names = [item.tool_name for item in returns]
            if 'browse_knowledge_tree' not in names:
                return ModelResponse([ToolCallPart('browse_knowledge_tree', {})])
            if 'read_page' not in names:
                return ModelResponse([ToolCallPart('read_page', {'page_id': str(target_page_id)})])
            if 'search_keywords' not in names:
                return ModelResponse([ToolCallPart('search_keywords', {'query': '索引'})])
            if 'search_semantic' not in names:
                return ModelResponse([ToolCallPart('search_semantic', {'query': '索引一致性'})])
            read = next(item.content for item in returns if item.tool_name == 'read_page')
            from pydantic_ai.messages import TextPart
            return ModelResponse([TextPart(f"索引资料已读取。[[cite:{read['source_id']}]]")])
    return CuratorTestModel()
