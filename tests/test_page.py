"""Safety rules of the approval step, checked in a real browser against the dev server.

They find things by role and wording, not by looks, so they also hold for a new design.
Needs the `playwright` package and an installed Chrome; skipped without them.
"""

import re
import subprocess
import sys
from pathlib import Path

import pytest

playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect
PATIENCE = 30000  # milliseconds; a busy computer or GitHub can be slow, and a check that passes does not wait
expect.set_options(timeout=PATIENCE)
ROOT = Path(__file__).resolve().parent.parent
YES = "Yes, approve it"


@pytest.fixture(scope="module")
def browser():
    with playwright.sync_playwright() as p:
        try:
            browser = p.chromium.launch(channel="chrome")
        except playwright.Error as error:
            pytest.skip(f"no Chrome: {error.message.splitlines()[0]}")
        yield browser
        browser.close()


@pytest.fixture(scope="module")
def url():
    yield from serve()


def serve(*options):
    # A long delay, so the sample items stay in the state they start in.
    command = [sys.executable, str(ROOT / "scripts" / "dev_server.py"), "--port", "0", "--delay", "300", *options]
    server = subprocess.Popen(command, stdout=subprocess.PIPE, text=True)
    try:
        yield server.stdout.readline().split()[0]
    finally:
        server.terminate()
        server.wait()


@pytest.fixture(scope="module")
def session(browser, url):
    """Signs in once, because the login limit also counts the sign-ins of tests."""
    return sign_in(browser, url)


def sign_in(browser, url):
    page = browser.new_page()
    page.goto(url)
    page.get_by_label("Passphrase").fill("demo")
    page.get_by_role("button", name="Sign in").click()
    page.get_by_role("heading", name="Topics", exact=True).wait_for()
    state = page.context.storage_state()
    page.close()
    return state


@pytest.fixture
def page(browser, url, session):
    yield from drafts_page(browser, url, session)


def drafts_page(browser, url, session, **options):
    context = browser.new_context(storage_state=session, **options)
    page = context.new_page()
    page.set_default_timeout(PATIENCE)
    page.goto(url + "/#drafts")
    yield page
    page.unroute_all(behavior="ignoreErrors")  # a refresh may still be on its way
    context.close()


def article(page, name):
    page.get_by_role("link", name=name).click()
    return page.get_by_role("article", name=name)


def open_confirmation(page):
    page.get_by_role("link", name="Why eval scores").click()
    draft = page.get_by_role("article", name="Why eval scores")
    draft.get_by_role("button", name="Approve").click()
    return draft, page.get_by_role("dialog")


def test_cannot_approve_until_every_slide_is_loaded(page):
    broken = []
    page.route("**/dev-file/**/7.png", lambda route: (broken.append(1), route.abort()))
    _, dialog = open_confirmation(page)
    expect(dialog).to_contain_text("could not be loaded")
    expect(dialog.get_by_role("img", name="Slide 1 of 7")).to_be_visible()
    page.wait_for_timeout(800)
    expect(dialog.get_by_role("button", name=YES)).to_be_disabled()
    page.unroute("**/dev-file/**/7.png")
    dialog.get_by_role("button", name="Load the slides again").click()
    expect(dialog.get_by_role("button", name=YES)).to_be_enabled()
    assert broken and dialog.get_by_role("img").count() == 7


def test_cannot_approve_while_a_slide_is_loading(page):
    waiting = []
    page.route("**/dev-file/**/5.png", waiting.append)
    _, dialog = open_confirmation(page)
    page.wait_for_timeout(800)
    expect(dialog.get_by_role("button", name=YES)).to_be_disabled()
    for route in waiting:
        route.continue_()
    expect(dialog.get_by_role("button", name=YES)).to_be_enabled()


def test_slides_of_another_version_are_not_accepted(page):
    def newer(route):
        answer = route.fetch()
        route.fulfill(response=answer, json={**answer.json(), "version": 99})

    page.route("**/files", newer)
    _, dialog = open_confirmation(page)
    expect(dialog).to_contain_text("could not be loaded")
    page.wait_for_timeout(700)
    expect(dialog.get_by_role("button", name=YES)).to_be_disabled()


def test_slides_turn_and_do_not_load_twice(page):
    asked = []
    page.on("request", lambda r: ("/files" in r.url or "/dev-file/" in r.url) and asked.append(r.url))

    draft, dialog = open_confirmation(page)
    expect(dialog).to_contain_text("You have not looked at")
    dialog.get_by_role("button", name="Not yet").click()
    expect(draft).to_contain_text("Slide 1 of 7")
    expect(draft.get_by_role("button", name="Previous slide")).to_be_disabled()
    for n in range(1, 8):  # only a slide that has loaded counts as seen
        expect(draft).to_contain_text(f"Slide {n} of 7")
        expect(draft.get_by_role("img", name=f"Slide {n} of 7")).to_have_js_property("complete", True)
        if n < 7:
            draft.get_by_role("button", name="Next slide").click()
    expect(draft.get_by_role("button", name="Next slide")).to_be_disabled()
    draft.get_by_role("button", name="Show the whole text").click()  # draws the draft again
    expect(draft).to_contain_text("Slide 7 of 7")
    expect(page.locator("#list img").last).to_have_js_property("complete", True, timeout=20000)  # drawn meanwhile
    before = len(asked)
    page.evaluate("load()")
    page.wait_for_timeout(400)
    assert len(asked) == before and sum(url.endswith("/files") for url in asked) == len({u for u in asked if u.endswith("/files")})
    draft.get_by_role("button", name="Approve").click()
    expect(dialog.get_by_role("button", name=YES)).to_be_enabled()
    expect(dialog).not_to_contain_text("You have not looked at")


def test_each_fact_shows_its_quote_and_whether_it_holds(page):
    draft, dialog = open_confirmation(page)
    expect(dialog).to_contain_text("1 fact is not shown by its quote.")
    expect(dialog).to_contain_text("1 fact was not checked against its quote.")
    dialog.get_by_role("button", name="Not yet").click()
    facts = draft.locator(".check")
    expect(facts.nth(0)).to_contain_text("Our internal suite said 94%.")
    expect(facts.nth(0)).not_to_contain_text("ot checked")
    expect(facts.nth(1)).to_contain_text("apart from the office")
    expect(facts.nth(1)).to_contain_text("The quote does not show this")
    expect(facts.nth(0)).not_to_contain_text("The quote does not show this")
    expect(facts.nth(2)).to_contain_text("Not checked")


