"""
Offline test of the whole pipeline WITHOUT any LLM API key.

A scripted FunctionModel plays the role of the LLM: it
  1) resolves the constant with find_entity,
  2) sends a deliberately broken SPARQL query (to test the retry loop),
  3) sends a corrected query,
  4) writes the final answer from the tool result.
Everything else (PydanticAI agent, MCP stdio server, SPARQL engine) is real.

    python part2_text2sparql/test_offline.py
    SPARQL_ENGINE=oxigraph python part2_text2sparql/test_offline.py
"""
import asyncio

from pydantic_ai.messages import (ModelMessage, ModelResponse, RetryPromptPart,
                                  TextPart, ToolCallPart, ToolReturnPart)
from pydantic_ai.models.function import AgentInfo, FunctionModel

from text2sparql_agent import make_agent, print_trace

GOOD = """SELECT ?name WHERE {
  ?p ex:deanOf ex:Faculty_of_Computer_Science ; rdfs:label ?name . }"""
BROKEN = "SELECT ?name WHERE { ?p ex:deanOf ex:Faculty_of_Computer_Science  rdfs:label ?name"


def scripted_llm(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    tool_names = sorted(t.name for t in info.function_tools)
    assert {"sparql_query", "find_entity", "describe_entity"} <= set(tool_names), tool_names
    assert "ex:deanOf" in messages[0].parts[0].content  # vocabulary is in the system prompt

    last = messages[-1].parts[-1]
    step = sum(isinstance(m, ModelResponse) for m in messages)
    if step == 0:
        return ModelResponse(parts=[ToolCallPart("find_entity",
                                                 {"text": "computer science", "cls": "Faculty"})])
    if step == 1:
        print("  [fake LLM] find_entity returned:\n   ", last.content.replace("\n", "\n    "))
        return ModelResponse(parts=[ToolCallPart("sparql_query", {"query": BROKEN})])
    if step == 2:
        assert isinstance(last, RetryPromptPart), "broken query must trigger a retry"
        print("  [fake LLM] got error, retrying:", str(last.content)[:90], "...")
        return ModelResponse(parts=[ToolCallPart("sparql_query", {"query": GOOD})])
    assert isinstance(last, ToolReturnPart)
    name = last.content.splitlines()[1]
    return ModelResponse(parts=[TextPart(
        f"The dean of the Faculty of Computer Science is {name}.\n```sparql\n{GOOD}\n```")])


async def main():
    agent = make_agent(FunctionModel(scripted_llm))
    async with agent:
        res = await agent.run("Who is the dean of the Faculty of Computer Science?")
    print_trace(res)
    print("ANSWER:", res.output)
    assert "Sergey Morozov" in res.output
    print("\nOFFLINE TEST PASSED")


if __name__ == "__main__":
    asyncio.run(main())
