"""
Part 2 - KG question answering with a SPARQL MCP agent.

The agent (PydanticAI) talks to `sparql_mcp_server.py` through MCP (stdio).
The LLM gets the KG vocabulary in its system prompt, writes SPARQL, runs it
with the MCP tool `sparql_query`, inspects the result and repairs the query
if needed (several attempts), then answers in natural language.

    export OPENAI_API_KEY=...        # or see ../common_model.py for others
    python part2_text2sparql/text2sparql_agent.py                 # demo questions
    python part2_text2sparql/text2sparql_agent.py "Who is the dean of the Faculty of Physics?"
    python part2_text2sparql/text2sparql_agent.py -i              # interactive chat
    SPARQL_ENGINE=oxigraph python part2_text2sparql/text2sparql_agent.py
"""
import asyncio
import os
import sys
from pathlib import Path

from pydantic_ai import Agent
from pydantic_ai.mcp import MCPServerStdio
from pydantic_ai.messages import ModelResponse, ToolCallPart

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from common_model import get_model  # noqa: E402

# --------------------------------------------------------- system prompt
VOCABULARY = """
Namespace: PREFIX ex: <http://example.org/univ#>   (rdf:, rdfs:, xsd:, owl: are standard)
The prefixes are added automatically, but you may also write them yourself.

CLASSES
  ex:Campus, ex:Faculty, ex:Department, ex:Course, ex:Publication, ex:ResearchArea
  ex:Person with subclasses (rdfs:subClassOf ex:Person):
      ex:Professor, ex:AssociateProfessor, ex:SeniorLecturer, ex:PhDStudent
  NOTE: individuals are typed only with the most specific class, so to get
  all people use   ?p rdf:type/rdfs:subClassOf* ex:Person .
  "Academic staff" = Professor, AssociateProfessor and SeniorLecturer (not PhDStudent).

OBJECT PROPERTIES (domain -> range)
  DIRECTION: the domain is ALWAYS the subject, the range the object:
     ?person ex:headOf ?department      (never  ?department ex:headOf ?person)
     ?person ex:supervises ?phdStudent  (never  ?phdStudent ex:supervises ?x)
  So "who is the X of <entity>?" puts the unknown person in SUBJECT position.
  ex:locatedIn       Faculty    -> Campus
  ex:partOf           Department -> Faculty
  ex:worksIn          Person     -> Department
  ex:headOf           Person     -> Department   (head of department)
  ex:deanOf           Person     -> Faculty      (dean of faculty)
  ex:teaches          Person     -> Course
  ex:offeredBy        Course     -> Faculty
  ex:authorOf         Person     -> Publication
  ex:researchInterest Person     -> ResearchArea
  ex:supervises       Person     -> PhDStudent   (PhD supervisor)

DATATYPE PROPERTIES
  ex:city      Campus      -> string   e.g. "Moscow"
  ex:hireYear  Person      -> integer
  ex:hIndex    Person      -> integer   (not for PhD students)
  ex:email     Person      -> string
  ex:level     Course      -> "Bachelor" | "Master"
  ex:credits   Course      -> integer (ECTS)
  ex:year      Publication -> integer
  ex:venue     Publication -> string   e.g. "NeurIPS", "Remote Sensing"
  ex:citations Publication -> integer
  rdfs:label   every individual -> its name as a language-tagged string, e.g. "Anna Smirnova"@en

NAMING CONVENTIONS FOR CONSTANTS
  IRI local name = the English name with every run of non-alphanumeric
  characters replaced by "_":
     "Faculty of Computer Science"  -> ex:Faculty_of_Computer_Science
     "Department of Applied Economics" -> ex:Department_of_Applied_Economics
     "Machine Learning" (area)      -> ex:Machine_Learning
     person "Ivan Volkov"           -> ex:Ivan_Volkov
  Labels are @en-tagged, so compare them with STR(): FILTER(STR(?l) = "...").
  If you are not sure about the exact name, call find_entity first.
"""

EXAMPLES = """
EXAMPLES (they illustrate query patterns only - they do NOT contain answers;
you must always execute a query to get the facts):

Q: Which departments belong to the Faculty of Mathematics?
SPARQL:
  SELECT ?dept ?name WHERE {
    ?dept ex:partOf ex:Faculty_of_Mathematics ; rdfs:label ?name . }

Q: How many Master courses are worth more than 5 credits?
SPARQL:
  SELECT (COUNT(?c) AS ?n) WHERE {
    ?c a ex:Course ; ex:level "Master" ; ex:credits ?cr . FILTER(?cr > 5) }

Q: Which people working at the Perm campus are interested in Operations Research?
SPARQL:
  SELECT DISTINCT ?name WHERE {
    ?p ex:worksIn/ex:partOf/ex:locatedIn ?campus ;
       ex:researchInterest ex:Operations_Research ; rdfs:label ?name .
    ?campus ex:city "Perm" . }

Q: List venues by number of papers published since 2020.
SPARQL:
  SELECT ?venue (COUNT(?pub) AS ?n) WHERE {
    ?pub a ex:Publication ; ex:venue ?venue ; ex:year ?y . FILTER(?y >= 2020) }
  GROUP BY ?venue ORDER BY DESC(?n)
"""

