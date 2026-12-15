"""
SPARQL MCP server: exposes a local RDF knowledge graph to an LLM agent via
the Model Context Protocol (stdio transport).

Tools
  * sparql_query(query)     - run a read-only SELECT / ASK query
  * find_entity(text, cls)  - look up IRIs by (part of) their rdfs:label
  * describe_entity(iri)    - all outgoing / incoming triples of one node

Engine (env SPARQL_ENGINE): "rdflib" (default) or "oxigraph" (pyoxigraph).
KG file   (env KG_FILE)   : defaults to university.ttl next to this file.

Stand-alone run (for debugging with `mcp dev` / MCP Inspector):
    python part2_text2sparql/sparql_mcp_server.py
"""
import os
import re
from pathlib import Path

from mcp.server.fastmcp import FastMCP

KG_FILE = os.getenv("KG_FILE", str(Path(__file__).with_name("university.ttl")))
ENGINE = os.getenv("SPARQL_ENGINE", "rdflib").lower()
MAX_ROWS = int(os.getenv("MAX_ROWS", "50"))

PREFIXES = """PREFIX ex: <http://example.org/univ#>
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
PREFIX owl: <http://www.w3.org/2002/07/owl#>
"""


SHORT = {"http://example.org/univ#": "ex:",
         "http://www.w3.org/1999/02/22-rdf-syntax-ns#": "rdf:",
         "http://www.w3.org/2000/01/rdf-schema#": "rdfs:",
         "http://www.w3.org/2002/07/owl#": "owl:"}


def shorten(s: str) -> str:
    for long, short in SHORT.items():
        if s.startswith(long):
            return short + s[len(long):]
    return s


# ------------------------------------------------------------------ engines
class RdflibEngine:
    def __init__(self, path):
        from rdflib import Graph
        self.g = Graph()
        self.g.parse(path)

    def query(self, q):
        res = self.g.query(q)
        if res.type == "ASK":
            return ["answer"], [[str(res.askAnswer).lower()]]
        if res.type != "SELECT":
            raise ValueError("Only SELECT and ASK queries are supported.")
        vars_ = [str(v) for v in res.vars]
        rows = [[self._fmt(v) for v in row] for row in res]
        return vars_, rows

    @staticmethod
    def _fmt(v):
        if v is None:
            return ""
        return shorten(str(v))


class OxigraphEngine:
    def __init__(self, path):
        import pyoxigraph as ox
        self.ox = ox
        self.store = ox.Store()
        self.store.load(path=path, format=ox.RdfFormat.TURTLE)

    def query(self, q):
        res = self.store.query(q)
        if isinstance(res, self.ox.QueryBoolean):
            return ["answer"], [[str(bool(res)).lower()]]
        if not isinstance(res, self.ox.QuerySolutions):
            raise ValueError("Only SELECT and ASK queries are supported.")
        vars_ = [v.value for v in res.variables]
        rows = [[self._fmt(sol[v]) for v in vars_] for sol in res]
        return vars_, rows

    @staticmethod
    def _fmt(t):
        if t is None:
            return ""
        return shorten(t.value)


ENGINE_OBJ = OxigraphEngine(KG_FILE) if ENGINE == "oxigraph" else RdflibEngine(KG_FILE)

UPDATE_RE = re.compile(r"\b(INSERT|DELETE|LOAD|CLEAR|DROP|CREATE|COPY|MOVE|ADD)\b", re.I)


def _with_prefixes(q: str) -> str:
    """Add the standard prefixes if the model forgot them."""
    missing = [line for line in PREFIXES.strip().splitlines()
               if not re.search(r"PREFIX\s+" + re.escape(line.split()[1]), q, re.I)]
    return "\n".join(missing) + "\n" + q if missing else q


def _table(vars_, rows) -> str:
    if not rows:
        return ("Query executed successfully but returned 0 rows. "
                "Check IRIs (use find_entity), class/property names and filters.")
    shown = rows[:MAX_ROWS]
    out = [" | ".join(vars_)] + [" | ".join(r) for r in shown]
    if len(rows) > MAX_ROWS:
        out.append(f"... ({len(rows)} rows in total, first {MAX_ROWS} shown; "
                   f"use COUNT or LIMIT for large results)")
    else:
        out.append(f"({len(rows)} rows)")
    return "\n".join(out)


def _run(q):
    return ENGINE_OBJ.query(_with_prefixes(q))


# ------------------------------------------------- direction (domain/range) lint
# The KG has no rdfs:domain/range axioms, so we derive, for every ex: object
# property, which classes occur as its subject and as its object. This is
# schema knowledge only (classes), never instance answers.
def _schema():
    _, rows = _run("""SELECT DISTINCT ?p ?st ?ot WHERE {
        ?s ?p ?o . FILTER(STRSTARTS(STR(?p), STR(ex:)))
        ?s rdf:type/rdfs:subClassOf* ?st . ?o rdf:type/rdfs:subClassOf* ?ot }""")
    dom, rng = {}, {}
    for p, st, ot in rows:
        dom.setdefault(p, set()).add(st)
        rng.setdefault(p, set()).add(ot)
    return dom, rng