def test_sentences_without_a_source_are_listed_marked_and_counted(page):
    sentence = "The tests are written by the people who wrote the prompt, in the week they wrote it."
    draft, dialog = open_confirmation(page)
    expect(dialog).to_contain_text("2 sentences state a fact without a source, marked in the text and on slide 3.")
    expect(dialog.locator("mark")).to_have_text(sentence)
    dialog.get_by_role("button", name="Not yet").click()
    expect(draft).to_contain_text("No source found for" + sentence + "Slide 3: The tests were written by the prompt's author.")
    expect(draft).not_to_contain_text("were not checked")
    expect(article(page, "Small models")).to_contain_text("The facts were not checked")


def test_only_a_sentence_edited_out_of_the_post_is_no_longer_counted(page):
    def edited(route):
        answer = route.fetch()
        data = answer.json()
        for draft in data["drafts"]:
            draft.update(edited=True, text=draft["text"].replace("The tests are written", "Tests are often written"))
        route.fulfill(response=answer, json=data)

    page.route("**/api/drafts", edited)
    page.reload()
    draft = article(page, "Why eval scores")
    expect(draft).to_contain_text("not source-checked")
    expect(draft).to_contain_text("No source found forSlide 3: The tests were")
    draft.get_by_role("button", name="Approve").click()
    expect(page.get_by_role("dialog")).to_contain_text("1 sentence states a fact without a source, on slide 3.")


FOUND = [{"text": "Is your AI agent ready", "where": 1}]


def running_check(page, **after):
    """The check of every ready draft runs until check["done"]; then `after` is added."""
    check = {"done": False}

    def drafts(route):
        answer = route.fetch()
        data = answer.json()
        for draft in data["drafts"]:
            draft.update(updated_at=data["now"], claims=[], unproven=[], unproven_checked=None)
            if check["done"]:
                draft.update({"unproven_checked": True, **after, "version": draft["version"] + 1})
        route.fulfill(response=answer, json=data)

    page.route("**/api/drafts", drafts)
    page.reload()
    return check


@pytest.mark.parametrize("result,words", [(True, "Slide 1: Is your AI agent ready"), (False, "The facts were not checked")])
def test_cannot_approve_while_the_facts_are_checked(page, result, words):
    check = running_check(page, unproven_checked=result, unproven=FOUND if result else [])
    draft = article(page, "Why eval scores")
    expect(draft).to_contain_text("Checking the facts, usually a few minutes")
    expect(draft.get_by_role("button", name="Approve")).to_be_disabled()
    expect(draft.get_by_role("button", name="Redraft")).to_be_enabled()
    check["done"] = True
    page.evaluate("load()")
    expect(draft).to_contain_text(words)
    expect(draft).not_to_contain_text("Checking the facts")
    draft.get_by_role("button", name="Approve").click()
    dialog = page.get_by_role("dialog")
    expect(dialog).to_contain_text("1 sentence states a fact without a source, on slide 1." if result else "The facts were not checked")
    expect(dialog.get_by_role("button", name=YES)).to_be_enabled()


def test_saving_while_the_check_ends_goes_through(page):
    check, sent = running_check(page), []

    def save(route):
        sent.append(route.request.post_data_json)
        check["done"] = True
        route.fulfill(status=409 if len(sent) == 1 else 500, json={"error": "seen by the test"})

    page.route("**/api/drafts/*", save)
    draft = article(page, "Why eval scores")
    draft.get_by_role("button", name="Show the whole text").click()
    draft.get_by_role("textbox", name="Post text").fill("My own words")
    draft.get_by_role("button", name="Save changes").click()
    expect(draft.get_by_role("alert")).to_contain_text("seen by the test")  # the second request arrived
    assert [s["text"] for s in sent] == ["My own words"] * 2 and sent[1]["version"] == sent[0]["version"] + 1


def test_title_and_description_without_a_source_are_named(page):
    check = running_check(page, unproven=[{"text": "A bold title", "where": "title"}, {"text": "A bold description", "where": "alt"}])
    check["done"] = True
    page.evaluate("load()")
    draft = article(page, "Why eval scores")
    expect(draft).to_contain_text("Document title: A bold title")
    expect(draft).to_contain_text("Description: A bold description")
    draft.get_by_role("button", name="Approve").click()
    expect(page.get_by_role("dialog")).to_contain_text("2 sentences state a fact without a source, in the document title and in the description.")


@pytest.mark.parametrize("new_text,conflict", [(None, False), ("Another text", True)])
def test_only_a_changed_text_is_a_conflict_while_typing(page, new_text, conflict):
    draft, dialog = open_confirmation(page)
    dialog.get_by_role("button", name="Not yet").click()
    draft.get_by_role("button", name="Show the whole text").click()
    text = draft.get_by_role("textbox", name="Post text")
    text.fill("My own words")

    def newer(route):  # as after the worker's late check, or a change on another device
        answer = route.fetch()
        data = answer.json()
        for item in data["drafts"]:
            item.update(version=item["version"] + 1, text=new_text or item["text"], unproven=[{"text": "Late finding.", "where": 2}])
        route.fulfill(response=answer, json=data)

    page.route("**/api/drafts", newer)
    page.evaluate("load()")
    expect(draft).to_contain_text("Late finding.")
    expect(text).to_have_value("My own words")
    expect(draft.get_by_text("changed somewhere else")).to_have_count(int(conflict))
    expect(draft.get_by_role("button", name="Save changes")).to_be_enabled(enabled=not conflict)


def test_the_opening_is_cut_like_on_linkedin_and_opens(page):
    draft, dialog = open_confirmation(page)
    expect(dialog).to_contain_text("Who owns that job on your team?")  # the confirm step is never cut
    dialog.get_by_role("button", name="Not yet").click()
    expect(draft).to_contain_text("That is usually the wrong answer. …more")
    expect(draft).not_to_contain_text("Three habits")
    expect(draft).to_contain_text("About where LinkedIn cuts it")
    draft.get_by_role("button", name="Show the whole text").click()
    text = draft.get_by_role("textbox", name="Post text")
    expect(draft).to_contain_text("Opening: 106 of 140 characters, 3 of 3 lines, so it shows")
    whole = text.input_value()
    text.fill("One more line first.\n" + whole)
    expect(draft).to_contain_text("4 of 3 lines. LinkedIn may hide")
    draft.get_by_role("button", name="Undo").click()
    draft.get_by_role("button", name="Show only the opening").click()
    expect(text).to_have_count(0)


