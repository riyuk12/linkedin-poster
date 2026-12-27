import json
import time
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path

import pytest

from poster import config, llm, research, sources
from poster.research import FetchError

NOW = datetime.now(timezone.utc)
ISO = (NOW - timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def rss(*items):
    body = "".join(
        f"<item><title><![CDATA[{t}]]></title><link>{u}</link><pubDate>{format_datetime(w)}</pubDate>"
        f"<description><![CDATA[<p>About {t} in enough words to keep it.</p>]]></description></item>" for t, u, w in items)
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>Feed</title>{body}</channel></rss>'


def hit(title, url, points=200, comments=100):
    return {"title": title, "url": url, "points": points, "num_comments": comments, "created_at": ISO, "objectID": "77"}


def model(id, name, days=2, **extra):
    return {"id": id, "name": name, "created": int((NOW - timedelta(days=days)).timestamp()), "description": f"{name} is a model.",
            "pricing": {"prompt": "0.000004", "completion": "0.00002"}, **extra}


MODELS = [
    model("tinylab/obscure-1", "TinyLab: Obscure 1", 1),
    model("anthropic/claude-opus-5.6", "Anthropic: Claude Opus 5.6", 5),
    model("anthropic/claude-opus-5.6:batch", "Anthropic: Claude Opus 5.6 (batch)", 5),
    model("anthropic/claude-sonnet-5.6", "Anthropic: Claude Sonnet 5.6", 5),
    model("~google/gemini-helium-latest", "Google: Gemini Helium Latest", 8),
    model("google/gemini-helium", "Google: Gemini Helium", 8),
    model("meta/muse-1.5", "Meta: Muse 1.5", 8), model("meta/muse-1.5:tee", "Meta: Muse 1.5 (TEE)", 8),
    model("openai/gpt-6.2", "OpenAI: GPT-6.2", 39),
    model("openrouter/auto", "Auto Router", 1),
]


def anthropic_page(*posts):
    """The news page as it is: the list is JSON inside a string inside a script, after other pieces of it."""
    rows = [{"_id": f"p{n}", "_type": "article", "articleType": "news", "linkedUrl": link, "publishedOn": day(days),
             "slug": slug and {"_type": "slug", "current": slug}, "title": title, "summary": f"About {title}."}
            for n, (title, slug, link, days) in enumerate(posts)]
    data = '61:["$",{"posts":' + json.dumps(rows, ensure_ascii=False) + "}]"
    half = len(data) // 2
    pieces = "".join(f"<script>self.__next_f.push([1,{json.dumps(part)}])</script>" for part in (data[:half], data[half:]))
    return f"<html><a href='/news/x'>x</a>{pieces}</html>"


def day(days):
    return (NOW - timedelta(days=days)).strftime("%Y-%m-%d")


def atom(*items):
    rows = "".join(f'<entry><title type="html"><![CDATA[{t}]]></title><link rel="replies" href="https://x.example/r"/>'
                   f'<link rel="alternate" href="{u}"/><published>{w.isoformat()}</published>'
                   f'<summary type="html"><![CDATA[<p>About {t} in enough words to keep it.</p>]]></summary></entry>' for t, u, w in items)
    return f'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>F</title>{rows}</feed>'


ARXIV = f"""<?xml version='1.0' encoding='UTF-8'?><feed xmlns="http://www.w3.org/2005/Atom"><entry>
<id>http://arxiv.org/abs/2612.00009v1</id><title>Tiny
 paper about agents</title><summary>Text.</summary><published>{ISO}</published></entry></feed>"""


@pytest.fixture
def feeds(monkeypatch):
    pages = {
        "hn.algolia.com": json.dumps({"hits": [
            hit("OpenAI cuts GPT prices by half", "https://news.example/openai-prices", 900, 500),
            hit("A new bicycle lane in Paris", "https://bikes.example/lane", 999),
            hit("Ask HN: Which LLM do you use?", None, 90),
        ]}),
        "daily_papers": json.dumps([{"paper": {"id": "2612.00001", "title": "Agents that forget", "summary": "S",
                                               "publishedAt": ISO, "upvotes": 40}}]),
        "api/models": json.dumps([
            {"id": "org/fresh", "createdAt": ISO, "likes": 400, "downloads": 5, "pipeline_tag": "text-generation"},
            {"id": "org/old", "createdAt": "2024-01-01T00:00:00.000Z", "likes": 9000},
        ]),
        "arxiv.org/api": ARXIV,
        "openrouter.ai": json.dumps({"data": MODELS}),
        "anthropic.com": anthropic_page(
            ("Introducing Claude Opus 5.6 and Claude Sonnet 5.6", "claude-5-6", "/claude-opus-5-6-and-sonnet-5-6", 5),
            ("Opening an office in Oslo", "oslo", None, 3), ("Introducing Claude 4", "claude-4", None, 500)),
        "mistral.ai": rss(("Voxtral 3", "https://mistral.ai/news/voxtral-3", NOW - timedelta(days=9))),
        "theverge.com": atom(("Friend\u2019s AI pendant is now $999", "https://www.theverge.com/1/friend", NOW - timedelta(hours=30))),
        "the-decoder.com": rss(("Claude Opus 5.6 deletes research data", "https://the-decoder.com/opus-deletes", NOW)),
        "arstechnica.com": rss(("Gemini Helium is available today, replacing Gemini 4", "https://arstechnica.com/ai/helium", NOW)),
        "openai.com": rss(("OpenAI cuts GPT prices by half today", "https://openai.com/index/prices", NOW),
                          ("Very old news", "https://openai.com/index/old", NOW - timedelta(days=30))),
        "blog.google": rss(("Gemini gets a bigger window", "https://blog.google/window", NOW)),
        "deepmind.google": rss(("Protein folding step forward", "https://deepmind.google/protein", NOW)),
        "huggingface.co/blog": rss(("Faster tokenizers released", "https://huggingface.co/blog/tok", NOW)),
    }

    def fetch(url, seconds=0):
        for part, page in pages.items():
            if part in url:
                if isinstance(page, Exception):
                    raise page
                return url, page
        raise AssertionError(url)

    monkeypatch.setattr(sources, "fetch", fetch)
    monkeypatch.setattr(config, "secret", lambda name: "")
    return pages


def titles(items):
    return [i["title"] for i in items]


def collect(existing=(), **options):
    return sources.collect(sources._Known(existing), **options)


def test_collect_reads_filters_and_merges(feeds):
    items = collect()
    names = titles(items)
    assert "A new bicycle lane in Paris" not in names and "Very old news" not in names
    assert not any("org/old" in n for n in names)
    top = next(i for i in items if i["title"] == "OpenAI cuts GPT prices by half")
    assert top["also"] == [{"title": "OpenAI cuts GPT prices by half today", "url": "https://openai.com/index/prices"}]
    assert "Hacker News" in top["signal"] and "announced by OpenAI" in top["signal"]
    urls = {i["url"] for i in items}
    assert {"https://news.ycombinator.com/item?id=77", "https://arxiv.org/abs/2612.00009v1",
            "https://arxiv.org/abs/2612.00001", "https://huggingface.co/org/fresh"} <= urls


@pytest.mark.parametrize("dead", ["hn.algolia.com", "daily_papers", "api/models", "arxiv.org/api", "openai.com",
                                  "blog.google", "deepmind.google", "huggingface.co/blog", "openrouter.ai", "mistral.ai",
                                  "anthropic.com", "theverge.com", "the-decoder.com", "arstechnica.com"])
@pytest.mark.parametrize("failure", [FetchError("HTTP 500"), "<html>not a feed"])
def test_one_dead_source_is_survived(feeds, dead, failure):
    total, seen = len(collect()), {}
    feeds[dead] = failure
    assert total - 5 <= len(collect(seen=seen)) <= total + 2  # what was joined with it now stands alone
    failed = [row for row in seen["sources"] if row["error"]]
    assert len(failed) == 1 and (failed[0]["found"], failed[0]["kept"]) == (0, 0)
    assert failed[0]["error"] in ("HTTP 500", "The answer did not have the expected form")


def test_all_sources_dead(feeds):
    for name in feeds:
        feeds[name] = FetchError("down")
    seen = {}
    with pytest.raises(llm.PosterError, match="None of the news sources"):
        collect(seen=seen)
    assert {row["error"] for row in seen["sources"]} == {"down"} and seen["candidates"] == []


def test_feed_with_entities_is_refused():
    with pytest.raises(ValueError):
        sources._xml('<!DOCTYPE x [<!ENTITY a "b">]><x>&a;</x>')


def test_similar():
    assert sources.similar("OpenAI cuts GPT prices by half", "GPT prices cut by half at OpenAI, cuts deep")
    assert not sources.similar("OpenAI releases GPT-6", "OpenAI hires a new CFO")
    assert not sources.similar("Trending open model: org/alpha-7b", "Trending open model: org/beta-30b")
    assert not sources.similar("", "")


def test_repeats_in_one_source_do_not_raise_heat(feeds):
    def prices():
        return next(i for i in collect() if "GPT prices" in i["title"])

    before = prices()["heat"]
    data = json.loads(feeds["hn.algolia.com"])
    data["hits"].append(hit("OpenAI cuts GPT prices by half, again", "https://other.example/x", 100, 10))
    feeds["hn.algolia.com"] = json.dumps(data)
    assert prices()["heat"] == before and len(prices()["also"]) == 2


MINE = ["new claude model", "chatgpt update", "gemini update", "new ai tools"]  # the owner's own words
SETTINGS = {"always": [], "skip": ["Hype"]}


class FakeModels:
    def __init__(self, pick=None):
        self.pick, self.user, self.system = pick, "", ""

    def ask(self, setting, system, user, schema, validate=None):
        self.user, self.system = user, system
        if self.pick is None:
            raise llm.PosterError("No AI model gave a usable answer")
        answer = {"topics": self.pick}
        llm.check_schema(answer, schema)
        try:
            validate(answer)
        except ValueError as error:  # as when no other model is left
            raise llm.PosterError(str(error)) from None
        return answer, "fake"


def pick(n, title, score=50, more=(), kind="news", mine=0):
    return {"candidates": [n, *more], "my_topic": mine, "kind": kind, "title": title, "summary": "s", "why": "w", "angle": "a",
            "relevance": "AI agents", "score": score}


def number(models_or_items, part):
    """The number under which the model sees a candidate."""
    return next(n for n, i in enumerate(models_or_items, 1) if part in i["title"])


def test_shortlist_ranks_and_keeps_real_links(feeds):
    items = collect()
    price, free = number(items, "GPT prices"), [n for n, i in enumerate(items, 1) if i["kind"] == "news" and "GPT prices" not in i["title"]]
    models = FakeModels([pick(price, "Price cut", 70), pick(free[0], "Second thing", 95), pick(free[1], "Third thing", 140),
                         pick(99, "Invented"), pick(free[2], "Price cut again", 10, [price])])
    topics = [t for t in sources.shortlist([], models, SETTINGS) if t["kind"] != "release"]
    assert titles(topics) == ["Third thing", "Second thing", "Price cut"]
    assert topics[0]["score"] == 100 and all(isinstance(t["score"], int) for t in topics)
    # The maker's own page comes first, although Hacker News was the hotter one.
    assert [s["url"] for s in topics[2]["sources"]] == ["https://openai.com/index/prices", "https://news.example/openai-prices"]
    assert "points" in topics[2]["why"] and topics[2]["source"] == "Hacker News, OpenAI"


def test_known_topics_are_not_suggested_again(feeds):
    known = [
        {"title": "OpenAI cuts GPT prices by half", "sources": []},
        {"title": "Something else", "sources": [{"title": "x", "url": "http://www.blog.google/window/"}]},
        {"title": "What Opus 5.6 changes for your team", "kind": "release"},  # in the list of models for two weeks
    ]
    models = FakeModels()
    names = titles(sources.shortlist(known, models, SETTINGS))
    assert not any(part in n for n in names for part in ("GPT prices", "bigger window", "New from Anthropic", "Introducing Claude"))
    assert "Claude Opus 5.6 deletes research data" in names  # other news about the same model is still news
    assert "OpenAI cuts GPT prices by half" in models.user  # and the model is told about them


def test_model_cannot_retitle_a_candidate_into_a_known_topic(feeds):
    models = FakeModels([pick(n, title) for n, title in enumerate(["Red cats", "Blue dogs", "Tall trees", "Old boats"], 1)]
                        + [pick(5, "Quantum chips beat classical ones")])
    known = [{"title": "Quantum chips beat classical ones", "sources": []}]
    assert "Quantum chips beat classical ones" not in titles(sources.shortlist(known, models, SETTINGS))


def test_popularity_is_used_when_models_fail(feeds):
    seen = {}
    topics = sources.shortlist([], FakeModels(), SETTINGS, seen=seen)
    assert titles(topics)[:2] == ["OpenAI cuts GPT prices by half", "New from Anthropic: Claude Opus 5.6 and Claude Sonnet 5.6"]
    assert "popularity only" in topics[0]["why"] and seen["ranked_by"] == "popularity"
    assert len(topics) == sources.SHORTLIST and sum(t["kind"] == "research" for t in topics) <= 1


def test_nothing_new_gives_an_empty_list(feeds, monkeypatch):
    monkeypatch.setattr(sources, "collect", lambda *a, **k: [])
    assert sources.shortlist([], FakeModels(), SETTINGS) == []


def test_hn_window(feeds, monkeypatch):
    seen = []
    real = sources.fetch
    monkeypatch.setattr(sources, "fetch", lambda url, *a: seen.append(url) or real(url))
    sources.hacker_news()
    sources.hacker_news("Opus 5.6 & more")
    since = [int(url.split("created_at_i>")[1].split(",")[0]) for url in seen]
    assert abs(time.time() - 48 * 3600 - since[0]) < 5 and abs(time.time() - 30 * 86400 - since[1]) < 5
    assert "query=" not in seen[0] and seen[1].endswith("&query=Opus%205.6%20%26%20more")


def test_cleaning_hostile_text_is_linear():
    start = time.process_time()
    sources._clean("<" * 100_000)
    assert time.process_time() - start < 0.5
    assert sources._clean("<p>a <b>b</b></p>\n c") == "a b c"


# --- new models and the mix ---


def test_new_models_are_one_story_for_each_family(feeds):
    found, items = sources.openrouter()
    assert found == len(MODELS)
    assert titles(items) == ["New from Anthropic: Claude Opus 5.6 and Claude Sonnet 5.6", "New from Google: Gemini Helium",
                             "New from Meta: Muse 1.5", "New from TinyLab: Obscure 1"]  # known makers first
    assert items[0]["url"] == "https://openrouter.ai/anthropic/claude-opus-5.6"
    assert "Claude Sonnet 5.6: $4 in and $20 out per million tokens" in items[0]["summary"]
    feeds["openrouter.ai"] = json.dumps({"data": [model("a/b-1", "A: B 1", pricing={"prompt": "-1"}), model("c/d-2", "D 2", description=None)]})
    assert {i["title"]: i["summary"] for i in sources.openrouter()[1]} == {"New from A: B 1": "B 1 is a model.".replace("B 1", "A: B 1"), "New: D 2": "D 2: $4 in and $20 out per million tokens"}


def test_a_sister_model_of_next_week_is_its_own_story(feeds):
    feeds["openrouter.ai"] = json.dumps({"data": [model("g/a", "Google: Gemini 4 Neon", 1), model("g/b", "Google: Gemini 4 Hydrogen", 7)]})
    assert titles(sources.openrouter()[1]) == ["New from Google: Gemini 4 Neon", "New from Google: Gemini 4 Hydrogen"]
    items = collect([{"title": "Google releases Gemini 4 Hydrogen", "kind": "release"}])
    assert "New from Google: Gemini 4 Neon" in titles(items) and "New from Google: Gemini 4 Hydrogen" not in titles(items)


def test_a_new_model_is_joined_with_its_announcement(feeds):
    """The list of models is only a sign. The maker's page has to be there for the draft."""
    items = collect()
    opus = next(i for i in items if "New from Anthropic" in i["title"])
    assert opus["seen_in"] == ["OpenRouter", "Anthropic"]
    assert opus["also"][0]["url"] == "https://www.anthropic.com/claude-opus-5-6-and-sonnet-5-6"
    helium = next(i for i in items if "New from Google" in i["title"])
    assert helium["seen_in"] == ["OpenRouter", "Ars Technica"]  # without a version number, the name counts
    assert "Claude Opus 5.6 deletes research data" in titles(items)  # another story about the same model
    topic = next(t for t in sources.shortlist([], FakeModels(), SETTINGS) if "New from Anthropic" in t["title"])
    assert [s["url"] for s in topic["sources"]] == ["https://www.anthropic.com/claude-opus-5-6-and-sonnet-5-6",
                                                    "https://openrouter.ai/anthropic/claude-opus-5.6"]


def test_an_older_announcement_only_counts_for_its_model(feeds):
    feeds["deepmind.google"] = rss(("Introducing Gemini Helium", "https://deepmind.google/helium", NOW - timedelta(days=20)),
                                   ("Introducing Gemini Xenon", "https://deepmind.google/xenon", NOW - timedelta(days=20)))
    items = collect()
    helium = next(i for i in items if "New from Google" in i["title"])
    assert {"title": "Introducing Gemini Helium", "url": "https://deepmind.google/helium"} in helium["also"]
    assert not any("Xenon" in t for t in titles(items))


def test_anthropic_news_page(feeds):
    found, items = sources.anthropic()
    assert found == 3 and not any(i["old"] for i in items) and titles(items) == ["Introducing Claude Opus 5.6 and Claude Sonnet 5.6", "Opening an office in Oslo"]
    assert [(i["url"], i["kind"]) for i in items] == [
        ("https://www.anthropic.com/claude-opus-5-6-and-sonnet-5-6", "release"), ("https://www.anthropic.com/news/oslo", "news")]
    feeds["anthropic.com"] = "<html>a new design</html>"
    with pytest.raises(ValueError):  # the record then says that this source did not work
        sources.anthropic()


def test_atom_and_rss(feeds):
    found, items = sources.feed("The Verge", False, "https://www.theverge.com/rss")
    assert found == 1 and items[0]["url"] == "https://www.theverge.com/1/friend" and items[0]["age_hours"] in (29, 30)
    assert items[0]["title"] == "Friend\u2019s AI pendant is now $999" and items[0]["signal"] == "reported by The Verge"
    assert titles(sources.feed("Mistral", True, "https://mistral.ai/rss.xml")[1]) == ["Voxtral 3"]  # labs keep two weeks


@pytest.mark.parametrize("title,kind", [
    ("Introducing Claude Opus 5.6 and Claude Sonnet 5.6", "release"), ("Mistral 5. Nano and Flash", "release"),
    ("Introducing GPT\u20116.2 Cyber and cyber-critical models in Daybreak", "release"), ("Hy4.1 Flash", "release"),
    ("Gemini Helium is available today, replacing the month-old Gemini 4 Hydrogen", "release"),
    ("Anthropic announces closing of initial public offering", "news"), ("Mom sues Google, says Gemini urged teen daughter to run away", "news"),
    ("OpenAI reportedly delays smart speaker as it mulls potential business use", "news"),
    ("70 of our most helpful tips and prompts of the year", "how_to"),
    ("Claude Opus 5.6 takes rule-following too far and silently deletes research data", "news"),
])
def test_first_guess_of_the_kind(title, kind):  # real headlines of December 2026
    assert sources._guess_kind(title) == kind


def test_same_release_in_other_words():
    def same(a, b):
        return sources._same_story(*({"title": t, "kind": "release"} for t in (a, b)))

    assert same("Anthropic releases new Opus 5.6", "New from Anthropic: Claude Opus 5.6 and Claude Sonnet 5.6")
    assert same("Introducing GPT\u20116.2 Cyber", "OpenAI launches GPT-6.2")
    assert not same("Introducing Claude Opus 5.6", "Introducing Claude Opus 5.5")
    assert not same("OpenAI releases GPT-6.2 Astra", "Introducing GPT-6.2 Cyber")  # a month apart, both news
    assert not same("Google launches Gemini 4 Neon", "Google launches Gemini 4 Hydrogen")
    assert not same("Google announces 5 new tools", "OpenAI announces 5 new shops")
    assert not same("The best launches of 2026", "Apple launches of 2026 ranked")


def test_the_mix_has_new_models_and_little_research(feeds):
    items = collect()
    papers = [n for n, i in enumerate(items, 1) if i["kind"] == "research"]
    news = [n for n, i in enumerate(items, 1) if i["kind"] == "news"]
    # The model ignores its orders: it calls papers news, and forgets the new models.
    picks = [pick(n, f"Paper number {n} says{n}", 99) for n in papers] + [pick(n, f"Headline {n} about{n}", 90) for n in news]
    topics = sources.shortlist([], FakeModels(picks), SETTINGS)
    kinds = [t["kind"] for t in topics]
    assert len(papers) == 2 and kinds.count("research") == 1 and kinds.count("release") == 3
    assert [t["title"] for t in topics if t["kind"] == "release"] == ["New from Anthropic: Claude Opus 5.6 and Claude Sonnet 5.6", "New from Google: Gemini Helium", "New from Meta: Muse 1.5"]
    assert not any("Obscure" in t for t in titles(topics))  # nobody has heard of it


def test_too_few_new_models_are_not_padded():
    known = sources._Known([])
    topics = [{"title": f"T{n} x{n}", "kind": "news", "score": n, "query": "", "sources": [{"url": f"https://a.com/{n}"}]} for n in range(10)]
    chosen = sources._share_out(topics, [], known, [])
    assert [t["score"] for t in chosen] == [9, 8, 7, 6, 5, 4, 3, 2]


# --- My topics: searched each time, with realistic results for the owner's four ---


def ago(days):
    return format_datetime(NOW - timedelta(days=days))


NEW = (NOW - timedelta(days=5)).strftime("%Y/%m/%d")
RESULTS = {  # (title, url, date that the search engine gives); old pages as such searches really return them
    "new claude model": [
        ("Introducing Claude 4", "https://www.anthropic.com/news/claude-4?id=11674", ago(580)),
        ("Introducing Claude 4", "https://www.anthropic.com/news/claude-4?authuser=0", ""),
        ("Claude 3.5 Sonnet", "https://www.anthropic.com/news/claude-3-5-sonnet?t=n", ""),
        ("Anthropic releases new model, Opus 5", "https://www.axios.com/2026/07/24/anthropic-releases-new-model-opus-5", ago(2)),  # "updated"
        ("Anthropic releases new Sonnet and Opus 5.6 models with enhanced 3D skills", f"https://techcrunch.com/{NEW}/anthropic-releases-new-models/", ago(5)),
        ("Anthropic releases new Sonnet and Opus 5.6 models with enhanced 3D skills", f"https://techcrunch.com/{NEW}/anthropic-releases-new-models/?utm_source=x&id=2", ago(5)),
        ("Anthropic launches Claude Opus 5.6", "https://www.example-news.com/ai/anthropic-opus-5-6", ago(4)),
        ("Claude is refusing to do a ton of math now", "https://www.theverge.com/ai/claude-math", ago(3)),
    ],
    "chatgpt update": [
        ("ChatGPT: Everything you need to know about the AI chatbot", "https://techcrunch.com/2024/1/23/chatgpt-everything-to-know-about-the-ai-chatbot/", ago(1)),
        ("OpenAI updates ChatGPT after \"Code Red\" scramble", "https://www.axios.com/2025/12/11/openai-chatgpt-model-code-red-google-gemini?stream=top", ago(380)),
        ("ChatGPT login", "https://help.openai.com/en/articles/6825453-chatgpt-login", ""),
        ("ChatGPT gets a big update with tables you can edit", "https://www.tomsguide.com/ai/chatgpt-tables", ago(1)),
        ("ChatGPT now edits tables: here is how", "https://www.zdnet.example/chatgpt-tables", ago(2)),
    ],
    "gemini update": [
        ("Gemini Drop: July 2025", "https://blog.google/products-and-platforms/products/gemini/gemini-drop-july-2025/", ""),
        ("Gemini Upgrade 2024: Focus on Boosting Power and Accessibility", "https://analyticsvidhya.example/?p=165659", ""),
        ("Gemini Helium rolls out to everybody in the Gemini app", "https://9to5google.example/gemini-helium-app", ago(6)),
        ("Gemini horoscope update for this week", "https://stars.example/gemini", ago(1)),
    ],
    "new ai tools": [
        ("AI Tools Released This Week: 10 Excellent Apps [March 1st]", "https://mspoweruser.example/ai-tools-released-this-week", ago(300)),
        ("July 2025: All AI updates from the past month", "https://sdtimes.example/ai/july-2025-all-ai-updates-from-the-past-month/", ""),
        ("A free AI tool that turns meeting notes into tasks launches today", "https://news.example/meeting-tool", ago(1)),
    ],
}


@pytest.fixture
def tavily(feeds, monkeypatch):
    """Tavily's answers, of which only the dated ones come when only those are asked for."""
    asked = []

    def post(url, headers, body, timeout):
        assert url == "https://api.tavily.com/search"
        asked.append(body)
        rows = RESULTS.get(body["query"], [])
        return {"results": [{"title": t, "url": u, "content": f"{t}. More about it.", "score": 0.7, "published_date": d or None}
                            for t, u, d in rows if d or not body["filter_by_published_date"]]}

    monkeypatch.setattr(research.llm, "post_json", post)
    monkeypatch.setattr(config, "secret", lambda name: "tvly-x")
    return asked


def test_my_topics_are_searched_and_old_pages_stay_out(tavily):
    seen = {}
    items = collect(always=MINE, seen=seen)
    assert [b["query"] for b in sorted(tavily, key=lambda b: MINE.index(b["query"]))] == MINE == seen["queries"]
    assert all((b["topic"], b["time_range"], b["search_depth"], b["filter_by_published_date"]) == ("news", "week", "basic", True) for b in tavily)
    found = " ".join(link["url"] for i in items for link in [i, *i["also"]])
    assert not any(old in found for old in ("claude-4", "claude-3-5", "2026/07/24", "2024/1", "2025", "login", "p=165659", "mspoweruser"))
    rows = {row["name"]: row for row in seen["sources"] if row["name"].startswith("Web search")}
    assert {name: (row["found"], row["kept"]) for name, row in rows.items()} == {
        "Web search: new claude model": (6, 4), "Web search: chatgpt update": (4, 2), "Web search: gemini update": (2, 2),
        "Web search: new ai tools": (2, 1)}


def test_the_same_release_from_five_sites_is_one_story(tavily):
    items = collect(always=MINE)
    opus = [i for i in items if i["kind"] == "release" and "5.6" in i["title"]]
    assert len(opus) == 1 and opus[0]["mine"] == ["new claude model"]
    assert {i["url"].split("/")[2] for i in opus[0]["also"]} == {"www.anthropic.com", "techcrunch.com", "www.example-news.com"}
    helium = next(i for i in items if "Gemini Helium" in i["title"])
    assert helium["mine"] == ["gemini update"] and "Web search" in helium["seen_in"]


def test_each_of_my_topics_gets_a_place_before_any_gets_two(tavily):
    items = collect(always=MINE)
    news = [n for n, i in enumerate(items, 1) if i["kind"] == "news" and not i["mine"]]
    picks = [pick(n, f"Loud headline {n} about{n}", 99) for n in news[:9]] + [
        pick(number(items, "New from Anthropic"), "Claude Opus 5.6 is out", 95, kind="release", mine=1),
        pick(number(items, "ton of math"), "Claude refuses to do math", 94, mine=1),
        pick(number(items, "tables you can edit"), "ChatGPT can now edit tables", 60, kind="release", mine=2),
        pick(number(items, "Gemini Helium"), "Google's new Gemini Helium", 58, kind="release", mine=3),
        pick(number(items, "meeting notes"), "A free tool for meeting notes", 51, kind="release", mine=4),
        pick(number(items, "horoscope"), "Your Gemini week", 49, mine=3),
    ]
    models, seen = FakeModels(picks), {}
    topics = sources.shortlist([], models, {**SETTINGS, "always": MINE}, seen=seen)
    assert len(topics) == 8 and {t["query"] for t in topics} == {"", *MINE}
    assert [t["title"] for t in topics if t["query"]] == ["Claude Opus 5.6 is out", "ChatGPT can now edit tables", "Google's new Gemini Helium", "A free tool for meeting notes"]
    assert "1. new claude model\n2. chatgpt update\n3. gemini update\n4. new ai tools\n" in models.user and "wants to skip: Hype\n" in models.user
    marks = {c["title"]: c["picked"] for c in seen["candidates"]}
    assert marks["New from Anthropic: Claude Opus 5.6 and Claude Sonnet 5.6"] and not marks["Gemini horoscope update for this week"]


def test_without_a_model_my_topics_still_come_first(tavily):
    topics = sources.shortlist([], FakeModels(), {**SETTINGS, "always": MINE})
    assert {t["query"] for t in topics} >= set(MINE)
    assert sum(t["kind"] == "release" for t in topics) >= 3
    assert len({t["title"] for t in topics}) == len(topics) and sum("5.6" in t["title"] and t["kind"] == "release" for t in topics) == 1


def test_a_story_cannot_be_put_under_a_topic_it_is_not_about(tavily):
    items = collect(always=MINE)
    picks = [pick(number(items, "pendant"), "A pendant for $999", 90, mine=1), pick(number(items, "GPT prices"), "Prices fall", 90, mine=9),
             pick(number(items, "Gemini gets"), "Gemini reads more at once", 80, mine=0), pick(number(items, "office"), "Office in Oslo", 70)]
    topics = {t["title"]: t["query"] for t in sources.shortlist([], FakeModels(picks), {**SETTINGS, "always": MINE})}
    assert topics["A pendant for $999"] == topics["Prices fall"] == topics["Office in Oslo"] == ""


def test_many_good_stories_of_my_topics_make_a_longer_list():
    known, mine = sources._Known([]), [f"topic {n}" for n in range(5)]

    def story(n, words, score):
        return {"title": f"Story{n} thing{n}", "kind": "release", "score": score, "query": words, "sources": [{"url": f"https://a.com/{n}"}]}

    many = [story(n, mine[n % 5], 90 - n) for n in range(15)]
    chosen = sources._share_out(many, [], known, mine)
    assert len(chosen) == 12 and {t["query"] for t in chosen} == set(mine)
    assert len(sources._share_out(many[:8] + [story(99, "", 10)], [], known, mine)) == 8


def test_no_tavily_key(feeds, monkeypatch):
    def none(name):
        raise KeyError(name)

    monkeypatch.setattr(config, "secret", none)
    seen = {}
    assert collect(always=MINE, seen=seen) and collect(query="Claude Opus 5.6", seen=seen)
    assert seen["sources"][-1] == {"name": "Web search", "url": "", "found": 0, "kept": 0, "error": "No Tavily key"}
    assert seen["queries"] == [] and "Web search" not in [row["name"] for row in sources.listed("", [])]


def test_tavily_refuses(tavily, monkeypatch):
    def refuse(*args):
        raise llm.HttpError("HTTP 432", 432)

    monkeypatch.setattr(research.llm, "post_json", refuse)
    seen = {}
    assert collect(always=MINE, seen=seen) and seen["queries"] == []
    assert [row["error"] for row in seen["sources"] if row["error"]] == ["The monthly limit of Tavily is used up"] * 4


def test_the_record_lists_all_sources_from_the_start(feeds):
    rows, seen = sources.listed("", MINE), {}
    collect(always=MINE, seen=seen)
    assert len(sources.listed("", [])) == 14 and all(r["found"] is None and r["kept"] is None for r in rows)
    assert [r["name"] for r in rows] == [r["name"] for r in seen["sources"]]
    assert len(sources.listed("", MINE, search=False)) == 14  # Claude searches the web itself


# --- a search for exact words ---


def test_an_exact_search_finds_only_what_it_is_about(tavily):
    RESULTS["Claude Opus 5.6"] = [("Claude Opus 5.6: a first look", "https://a.example/look", ago(20)), ("Claude Opus 5.5 review", "https://a.example/55", ago(20)),
                                  ("Claude Opus 5.6 pricing", "https://a.example/price", ""), ("Best sofas", "https://a.example/sofa", ago(2))]
    try:
        seen = {}
        items = collect(query="Claude Opus 5.6", always=MINE, seen=seen)
    finally:
        del RESULTS["Claude Opus 5.6"]
    assert sorted(b["topic"] for b in tavily) == ["general", "news"] and {b["time_range"] for b in tavily} == {"month"}  # 2 credits
    assert seen["queries"] == ["Claude Opus 5.6"]
    assert sorted(titles(items)) == ["Claude Opus 5.6 deletes research data", "Claude Opus 5.6 pricing", "Claude Opus 5.6: a first look",
                                     "New from Anthropic: Claude Opus 5.6 and Claude Sonnet 5.6"]
    assert next(i for i in items if "pricing" in i["title"])["age_hours"] is None  # the model is told that nobody knows


def test_an_exact_search_is_ranked_without_padding(tavily):
    items = collect(query="gemini update")
    models = FakeModels([pick(number(items, "Helium"), "Gemini Helium is out", 90, kind="release"),
                         pick(number(items, "bigger window"), "Gemini reads more at once", 70)])
    topics = sources.shortlist([], models, {**SETTINGS, "always": MINE}, "gemini update")
    assert [(t["title"], t["query"]) for t in topics] == [("Gemini Helium is out", "gemini update"), ("Gemini reads more at once", "gemini update")]
    assert "searched for exactly these words: gemini update\n" in models.user and "Hype" not in models.user
    assert models.system.startswith(sources.QUERY_SYSTEM)


def test_an_exact_search_may_find_nothing(tavily):
    seen = {}
    assert sources.shortlist([], FakeModels([]), SETTINGS, "quantum knitting", seen) == [] and seen["candidates"] == []
    assert sources.shortlist([], FakeModels([]), SETTINGS, "bicycle lane", seen) != []  # headlines have it: a model that says "none" is wrong


@pytest.mark.parametrize("query", MINE + ["Claude Opus 5.6"])
def test_an_exact_search_without_a_model(tavily, query):
    topics = sources.shortlist([], FakeModels(), SETTINGS, query)
    assert topics and all(t["query"] == query for t in topics)
    for topic in topics:
        assert sources._core(query) <= sources._tokens(topic["title"]), topic["title"]


@pytest.mark.parametrize("query,text,right", [
    ("new claude model", "Claude is refusing math", True), ("new claude model", "A new model from Meta", False),
    ("Claude Opus 5.6", "opus 5.6 is here", True), ("Claude Opus 5.6", "Claude Opus 5.5 is here", False),
    ("GPT6.3", "Introducing GPT\u20116.3 Astra", True), ("new ai tools", "A tool for teachers", True), ("new ai tools", "AI and war", False),
    ("how do teachers use chatgpt", "Teachers and AI", True), ("\u0928\u092f\u093e \u092e\u0949\u0921\u0932", "Claude", False),
    ("???", "what???", True), ("???", "what", False),
])
def test_about(query, text, right):
    assert sources.about(query, text) is right


# --- topics from the sandbox agent, which are untrusted ---


def found(title="Agents forget less", url="https://a.com/new", **extra):
    return {"title": title, "summary": "s", "why": "w", "angle": "a", "relevance": "AI agents", "score": 80, "kind": "news", "my_topic": 0,
            "sources": [{"title": "A", "url": url}], **extra}


def test_agent_topics_are_cleaned_and_ranked():
    answer = {"topics": [found(score=50), found("Chips  get\ncheaper", "https://b.com/chips", score=900)]}
    topics = sources.accept(answer, [], SETTINGS)
    assert titles(topics) == ["Chips get cheaper", "Agents forget less"]
    assert topics[0]["score"] == 100 and topics[0]["relevance"] == "AI agents"
    assert topics[0]["sources"] == [{"title": "A", "url": "https://b.com/chips"}]


def test_agent_topics_without_a_web_link_or_already_known_are_dropped():
    bad = [found("One thing", "javascript:alert(1)"), found("Two things", "file:///etc/passwd"), found("  "),
           found("Three things", sources=[]), found("Four things", "https://known.com/a?utm_source=x"),
           found("Quantum chips beat classical ones", "https://c.com/1"), found("Long", "https://d.com/" + "x" * 2000)]
    known = [{"title": "Quantum chips beat classical ones", "sources": [{"url": "http://known.com/a"}]}]
    assert titles(sources.accept({"topics": [*bad, found(), found("Same link again")]}, known, SETTINGS)) == ["Agents forget less"]
    with pytest.raises(llm.PosterError, match="no new topic"):
        sources.accept({"topics": bad}, known, SETTINGS)


def test_at_most_eight_agent_topics():
    many = [found(f"Thing{n} beats rival{n}", f"https://a.com/{n}") for n in range(20)]
    assert len(sources.accept({"topics": many}, [], SETTINGS)) == sources.SHORTLIST


@pytest.mark.parametrize("answer", [{}, {"topics": "x"}, {"topics": [1]}, {"topics": [{"title": "x"}]},
                                    {"topics": [found(score="high")]}, {"topics": [found(kind="gossip")]}, {"topics": [found(sources=["https://a.com"])]}])
def test_malformed_agent_topics(answer):
    with pytest.raises(llm.PosterError, match="expected form"):
        sources.accept(answer, [], SETTINGS)


def test_the_agent_starts_from_the_feeds(feeds, tavily):
    seen = {}
    given = sources.agent_input([{"title": "Old one"}], {**SETTINGS, "always": MINE}, seen)
    skill = (Path(sources.__file__).parent / "agent/skills/find-topics/SKILL.md").read_text()
    assert not [name for name in given if f"`{name}`" not in skill]
    first = next(c for c in given["candidates"] if "Opus" in c["title"])
    assert "New from Anthropic" in first["title"] and len(first["links"]) == 2 and first["kind"] == "release"
    assert (given["my_topics"], given["skip"], given["used"]) == (MINE, ["Hype"], ["Old one"])
    assert tavily == [] and len(seen["sources"]) == 14 and seen["candidates"]  # Claude searches the web itself
    for name in feeds:
        feeds[name] = FetchError("down")
    assert sources.agent_input([], SETTINGS)["candidates"] == []  # the agent can still search


def test_agent_topics_get_the_same_mix_and_places():
    stories = [found(f"Loud{n} news{n}", f"https://a.com/{n}", score=95) for n in range(9)]
    stories += [found("A paper called news", "https://arxiv.org/abs/2612.1", score=99), found("Another study", "https://b.com/s", score=98, kind="research")]
    stories += [found("Gemini can plan trips", "https://c.com/g", score=55, my_topic=3), found("A pendant", "https://c.com/p", score=94, my_topic=1)]
    listed = [{"title": f"New from Lab{n}: Nova{n} {n}.1", "url": f"https://openrouter.ai/l/{n}", "source": "OpenRouter", "kind": "release", "picked": False} for n in range(4)]
    topics = sources.accept({"topics": stories}, [], {**SETTINGS, "always": MINE}, listed)
    assert len(topics) == 8 and [t["title"] for t in topics if t["kind"] == "research"] == ["A paper called news"]
    assert [t["query"] for t in topics if t["title"].startswith("Gemini")] == ["gemini update"] and "A pendant" not in [t["title"] for t in topics if t["query"]]
    assert sum(t["kind"] == "release" for t in topics) == 3  # Claude forgot them, the list of models had them


def test_the_skill_knows_every_field():
    skill = (Path(sources.__file__).parent / "agent/skills/find-topics/SKILL.md").read_text()
    asked = sources.AGENT_SCHEMA["properties"]["topics"]["items"]["properties"]
    assert not [name for name in asked if name != "score" and f"- `{name}`: " not in skill]
    assert not [kind for kind in sources.KINDS if f"`{kind}`" not in skill]


def test_marks_in_the_record():
    listed = [{"title": "New from Anthropic: Claude Opus 5.6", "url": "https://openrouter.ai/a", "source": "OpenRouter", "kind": "release", "picked": False},
              {"title": "Other", "url": "https://o.com/1", "source": "The Verge", "kind": "news", "picked": False}]
    topics = [{"title": "Opus 5.6 is out", "kind": "release", "sources": [{"url": "https://openrouter.ai/a/"}]},
              {"title": "Only Claude saw this", "kind": "news", "sources": [{"url": "https://x.com/2"}]}]
    marks = sources.marked(listed, topics, "Claude's own search")
    assert [(m["title"], m["source"], m["picked"]) for m in marks] == [
        ("Only Claude saw this", "Claude's own search", True), ("New from Anthropic: Claude Opus 5.6", "OpenRouter", True), ("Other", "The Verge", False)]
