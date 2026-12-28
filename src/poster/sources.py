"""Finds AI stories in free public feeds and searches, then ranks them into a shortlist for ordinary readers.

A normal search reads every feed and searches the web for each of the owner's own topics ("My topics", `always` in the
settings). A search for exact words looks for those words only: on the web, on Hacker News and in the feeds.
`seen`, a dict that the caller gives, is filled along the way with what was read and found, so that the page can show
it even when the search fails halfway.
"""

import json
import math
import re
import time
import unicodedata
import xml.etree.ElementTree as ET
from calendar import monthrange
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urljoin, urlsplit

from . import progress, research
from .llm import INT, STR, HttpError, PosterError, arr, check_schema, obj
from .research import FetchError, domain, fence, fetch, html_to_text, is_listing, url_key, visible

SHORTLIST = 8
LONG_SHORTLIST = 12  # when My topics alone has more good stories than fit
GOOD = 50  # the score from which a story of My topics is sure of a place
MIN_RELEASES = 3  # of a normal search, if there are that many
MAX_RESEARCH = 1
RANKED = 18  # what the model gives, so that places can be shared out
MAX_CANDIDATES = 90  # for the ranking; the record of a search keeps 60
AGENT_CANDIDATES = 50
HN_HOURS = 48
NEWS_DAYS = 5
LAB_DAYS = 14
MODEL_DAYS = 14
TREND_DAYS = 21
QUERY_DAYS = 30  # for a search for exact words
TOPIC_DAYS = 7  # for My topics in a normal search
KINDS = ["release", "news", "how_to", "research"]
PAPERS = {"arXiv", "Hugging Face papers"}
WEB = "Web search"
_AI = re.compile(
    r"\b(ai|a\.i\.|agi|llms?|gpt|chatgpt|openai|anthropic|claude|opus|sonnet|gemini|deepmind|mistral|llama|qwen|"
    r"deepseek|glm|kimi|grok|copilot|cursor|codex|hugging ?face|nvidia|cuda|gpus?|tpus?|agents?|agentic|"
    r"mcp|rag|transformers?|diffusion|neural|machine learning|deep learning|language models?|"
    r"foundation models?|inference|fine-?tun\w+|embeddings?|prompt\w*|chatbots?|robot\w*)\b",
    re.I,
)
_STOP = set(
    "a an the of to in on for and or with from by at as is are was how why what new its it this that "
    "ai open model models trending introducing".split()  # too common here to say two stories are the same
)


# --- What a title says ---------------------------------------------------------------------------

_NEW = re.compile(
    r"\b(introduc(es|ed|ing)|launch(es|ed|ing)?|releas(es|ed|ing)|unveil(s|ed|ing)?|announc(es|ed|ing)|debuts?|"
    r"roll(s|ed|ing)? out|(now|is|are) (generally )?available|available (today|now)|(is|are) here|new model|"
    r"updates? (to|for|with|brings?|adds?)|gets? (a |an )?(new|major|big)|upgrade[sd]?)\b", re.I)
_NOT_NEW = re.compile(r"\b(offering|partner(s|ship)?|funding|raises|IPO|office|lawsuit|sues|leaked?|rumou?rs?|"
                      r"reportedly|delays?|study|researchers)\b", re.I)
_HOW_TO = re.compile(r"\b(how to|tips|guide|tutorial|ways to|step by step|explained)\b", re.I)
_DASH = "\u2010-\u2015-"
_MODEL = re.compile(rf"([^\W\d_]+)[\s{_DASH}]*[vV]?(\d+(?:\.\d+)*)(?:\.?[\s{_DASH}]+([A-Z][^\W\d_]+))?")
_NO_NAME = _STOP | set("top best than over under about nearly just only more least most releases released launches "
                       "launched announces announced unveils adds gets day week year version part".split())
_NO_TIER = _NO_NAME | set("becomes beats takes makes has can will may now here after before review".split())


def _models(title):
    """{("gpt", "6.2", "cyber"), ("opus", "5.6", "")}: the models that a headline names, by what stands before and
    after the version number."""
    found = set()
    for name, number, tier in _MODEL.findall(unicodedata.normalize("NFKC", title)):
        if name.lower() not in _NO_NAME and not re.fullmatch(r"20\d\d", number):
            found.add((name.lower(), number, "" if tier.lower() in _NO_TIER else tier.lower()))
    return found


def _same_model(a, b):
    """Do two sets of models share one? "GPT-6.2" may be "GPT-6.2 Cyber", but "GPT-6.2 Astra" is another one."""
    return any(x[:2] == y[:2] and (x[2] == y[2] or not x[2] or not y[2]) for x in a for y in b)


def _words(title):
    found = (w.strip(".") for w in re.findall(r"[a-z0-9][a-z0-9.]*", title.lower()))
    return {w for w in found if w and w not in _STOP}


def _guess_kind(title, source=""):
    """A first guess for the ranking, which may correct it."""
    models = _models(title)
    only_names = models and len(_words(title) - {part for model in models for part in model}) <= 1
    if source in PAPERS:
        return "research"
    if not _NOT_NEW.search(title) and (_NEW.search(title) or only_names):
        return "release"
    return "how_to" if _HOW_TO.search(title) else "news"