def test_approved_post_is_copied_exactly_and_can_be_reopened(page):
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    draft = article(page, "Agents that ask")
    draft.get_by_text("Post it by hand instead").click()
    expect(draft.get_by_role("textbox")).to_have_count(0)
    draft.get_by_role("button", name="Copy text").click()
    expect(page.get_by_text("Text copied.")).to_be_visible()
    copied = page.evaluate("navigator.clipboard.readText()")
    stored = page.evaluate("""fetch("/api/drafts").then((r) => r.json()).then((d) => d.drafts.find((x) => x.status === "approved").text)""")
    assert copied == stored and stored.count("\n") > 5
    draft.get_by_role("button", name="Copy title").click()
    expect(page.get_by_text("Title copied.")).to_be_visible()
    assert page.evaluate("navigator.clipboard.readText()") == "Let the agent ask first"
    with page.expect_download() as download:
        draft.get_by_role("button", name="Download slides (PDF)").click()
    assert download.value.suggested_filename == "linkedin-let-the-agent-ask-first.pdf"
    draft.get_by_text("Single images instead").click()
    with page.expect_download() as download:
        draft.get_by_role("button", name="Download slide 2").click()
    assert download.value.suggested_filename == "linkedin-let-the-agent-ask-first-2.png"
    assert draft.get_by_role("link", name="Open LinkedIn").get_attribute("href").startswith("https://www.linkedin.com/")
    draft.get_by_role("button", name="Edit again").click()
    expect(draft.get_by_role("button", name="Approve")).to_be_enabled()
    expect(draft.get_by_role("button", name="Copy text")).to_have_count(0)
    draft.get_by_role("button", name="Approve").click()  # as it was, for the other tests
    page.get_by_role("button", name=YES).click()
    expect(draft.get_by_role("button", name="Post to LinkedIn")).to_be_focused()


def test_text_is_selected_when_copying_is_not_allowed(page):
    page.add_init_script("navigator.clipboard.writeText = () => Promise.reject(new Error('no'))")
    page.reload()
    article(page, "Agents that ask").get_by_text("Post it by hand instead").click()
    page.get_by_role("button", name="Copy text").click()
    expect(page.get_by_text("so you can copy it yourself")).to_be_visible()
    assert page.evaluate("getSelection().toString()") == page.locator("#detail p.words").inner_text()


def test_items_in_line_show_their_place(page):
    expect(article(page, "Where on-device")).to_contain_text("Next in line")
    expect(article(page, "Meeting notes")).to_contain_text("Number 2 in line")
    expect(article(page, "The quiet return")).to_contain_text("Number 3 in line")


def test_waiting_for_claude_and_the_free_model(browser):
    for url in serve("--limit"):
        for page in drafts_page(browser, url, sign_in(browser, url)):
            topic = article(page, "Where on-device")
            expect(topic).to_contain_text("Waiting for Claude, resumes about")
            expect(article(page, "The quiet return")).to_contain_text("Waiting for Claude")
            topic = article(page, "Where on-device")
            topic.get_by_role("button", name="Use free model").click()
            expect(topic).to_contain_text("Researching and writing")
            draft = article(page, "Meeting notes")
            expect(draft).to_contain_text("Shorter, and open with the number.")
            draft.get_by_role("button", name="Keep the previous version").click()
            expect(draft.get_by_role("button", name="Approve")).to_be_enabled()


@pytest.mark.parametrize("reason,text", [("e2b", "Claude could not be started, next try about"), ("daily_cap", "Daily limit reached, resumes about"),
                                         ("something new", "Paused until about")])
def test_every_reason_to_wait_is_readable(page, reason, text):
    def hold(route):
        answer = route.fetch()
        route.fulfill(response=answer, json={**answer.json(), "hold": {"reason": reason, "until": "2999-01-01T00:00:00Z"}})

    page.route("**/api/drafts", hold)
    page.reload()
    topic = article(page, "Where on-device")
    expect(topic).to_contain_text(text)
    expect(topic.get_by_role("button", name="Use free model")).to_be_enabled()


def test_unsaved_or_too_long_text_cannot_be_approved(page):
    draft, dialog = open_confirmation(page)
    dialog.get_by_role("button", name="Not yet").click()
    draft.get_by_role("button", name="Show the whole text").click()
    text = draft.get_by_role("textbox", name="Post text")
    before = text.input_value()
    text.press("End")
    text.press_sequentially("jk edit")
    assert "jk edit" in text.input_value()
    expect(draft.get_by_role("button", name="Approve")).to_be_disabled()
    text.fill("x" * 3001)
    expect(draft.get_by_role("button", name="Save changes")).to_be_disabled()
    page.reload()
    expect(text).to_have_value("x" * 3001)
    draft.get_by_role("button", name="Undo").click()
    expect(text).to_have_value(before)
    expect(draft.get_by_role("button", name="Approve")).to_be_enabled()


def test_no_single_key_changes_or_approves_anything(page):
    open_confirmation(page)
    page.keyboard.press("Escape")
    page.get_by_role("heading", name="Drafts").focus()
    changes = []
    page.on("request", lambda r: r.method != "GET" and changes.append(r.url))
    for key in "abcdefghijklmnopqrstuvwxyz0123456789":
        page.keyboard.press(key)
        expect(page.get_by_role("dialog")).to_be_hidden()
    assert changes == []


def test_j_and_k_move_through_the_list(page):
    open_confirmation(page)
    page.keyboard.press("Escape")
    current = page.locator("#list a[aria-current=true]")
    start = current.inner_text()
    page.keyboard.press("k")
    expect(current).not_to_have_text(start)
    page.keyboard.press("j")
    expect(current).to_have_text(start)


def test_theme_choice_is_remembered(page):
    open_confirmation(page)
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Automatic theme").click()
    page.reload()
    expect(page.get_by_role("button", name="Dark theme")).to_be_visible()
    assert page.evaluate("getComputedStyle(document.documentElement).colorScheme") == "dark"


def test_retry_stays_on_the_same_item(page):
    open_confirmation(page)
    page.keyboard.press("Escape")
    page.get_by_role("link", name="Robots that learn").click()
    job = page.get_by_role("article", name="Robots that learn")
    job.get_by_role("button", name="Try again").click()
    expect(job).to_contain_text("in line")


# --- searches ---


def topics_page(page):
    page.goto(page.url.split("#")[0] + "#topics")
    page.get_by_role("heading", name="Topics", exact=True).wait_for()
    return page.locator("#list")


def test_topics_show_their_kind_and_can_be_filtered(page):
    rows = topics_page(page).locator("li.item")
    expect(rows).to_have_count(6)
    kinds = page.get_by_role("group", name="Show topics of one kind")
    expect(kinds.get_by_role("button")).to_have_text(["All", "Releases2", "News1", "How to1", "Research1"])
    expect(rows.filter(has_text="Heron 3")).to_contain_text("Release")
    kinds.get_by_role("button", name="How to").click()
    expect(rows).to_have_count(1)
    expect(page.get_by_role("article")).to_have_accessible_name(re.compile("Get better answers"))
    kinds.get_by_role("button", name="How to").press("j")  # moves within the filtered list
    expect(rows).to_have_count(1)
    kinds.get_by_role("button", name="All", exact=True).click()
    expect(rows).to_have_count(6)  # with the old one that has no kind


