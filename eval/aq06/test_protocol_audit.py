"""离线协议探针，不能还原历史模型未保存的参数。"""
import pytest
from pydantic import ValidationError

from folio.agent_runtime.final_output import StructuredAnswer
from folio.agent_runtime.editing_operations import EditOperation, TextAnchor, TextAnchorSegment
from uuid import uuid4


def test_editing_answer_requires_source_list_even_after_candidate_exists():
    # 此输入仅模拟一种可能的畸形形状，并不声称它是历史 DE1 的原始输入。
    with pytest.raises(ValidationError) as error:
        StructuredAnswer.model_validate({"text": "已生成待审候选", "citations": [
            {"anchor_key": "a", "offset_cp": 0, "source_ids": {"item": "s123"}}]})
    assert any(item["type"] == "tuple_type" and item["loc"] == ("citations", 0, "source_ids")
               for item in error.value.errors())


def test_cursor_rejects_text_operation_without_replacement():
    segment = TextAnchorSegment(block_path=(0,), block_id="b", text_path=("content", 0, "text"),
                                start_cp=0, end_cp=0, expected_text="", expected_hash="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855")
    anchor = TextAnchor(page_id=uuid4(), revision_id=uuid4(), kind="cursor", segments=(segment,))
    with pytest.raises(ValidationError, match="Text replacement requires only replacement_text"):
        EditOperation(anchor=anchor, kind="replace_text")