def similar(a, b):
    """True when two titles are about the same story."""
    models_a, models_b = _models(a), _models(b)
    a, b = _words(a), _words(b)
    if {name for name, _, _ in models_a} & {name for name, _, _ in models_b}:
        if not _same_model(models_a, models_b):
            return False  # one number apart, and yet the news of the day
        # The name of the model alone does not make it the same story.
        names = {part for model in models_a | models_b for part in model}
        a, b = a - names, b - names
        return a == b or len(a & b) / len(a | b) >= 0.5
    shared = len(a & b)
    return shared >= 2 and (shared / len(a | b) >= 0.5 or shared >= 4 and shared / min(len(a), len(b)) >= 0.7)


def _same_story(a, b):
    """Two {title, kind, names?}: the same headline, or the release of the same model in other words."""
    if similar(a["title"], b["title"]):
        return True
    if a["kind"] != "release" or b["kind"] != "release":
        return False
    if _same_model(_models(a["title"]), _models(b["title"])):
        return True
    # Models without a version number, such as "Gemini Helium".
    return any(_words(name) <= _words(other["title"]) and len(_words(name)) > 1
               for one, other in ((a, b), (b, a)) for name in one.get("names") or [] if not _models(name))


_GRAMMAR = set("a an the of to in on for and or with from by at as is are was how why what which who when do does "
               "i me my can it its this that about use using".split())
_GENERAL = set("new latest recent update release launch news ai model tool app feature version today".split())


def _tokens(text):
    """Words without their plural "s", and numbers. "GPT6.3" and "GPT-6.3" give the same."""
    found = re.findall(r"[^\W\d_]+|\d+(?:\.\d+)*", unicodedata.normalize("NFKC", text).casefold())
    return {w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in found}


def _core(query):
    """The words of a search that say what it is about: {"claude"} for "new claude model"."""
    words = _tokens(query) - _GRAMMAR
    return words - _GENERAL or words - {"new", "latest", "recent", "ai"} or words


def about(query, text):
    """Is a text about the words that were searched? Half of the telling words are enough, but every number counts."""
    core, found = _core(query), _tokens(text)
    if not core:
        return query.casefold() in text.casefold()
    return 2 * len(core & found) >= len(core) and all(w in found for w in core if w[0].isdigit())


def _exactly(query, item):
    """A stricter test, for when no model can judge: the headline itself is about it, and is news if that was asked."""
    core, title = _core(query), _tokens(item["title"])
    wants_new = _tokens(query) & {"new", "latest", "recent", "update", "release", "launch"}
    return (core <= title if core else about(query, item["title"])) and (not wants_new or item["kind"] == "release")


# --- Dates ---------------------------------------------------------------------------------------