def test_the_filter_ends_with_the_last_topic_of_its_kind(page):
    rows = topics_page(page).locator("li.item")
    page.get_by_role("button", name="Research 1").click()

    def without(route):
        answer = route.fetch()
        data = answer.json()
        data["topics"] = [t for t in data["topics"] if t.get("kind") != "research"]
        route.fulfill(response=answer, json=data)

    page.route("**/api/topics", without)
    page.evaluate("load()")
    expect(rows).to_have_count(5)
    expect(page.get_by_role("button", name="All")).to_have_attribute("aria-pressed", "true")


def test_what_was_searched(page):
    topics_page(page)
    expect(page.locator("#search-state")).to_contain_text("6 of 7 sources read")
    page.get_by_role("link", name="What was searched").click()
    record = page.get_by_role("article", name="What was searched")
    expect(record).to_contain_text("7 sources, 1 could not be read")
    expect(record.locator("li", has_text="Evening tech")).to_contain_text("Refused (403)")
    expect(record.locator("li", has_text="Daily AI paper").first).to_contain_text("30 found, 5 kept")
    expect(record).to_contain_text("new claude model, chatgpt update, gemini update, new ai tools")
    expect(record).to_contain_text("12 listed, 5 picked")
    expect(record.get_by_text("Picked", exact=True)).to_have_count(5)


def with_search(page, search):
    page.route("**/api/searches/latest", lambda route: route.fulfill(json={"search": search and {
        "id": "29990101000000-aaaaaa", "started_at": "2026-12-27T08:00:00Z", "finished_at": "", "stuck": False, "by": "claude",
        "interests": {"always": [], "skip": []}, **search}, "now": ""}))  # fmt: skip
    page.goto(page.url.split("#")[0] + "#topics/search")
    page.reload()
    return page.get_by_role("article", name="What was searched")


def test_nothing_recorded_yet(page):  # data from before there were search records
    expect(with_search(page, None)).to_contain_text("No search is recorded yet")
    expect(page.locator("#search-state")).to_be_empty()
    expect(page.get_by_role("button", name="Search now")).to_be_enabled()


def test_a_stopped_or_failed_search_says_so(page):
    expect(with_search(page, {"stuck": True})).to_contain_text("probably stopped")
    expect(page.get_by_role("button", name="Search now")).to_be_enabled()
    page.unroute("**/api/searches/latest")
    expect(with_search(page, {"finished_at": "2026-12-27T08:01:00Z", "error": "No model answered."})).to_contain_text("No model answered.")


def test_a_failing_record_does_not_hide_the_topics(page):
    page.route("**/api/searches/latest", lambda route: route.fulfill(status=500, json={"error": "no"}))
    page.reload()
    expect(topics_page(page).locator("li.item")).to_have_count(6)
    expect(page.locator("#problem")).to_be_hidden()


def test_found_text_is_never_markup_and_never_a_script_link(page):
    bad = "<img src=x onerror=alert(1)>"
    record = with_search(page, {
        "finished_at": "2026-12-27T08:01:00Z", "query": bad, "queries": [bad], "sources": [{"name": bad, "url": "javascript:alert(1)", "error": bad}],
        "candidates": [{"title": bad, "url": "javascript:alert(1)", "source": bad, "kind": "constructor", "picked": True}]})  # fmt: skip
    expect(record.get_by_text(bad).first).to_be_visible()
    assert record.locator("img").count() == 0 and page.locator("a[href^='javascript']").count() == 0


def test_how_a_draft_was_researched(page):
    draft = article(page, "Why eval scores")
    draft.get_by_text("3 searches, 2 pages read, 3 facts").click()
    expect(draft).to_contain_text("eval set ageing study")
    expect(draft.locator(".log li", has_text="Ten tips for testing")).to_contain_text("Not read")
    page.evaluate("load()")
    expect(draft.get_by_text("eval set ageing study")).to_be_visible()
    expect(article(page, "Small models")).not_to_contain_text("How this was researched")


def mine(page):
    return page.get_by_role("region", name="My topics")


def test_a_topic_shows_its_own_stories(page):
    rows = topics_page(page).locator("li.item")
    expect(rows.filter(has_text="Quill")).to_contain_text("From “new ai tools”")
    expect(rows.filter(has_text="Heron 3")).to_contain_text("heron-notes.example")
    mine(page).get_by_role("button", name="new ai tools 2").click()
    expect(rows).to_have_count(2)
    expect(page.get_by_role("button", name="Search this now")).to_be_visible()
    mine(page).get_by_role("button", name="gemini update").first.click()
    expect(rows).to_have_count(0)
    expect(page.locator("#detail")).to_contain_text("No stories from “gemini update”")
    expect(page.locator("#detail").get_by_role("button", name="Search this now")).to_be_visible()
    mine(page).get_by_role("button", name="gemini update").first.click()
    expect(rows).to_have_count(6)


def under_way(query):
    """Any of the texts while a search runs. Each one shows only for a moment, so a slow computer may miss one."""
    return re.compile(f"(Searching|Reading 7 sources|Choosing from 12 stories).* for “{re.escape(query)}”|Searching for “{re.escape(query)}”")


def test_my_topics_from_adding_to_searching(browser):
    for url in serve("--delay", "3"):
        for page in drafts_page(browser, url, sign_in(browser, url)):
            rows, line, box = topics_page(page).locator("li.item"), page.locator("#search-state"), page.get_by_label("Add a topic to search for")
            box.fill("Claude Opus 5.6")
            page.reload()
            expect(box).to_have_value("Claude Opus 5.6")
            # Quicker than the page asks by itself. One after the other, because a new load() cancels the one before.
            page.evaluate("(async () => { for (;;) { await load(); await new Promise((done) => setTimeout(done, 400)); } })(), null")
            box.press("Enter")  # saved and searched at once
            expect(box).to_have_value("")
            expect(line).to_contain_text(under_way("Claude Opus 5.6"))
            expect(page.locator("#detail")).to_contain_text("Searching for “Claude Opus 5.6”")
            box.fill("Robots [none]")  # this one waits for its turn
            mine(page).get_by_role("button", name="Add").first.click()
            expect(line).to_contain_text("Next: “Robots [none]”")
            expect(line).to_contain_text(under_way("Robots [none]"))
            expect(line).to_contain_text("Nothing new found about “Robots [none]”")
            mine(page).get_by_role("button", name="Claude Opus 5.6 1").click()
            expect(rows).to_have_count(1)
            expect(rows).to_contain_text("From “Claude Opus 5.6”")
            mine(page).get_by_role("button", name="Remove Claude Opus 5.6").click()
            expect(rows).to_have_count(7)  # its story stays
            box.fill("Only once")
            page.get_by_role("button", name="Search once without saving").click()
            expect(line).to_contain_text("Last search for “Only once”")
            expect(rows.filter(has_text="From “Only once”")).to_have_count(1)
            page.get_by_role("button", name="Search now").click()
            expect(line).to_contain_text(re.compile("Starting the search|Looking for topics|Reading 7 sources|Choosing from 12 stories"))
            expect(rows).to_have_count(10)
            saved = page.evaluate("""fetch("/api/settings").then((r) => r.json())""")
            assert saved["always"] == ["new claude model", "chatgpt update", "gemini update", "new ai tools", "Robots [none]"]


