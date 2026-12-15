# Bonus Homework 4: KG question answering with a SPARQL MCP agent

```
kgqa/
├── common_model.py                  # picks the LLM provider from env vars
├── requirements.txt
├── part1_text2sql/
│   └── text2sql_agent.py            # Step 1: tutorial Text-to-SQL agent (SQLite)
└── part2_text2sparql/
    ├── build_kg.py                  # builds the synthetic university KG
    ├── university.ttl               # generated KG (1304 triples)
    ├── sparql_mcp_server.py         # MCP server: SPARQL engine (RDFlib or PyOxigraph)
    ├── text2sparql_agent.py         # Step 2: Text-to-SPARQL agent (MCP client)
    ├── test_offline.py              # end-to-end test with a scripted fake LLM (no API key)
    └── evaluate.py                  # 12-question benchmark with gold SPARQL
```

## 1. Step 1: Text-to-SQL (the tutorial)

`part1_text2sql/text2sql_agent.py` follows the dev.to tutorial: a PydanticAI `Agent`, an in-memory
SQLite `employees` table and a `run_query` tool. When a query is invalid, the tool raises `ModelRetry`,
so the LLM sees the error and writes a corrected query. I fixed three problems in the article's code:

* The article's prompt says "return ONLY the SQL", but the agent has to answer in natural language.
* The article only allows queries that start with `SELECT`. My version also allows `WITH` and blocks write keywords.
* SQLite is opened with `check_same_thread=False`, because PydanticAI runs sync tools in a thread pool.

## 2. Step 2: SQL → SPARQL, SQLite → SPARQL engine, tool → MCP

| Text-to-SQL | Text-to-SPARQL |
|---|---|
| SQLite table `employees` | RDF graph `university.ttl` (RDFlib **or** PyOxigraph, `SPARQL_ENGINE=oxigraph`) |
| `@agent.tool run_query` inside the agent | separate **MCP server** (`FastMCP`, stdio) with tools `sparql_query`, `find_entity`, `describe_entity` |
| table schema in the prompt | **KG vocabulary** in the prompt: classes, subclass hierarchy, properties with domain/range, datatypes, constant-naming convention |
| `ModelRetry` on SQLite error | an MCP tool error (`isError`) becomes a `ModelRetry`, and the prompt asks for up to 4 repair attempts (error, 0 rows, or an implausible result) |

The agent (`text2sparql_agent.py`) is a PydanticAI agent with `toolsets=[MCPServerStdio(...)]`. It starts the server
as a subprocess and finds the tools through the MCP protocol. Because the server is a standard MCP server,
other MCP clients (Claude Desktop, MCP Inspector via `mcp dev part2_text2sparql/sparql_mcp_server.py`) can also use it.

### The knowledge graph
The KG is synthetic and HSE-like. All people are fictional. It has 4 campuses, 6 faculties, 12 departments, about 60 staff,
17 PhD students, 26 courses, 90 publications and 15 research areas.
Classes: `Campus, Faculty, Department, Course, Publication, ResearchArea, Person ⊃ {Professor, AssociateProfessor, SeniorLecturer, PhDStudent}`.
Properties: `locatedIn, partOf, worksIn, headOf, deanOf, teaches, offeredBy, authorOf, researchInterest, supervises,
city, hireYear, hIndex, email, level, credits, year, venue, citations, rdfs:label`.

### Prompt design
* **Vocabulary**: every class and property, with domain → range. The prompt also gives conventions:
  individuals carry only their most specific class, so use `rdf:type/rdfs:subClassOf*`; labels are `@en`, so compare them with `STR()`;
  IRI = name with non-alphanumerics replaced by `_`.
* **Few-shot Text2SPARQL examples**: these show query patterns (property paths, COUNT+FILTER, GROUP BY, chained joins)
  and contain **no answers**. Each example uses different entities and question shapes from the benchmark. The prompt
  states that facts may only come from tool results.
* **Entity linking tool** `find_entity`: the LLM can resolve "the CS faculty" → `ex:Faculty_of_Computer_Science`
  by querying the graph. It does not guess the IRI.
* **Multi-attempt loop**: tool errors come back to the LLM (`max_retries=4`). The prompt also asks the LLM to re-query when it gets 0 rows.
* **Safety**: only SELECT/ASK queries are accepted (SPARQL Update is rejected). Results are capped at 50 rows.
* **Direction hint** (added after error analysis, see Results): when a query returns 0 rows or ASK `false`, the
  MCP server checks every `ex:Constant ex:prop` / `ex:prop ex:Constant` pattern against the classes that actually
  occur as subject/object of that property (derived from the graph at start-up, so it is schema knowledge, not answers)
  and appends e.g. *"ex:Faculty_of_Physics is a ex:Faculty, but the SUBJECT of ex:deanOf is always a Person. Wrong
  direction? Try `?x ex:deanOf ex:Faculty_of_Physics`"*. The LLM still has to write and run the fixed query itself.
* **Yes/no questions**: the prompt asks for an ASK query and an answer that starts with "Yes"/"No" matching the result.

## 3. How to run