def _age(when):
    return max(0, int((datetime.now(timezone.utc) - when).total_seconds() // 3600))


def _iso(text):
    when = datetime.fromisoformat(text)
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def _date(text):
    """A date in one of the forms that feeds and search results use. None if it is none."""
    for read in (parsedate_to_datetime, _iso):
        try:
            when = read((text or "").strip())
            return when if when.tzinfo else when.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError, IndexError):
            pass
    return None


def _date_in(url):
    """The date that news sites put in an address, such as /2024/1/23/. The end of the month if there is no day."""
    match = re.search(r"/(20\d\d)/(\d{1,2})(?:/(\d{1,2}))?(?=/|$)", urlsplit(url).path)
    try:
        year, month, day = (int(part or 0) for part in match.groups())
        return datetime(year, month, day or monthrange(year, month)[1], tzinfo=timezone.utc) + timedelta(days=1)
    except (AttributeError, ValueError):
        return None


def _web_age(page, days):
    """The age of a search result in hours, None if nobody knows it, or False if it is too old.

    A page that is updated all the time looks new to the search engine, so the oldest date counts.
    """
    dates = [when for when in (_date(page["published"]), _date_in(page["url"])) if when]
    if dates:
        age = _age(min(dates))
        return age if age <= days * 24 else False
    # "Best AI tools of 2024": without any date, a year that has gone by is the only sign.
    years = [int(y) for y in re.findall(r"(?<!\d)20[0-3]\d(?!\d)", page["title"] + " " + urlsplit(page["url"]).path)]
    oldest = (datetime.now(timezone.utc) - timedelta(days=days)).year
    return False if years and max(years) < oldest else None


# --- Sources: each returns (number of entries read, [candidate]) -----------------------------------
# A candidate is {title, url, summary, source, signal, heat, age_hours, kind}. It may have `names` of models, `mine`,
# those of My topics that it was found for, and `old`, if it only counts as the announcement of a newer candidate.


def _clean(html, limit=300):
    text = re.sub(r"<[^<>]+>", " ", html or "")  # "<" is excluded to keep this linear
    return re.sub(r"\s+", " ", text).strip()[:limit]


def _xml(text):
    if "<!ENTITY" in text:
        raise ValueError("feed declares entities")
    return ET.fromstring(text.lstrip("\ufeff \r\n"))


def hacker_news(query=""):
    since = int(time.time()) - (QUERY_DAYS * 24 if query else HN_HOURS) * 3600
    _, body = fetch(
        f"https://hn.algolia.com/api/v1/search?tags=story&hitsPerPage={50 if query else 200}"
        f"&numericFilters=created_at_i>{since},points>{3 if query else 40}"
        + (f"&restrictSearchableAttributes=title&query={quote(query, safe='')}" if query else "")
    )
    hits, items = json.loads(body)["hits"], []
    for hit in hits:
        if not query and not _AI.search(hit.get("title") or ""):
            continue
        points, comments = hit.get("points") or 0, hit.get("num_comments") or 0
        items.append({
            "title": hit["title"],
            "url": hit.get("url") or f"https://news.ycombinator.com/item?id={hit['objectID']}",
            "summary": _clean(hit.get("story_text")),
            "source": "Hacker News",
            "signal": f"{points} points and {comments} comments on Hacker News",
            "heat": min(100, round(25 * math.log10(points + comments + 1))),  # 50 gives 43, 3000 gives 87
            "age_hours": _age(_iso(hit["created_at"])),
        })
    return len(hits), sorted(items, key=lambda i: -i["heat"])


# Labs whose new models ordinary people may meet, best known first: (heat, the names that OpenRouter gives them).
_LABS = {
    88: "openai anthropic google meta meta-llama x-ai microsoft mistralai".split(),
    62: "deepseek qwen moonshotai z-ai nvidia amazon perplexity cohere minimax tencent".split(),
}


def _price(model):
    """ "$4 in and $20 out per million tokens", or "" if the list does not say it."""
    try:
        costs = [float(model["pricing"][name]) * 1_000_000 for name in ("prompt", "completion")]
    except (KeyError, TypeError, ValueError):
        return ""
    return "${:.4g} in and ${:.4g} out per million tokens".format(*costs) if min(costs) > 0 else ""


def openrouter(query=""):
    """New models of the last days, one entry for each family: "Claude Opus 5.6 and Claude Sonnet 5.6"."""
    _, body = fetch("https://openrouter.ai/api/v1/models", 25)
    rows, families = json.loads(body)["data"], []
    for model in sorted(rows, key=lambda m: -m["created"]):
        lab = model["id"].split("/")[0]
        # ":free" and the like are variants of an entry that is also there, "~" is a pointer to the newest model.
        if ":" in model["id"] or lab.startswith("~") or lab == "openrouter":
            continue
        age = _age(datetime.fromtimestamp(model["created"], timezone.utc))
        if age > (QUERY_DAYS if query else MODEL_DAYS) * 24:
            continue
        maker, _, name = model["name"].rpartition(": ")
        first = _MODEL.search(name)
        entry = {**model, "maker": maker, "short": name, "age": age, "lab": lab,
                 "family": (lab, name.lower().split()[0], first[2] if first else name)}
        # Only what came out together: a sister model of next week is news again.
        family = next((f for f in families if f[-1]["family"] == entry["family"] and age - f[-1]["age"] <= 48), None)
        if family:
            family.append(entry)
        else:
            families.append([entry])
    items = []
    for models in families:
        main, names = models[0], [m["short"] for m in models]
        prices = [f"{m['short']}: {price}" for m in models if (price := _price(m))]
        items.append({
            "title": f"New from {main['maker']}: {' and '.join(names[:3])}" if main["maker"] else f"New: {names[0]}",
            "url": "https://openrouter.ai/" + main["id"],
            "summary": f"{_clean(main.get('description'), 400)} {'; '.join(prices[:3])}".strip(),
            "source": "OpenRouter",
            "signal": "new on OpenRouter's list of models",
            "heat": next((heat for heat, labs in _LABS.items() if main["lab"] in labs), 25) - main["age"] // 12,
            "age_hours": main["age"], "kind": "release", "names": names,
        })
    return len(rows), sorted(items, key=lambda i: -i["heat"])


def hf_papers(query=""):
    _, body = fetch("https://huggingface.co/api/daily_papers?limit=50")
    rows, items = json.loads(body), []
    for row in rows:
        paper = row["paper"]
        votes = paper.get("upvotes") or 0
        items.append({
            "title": paper["title"],
            "url": f"https://arxiv.org/abs/{paper['id']}",
            "summary": _clean(paper.get("summary"), 500),
            "source": "Hugging Face papers",
            "signal": f"{votes} upvotes on Hugging Face papers",
            "heat": min(45, 10 + votes // 3),  # popular with researchers, who are not our readers
            "age_hours": _age(_iso(paper.get("submittedOnDailyAt") or paper["publishedAt"])),
        })
    return len(rows), sorted(items, key=lambda i: -i["heat"])


def hf_models(query=""):
    _, body = fetch("https://huggingface.co/api/models?sort=trendingScore&limit=20")
    rows, items = json.loads(body), []
    for model in rows:
        age = _age(_iso(model["createdAt"]))
        if age > (QUERY_DAYS if query else TREND_DAYS) * 24:
            continue
        likes = model.get("likes") or 0
        items.append({
            "title": f"Trending open model: {model['id']}",
            "url": f"https://huggingface.co/{model['id']}",
            "summary": f"{model.get('pipeline_tag') or 'model'}, {model.get('downloads') or 0} downloads",
            "source": "Hugging Face models",
            "signal": f"{likes} likes on Hugging Face",
            "heat": min(45, 15 + likes // 80),
            "age_hours": age, "kind": "release", "names": [model["id"].split("/")[-1].replace("-", " ")],
        })
    return len(rows), items


def arxiv(query=""):
    atom = "{http://www.w3.org/2005/Atom}"
    _, body = fetch(
        "https://export.arxiv.org/api/query?search_query=cat:cs.CL+OR+cat:cs.AI"
        "&sortBy=submittedDate&sortOrder=descending&max_results=10", 25,
    )
    items = [{
        "title": _clean(entry.findtext(atom + "title")),
        "url": re.sub(r"^http:", "https:", entry.findtext(atom + "id").strip()),
        "summary": _clean(entry.findtext(atom + "summary"), 400),
        "source": "arXiv",
        "signal": "new on arXiv",
        "heat": 5,  # newest first says nothing about interest, so these rank last
        "age_hours": _age(_iso(entry.findtext(atom + "published"))),
    } for entry in _xml(body).iter(atom + "entry")]
    return len(items), items


def _entry(source, lab, title, url, summary, when, query):
    """A candidate from the news of a lab or of a news site. A model often gets into the list of models long after its
    announcement, so the older ones of a lab are read too."""
    age, kind = _age(when), _guess_kind(title)
    return {
        "title": title, "url": url, "summary": summary, "source": source,
        "signal": f"announced by {source}" if lab else f"reported by {source}",
        "heat": max(10, (75 if lab and kind == "release" else 55) - age // 12), "age_hours": age, "kind": kind,
        "old": age > (QUERY_DAYS if query else LAB_DAYS) * 24,
    }


def feed(source, lab, url, query=""):
    """An RSS or Atom feed."""
    _, body = fetch(url)
    days, atom = QUERY_DAYS if query or lab else NEWS_DAYS, "{http://www.w3.org/2005/Atom}"
    root, items = _xml(body), []
    rows = [*root.iter("item"), *root.iter(atom + "entry")]
    for row in rows:
        if row.tag == "item":
            link, about_it = row.findtext("link"), row.findtext("description")
            title, when = row.findtext("title"), _date(row.findtext("pubDate"))
        else:
            links = {a.get("rel", "alternate"): a.get("href") for a in row.iter(atom + "link")}
            link, about_it = links.get("alternate"), row.findtext(atom + "summary")
            title, when = row.findtext(atom + "title"), _date(row.findtext(atom + "published"))
        if when and _age(when) <= days * 24:
            summary = _clean(html_to_text(about_it or "")[1] or about_it)
            items.append(_entry(source, lab, _clean(html_to_text(f"<p>{title}</p>")[1] or title), (link or "").strip(),
                                summary, when, query))
    if not rows:
        raise ValueError("no entries")
    return len(rows), items


def anthropic(query=""):
    """Anthropic has no feed. Its news page holds the list as data, in pieces of a script."""
    page = "https://www.anthropic.com/news"
    _, html = fetch(page)
    pieces = re.findall(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)', html)
    data, posts = "".join(json.loads(f'"{piece}"') for piece in pieces), {}
    for start in list(re.finditer(r'\{"_id":', data))[:400]:
        try:
            post, _ = json.JSONDecoder().raw_decode(data, start.start())
            slug = (post.get("slug") or {}).get("current")
            path = post.get("linkedUrl") or slug and f"/{post['articleType']}/{slug}"
            if post.get("_type") == "article" and path and _date(post.get("publishedOn")):
                posts.setdefault(urljoin(page, path), post)
        except (ValueError, RecursionError, KeyError, AttributeError):
            continue
    if not posts:
        raise ValueError("no entries")
    items = [_entry("Anthropic", True, _clean(post.get("title")), url, _clean(post.get("summary")), when, query)
             for url, post in posts.items() if _age(when := _date(post["publishedOn"])) <= QUERY_DAYS * 24]
    return len(posts), items


def web(words, topic, days, only_dated):
    """One web search for exactly these words. Costs one Tavily credit."""
    pages, items = research.web_search(words, topic, "week" if days <= 7 else "month", only_dated), []
    for page in pages:
        age = _web_age(page, days)
        if age is False or age is None and only_dated:
            continue
        items.append({
            "title": _clean(page["title"], 200), "url": page["url"], "summary": _clean(page["text"], 400),
            "source": WEB,
            "signal": f'found by searching for "{words}"', "mine": [words],
            "heat": max(10, (70 if age is not None else 40) - 4 * len(items)), "age_hours": age,
        })
    return len(pages), items


_LAB_FEEDS = {
    "OpenAI": ("https://openai.com/news/", "https://openai.com/news/rss.xml"),
    "Google AI": ("https://blog.google/technology/ai/", "https://blog.google/technology/ai/rss/"),
    "Google DeepMind": ("https://deepmind.google/blog/", "https://deepmind.google/blog/rss.xml"),
    "Mistral": ("https://mistral.ai/news", "https://mistral.ai/rss.xml"),
    "Hugging Face": ("https://huggingface.co/blog", "https://huggingface.co/blog/feed.xml"),
}
_NEWS_FEEDS = {
    "The Verge": ("https://www.theverge.com/ai-artificial-intelligence",
                  "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml"),
    "The Decoder": ("https://the-decoder.com/", "https://the-decoder.com/feed/"),
    "Ars Technica": ("https://arstechnica.com/ai/", "https://arstechnica.com/ai/feed/"),
}


def _plan(query, always, search):
    """[(name, page for people, function to read it, most candidates to take)] for this search.
    `search`: also search the web from here. Claude does that itself."""
    plan = [
        ("OpenRouter", "https://openrouter.ai/models", openrouter, 20),
        ("Anthropic", "https://www.anthropic.com/news", anthropic, 10),
        *((name, page, lambda q, name=name, url=url, lab=feeds is _LAB_FEEDS: feed(name, lab, url, q), 10)
          for feeds in (_LAB_FEEDS, _NEWS_FEEDS) for name, (page, url) in feeds.items()),
        ("Hacker News",
         f"https://hn.algolia.com/?q={quote(query, safe='')}" if query else "https://news.ycombinator.com/",
         hacker_news, 30),  # leaves room for the other sources
        ("Hugging Face models", "https://huggingface.co/models?sort=trending", hf_models, 8),
        ("Hugging Face papers", "https://huggingface.co/papers", hf_papers, 12),
        ("arXiv", "https://arxiv.org/list/cs.AI/recent", arxiv, 10),
    ]
    if query:
        searches = [(f"{WEB}: news", lambda q: web(q, "news", QUERY_DAYS, False), 10),
                    (f"{WEB}: all pages", lambda q: web(q, "general", QUERY_DAYS, False), 10)]
    else:
        # Nobody looks at these results before they are used, and the words match many old pages.
        searches = [(f"{WEB}: {words}", lambda q, words=words: web(words, "news", TOPIC_DAYS, True), 5)
                    for words in always]
    if search and searches:
        found = research.can_search()
        plan += [(name, "", load, most) for name, load, most in searches] if found else [(WEB, "", None, 0)]
    return plan


def listed(query="", always=(), search=True):
    """The sources that a search will read, for its record at the start."""
    return [{"name": name, "url": page, "found": None, "kept": None, "error": ""}
            for name, page, _, _ in _plan(query, always, search)]


# --- Merging and duplicates --------------------------------------------------------------------


class _Known:
    """What was suggested or written before. `existing` holds topics, and drafts as {title, kind}."""

    def __init__(self, existing):
        self.stories = [{"title": t["title"], "kind": t.get("kind") or _guess_kind(t["title"])}
                        for t in existing if t.get("title")]
        self.titles = [story["title"] for story in self.stories]
        self.urls = {url_key(s["url"]) for t in existing for s in t.get("sources") or [] if s.get("url")}

    def has(self, story, urls):
        return any(url_key(u) in self.urls for u in urls) or any(_same_story(story, old) for old in self.stories)


_REFUSED = {401: "The Tavily key was refused", 432: "The monthly limit of Tavily is used up",
            433: "The monthly limit of Tavily is used up"}


def _why(error):
    if isinstance(error, HttpError):
        return _REFUSED.get(error.status, str(error))
    return str(error) if isinstance(error, FetchError) else "The answer did not have the expected form"


def _page_key(url):
    """For search results, which list one page several times with different endings (?id=4420)."""
    return url_key(url.split("?")[0])


def collect(known, query="", always=(), search=True, seen=None):
    """Merged candidates from every source that answered, hottest first, without known stories."""
    seen = {} if seen is None else seen
    plan = _plan(query, always, search)
    progress.step("sources_reading", sources=sum(bool(load) for _, _, load, _ in plan))

    def run(entry):
        name, page, load, most = entry
        row = {"name": name, "url": page, "found": 0, "kept": 0, "error": ""}
        if not load:
            return {**row, "error": "No Tavily key"}, [], []
        try:
            row["found"], items = load(query)
            items = [{"kind": _guess_kind(i["title"], i["source"]), "mine": [], **i} for i in items
                     if i["title"] and i["url"].startswith(("http://", "https://")) and len(i["url"]) <= 1000]
        except Exception as error:  # one dead or changed source must never stop the others
            print(f"source {name} failed: {type(error).__name__}: {error}")
            return {**row, "found": 0, "error": _why(error)}, [], []
        if query:
            items = [i for i in items if about(query, f"{i['title']} {i['summary']} {i['url']}")]
        old = [i for i in items if i.get("old")]
        items = [i for i in items if i not in old and not known.has(i, [i["url"]])]
        items = sorted(items, key=lambda i: -i["heat"])[:most]
        return {**row, "kept": len(items)}, items, old

    with ThreadPoolExecutor(len(plan)) as pool:
        results = list(pool.map(run, plan))
    seen["sources"] = [row for row, _, _ in results]
    made = [query] if query else always
    seen["queries"] = [words for words in made if any(
        row["name"].startswith(WEB + ":") and not row["error"] and (query or row["name"] == f"{WEB}: {words}")
        for row in seen["sources"])]
    merged = []
    for item in sorted((i for _, items, _ in results for i in items), key=lambda i: -i["heat"]):
        twin = next((m for m in merged if url_key(m["url"]) == url_key(item["url"])
                     or WEB in (m["source"], item["source"]) and _page_key(m["url"]) == _page_key(item["url"])
                     or _same_story(m, item)), None)
        if twin:
            if url_key(twin["url"]) != url_key(item["url"]):
                twin["also"].append({"title": item["title"], "url": item["url"]})
            if item["source"] not in twin["seen_in"]:
                twin["seen_in"].append(item["source"])
                twin["signal"] += "; " + item["signal"]
                twin["heat"] = min(100, twin["heat"] + 15)  # being in several places is a signal
            if twin["age_hours"] is None:
                twin["age_hours"] = item["age_hours"]
            twin["summary"] = twin["summary"] or item["summary"]
            twin["mine"] += [words for words in item["mine"] if words not in twin["mine"]]
        else:
            merged.append({**item, "also": [], "seen_in": [item["source"]], "mine": list(item["mine"])})
    for item in merged:
        item["also"] += [{"title": i["title"], "url": i["url"]} for _, _, old in results for i in old
                         if "OpenRouter" in item["seen_in"] and _same_story(item, i)]
        item["mine"] += [words for words in always if words not in item["mine"] and _exactly(words, item)]
    merged = sorted(merged, key=lambda i: -i["heat"])[:MAX_CANDIDATES]
    seen["candidates"] = [{"title": i["title"][:200], "url": i["url"], "source": ", ".join(i["seen_in"]),
                           "kind": i["kind"], "picked": False} for i in merged]
    if all(row["error"] for row in seen["sources"]):
        raise PosterError("None of the news sources could be reached. Try again later.")
    return merged


def marked(candidates, topics, by=""):
    """The candidates with those marked that became topics. Topics found elsewhere, `by` whom, come first."""
    links = [({url_key(s["url"]) for s in t["sources"]}, t) for t in topics]
    marks = [{**c, "picked": any(url_key(c["url"]) in urls or similar(c["title"], t["title"]) for urls, t in links)}
             for c in candidates]
    listed_urls = {url_key(c["url"]) for c in candidates}
    titles = [c["title"] for c in candidates]
    new = [{"title": t["title"], "url": t["sources"][0]["url"], "source": by, "kind": t["kind"], "picked": True}
           for urls, t in links if by and not urls & listed_urls and not any(similar(t["title"], c) for c in titles)]
    return new + marks


# --- Scoring -----------------------------------------------------------------------------------

_KIND = {"type": "string", "enum": KINDS}
RANK_SCHEMA = obj(topics=arr(obj(
    candidates=arr(INT), my_topic=INT, kind=_KIND, title=STR, summary=STR, why=STR, angle=STR, relevance=STR, score=INT,
)))
AGENT_SCHEMA = obj(topics=arr(obj(
    my_topic=INT, kind=_KIND, title=STR, summary=STR, why=STR, angle=STR, relevance=STR, score=INT,
    sources=arr(obj(title=STR, url=STR)),
)))
_FIELDS = """For each story:
- candidates: the numbers of every candidate about this same story, main one first
- my_topic: the number of the author's topic that it belongs to, or 0
- kind: release (a new model, product or feature that people can use), news, how_to (how to do something with AI)
  or research (a study or paper)
- title: at most 90 characters: what happened, in words that a reader outside software understands
- summary: one or two short sentences on what happened, using only what the candidate says
- why: one sentence on what it means for a normal user or team
- angle: one specific point of view the post could argue, or one thing the reader can try. Not the news again.
- relevance: one short line on how it fits the author's topic, or why it is worth it although it fits none
Write everyday words. Say in a few words what a technical term means, or leave it out: "how much text it can read at
once", not "context window". Name a model the way its maker does. Add no facts that are not in the candidates."""
READERS = """Readers are curious about AI, but they are not researchers or programmers: think of a friend who uses
ChatGPT at work. They want to know what happened, what it means for them or their team, and what they can try."""
RANK_SYSTEM = f"""You pick stories for one person's LinkedIn posts about AI. {READERS}
From the numbered candidates choose up to {RANKED} different stories, best first.
- The author's topics come first: for each of them the best one to three fresh stories, if it has any that really are
  about it. Never stretch a story to fit a topic.
- Then the best of the rest. New models and products that people can use matter most: at least {MIN_RELEASES + 1} of
  kind release in all, if there are that many from makers that people have heard of. A new version is worth it even when
  little is known about it yet.
- At most {MAX_RESEARCH} of kind research, and only if its result can be told without the paper.
- Leave out what only researchers or programmers would follow, and what is mainly about something the author wants to
  skip. Do not pick anything close to the already used stories.
Score 0 to 100: how much it changes for a normal user or team (35), fit with the author's topics (25), whether the post
can say what to try or decide (20), how concrete and checkable it is (10), variety against the others (10).
{_FIELDS}"""
QUERY_SYSTEM = f"""You pick stories for one person's LinkedIn posts about AI. {READERS}
The author searched for exact words, and wants stories about that and nothing else.
From the numbered candidates choose up to {SHORTLIST} different stories that are really about these words, best first.
- Leave out everything that only shares a word with the search. A short list is right when little fits, and an empty
  list when nothing does. Never fill it up with other subjects.
- Newest first when two are equally good. Leave out old news, and a page of unknown date without a sign that it is new.
- Several stories may be about one product if each tells something else, such as what is new, the price or a problem.
Score 0 to 100: how exactly it answers the search (60), how much it changes for a normal user or team (25), how concrete
and checkable it is (15). The author's other topics may only decide between equals. my_topic is always 0.
{_FIELDS}"""


_MAKERS = {"openai.com", "anthropic.com", "claude.com", "blog.google", "deepmind.google", "mistral.ai", "ai.meta.com",
           "x.ai", "microsoft.com", "blogs.microsoft.com", "deepseek.com", "qwen.ai", "nvidia.com", "blogs.nvidia.com"}


def _source_order(link):
    """The maker's own page first, then other pages, then lists of models, which prove nothing."""
    return is_listing(link["url"]), domain(link["url"]) not in _MAKERS


def _line(text, limit):
    return " ".join(text.split())[:limit]


def _to_topic(links, kind, title, summary, why, angle, relevance, score, query="", source=""):
    sources, seen = [], set()
    for link in sorted(links, key=_source_order):
        if url_key(link["url"]) not in seen:
            seen.add(url_key(link["url"]))
            sources.append({"title": _line(link["title"], 200) or domain(link["url"]), "url": link["url"]})
    return {
        "kind": kind, "title": _line(title, 160), "summary": _line(summary, 600), "why": _line(why, 400),
        "angle": _line(angle, 400), "relevance": _line(relevance, 200), "sources": sources[:5],
        "score": max(0, min(100, score)), "query": query, "source": source or domain(sources[0]["url"]),
    }


def _links(item):
    return [{"title": item["title"], "url": item["url"]}, *item["also"]]


def _add_new(topics, topic, known, query=""):
    """Add a topic unless it repeats a known one or one already in the list."""
    urls, taken = [s["url"] for s in topic["sources"]], {url_key(s["url"]) for t in topics for s in t["sources"]}
    # A search for one model may bring several topics about it, so there only the headline counts.
    same = (lambda a, b: similar(a["title"], b["title"])) if query else _same_story
    if not known.has(topic, urls) and not any(url_key(u) in taken for u in urls) \
            and not any(same(topic, t) for t in topics):
        topics.append(topic)


def _simple_topic(item, why, query=""):
    """A topic without a model's words."""
    return _to_topic(_links(item), item["kind"], item["title"], item["summary"], why, "", "", item["heat"],
                     query or (item["mine"] or [""])[0], ", ".join(item["seen_in"]))


def _mine(number, always, text, kind, found_for=()):
    """Which of My topics a story belongs to, "" if none. What the model says must be plausible: nothing may take the
    place of a topic that it is not about."""
    if 1 <= number <= len(always):
        words = always[number - 1]
        # "new ai tools" names no product that a story would have to mention.
        fits = about(words, text) if _core(words) - _GENERAL else kind in ("release", "how_to")
        if words in found_for or fits:
            return words
    return next(iter(found_for), "")


def _share_out(topics, releases, known, always):
    """The final list of a normal search: first one good story for each of My topics, then enough new models and
    products, then the best of the rest. `releases` are topics to fill up with, if the ranking has too few."""
    topics = sorted(topics, key=lambda t: -t["score"])
    for extra in releases:
        if sum(t["kind"] == "release" for t in topics) >= MIN_RELEASES:
            break
        _add_new(topics, extra, known)
    good = [t for t in topics if t["query"] and t["score"] >= GOOD]
    limit = LONG_SHORTLIST if len(good) > SHORTLIST else SHORTLIST
    chosen = []

    def take(candidates, most):
        for topic in candidates:
            studies = sum(t["kind"] == "research" for t in chosen)
            if most > 0 and len(chosen) < limit and topic not in chosen \
                    and (topic["kind"] != "research" or studies < MAX_RESEARCH):
                chosen.append(topic)
                most -= 1

    for words in always:
        take([t for t in good if t["query"] == words], 1)
    take([t for t in topics if t["kind"] == "release"], MIN_RELEASES - sum(t["kind"] == "release" for t in chosen))
    take(topics, limit)
    return sorted(chosen, key=lambda t: -t["score"])


def agent_input(existing, settings, seen=None):
    """What the agent's find-topics skill reads as input.json."""
    known = _Known(existing)
    try:
        items = collect(known, "", settings["always"], search=False, seen=seen)
    except PosterError as error:
        print(f"no candidates for the agent: {error}")
        items = []
    return {
        "my_topics": settings["always"], "skip": settings["skip"], "used": known.titles[:60],
        "candidates": [
            {"title": i["title"], "summary": i["summary"], "kind": i["kind"], "popularity": i["signal"],
             "age_hours": i["age_hours"], "links": [link["url"] for link in _links(i)]}
            for i in items[:AGENT_CANDIDATES]
        ],
    }


def accept(answer, existing, settings, candidates=()):
    """Check the topics an agent found. It reads hostile pages, so its answer is only text with web links.
    `candidates` are those of the search record."""
    try:
        check_schema(answer, AGENT_SCHEMA)
    except ValueError as error:
        print(f"agent topics refused: {error}")
        raise PosterError("Claude's topic list did not have the expected form.") from None
    topics, known, by_url = [], _Known(existing), {url_key(c["url"]): c["source"] for c in candidates}
    for t in sorted(visible(answer["topics"][:2 * RANKED]), key=lambda t: -t["score"]):
        links = [s for s in t["sources"] if re.match(r"https?://[^\s/]+\.[^\s]+$", s["url"]) and len(s["url"]) <= 1000]
        if not t["title"].strip() or not links:
            continue
        text = " ".join([t["title"], t["summary"], t["why"], t["angle"], *(s["title"] + " " + s["url"] for s in links)])
        papers = all(domain(s["url"]) == "arxiv.org" or "huggingface.co/papers" in s["url"] for s in links)
        kind = "research" if papers else t["kind"]
        mine = _mine(t["my_topic"], settings["always"], text, kind)
        source = next((by_url[url_key(s["url"])] for s in links if url_key(s["url"]) in by_url), "")
        _add_new(topics, _to_topic(links, kind, t["title"], t["summary"], t["why"], t["angle"], t["relevance"],
                                   t["score"], mine, source), known)
    if not topics:
        raise PosterError("Claude found no new topic with a source.")
    missed = [_simple_topic({**c, "summary": "", "heat": GOOD, "also": [], "seen_in": [c["source"]],
                             "mine": [words for words in settings["always"] if _exactly(words, c)]},
                            "One of the newest models that people can use.")
              for c in candidates if c["kind"] == "release" and "OpenRouter" in c["source"]]
    return _share_out(topics, missed, known, settings["always"])


def shortlist(existing, models, settings, query="", seen=None):
    """The ranked new topics of a normal search, 8 to 12, or those that fit `query`: up to 8, and none if nothing fits.
    `existing` holds the topics and drafts to stay away from. `seen` is filled for the record of the search.
    `settings` are the owner's, and `skills` in them the text of the skills for topics (skills.as_text). It can change the
    choice among the candidates, and nothing else."""
    seen = {} if seen is None else seen
    known, always = _Known(existing), settings["always"]
    items = collect(known, query, always, seen=seen)
    seen["ranked_by"] = "popularity"
    if not items:
        return []

    def age(item):
        return "date unknown" if item["age_hours"] is None else f"{item['age_hours']} hours old"

    lines = fence((n, f"{i['title']}\n{domain(i['url'])}, {i['kind']}, {i['signal']}, {age(i)}\n{i['summary']}")
                  for n, i in enumerate(items, 1))
    mine = "\n".join(f"{n}. {words}" for n, words in enumerate(always, 1)) or "none, so anything about AI"
    if query:
        user = f"The author searched for exactly these words: {query}\n\nThe author's other topics:\n{mine}\n"
    else:
        skip = ", ".join(settings["skip"]) or "nothing"
        user = f"The author's topics:\n{mine}\n\nThe author wants to skip: {skip}\n"
    used = "\n".join(known.titles[:60]) or "none"
    user += f"\nCandidates.\n{lines}\n\nAlready used stories.\n{fence([("used", used)])}"
    releases = [_simple_topic(i, f"One of the newest models that people can use ({i['signal']}).") for i in items
                if "OpenRouter" in i["seen_in"] and i["heat"] >= GOOD]
    exact = [i for i in items if _exactly(query, i)] if query else items
    # Without a model to judge: rather all news with the name in the headline than nothing.
    by_name = exact or [i for i in items if _core(query) <= _tokens(i["title"]) and i["kind"] != "research"]

    def build(answer):
        topics = []
        for pick in answer["topics"]:
            ids = [n for n in pick["candidates"] if 1 <= n <= len(items)]
            if not ids or not pick["title"].strip():
                continue
            group = [items[n - 1] for n in dict.fromkeys(ids)]
            main, links = group[0], [link for item in group for link in _links(item)]
            kind = "research" if set(main["seen_in"]) <= PAPERS else pick["kind"]
            text = " ".join([pick["title"], pick["summary"], *(link["title"] for link in links)])
            words = query or _mine(pick["my_topic"], always, text, kind, main["mine"])
            _add_new(topics, _to_topic(links, kind, pick["title"], pick["summary"],
                                       f"{pick['why'].strip()} ({main['signal']})", pick["angle"], pick["relevance"],
                                       pick["score"], words, ", ".join(main["seen_in"])), known, query)
        if query:
            return sorted(topics, key=lambda t: -t["score"])[:SHORTLIST]
        return _share_out(topics, releases, known, always)

    def enough(answer):
        usable = [p for p in answer["topics"] if any(1 <= n <= len(items) for n in p["candidates"])]
        if query and not usable and (exact or answer["topics"]) or not query and len(usable) < min(4, len(items)):
            raise ValueError("too few usable topics")

    try:
        system = "\n\n".join(filter(None, [QUERY_SYSTEM if query else RANK_SYSTEM, settings.get("skills")]))
        progress.question("sources_ranking", stories=len(items))
        answer, seen["ranked_by"] = models.ask("CHEAP_MODELS", system, user, RANK_SCHEMA, enough)
        topics = build(answer)
    except PosterError as error:
        print(f"ranking by popularity only: {error}")
        plain = []
        for item in by_name:
            why = f"Ranked by popularity only, because AI scoring was not available ({item['signal']})."
            _add_new(plain, _simple_topic(item, why, query), known, query)
        topics = plain[:SHORTLIST] if query else _share_out(plain, releases, known, always)
    seen["candidates"] = marked(seen["candidates"], topics)
    return topics