DOMAIN, RANGE = _schema()
_TERM = r"ex:[A-Za-z0-9_]+"


def _types(iri):
    _, rows = _run(f"SELECT DISTINCT ?t WHERE {{ {iri} rdf:type/rdfs:subClassOf* ?t }}")
    return {r[0] for r in rows}


def _direction_hints(q: str) -> list[str]:
    """Find patterns  <const> ex:prop ?x  /  ?x ex:prop <const>  whose constant
    has a class that never occurs in that position of the property."""
    body = re.sub(r'"[^"]*"', '""', q)
    hints = []
    for m in re.finditer(rf"(?<![\^/\w:])({_TERM})\s+({_TERM})(?![/\w])", body):
        s, p = m.groups()
        if p in DOMAIN and (ts := _types(s)) and not ts & DOMAIN[p]:
            hints.append(f"{s} is a {'/'.join(sorted(ts))}, but the SUBJECT of {p} is "
                         f"always a {'/'.join(sorted(DOMAIN[p]))}. Wrong direction? "
                         f"Try  ?x {p} {s} .")
    for m in re.finditer(rf"(?<![\^/\w:])({_TERM})\s+({_TERM})\s*[.;}}]", body):
        p, o = m.groups()
        if p in RANGE and (ts := _types(o)) and not ts & RANGE[p]:
            hints.append(f"{o} is a {'/'.join(sorted(ts))}, but the OBJECT of {p} is "
                         f"always a {'/'.join(sorted(RANGE[p]))}. Wrong direction? "
                         f"Try  {o} {p} ?x .")
    return list(dict.fromkeys(hints))


# ---------------------------------------------------------------- MCP server
mcp = FastMCP("sparql-kg", log_level="WARNING")


@mcp.tool()
def sparql_query(query: str) -> str:
    """Execute a read-only SPARQL 1.1 SELECT or ASK query on the university
    knowledge graph and return the result as a text table.
    Standard prefixes (ex:, rdf:, rdfs:, xsd:, owl:) are added automatically."""
    if UPDATE_RE.search(re.sub(r'"[^"]*"', "", query)):
        raise ValueError("SPARQL Update is not allowed - only SELECT/ASK queries.")
    try:
        vars_, rows = _run(query)
    except Exception as e:  # syntax / evaluation errors go back to the LLM
        raise ValueError(f"SPARQL error: {e}. Fix the query and try again.")
    out = _table(vars_, rows)
    if not rows or rows == [["false"]]:
        hints = _direction_hints(query)
        if hints:
            out += "\nWARNING - this empty/false result is probably caused by a query error:\n  " \
                   + "\n  ".join(hints)
    return out


@mcp.tool()
def find_entity(text: str, cls: str = "") -> str:
    """Find entities whose rdfs:label contains `text` (case-insensitive).
    Optionally restrict to a class, e.g. cls="Department" or cls="ex:Course".
    Use this to get the exact IRI of a constant mentioned in the question."""
    cls_iri = ""
    if cls:
        cls = cls.replace("ex:", "")
        cls_iri = f"?e rdf:type/rdfs:subClassOf* ex:{cls} ."
    safe = text.replace("\\", "").replace('"', "")
    q = f"""SELECT DISTINCT ?e ?label ?type WHERE {{
              ?e rdfs:label ?label ; rdf:type ?type . {cls_iri}
              FILTER(CONTAINS(LCASE(STR(?label)), LCASE("{safe}")))
              FILTER(?type != owl:Class)
            }} LIMIT 25"""
    vars_, rows = _run(q)
    return _table(vars_, rows)


@mcp.tool()
def describe_entity(iri: str) -> str:
    """Return all triples where the given entity (e.g. ex:Faculty_of_Physics)
    is the subject or the object. Useful to explore the neighbourhood of a node."""
    iri = iri.strip()
    if iri.startswith(("http://", "https://")):
        iri = f"<{iri}>"
    elif not iri.startswith(("ex:", "<")):
        iri = "ex:" + iri
    q = f"""SELECT ?direction ?p ?o WHERE {{
              {{ {iri} ?p ?o . BIND("out" AS ?direction) }}
              UNION
              {{ ?o ?p {iri} . BIND("in" AS ?direction) }}
            }} LIMIT 200"""
    try:
        vars_, rows = _run(q)
    except Exception as e:
        raise ValueError(f"Bad IRI {iri!r}: {e}")
    return _table(vars_, rows)


if __name__ == "__main__":
    mcp.run()  # stdio transport
