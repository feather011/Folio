"""Offline API plumbing only. Never produces an eligible quality result."""
import json
from pydantic_ai.messages import ModelResponse, ToolCallPart, UserPromptPart
from pydantic_ai.models.function import DeltaToolCall, FunctionModel

from .provider import BUDGET
from folio.agent_runtime.request_budget import RequestBudget
from folio.agent_runtime.runtime_service import AgentRuntimeService


def local_runtime(engine):
    def prepare(messages, info):
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, dict(decision="direct",
            plan=dict(goal="fixture",dimensions=[dict(id="main",objective="fixture")])))])

    async def respond(messages,info):
        if not info.output_tools:
            yield "INSUFFICIENT_MATERIAL"
            return
        last = info.output_tools[0]
        args = {"text":"OFFLINE"}
        name = last.name
        if (any(t.name=="apply_frozen_edit" for t in info.function_tools)
                and any(isinstance(p,UserPromptPart) for p in messages[-1].parts)):
            name,args = "apply_frozen_edit",dict(operation_kind="replace_text",replacement_text="OFFLINE")
        if "assessments" in last.parameters_json_schema.get("properties",{}):
            if any(isinstance(p,UserPromptPart) for p in messages[-1].parts):
                name,args = "search_keywords",dict(query="AQ02offlineProbe")
            else:
                args.update(outcome="partial",gaps=["fixture"],assessments=[dict(dimension_id="main",
                    status="unsupported",relevance="fixture",quality="fixture",consistency="fixture",gap="fixture")])
        yield {0:DeltaToolCall(name=name,json_args=json.dumps(args))}

    model = FunctionModel(prepare, stream_function=respond)

    class Counter:
        protocol_version = "offline"
        validated_model_id = model.model_name
        async def count(self,*args):
            return 100

    return AgentRuntimeService(engine,model_factory=lambda:model,counter_factory=Counter,budget=RequestBudget(*BUDGET))