def test_changes_on_another_device_are_kept_and_the_limit_is_explained(browser):
    for url in serve():
        for page in drafts_page(browser, url, sign_in(browser, url)):
            topics_page(page)
            put = """(lists) => fetch("/api/settings", {method: "PUT", headers: {"X-Requested-With": "poster"}, body: JSON.stringify(lists)})"""
            page.evaluate(put, {"always": ["Chips"], "version": 0})
            mine(page).get_by_role("button", name="Remove gemini update").click()
            expect(page.locator("#always-list li")).to_have_text(["Chips"])
            page.evaluate(put, {"always": list("abcdefgh"), "version": 2})
            page.get_by_label("Add a topic to search for").fill("Ninth")
            mine(page).get_by_role("button", name="Add").first.click()
            expect(mine(page).get_by_role("alert")).to_contain_text("at most 8 entries. Remove one first.")
            expect(page.get_by_label("Add a topic to search for")).to_have_value("Ninth")
            mine(page).get_by_text("Skip list (3)").click()
            mine(page).get_by_role("button", name="Remove Hype").click()
            page.get_by_label("Add something to skip").fill("Rumours")
            page.get_by_label("Add something to skip").press("Enter")
            expect(page.locator("#skip-list li")).to_have_count(3)
            expect(page.locator("#skip-list")).to_contain_text("Rumours")
            expect(page.locator("#search-state")).not_to_contain_text("Searching")


def test_a_search_that_does_not_start_says_so(page):
    topics_page(page)
    page.route("**/api/discover", lambda route: route.fulfill(status=202, json={"started": True}))
    page.get_by_role("button", name="Search now").click()
    expect(page.locator("#search-state")).to_contain_text("Starting the search")
    page.evaluate("state.search.at -= 100000; load()")
    expect(page.locator("#search-state")).to_contain_text("No new search was started")
    expect(page.get_by_role("button", name="Search now")).to_be_enabled()


# --- posting to LinkedIn ---

NOW = "Post to LinkedIn now"


def posting(browser, how, name="Agents that ask"):
    """The approved sample draft, with a pretended Buffer that behaves in one way."""
    for url in serve("--posting", how):
        for page in drafts_page(browser, url, sign_in(browser, url)):
            sent = []
            page.on("request", lambda r: r.url.endswith("/publish") and sent.append(r.post_data_json))
            draft = article(page, name)
            draft.get_by_role("button", name="Post to LinkedIn").click()
            yield page, draft, page.get_by_role("dialog"), sent


def test_a_post_is_sent_once_and_ends_with_its_link(browser):
    for page, draft, dialog, sent in posting(browser, "ok"):
        expect(dialog).to_contain_text("Posts as: Sample Person")
        expect(dialog).to_contain_text("Let the agent ask first")
        expect(dialog).to_contain_text("Where should your agent always stop and ask?")
        assert dialog.get_by_role("img").count() == 5 and sent == []
        held = []  # the request waits here, so "Sending" shows until it is let through
        page.route("**/publish", held.append)
        dialog.get_by_role("button", name=NOW).dblclick()
        expect(draft).to_contain_text("Sending to LinkedIn")
        held[0].continue_()
        expect(draft).to_contain_text("Sent, waiting for LinkedIn")
        expect(draft.get_by_role("button", name="Post to LinkedIn")).to_have_count(0)
        page.wait_for_timeout(5500)
        page.evaluate("load()")
        expect(page.get_by_text("It is on LinkedIn.")).to_be_visible()
        assert len(sent) == 1 and set(sent[0]) == {"version", "channel"}
        page.goto(page.url.split("#")[0] + "#history")
        expect(article(page, "Agents that ask").get_by_role("link", name="See it on LinkedIn")).to_be_visible()


def test_nothing_can_be_posted_before_every_slide_shows(browser):
    for page, _, dialog, sent in posting(browser, "ok"):
        dialog.get_by_role("button", name="Not yet").click()
        page.route("**/dev-file/**/3.png", lambda route: route.abort())
        page.reload()
        article(page, "Agents that ask").get_by_role("button", name="Post to LinkedIn").click()
        expect(dialog).to_contain_text("Posts as: Sample Person")
        page.wait_for_timeout(800)
        expect(dialog.get_by_role("button", name=NOW)).to_be_disabled()
        assert sent == []


@pytest.mark.parametrize("how,words", [("off", "LinkedIn is not connected yet"), ("expired", "has expired")])
def test_without_a_working_key_the_page_explains(browser, how, words):
    for page, _, dialog, sent in posting(browser, how):
        expect(dialog).to_contain_text(words)
        page.wait_for_timeout(800)
        expect(dialog.get_by_role("button", name=NOW)).to_be_disabled()
        assert sent == []


@pytest.mark.parametrize("how,words", [("refuse", "You have reached your posting limit"), ("later", "The document could not be processed")])
def test_a_refusal_is_shown_and_can_be_tried_again(browser, how, words):
    for page, draft, dialog, _ in posting(browser, how):
        dialog.get_by_role("button", name=NOW).click()
        if how == "later":
            expect(draft).to_contain_text("Sent, waiting for LinkedIn")
            page.wait_for_timeout(5500)
            page.evaluate("load()")
        expect(draft).to_contain_text("It was not posted")
        expect(draft).to_contain_text(words)
        expect(draft.get_by_role("button", name="Post to LinkedIn")).to_be_enabled()


def test_a_timeout_asks_the_owner_and_never_sends_again(browser):
    for page, draft, dialog, sent in posting(browser, "timeout"):
        dialog.get_by_role("button", name=NOW).click()
        expect(draft).to_contain_text("Is this post on LinkedIn?")
        page.evaluate("load()")
        expect(draft.get_by_role("button", name="Post to LinkedIn")).to_have_count(0)
        draft.get_by_role("button", name="It was not").click()
        expect(draft.get_by_role("button", name="Post to LinkedIn")).to_be_enabled()
        assert len(sent) == 1


def test_a_lost_connection_shows_what_the_server_knows(browser):
    for page, draft, dialog, sent in posting(browser, "ok"):
        page.route("**/publish", lambda route: (route.fetch(), route.abort()))
        dialog.get_by_role("button", name=NOW).click()
        expect(draft).to_contain_text("Sent, waiting for LinkedIn")
        assert len(sent) == 1