SYSTEM_PROMPT = f"""You are a question-answering assistant over a university
knowledge graph (RDF). You can ONLY learn facts by querying the graph with the
MCP tools. Never answer from your own knowledge or from the examples.

Tools:
  - sparql_query(query): run a SPARQL 1.1 SELECT/ASK query.
  - find_entity(text, cls): find the exact IRI of a named entity by its label.
  - describe_entity(iri): list all triples around one entity (exploration).

{VOCABULARY}
{EXAMPLES}

PROCEDURE
1. Identify the constants in the question (people, faculties, courses ...).
   If unsure of their exact IRI, resolve them with find_entity.
2. Write a SPARQL query using ONLY the vocabulary above and run it with sparql_query.
3. Check the result. If there is an error, 0 rows, or the result does not
   answer the question, analyse why (wrong IRI? wrong direction of a property?
   missing subclass path? literal datatype/language tag?), fix the query
   and run it again. Make up to 4 attempts before giving up.
4. Answer in concise natural language based only on the query results.
   For a yes/no question, prefer an ASK query, and START the answer with
   "Yes" or "No" exactly matching the result (ASK true -> "Yes", false -> "No";
   an empty SELECT for the asked condition also means "No").
   After the answer, show the final SPARQL query in a ```sparql block.
   If after several attempts nothing is found, say that the graph does not
   contain the answer.
"""


def make_server() -> MCPServerStdio:
    return MCPServerStdio(
        sys.executable,
        args=[str(HERE / "sparql_mcp_server.py")],
        env={**os.environ},
        timeout=30,
        max_retries=4,          # tool errors are sent back to the LLM as retries
    )


def make_agent(model=None) -> Agent:
    return Agent(
        model or get_model(),
        system_prompt=SYSTEM_PROMPT,
        toolsets=[make_server()],
        retries=4,
    )


async def run_with_retry(agent: Agent, question: str, attempts: int = 6, **kw):
    """agent.run() that waits and retries on transient provider errors
    (HTTP 429 rate limit / 5xx overloaded) - common on free API tiers."""
    import httpx
    from pydantic_ai.exceptions import ModelHTTPError

    for i in range(attempts):
        try:
            return await agent.run(question, **kw)
        except (ModelHTTPError, httpx.TransportError) as e:
            code = getattr(e, "status_code", None)  # None = connection dropped
            # Gemini answers 400 "User location is not supported" while a VPN reconnects
            vpn_glitch = code == 400 and "location is not supported" in str(e)
            if (code is not None and code not in (429, 500, 502, 503, 504) and not vpn_glitch) \
                    or i == attempts - 1:
                raise
            wait = 15 * (i + 1)
            print(f"  [provider error {code or type(e).__name__}, retrying in {wait}s]",
                  file=sys.stderr)
            await asyncio.sleep(wait)


def print_trace(result):
    """Show every tool call the agent made (the SPARQL attempts)."""
    for msg in result.all_messages():
        if isinstance(msg, ModelResponse):
            for part in msg.parts:
                if isinstance(part, ToolCallPart):
                    args = part.args_as_dict()
                    body = args.get("query") or args
                    print(f"  -> {part.tool_name}: {body}")


DEMO_QUESTIONS = [
    "Who is the dean of the Faculty of Computer Science?",
    "How many PhD students are there in total?",
    "Which professors interested in Machine Learning work in Saint Petersburg?",
    "Which courses does the head of the Department of Software Engineering teach?",
    "Who is the most cited author among people from the Faculty of Economic Sciences?",
    "Who supervises PhD students and has an h-index above 30?",
]


async def main():
    agent = make_agent()
    interactive = "-i" in sys.argv
    questions = [a for a in sys.argv[1:] if a != "-i"] or ([] if interactive else DEMO_QUESTIONS)
    async with agent:  # starts the MCP server subprocess once
        for q in questions:
            result = await run_with_retry(agent, q)
            print(f"\n=== Q: {q}")
            print_trace(result)
            print(f"A: {result.output}")
        if interactive:
            history = None
            while True:
                try:
                    q = input("\nYou> ").strip()
                except EOFError:
                    break
                if q.lower() in {"exit", "quit", ""}:
                    break
                result = await run_with_retry(agent, q, message_history=history)
                print_trace(result)
                print(f"Agent> {result.output}")
                history = result.all_messages()


if __name__ == "__main__":
    asyncio.run(main())
