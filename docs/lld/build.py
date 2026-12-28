"""Builds docs/lld.html: the design as Mermaid diagrams, with the real source code behind every box.

Run again after code changes:  python3 docs/lld/build.py
"""
import ast, html, io, json, keyword, re, tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src/poster"
MODULES = {p.stem: p for p in sorted(SRC.glob("*.py")) if p.stem != "__init__"}
MODULES |= {"runner": SRC / "agent/runner.py", "slides": SRC / "slides/__init__.py"}

# --- every Python function, its code, and what it calls
funcs, trees, imported = {}, {}, {}
for mod, path in MODULES.items():
    text = path.read_text(encoding="utf-8")
    tree = ast.parse(text)
    trees[mod] = (text, {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))})

    # "from .research import check_claims" makes a bare name point to another file
    imported[mod] = {a.asname or a.name: f"{n.module}.{a.name}" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
                     and n.module in MODULES for a in n.names}

def resolve(mod, name, owner=None):
    if owner is None:
        there = imported[mod].get(name)
        if there and there.split(".")[1] in trees[there.split(".")[0]][1]: return there
        return f"{mod}.{name}" if name in trees[mod][1] else None
    return f"{owner}.{name}" if owner in trees and owner != mod and name in trees[owner][1] else None

def paint(mod, code):
    """HTML with colours and links to other project functions; also the set of functions used."""
    out, used, at = [], [], (1, 0)
    lines = code.splitlines(keepends=True)
    def gap(to):
        nonlocal at
        (r, c), (r2, c2) = at, to
        piece = lines[r-1][c:c2] if r == r2 else lines[r-1][c:] + "".join(lines[r:r2-1]) + (lines[r2-1][:c2] if r2 <= len(lines) else "")
        out.append(html.escape(piece)); at = to
    toks = list(tokenize.generate_tokens(io.StringIO(code).readline))
    for i, t in enumerate(toks):
        if t.type in (tokenize.NEWLINE, tokenize.NL, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER): continue
        gap(t.start)
        s, kind = html.escape(t.string), ""
        prev = toks[i-1].string if i else ""
        if t.type == tokenize.COMMENT: kind = "c"
        elif t.type == tokenize.STRING or tokenize.tok_name[t.type].startswith("FSTRING"): kind = "s"
        elif t.type == tokenize.NUMBER: kind = "n"
        elif t.type == tokenize.NAME:
            ref = None
            if prev in ("def", "class"): kind = "d"
            elif keyword.iskeyword(t.string): kind = "k"
            elif prev == ".": ref = resolve(mod, t.string, toks[i-2].string)
            elif not (i+1 < len(toks) and toks[i+1].string == "=" ): ref = resolve(mod, t.string)
            if ref:
                used.append(ref)
                out.append(f'<a data-ref="{ref}">{s}</a>'); at = t.end; continue
        out.append(f'<span class="{kind}">{s}</span>' if kind else s); at = t.end
    return "".join(out), list(dict.fromkeys(used))

for mod, (text, nodes) in trees.items():
    for name, node in nodes.items():
        first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
        code = "\n".join(text.splitlines()[first-1:node.end_lineno]) + "\n"
        body, used = paint(mod, code)
        me = f"{mod}.{name}"
        doc = (ast.get_docstring(node) or "").split("\n\n")[0].replace("\n", " ")
        funcs[me] = dict(name=name, file=str(MODULES[mod].relative_to(ROOT)), line=first, html=body, doc=doc,
                         calls=[u for u in used if u != me])

# --- pieces of files that are not Python
def snippet(ref, name, file, start, end, doc):
    text = (ROOT / file).read_text(encoding="utf-8").splitlines()
    funcs[ref] = dict(name=name, file=file, line=start, html=html.escape("\n".join(text[start-1:end])), doc=doc, calls=[])

def js(ref, name, needle, doc, calls):
    file = "src/poster/web/index.html"; text = (ROOT / file).read_text(encoding="utf-8").splitlines()
    at = next(i for i, l in enumerate(text) if needle in l)
    while re.match(r"\s|[})]", text[at]): at -= 1
    end, depth = at, 0
    while True:
        depth += sum(text[end].count(c) for c in "{([") - sum(text[end].count(c) for c in "})]")
        if depth <= 0: break
        end += 1
    snippet(ref, name, file, at+1, end+1, doc); funcs[ref]["calls"] = calls

def yaml(ref, name, needle, doc, calls):
    file = "template.yaml"; text = (ROOT / file).read_text(encoding="utf-8").splitlines()
    at = next(i for i, l in enumerate(text) if needle in l)
    while not re.match(r"  \w+:$", text[at]): at -= 1
    end = at + 1
    while end < len(text) and not re.match(r"( {0,2}\w|  #)", text[end]): end += 1
    snippet(ref, name, file, at+1, end, doc); funcs[ref]["calls"] = calls