@pytest.mark.parametrize("name,words", [("A post that Buffer refused", "It was not posted"), ("A post that LinkedIn", "Sent, waiting for LinkedIn"),
                                        ("A post that is late", "has not confirmed"), ("A post without an answer", "may or may not be posted")])
def test_every_state_of_a_post_is_explained(page, name, words):
    draft = article(page, name)
    expect(draft).to_contain_text(words)
    expect(draft.get_by_role("textbox")).to_have_count(0)


def test_the_list_names_each_group_once(page):
    names = page.locator("#list .group").all_inner_texts()
    assert len(names) == len(set(names)) and names[0] == "Needs attention"


def test_on_a_phone_the_profile_shows_before_the_post(browser):
    for url in serve():
        for page in drafts_page(browser, url, sign_in(browser, url), viewport={"width": 390, "height": 844}):
            article(page, "Agents that ask").get_by_role("button", name="Post to LinkedIn").click()
            expect(page.get_by_role("dialog").get_by_text("Posts as:")).to_be_in_viewport()


# --- the writing prompt ---


@pytest.fixture
def prompt_page(browser):
    for url in serve():
        for page in drafts_page(browser, url, sign_in(browser, url)):
            page.goto(url + "/#prompt/voice")
            page.get_by_role("textbox", name="Your voice").wait_for()
            yield page


def test_the_prompt_is_edited_saved_and_brought_back(prompt_page):
    page, rows = prompt_page, prompt_page.locator("#list li.item")
    text = page.get_by_role("textbox", name="Your voice")
    first = text.input_value()
    expect(page.get_by_role("button", name="Save")).to_be_disabled()
    text.fill("My own voice.\n<img src=x onerror=alert(1)>")
    expect(rows.filter(has_text="How you sound")).to_contain_text("Not saved yet")
    expect(page.get_by_role("button", name="Write it again")).to_be_disabled()
    page.reload()
    expect(text).to_have_value(re.compile("My own voice"))
    text.press("ControlOrMeta+s")
    expect(page.get_by_text("Saved. It counts from the next draft on.")).to_be_visible()
    expect(rows.filter(has_text="Version 3")).to_contain_text("in use")
    rows.filter(has_text="Version 1").get_by_role("link").click()
    old = page.get_by_role("article", name="Version 1")
    expect(old).to_contain_text("different from now")
    old.get_by_role("button", name="Use this text: Your voice").click()
    expect(text).to_have_value(first)
    page.get_by_role("button", name="Undo").click()
    expect(text).to_have_value(re.compile("My own voice"))
    page.get_by_role("button", name="Reset to default").click()
    expect(text).to_have_value(re.compile("none yet"))
    page.get_by_role("button", name="Save").click()
    expect(rows.filter(has_text="How you sound")).to_contain_text("Default")
    rows.filter(has_text="Version 3").get_by_role("link").click()
    page.get_by_role("article", name="Version 3").get_by_text("Show the text").last.click()
    expect(page.locator("pre").last).to_contain_text("<img src=x onerror=alert(1)>")
    assert page.locator("#detail img").count() == 0


def test_fixed_parts_can_only_be_read(prompt_page):
    page = prompt_page
    page.get_by_role("link", name="Facts, limits, slides and worlds").click()
    fixed = page.get_by_role("article", name="Facts, limits, slides and worlds")
    expect(fixed).to_contain_text("This part is fixed")
    expect(fixed).to_contain_text("The program checks them too")
    expect(fixed.get_by_role("textbox")).to_have_count(0)


def test_a_change_elsewhere_is_never_overwritten(prompt_page):
    page = prompt_page
    save = """(parts) => fetch("/api/prompt", {method: "PUT", headers: {"X-Requested-With": "poster"}, body: JSON.stringify(parts)})"""
    text = page.get_by_role("textbox", name="Your voice")
    text.fill("Mine")
    page.evaluate(save, {"patterns": "Other part", "version": 2})  # no conflict: another part
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text("Saved. It counts")).to_be_visible()
    text.fill("Mine again")
    page.evaluate(save, {"voice": "From the phone", "version": 4})
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text("This part changed somewhere else")).to_be_visible()
    expect(text).to_have_value("Mine again")
    expect(page.get_by_role("button", name="Save")).to_be_disabled()
    page.get_by_role("button", name="Keep my text").click()
    page.get_by_role("button", name="Save").click()
    expect(page.locator("#list")).to_contain_text("Version 6")
    now = page.evaluate("""fetch("/api/prompt").then((r) => r.json()).then((p) => p.parts)""")
    assert now["voice"] == "Mine again" and now["patterns"] == "Other part"


def test_too_long_or_empty_text_is_not_saved(prompt_page):
    page, text = prompt_page, prompt_page.get_by_role("textbox", name="Your voice")
    for bad, words in (("x" * 20_001, "Shorten it by 1."), (" ", "It cannot be empty")):
        text.fill(bad)
        expect(page.locator("#prompt-count")).to_contain_text(words)
        expect(page.get_by_role("button", name="Save")).to_be_disabled()


def test_a_draft_names_its_prompt_and_can_be_written_again(prompt_page):
    page = prompt_page
    page.get_by_role("button", name="Write it again").click()
    draft = page.get_by_role("article", name="Why eval scores")
    expect(draft).to_contain_text("in line")
    expect(draft).to_contain_text("with the current writing prompt")
    draft.get_by_role("link", name="version 1 of your prompt").click()
    expect(page.get_by_role("article", name="Version 1")).to_contain_text("Show the text")
    page.goto(page.url.split("#")[0] + "#prompt/v99")
    expect(page.get_by_text("no longer kept")).to_be_visible()


def test_on_a_phone_the_prompt_starts_with_its_list(browser):
    for url in serve():
        for page in drafts_page(browser, url, sign_in(browser, url), viewport={"width": 390, "height": 844}):
            broken = []
            page.on("pageerror", broken.append)
            page.goto(url + "/#prompt")
            page.get_by_role("link", name="Your voice").click()
            expect(page.get_by_role("textbox", name="Your voice")).to_be_visible()
            page.get_by_role("link", name="Back to writing prompt").click()
            expect(page.get_by_role("link", name="Story patterns")).to_be_visible()
            assert broken == []


# --- who writes, and what happens now ---


def switch(page):
    return page.get_by_role("group", name="Writer")


def test_the_switch_moves_the_line_to_the_free_models(browser):
    for url in serve("--limit"):
        for page in drafts_page(browser, url, sign_in(browser, url)):
            expect(article(page, "Where on-device")).to_contain_text("Waiting for Claude")
            expect(switch(page).get_by_role("button", name="Claude")).to_have_attribute("aria-pressed", "true")
            switch(page).get_by_role("button", name="Free models").click()
            expect(page.get_by_text("Free models will write from the next draft on")).to_be_visible()
            expect(page.get_by_role("article", name="Where on-device")).to_contain_text("The free models are reading")
            page.reload()
            expect(switch(page).get_by_role("button", name="Free models")).to_have_attribute("aria-pressed", "true")


