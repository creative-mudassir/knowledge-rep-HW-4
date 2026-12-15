"""
Small benchmark: natural-language questions with gold SPARQL queries.

    python part2_text2sparql/evaluate.py --gold     # only print gold answers (no LLM needed)
    python part2_text2sparql/evaluate.py            # run the agent and score it

Scoring: a question counts as correct if every gold answer value
(names / numbers) appears in the agent's final answer text.
"""
import asyncio
import sys
import time

import sparql_mcp_server as kg
from text2sparql_agent import make_agent, print_trace, run_with_retry

BENCH = [
    ("Who is the dean of the Faculty of Physics?",
     "SELECT ?n WHERE { ?p ex:deanOf ex:Faculty_of_Physics ; rdfs:label ?n }"),
    ("In which city is the Faculty of Management located?",
     "SELECT ?c WHERE { ex:Faculty_of_Management ex:locatedIn/ex:city ?c }"),
    ("How many departments does the Faculty of Computer Science have?",
     "SELECT (COUNT(?d) AS ?n) WHERE { ?d ex:partOf ex:Faculty_of_Computer_Science }"),
    ("How many PhD students are there in total?",
     "SELECT (COUNT(?p) AS ?n) WHERE { ?p a ex:PhDStudent }"),
    ("Who teaches Deep Learning?",
     "SELECT ?n WHERE { ?p ex:teaches ex:Deep_Learning ; rdfs:label ?n }"),
    ("Which professors (full professors) are interested in Knowledge Graphs?",
     "SELECT ?n WHERE { ?p a ex:Professor ; ex:researchInterest ex:Knowledge_Graphs ; rdfs:label ?n }"),
    ("Which publication has the most citations?",
     "SELECT ?t WHERE { ?x ex:citations ?c ; rdfs:label ?t } ORDER BY DESC(?c) LIMIT 1"),
    ("Who has the highest h-index in the Faculty of Mathematics?",
     """SELECT ?n WHERE { ?p ex:worksIn/ex:partOf ex:Faculty_of_Mathematics ;
          ex:hIndex ?h ; rdfs:label ?n } ORDER BY DESC(?h) LIMIT 1"""),
    ("How many publications appeared at NeurIPS after 2020?",
     """SELECT (COUNT(?x) AS ?n) WHERE { ?x ex:venue "NeurIPS" ; ex:year ?y . FILTER(?y > 2020) }"""),
    ("Who supervises PhD students in the Department of Data Analysis?",
     """SELECT DISTINCT ?n WHERE { ?s ex:worksIn ex:Department_of_Data_Analysis .
          ?p ex:supervises ?s ; rdfs:label ?n }"""),
    ("Which courses are offered by faculties located in Moscow?",
     """SELECT ?n WHERE { ?c ex:offeredBy/ex:locatedIn/ex:city "Moscow" ; rdfs:label ?n }"""),
    ("Is the dean of the Faculty of Physics also the head of a department?",
     "ASK { ?p ex:deanOf ex:Faculty_of_Physics ; ex:headOf ?d }"),
]


def gold_values(q):
    _, rows = kg._run(q)
    return [cell for row in rows for cell in row]


async def run_agent():
    agent = make_agent()
    correct = 0
    async with agent:
        for i, (question, gold_q) in enumerate(BENCH, 1):
            gold = gold_values(gold_q)
            t = time.time()
            try:
                res = await run_with_retry(agent, question)
                out = res.output
            except Exception as e:  # e.g. too many retries
                res, out = None, f"FAILED: {e}"
            low = out.lower()
            if res is None:  # a crashed run is always wrong (its error text
                ok = False   # may accidentally contain a gold number, e.g. "400")
            elif gold in (["true"], ["false"]):  # ASK question -> yes / no
                ok = ("yes" if gold == ["true"] else "no") in low.split("```")[0][:40]
            else:
                ok = all(g.lower() in low for g in gold)
            correct += ok
            print(f"\n[{i}] {question}\n gold: {gold}\n {'OK ' if ok else 'BAD'} "
                  f"({time.time() - t:.1f}s)")
            if res:
                print_trace(res)
            print(" answer:", out.split("```")[0].strip()[:300])
    print(f"\nAccuracy: {correct}/{len(BENCH)} = {correct / len(BENCH):.0%}")


if __name__ == "__main__":
    if "--gold" in sys.argv:
        for q, s in BENCH:
            print(f"{q}\n   -> {gold_values(s)}")
    else:
        asyncio.run(run_agent())