def whole(ref, name, file, doc, calls=()):
    snippet(ref, name, file, 1, len((ROOT / file).read_text().splitlines()), doc); funcs[ref]["calls"] = list(calls)

yaml("aws.daily", "Daily schedule", '{"action":"discover"}', "EventBridge starts the worker once a day.", ["worker.handler"])
yaml("aws.tick", "30-minute check", '{"action":"tick"}', "EventBridge wakes the worker every 30 minutes to unblock stuck work.", ["worker.handler"])
yaml("aws.table", "DynamoDB table", "AWS::DynamoDB::Table", "Holds topics, drafts, runs, the lock and the settings.", [])
yaml("aws.bucket", "S3 bucket", "AWS::S3::Bucket", "Holds the slide images and PDFs. Private.", [])
js("page.api", "api()", "async function api(", "Every call from the page to the backend goes through here.", ["api.handler"])
js("page.pick", "Write draft button", "/pick`", "You approve a topic.", ["page.api", "api.pick_topic"])
js("page.redraft", "Redraft button", "/redraft`", "You ask for a rewrite.", ["page.api", "api.redraft"])
js("page.approve", "Approve step", "function askApprove(", "Shows the exact text and all slides, then approves that version.", ["page.api", "api.approve_draft"])
js("page.files", "Load the slides", "/files`", "Fetches links to all slides when a draft is opened.", ["page.api", "api.get_files"])
js("page.posted", "I posted it button", "/posted`", "You tell the app the post is on LinkedIn.", ["page.api", "api.posted_draft"])
js("page.publish", "Post to LinkedIn now", "const publish = (d, channel)", "The click on the last screen, with the version and the profile it showed.", ["page.api", "api.publish_draft"])
js("page.load", "Refresh the lists", "async function load(", "Reads topics and drafts again while work is going on.", ["page.api", "api.get_topics", "api.get_drafts"])
whole("skill.topics", "find-topics skill", "src/poster/agent/skills/find-topics/SKILL.md", "What Claude Code is told for the daily research.")
whole("skill.post", "write-post skill", "src/poster/agent/skills/write-post/SKILL.md", "What Claude Code is told for writing a post. This part is fixed.", ["skill.instructions", "skill.patterns"])
whole("skill.instructions", "Instructions", "src/poster/agent/skills/write-post/instructions.md", "Who reads the posts and what makes a good one. Can be edited on the page.")
whole("skill.patterns", "Story patterns", "src/poster/agent/skills/write-post/patterns.md", "The shapes a story can have. Can be edited on the page.")
whole("skill.settings", "Claude's permissions", "src/poster/agent/settings.json", "Claude may search, read pages and use its own folder. No shell.")

# --- links the code makes through the network, which no parser can see
for a, b in [("api._route", r) for r in funcs if r.startswith("api.") and funcs[r]["html"] and re.search(rf", {re.escape(r[4:])}\),", trees["api"][0])] + [
    ("api._invoke_worker", "worker.handler"), ("sandbox.launch", "runner.main"), ("runner.run_claude", "skill.topics"),
    ("runner.run_claude", "skill.post"), ("runner.run_claude", "skill.settings"), ("runner.deliver", "api._agent_result")]:
    if b not in funcs[a]["calls"]: funcs[a]["calls"].append(b)
for f in funcs.values(): f["by"] = []
for ref, f in funcs.items():
    for c in f["calls"]: funcs[c]["by"].append(ref)