def test_without_claude_the_switch_says_how_to_set_it_up(browser):
    for url in serve("--no-claude"):
        for page in drafts_page(browser, url, sign_in(browser, url)):
            expect(switch(page).get_by_role("button", name="Claude")).to_be_disabled()
            expect(switch(page)).to_contain_text(".venv/bin/python scripts/check_agent.py")
            topics_page(page)
            expect(page.get_by_role("combobox", name="Writer")).to_have_count(0)


def test_one_draft_can_have_the_other_writer(browser):
    for url in serve():
        for page in drafts_page(browser, url, sign_in(browser, url)):
            sent = []
            page.on("request", lambda r: r.method == "POST" and sent.append((r.url.rsplit("/", 1)[1], r.post_data_json)))
            topics_page(page)
            page.get_by_role("link", name="Heron 3").click()
            page.get_by_role("article").get_by_label("Writer").select_option("Free models, just this one")
            page.get_by_role("article").get_by_role("button", name="Write draft").click()
            expect(page.get_by_text("In line. The draft will be")).to_be_visible()
            page.get_by_role("article").get_by_role("button", name="Write draft").click()  # the next topic follows the switch
            page.wait_for_timeout(500)
            picks = [body for name, body in sent if name == "pick"]
            assert picks[0]["writer"] == "free" and "writer" not in picks[1]
            page.goto(url + "/#drafts")
            draft = article(page, "Why eval scores")
            draft.get_by_role("button", name="Redraft").click()
            dialog = page.get_by_role("dialog")
            dialog.get_by_label("What should change?").fill("Shorter")
            dialog.get_by_label("Writer").select_option("free")
            dialog.get_by_role("button", name="Write a new version").click()
            expect(draft).to_contain_text("in line")
            assert [body["writer"] for name, body in sent if name == "redraft"] == ["free"]


def test_what_happens_now_is_one_plain_line(page):
    now = "Claude is reading: 3 pages, 2 searches"
    expect(page.locator("#list li", has_text="million-token")).to_contain_text(now)
    expect(article(page, "What a million-token")).to_contain_text(now)


def test_every_step_has_a_sentence_and_unknown_ones_do_no_harm(page):
    from poster import store

    missing = page.evaluate("(codes) => codes.filter((code) => !stepText({code, detail: {}}))", list(store.CODES))
    assert missing == []
    odd = [None, {"code": "constructor"}, {"code": "new one", "detail": {"model": "x"}}]
    assert page.evaluate("(steps) => steps.map(stepText)", odd) == ["", "", ""]
    said = page.evaluate("(step) => stepText(step)", {"code": "model_busy", "detail": {"model": "OpenRouter", "next": "Gemini"}})
    assert said == "OpenRouter is busy, trying Gemini"


def test_how_a_draft_was_made_is_asked_for_only_when_opened(page):
    asked = []
    page.on("request", lambda r: "/api/progress/" in r.url and asked.append(r.url))
    draft = article(page, "Why eval scores")
    expect(draft.get_by_text("How this was made")).to_be_visible()
    page.evaluate("load()")
    page.wait_for_timeout(300)
    assert asked == []
    draft.get_by_text("Show the steps").click()
    expect(draft).to_contain_text("Written by Claude (Sonnet) in 25 minutes.")
    expect(draft).to_contain_text("Checking 25 facts with Gemini Flash-Lite")
    expect(draft).to_contain_text("Drawing 7 slides in Toolbox")
    other = article(page, "Small models")
    other.get_by_text("Show the steps").click()
    expect(other).to_contain_text("Nothing is recorded")
    assert len(asked) == 2


# --- skills ---


@pytest.fixture
def skills_page(browser):
    """Each test changes the skills, so each has its own server."""
    for url in serve():
        for page in drafts_page(browser, url, sign_in(browser, url)):
            page.broken = []
            page.on("pageerror", page.broken.append)
            page.goto(url + "/#skills")
            page.locator("#list li.item").first.wait_for()
            yield page
            assert page.broken == []


def open_skill(page, name):
    page.locator("#list").get_by_role("link", name=name).click()
    page.locator("#detail pre").first.wait_for()
    return page.locator("#detail")


def test_a_strangers_skill_is_read_to_the_end_before_it_is_switched_on(skills_page):
    page = skills_page
    page.set_viewport_size({"width": 1200, "height": 500})
    skill, on = open_skill(page, "Plain words"), page.get_by_role("button", name="Switch on")
    expect(skill).to_contain_text("Somebody else wrote this")
    expect(skill).to_contain_text("needs scripts, which cannot run here")
    expect(skill).to_contain_text("3 characters that nobody can see")
    expect(skill).to_contain_text("<!-- Comments are shown too")
    page.wait_for_timeout(300)
    expect(on).to_be_disabled()
    skill.locator("pre").last.evaluate("(e) => { const s = e.closest('.scroll'); s.scrollTop = s.scrollHeight; }")
    on.click()
    expect(page.get_by_role("button", name="Switch off")).to_be_visible()
    expect(page.locator("#list")).to_contain_text("Switched on, 2 of at most 5")


def test_import_and_a_new_version_that_needs_a_yes(skills_page):
    page = skills_page
    page.get_by_role("link", name="Add a skill").click()
    address = page.get_by_label("Address on GitHub")
    address.fill("https://github.com/sample/missing")
    page.get_by_role("button", name="Import").click()
    expect(page.get_by_role("alert").filter(has_text="GitHub has nothing")).to_be_visible()
    expect(address).to_have_value("https://github.com/sample/missing")
    address.fill("https://github.com/sample/skills/tree/main/other")
    page.get_by_role("button", name="Import").click()
    expect(page).to_have_url(re.compile("#skills/plain-words-2$"))
    skill = page.locator("#detail")
    page.goto(page.url.split("#")[0] + "#skills/plain-words")
    page.get_by_role("button", name="Check for a new version").click()
    expect(skill).to_contain_text("There is a new version on GitHub")
    expect(skill.locator(".diff .new").first).to_contain_text("at most 15 words")
    expect(skill.locator(".diff .old")).to_contain_text("One idea in each sentence.")
    expect(skill.locator(".pairs")).to_contain_text("1, Today")
    page.get_by_role("button", name="Use the new version").click()
    expect(skill.locator(".pairs")).to_contain_text("2, Today")
    expect(skill.locator("pre").first).to_contain_text("Never open with a question.")
    skill.get_by_text("what changed since then").click()
    expect(skill.locator("details .diff").first).to_contain_text("lines without a change")
    page.get_by_role("button", name="Check for a new version").click()
    expect(page.get_by_text("There is no newer version")).to_be_visible()