```bash
pip install -r requirements.txt
python part2_text2sparql/build_kg.py               # (re)generate university.ttl

# no API key needed:
python part2_text2sparql/test_offline.py           # full MCP pipeline with a scripted LLM, incl. a retry
python part2_text2sparql/evaluate.py --gold        # gold answers of the benchmark

# with an LLM (pick one):
export OPENAI_API_KEY=sk-...                        # default MODEL=openai:gpt-4o-mini
export MODEL=google-gla:gemini-2.5-flash GEMINI_API_KEY=...      # free tier
export BASE_URL=https://api.groq.com/openai/v1 MODEL=llama-3.3-70b-versatile API_KEY=...
export BASE_URL=http://localhost:11434/v1 MODEL=qwen2.5:14b API_KEY=ollama  # local Ollama

python part1_text2sql/text2sql_agent.py
python part2_text2sparql/text2sparql_agent.py                    # demo questions + SPARQL trace
python part2_text2sparql/text2sparql_agent.py -i                 # interactive chat
SPARQL_ENGINE=oxigraph python part2_text2sparql/evaluate.py      # benchmark, prints accuracy
```

## 4. Results

The offline test passes with both engines. RDFlib and PyOxigraph return identical results.
Example trace (scripted LLM; the second query is deliberately broken to exercise the retry):

```
-> find_entity: {'text': 'computer science', 'cls': 'Faculty'}
-> sparql_query: SELECT ?name WHERE { ?p ex:deanOf ex:Faculty_of_Computer_Science  rdfs:label ?name
   (error returned to the LLM: "SPARQL error: Expected SelectQuery ...")
-> sparql_query: SELECT ?name WHERE { ?p ex:deanOf ex:Faculty_of_Computer_Science ; rdfs:label ?name . }
ANSWER: The dean of the Faculty of Computer Science is Sergey Morozov.
```

### LLM runs

**Model:** `google-gla:gemini-2.5-flash` (Gemini API, free tier), PydanticAI 1.107, MCP 1.30.

**Part 1 (Text-to-SQL):** all 3 demo questions answered correctly (checked by hand against the 5 rows):
average salary per department 112,500 / 85,000 / 92,500; most recent hire Dave (2022-01-10); 2 employees earn > 100k.

**Part 2 demo:** all 6 demo questions answered correctly (checked with hand-written SPARQL).

**Benchmark (`evaluate.py`, 12 questions):**

| System version | RDFlib | PyOxigraph |
|---|---|---|
| original prompt / server | 11/12 (92%) | 12/12 (100%) |
| + direction note & yes/no rule in prompt | 11/12* | 12/12 |
| **+ server direction hint, `describe_entity` fix (final)** | **12/12 (100%)** | **12/12 (100%)** |

\* the miss was a dropped network connection (no answer), not a wrong answer; the retry now also covers this.

### Error analysis
**Q12 "Is the dean of the Faculty of Physics also the head of a department?"** failed in the first RDFlib run
for two reasons:
1. *Wrong property direction*: the model wrote `ex:Faculty_of_Physics ex:deanOf ?dean` (the vocabulary says
   `Person ex:deanOf Faculty`), got 0 rows and spent ~8 tool calls exploring. The same mistake happened in the demo
   (`ex:Department_of_Software_Engineering ex:headOf ?head`).
2. *Self-contradictory yes/no answer*: after finding that `headOf` is empty for the dean it still answered
   "**Yes**, ... but he is not the head of any department", so the scorer (which reads the leading yes/no) marked it wrong.

The prompt rule fixed (2), but not (1): with only the prompt change the ASK was still reversed and returned `false`
*for the wrong reason*, so it was scored correct by luck. The server-side direction hint fixes (1) for constants.
Final RDFlib trace:

```
-> sparql_query: ASK { ex:Faculty_of_Physics ex:deanOf ?dean . ?dean ex:headOf ?dept . }
   (false + WARNING: "ex:Faculty_of_Physics is a ex:Faculty, but the SUBJECT of ex:deanOf is always a ...Person...
    Wrong direction? Try ?x ex:deanOf ex:Faculty_of_Physics .")
-> sparql_query: ASK { ?dean ex:deanOf ex:Faculty_of_Physics . ?dean ex:headOf ?dept . }
-> sparql_query: SELECT ?deanName WHERE { ?dean ex:deanOf ex:Faculty_of_Physics ; rdfs:label ?deanName . }
-> sparql_query: SELECT ?deptName WHERE { ex:Andrey_Sokolov ex:headOf ?dept . ?dept rdfs:label ?deptName . }
ANSWER: No, the dean of the Faculty of Physics is not the head of any department.
```

**Remaining limitation.** In the final PyOxigraph run the model wrote
`ASK { ?faculty rdfs:label "Faculty of Physics"@en ; ex:deanOf ?dean . ?dean ex:headOf ?dept . }`:
the direction is again reversed, but the faculty is a *variable* bound via its label, so the hint (which only checks
IRI constants) did not fire, and the reversed ASK gives `false` = the gold answer. So that 12/12 contains one
answer that is right by luck. ASK questions whose gold answer is `false` are weak tests for this reason; a stricter
check would also need the dean's label or a SELECT. The scorer also counts an answer as correct when all gold values
appear in the text, so it does not punish extra (wrong) names.

**Other observations**
* Q10 is ambiguous: the gold query takes PhD students who work in Data Analysis; the model took supervisors who work
  there. Both give the same two people in this graph.
* `describe_entity` failed when the model passed a full IRI (`http://example.org/univ#...`); it now wraps it in `<...>`.
* Scorer bug fixed: a crashed run was scored by searching the gold values in the error text, so
  `status_code: 400` matched gold "4". Crashed runs now always count as wrong.
* Free-tier Gemini often returns 429 / 503 or drops the connection (and 400 "User location is not supported" when a
  VPN reconnects); `run_with_retry` waits and retries the question, which does not change what the agent sees.