# --- the diagrams. Box: id, function, short text. Arrow: from, to, words
G = {"page": "Your page (browser)", "aws": "AWS schedules", "api": "API Lambda", "worker": "Worker Lambda", "e2b": "E2B sandbox", "data": "Storage"}
DB, S3 = ("DB", "aws.table", "DynamoDB", "data"), ("S3", "aws.bucket", "S3 images and PDF", "data")
VIEWS = [
 dict(key="system", title="Whole system", dir="TB", note="Click a box to read its code. Blue underlined names in the code open the function they call.",
  boxes=[("PG","page.api","api()","page"),("DAY","aws.daily","Daily schedule","aws"),("TCK","aws.tick","30-minute check","aws"),
   ("AH","api.handler","handler()","api"),("AR","api._agent_result","_agent_result()","api"),("INV","api._invoke_worker","_invoke_worker()","api"),
   ("WH","worker.handler","handler()","worker"),("ST","worker._start","_start()","worker"),("FI","worker.finish","finish()","worker"),("FR","worker._write_free","_write_free()<br/>free models","worker"),
   ("LA","sandbox.launch","launch()","worker"),("RU","runner.main","main()<br/>runs Claude Code","e2b"),DB,S3],
  arrows=[("PG","AH","your key + request"),("AH","INV",""),("INV","WH","dispatch / free / finish"),("DAY","WH","discover"),("TCK","WH","tick"),("WH","ST",""),("ST","LA",""),("LA","RU","job + one-time pass"),("RU","AR","result + pass"),("AR","INV",""),("WH","FI",""),("WH","FR","free models chosen, or no Claude"),("AH","DB","read / write"),("WH","DB",""),("FI","S3","slides"),("FR","S3","slides")]),
 dict(key="research", title="1. Daily research", dir="TB", note="Runs once a day, or when you press the search button.",
  boxes=[("A","aws.daily","Daily schedule","aws"),("B","worker.handler","handler()","worker"),("C","worker.discover","discover()","worker"),("D","worker._start","_start()<br/>lock + run","worker"),("E","worker._task","_task()<br/>input + topics","worker"),("F","sandbox.create","create()","worker"),("F2","sandbox.launch","launch()","worker"),
   ("G1","runner.run_claude","run_claude()","e2b"),("G2","skill.topics","find-topics skill","e2b"),("H","runner.deliver","deliver()","e2b"),("I","api._agent_result","_agent_result()<br/>checks the pass","api"),("J","worker.finish","finish()","worker"),("K","worker._settle","_settle()","worker"),("L","sources.accept","sources.accept()<br/>checks + ranks","worker"),("M","worker._add_topics","_add_topics()","worker"),("X","worker._search_free","_search_free()<br/>free models","worker"),DB],
  arrows=[("A","B","discover"),("B","C",""),("C","D",""),("D","E",""),("D","F",""),("D","F2",""),("F2","G1","job + pass"),("G1","G2","follows"),("G1","H",""),("H","I","POST /api/agent/result"),("I","J","finish"),("J","K",""),("K","L",""),("K","M",""),("M","DB","suggested topics"),("C","X","exact words, or no Claude"),("X","M","")]),
 dict(key="draft", title="2. Topic to draft", dir="TB", note="Starts the moment you approve a topic. Claude writes one draft at a time, oldest approval first.",
  boxes=[("A","page.pick","Write draft button","page"),("B","api.pick_topic","pick_topic()<br/>saves approved_at","api"),("C","api._join_line","_join_line()","api"),("D","worker.dispatch","dispatch()","worker"),("D2","worker._start_next","_start_next()","worker"),("E","store.next_waiting","next_waiting()<br/>oldest first","data"),("F","worker._start","_start()","worker"),("F0","store.take_lock","take_lock()<br/>one at a time","data"),("F1","worker._claim","_claim()<br/>picked to drafting","worker"),("F2","worker._task","_task()<br/>input + prompt","worker"),("F3","skills.for_claude","for_claude()<br/>skills switched on","worker"),("G","sandbox.launch","launch()","worker"),
   ("H","runner.run_claude","run_claude()","e2b"),("H2","skill.post","write-post skill","e2b"),("I","runner.deliver","deliver()","e2b"),("J","api._agent_result","_agent_result()","api"),("K","worker.finish","finish()","worker"),("L","worker._settle","_settle()","worker"),("M","writer.accept","writer.accept()","worker"),("M2","research.check_claims","check_claims()<br/>finds each quote again","worker"),("N","worker._save","_save()","worker"),("O","worker._draw","_draw()","worker"),("P","slides.render","slides.render()","worker"),S3,DB],
  arrows=[("A","B","POST .../pick"),("B","C",""),("C","D","dispatch"),("D","D2",""),("D2","E",""),("D2","F",""),("F","F0",""),("F","F1",""),("F","F2",""),("F2","F3",""),("F","G",""),("G","H","job + pass"),("H","H2","follows"),("H","I",""),("I","J","post + slides as JSON"),("J","K","finish"),("K","L",""),("L","M",""),("M","M2",""),("L","N",""),("N","O",""),("O","P",""),("O","S3","PNGs + PDF"),("N","DB","draft: ready"),("K","D2","starts the next one")]),
 dict(key="review", title="3. Review and post", dir="TB", note="Nothing reaches LinkedIn by itself. You click on the last screen, or you copy an approved post by hand.",
  boxes=[("A","page.load","Refresh the lists","page"),("B","api.get_drafts","get_drafts()","api"),("C","page.files","Load the slides","page"),("D","api.get_files","get_files()<br/>links for 1 hour","api"),("E","page.approve","Approve step","page"),("F","api.approve_draft","approve_draft()<br/>exact version only","api"),("G","api._move","_move()","api"),("H","store.transition","transition()<br/>only if unchanged","data"),("P","page.publish","Post to LinkedIn now","page"),("Q","api.publish_draft","publish_draft()<br/>sent once, never again","api"),("R","buffer.publish","buffer.publish()","api"),("I","page.posted","I posted it button","page"),("J","api.posted_draft","posted_draft()","api"),("K","page.redraft","Redraft button","page"),("L","api.redraft","redraft()","api"),("M","worker.dispatch","dispatch()","worker"),S3,DB],
  arrows=[("A","B","GET /api/drafts"),("C","D","GET .../files"),("D","S3","signed links"),("E","F","POST .../approve"),("F","G","ready to approved"),("P","Q","POST .../publish"),("Q","H","approved to publishing"),("Q","R","only after that"),("I","J","POST .../posted"),("J","G","approved to posted"),("K","L","POST .../redraft"),("L","G","ready to waiting"),("L","M","dispatch"),("G","H",""),("B","DB",""),("H","DB","")]),
 dict(key="trouble", title="4. When things go wrong", dir="TB", note="Claude's limit, a dead sandbox, a crash, or an opening without proof.",
  boxes=[("A","aws.tick","30-minute check","aws"),("B","worker.tick","tick()","worker"),("C","worker._expire","_expire()<br/>no answer in time","worker"),("C2","sandbox.kill","kill()","worker"),("D","worker._finish","_finish()","worker"),("E","worker._settle","_settle()","worker"),("F","worker._put_back","_put_back()<br/>Claude limit","worker"),("G","worker._fail","_fail()<br/>keeps the notes","worker"),("H","worker._repair","_repair()<br/>opening or slides","worker"),("I","writer.repair","writer.repair()<br/>free model, one try","worker"),("J","worker._start_next","_start_next()<br/>next in line","worker"),("K","api.free_topic","free_topic()<br/>Use free model","api"),("L","worker.free","free()","worker"),("M","worker._write_free","_write_free()","worker"),("N","worker._save","_save()","worker"),DB],
  arrows=[("A","B","tick"),("B","C","expired run"),("C","C2",""),("C","G",""),("B","D","unfinished answer"),("D","E",""),("E","F","limit"),("E","G","error"),("E","H","weak opening or slides"),("H","I",""),("H","N",""),("H","G","repair failed"),("B","J",""),("F","DB","waiting, resumes at"),("G","DB","failed, can retry"),("K","L","free"),("L","M",""),("M","N",""),("N","DB","ready")]),
]
def mermaid(v):
    out = [f"flowchart {v['dir']}"]
    for g, title in G.items():
        mine = [b for b in v["boxes"] if b[3] == g]
        if mine:
            out.append(f'subgraph g_{g}["{title}"]')
            out += [f'{i}[("{t}")]:::{g}' if r.startswith("aws.table") or r.startswith("aws.bucket") else f'{i}["{t}"]:::{g}' for i, r, t, _ in mine]
            out.append("end")
    out += [f'{a} -->|"{w}"| {b}' if w else f"{a} --> {b}" for a, b, w in v["arrows"]]
    out += ["classDef page fill:#fde68a,stroke:#b45309,color:#1c1917", "classDef aws fill:#e5e7eb,stroke:#4b5563,color:#1c1917", "classDef api fill:#bfdbfe,stroke:#1d4ed8,color:#1c1917",
            "classDef worker fill:#bbf7d0,stroke:#15803d,color:#1c1917", "classDef e2b fill:#fbcfe8,stroke:#be185d,color:#1c1917", "classDef data fill:#ddd6fe,stroke:#6d28d9,color:#1c1917"]
    return "\n".join(out)
for v in VIEWS:
    for i, ref, _, _ in v["boxes"]: assert ref in funcs, ref
    ids = {b[0] for b in v["boxes"]}; assert all(a in ids and b in ids for a, b, _ in v["arrows"]), v["key"]
    # A direct arrow without words must be a real call in the code.
    at = {b[0]: b[1] for b in v["boxes"]}
    for a, b, w in v["arrows"]:
        if at[b] not in funcs[at[a]]["calls"] and b not in ("DB", "S3"): print(f"indirect: {v['key']}: {at[a]} -> {at[b]} ({w})")
data = dict(funcs=funcs, views=[dict(key=v["key"], title=v["title"], note=v["note"], src=mermaid(v), at={b[0]: b[1] for b in v["boxes"]}, order=[b[0] for b in v["boxes"]]) for v in VIEWS])
page = (Path(__file__).parent / "page.html").read_text(encoding="utf-8")
(ROOT / "docs/lld.html").write_text(page.replace("/*DATA*/null", json.dumps(data, ensure_ascii=False).replace("</", "<\\/")), encoding="utf-8")
print(len(funcs), "pieces of code")
