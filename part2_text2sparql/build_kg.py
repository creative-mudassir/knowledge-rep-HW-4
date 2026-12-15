"""
Builds a small synthetic university knowledge graph (HSE-staff style) and
writes it to university.ttl. All people are fictional.

    python part2_text2sparql/build_kg.py
"""
import random
import re
from pathlib import Path

from rdflib import RDF, RDFS, XSD, Graph, Literal, Namespace, OWL

EX = Namespace("http://example.org/univ#")
OUT = Path(__file__).with_name("university.ttl")
random.seed(42)


def iri(text: str):
    """Constant naming convention: words joined by '_', only [A-Za-z0-9_]."""
    return EX[re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_")]


g = Graph()
g.bind("ex", EX)

# ------------------------------------------------------------------ schema
classes = {
    "Campus": None, "Faculty": None, "Department": None, "Course": None,
    "Publication": None, "ResearchArea": None,
    "Person": None, "Professor": "Person", "AssociateProfessor": "Person",
    "SeniorLecturer": "Person", "PhDStudent": "Person",
}
for c, sup in classes.items():
    g.add((EX[c], RDF.type, OWL.Class))
    if sup:
        g.add((EX[c], RDFS.subClassOf, EX[sup]))

obj_props = ["locatedIn", "partOf", "worksIn", "headOf", "deanOf", "teaches",
             "authorOf", "researchInterest", "supervises", "offeredBy"]
data_props = ["hireYear", "hIndex", "email", "level", "credits", "year",
              "venue", "citations", "city"]
for p in obj_props:
    g.add((EX[p], RDF.type, OWL.ObjectProperty))
for p in data_props:
    g.add((EX[p], RDF.type, OWL.DatatypeProperty))


def node(name, cls, **props):
    s = iri(name)
    g.add((s, RDF.type, EX[cls]))
    g.add((s, RDFS.label, Literal(name, lang="en")))
    for k, v in props.items():
        g.add((s, EX[k], v if not isinstance(v, (int, str)) else
               Literal(v, datatype=XSD.integer) if isinstance(v, int) else Literal(v)))
    return s


# ---------------------------------------------------------------- campuses
campuses = {
    "Moscow Campus": "Moscow", "Saint Petersburg Campus": "Saint Petersburg",
    "Nizhny Novgorod Campus": "Nizhny Novgorod", "Perm Campus": "Perm",
}
for c, city in campuses.items():
    node(c, "Campus", city=city)

faculties = {
    "Faculty of Computer Science": ("Moscow Campus", [
        "Department of Big Data and Information Retrieval",
        "Department of Software Engineering",
        "Department of Theoretical Computer Science"]),
    "Faculty of Economic Sciences": ("Moscow Campus", [
        "Department of Applied Economics", "Department of Econometrics"]),
    "Faculty of Mathematics": ("Moscow Campus", [
        "Department of Algebra", "Department of Geometry and Topology"]),
    "Faculty of Informatics and Applied Mathematics": ("Saint Petersburg Campus", [
        "Department of Applied Mathematics", "Department of Data Analysis"]),
    "Faculty of Physics": ("Nizhny Novgorod Campus", [
        "Department of Quantum Physics"]),
    "Faculty of Management": ("Perm Campus", [
        "Department of Business Informatics"]),
}
dept_fac = {}
for f, (campus, depts) in faculties.items():
    node(f, "Faculty")
    g.add((iri(f), EX.locatedIn, iri(campus)))
    for d in depts:
        node(d, "Department")
        g.add((iri(d), EX.partOf, iri(f)))
        dept_fac[d] = f

areas = ["Machine Learning", "Natural Language Processing", "Knowledge Graphs",
         "Computer Vision", "Earth Observation", "Econometrics", "Game Theory",
         "Algebraic Geometry", "Topology", "Quantum Computing",
         "Software Testing", "Information Retrieval", "Operations Research",
         "Bioinformatics", "Financial Mathematics"]
for a in areas:
    node(a, "ResearchArea")

area_by_fac = {
    "Faculty of Computer Science": areas[:5] + ["Software Testing", "Information Retrieval"],
    "Faculty of Economic Sciences": ["Econometrics", "Game Theory", "Financial Mathematics"],
    "Faculty of Mathematics": ["Algebraic Geometry", "Topology", "Game Theory"],
    "Faculty of Informatics and Applied Mathematics": ["Machine Learning", "Operations Research",
                                                       "Bioinformatics", "Computer Vision"],
    "Faculty of Physics": ["Quantum Computing", "Machine Learning"],
    "Faculty of Management": ["Operations Research", "Information Retrieval"],
}

# ------------------------------------------------------------------- people
first = ["Ivan", "Anna", "Sergey", "Maria", "Dmitry", "Elena", "Alexey", "Olga",
         "Nikolay", "Tatiana", "Pavel", "Irina", "Andrey", "Natalia", "Mikhail",
         "Ekaterina", "Roman", "Svetlana", "Kirill", "Yulia", "Artem", "Daria"]
last = ["Volkov", "Smirnova", "Orlov", "Kuznetsova", "Sokolov", "Lebedeva",
        "Morozov", "Pavlova", "Fedorov", "Belova", "Zaitsev", "Golubeva",
        "Vinogradov", "Bogdanova", "Kozlov", "Novikova", "Egorov", "Titova"]
used = set()


def new_name():
    while True:
        f, l = random.choice(first), random.choice(last)
        female = f.endswith("a") or f in {"Irina", "Daria", "Yulia"}
        if female != l.endswith("a"):
            continue
        if (f, l) not in used:
            used.add((f, l))
            return f"{f} {l}"


ranks = ["Professor", "AssociateProfessor", "SeniorLecturer"]
staff_by_dept = {}
for d, f in dept_fac.items():
    staff = []
    for i in range(random.randint(3, 6)):
        name = new_name()
        rank = "Professor" if i == 0 else random.choice(ranks)
        s = node(name, rank, hireYear=random.randint(1998, 2024),
                 hIndex=random.randint(2, 45) if rank != "SeniorLecturer" else random.randint(0, 12),
                 email=name.lower().replace(" ", ".") + "@univ.example.org")
        g.add((s, EX.worksIn, iri(d)))
        for a in random.sample(area_by_fac[f], k=random.randint(1, 2)):
            g.add((s, EX.researchInterest, iri(a)))
        staff.append((name, rank))
    staff_by_dept[d] = staff
    g.add((iri(staff[0][0]), EX.headOf, iri(d)))

for f in faculties:
    depts = [d for d in dept_fac if dept_fac[d] == f]
    dean = random.choice(staff_by_dept[depts[0]])[0]
    g.add((iri(dean), EX.deanOf, iri(f)))

# PhD students + supervisors
for d, staff in staff_by_dept.items():
    profs = [n for n, r in staff if r in ("Professor", "AssociateProfessor")]
    for _ in range(random.randint(0, 3)):
        name = new_name()
        s = node(name, "PhDStudent", hireYear=random.randint(2019, 2025))
        g.add((s, EX.worksIn, iri(d)))
        g.add((iri(random.choice(profs)), EX.supervises, s))

# ------------------------------------------------------------------ courses
course_names = {
    "Faculty of Computer Science": ["Deep Learning", "Introduction to Programming",
        "Knowledge Graphs and Semantic Web", "Natural Language Processing",
        "Software Architecture", "Algorithms and Data Structures", "Computer Vision"],
    "Faculty of Economic Sciences": ["Microeconomics", "Advanced Econometrics",
        "Behavioral Economics", "Time Series Analysis"],
    "Faculty of Mathematics": ["Linear Algebra", "Calculus", "Algebraic Topology",
        "Probability Theory"],
    "Faculty of Informatics and Applied Mathematics": ["Optimization Methods",
        "Machine Learning Fundamentals", "Statistical Learning", "Bioinformatics Algorithms"],
    "Faculty of Physics": ["Quantum Mechanics", "Quantum Computing Basics"],
    "Faculty of Management": ["Business Process Modelling", "Data-Driven Management"],
}
for f, courses in course_names.items():
    teachers = [n for d in dept_fac if dept_fac[d] == f for n, _ in staff_by_dept[d]]
    for c in courses:
        s = node(c, "Course", level=random.choice(["Bachelor", "Master"]),
                 credits=random.choice([3, 4, 5, 6, 8]))
        g.add((s, EX.offeredBy, iri(f)))
        for t in random.sample(teachers, k=random.randint(1, 2)):
            g.add((iri(t), EX.teaches, s))

# ------------------------------------------------------------- publications
venues = ["NeurIPS", "ICML", "ACL", "ISWC", "CVPR", "Econometrica",
          "Journal of Algebra", "Physical Review A", "IEEE Access",
          "Remote Sensing", "Bioinformatics"]
title_words = ["Scalable", "Robust", "Efficient", "Neural", "Graph-Based",
               "Probabilistic", "Sparse", "Adaptive", "Interpretable", "Federated"]
title_obj = ["Embeddings", "Estimators", "Representations", "Transformers",
             "Equilibria", "Manifolds", "Sheaves", "Qubits", "Retrieval", "Segmentation"]
researchers = [n for st in staff_by_dept.values() for n, r in st if r != "SeniorLecturer"]
titles = set()
for i in range(90):
    while True:
        t = f"{random.choice(title_words)} {random.choice(title_obj)} for " \
            f"{random.choice(areas)}"
        if t not in titles:
            titles.add(t)
            break
    s = node(t, "Publication", year=random.randint(2015, 2026),
             venue=random.choice(venues), citations=random.randint(0, 400))
    for a in random.sample(researchers, k=random.randint(1, 3)):
        g.add((iri(a), EX.authorOf, s))

g.serialize(OUT, format="turtle")
print(f"Wrote {len(g)} triples to {OUT}")