HOSTILE = "<img src=x onerror=document.title='broken'> **bold** [x](javascript:alert(1))"


def test_write_edit_and_delete_a_skill(skills_page):
    page = skills_page
    page.get_by_role("link", name="Add a skill").click()
    save = page.get_by_role("button", name="Save")
    expect(save).to_be_disabled()
    page.get_by_label("Name", exact=True).fill("Été: my <b>rules</b>")
    page.get_by_label("SKILL.md").fill(HOSTILE)
    page.get_by_role("button", name="Add a file").click()
    page.get_by_label("File name").fill("../up.md")
    page.get_by_label("Text of").last.fill("x")
    page.reload()
    expect(page.get_by_label("SKILL.md")).to_have_value(HOSTILE)
    save.click()
    expect(page.get_by_role("alert").filter(has_text="not allowed")).to_be_visible()
    page.get_by_label("File name").fill("more.md")
    save.click()
    expect(page).to_have_url(re.compile("#skills/ete-my-b-rules-b$"))
    detail = page.locator("#detail")
    expect(detail.locator("pre").first).to_have_text(HOSTILE)
    assert detail.locator("img, b").count() == 0 and "broken" not in page.title()
    page.get_by_role("button", name="Edit", exact=True).click()
    page.get_by_role("button", name="Remove more.md").click()
    page.get_by_label("SKILL.md").fill("Shorter")
    expect(page.locator("#list li", has_text="my <b>rules</b>")).to_contain_text("Not saved yet")
    page.get_by_label("SKILL.md").press("ControlOrMeta+s")
    expect(detail.locator("pre")).to_have_text(["Shorter"])
    page.get_by_role("button", name="Switch on").click()  # the owner's own words need no reading
    expect(page.get_by_role("button", name="Switch off")).to_be_visible()
    page.get_by_role("button", name="Delete").click()
    page.get_by_role("dialog").get_by_role("button", name="Delete skill").click()
    expect(page.locator("#list li", has_text="my <b>rules</b>")).to_have_count(0)


def test_uploading_a_skill_fills_the_form(skills_page):
    page = skills_page
    page.get_by_role("link", name="Add a skill").click()
    head = "---\nname: short-lines\ndescription: \"Keeps lines short\"\n---\nBreak early."
    chosen = page.locator("input[type=file]")
    chosen.set_input_files([{"name": "guide.md", "mimeType": "text/markdown", "buffer": head.encode()}])
    expect(page.get_by_label("Name", exact=True)).to_have_value("Short lines")
    expect(page.get_by_label("What it does")).to_have_value("Keeps lines short")
    expect(page.get_by_label("SKILL.md")).to_have_value(head)
    chosen.set_input_files([{"name": "more.md", "mimeType": "text/markdown", "buffer": b"More"}, {"name": "run.sh", "mimeType": "text/x-sh", "buffer": b"rm"}])
    expect(page.get_by_label("File name")).to_have_value("more.md")
    expect(page.get_by_role("alert").filter(has_text="Only .md and .txt")).to_be_visible()


def test_a_skill_changed_elsewhere_is_not_overwritten(skills_page):
    page = skills_page
    open_skill(page, "Numbers first")
    page.get_by_role("button", name="Edit", exact=True).click()
    page.get_by_label("SKILL.md").fill("Mine")
    page.evaluate("""fetch("/api/skills/numbers-first", {method: "PUT", headers: {"X-Requested-With": "poster"},
        body: JSON.stringify({title: "Numbers first", description: "", when: "", for: "draft", files: {"SKILL.md": "From the phone"}, version: 2})})""")
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text("This skill changed somewhere else", exact=True)).to_be_visible()
    expect(page.get_by_label("SKILL.md")).to_have_value("Mine")
    page.get_by_role("button", name="Keep my text").click()
    page.get_by_role("button", name="Save").click()
    expect(page.locator("#detail pre").first).to_have_text("Mine")
    expect(page.locator("#detail .pairs")).to_contain_text("4, Today")


def test_skills_can_be_tried_and_a_draft_names_them(skills_page):
    page = skills_page
    skill = open_skill(page, "Numbers first")
    expect(skill).to_contain_text("Left out for drafts: long-examples.md.")
    sent = []
    page.on("request", lambda r: r.url.endswith("/redraft") and sent.append(r.post_data_json))
    page.goto(page.url.split("#")[0] + "#drafts")
    draft = article(page, "Why eval scores")
    expect(draft).to_contain_text("Skills given: Numbers first (version 2)")
    draft.get_by_role("link", name="Numbers first").click()
    page.get_by_role("button", name="Write it again").click()
    expect(page.get_by_role("article", name="Why eval scores")).to_contain_text("in line")
    from poster import prompt

    assert [body["instructions"] for body in sent] == [prompt.TRY_IT]


def test_a_skill_without_its_main_text_was_not_given_at_all(skills_page):
    page = skills_page
    said = page.evaluate("""skillsGiven({skills: [{name: "a", title: "A", version: 1, left_out: ["b.md"]},
        {name: "c", title: "C", version: 4, left_out: ["SKILL.md", "d.md"]}]}).innerText""")
    assert "Skills given: A (version 1)." in said and "Not given, because too long for the free models: C (version 4)." in said
    assert "A: b.md" in said and "d.md" not in said
    assert page.evaluate("[skillsGiven({}), skillsGiven({skills: []})]") == [False, False]  # also drafts from before there were skills
    open_skill(page, "Numbers first")
    page.evaluate("state.skills.left_out.draft['numbers-first'] = ['SKILL.md']; render()")
    expect(page.locator("#detail")).to_contain_text("For drafts they do not get this skill at all")


def test_the_difference_of_two_texts(page):
    shown = page.evaluate("""([a, b]) => [...difference(a, b).children].map((n) => n.className + ":" + n.lastChild.textContent)""",
                          ["1\n2\n3\n4\n5\n6\nold\n8", "1\n2\n3\n4\n5\n6\nnew\n8\n9"])  # fmt: skip
    assert shown == ["gap:4 lines without a change", ":5", ":6", "old:old", "new:new", ":8", "new:9"]
    assert page.evaluate("difference(undefined, 'a').children.length") == 1
    big = page.evaluate("(() => { const t = (x) => Array.from({length: 9000}, (_, i) => x + i).join('\\n'); return difference(t('a'), t('b')).children.length; })()")
    assert big == 18000


def test_the_short_name_is_one_the_server_takes(page):
    from poster import skill_import, skills

    for title in ("Plain words", "Été & co", "  --x--  ", "你好", "A" * 60, "a " * 30, "CLAUDE.md"):
        name = page.evaluate("(t) => shortName(t)", title)
        assert name == skill_import.short_name(title) and skills.to_save({"name": name, "for": "both", "files": {"SKILL.md": "x"}})
