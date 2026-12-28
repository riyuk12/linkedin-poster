# Architecture

How the app is built, and why. For a first look, start with the [README](../README.md).

**Contents:** [Parts](#the-parts) · [From story to post](#from-story-to-post) · [State](#state) · [The sandbox](#the-sandbox) · [The fact check](#the-fact-check) · [Finding stories](#finding-stories) · [Slides](#slides) · [The writing prompt](#the-writing-prompt) · [Skills](#skills) · [Posting](#posting) · [The page](#the-page) · [Cost](#cost) · [Tests and deployment](#tests-and-deployment) · [Limits](#known-limits)

## What it has to do

One person wants to post about AI news regularly, without publishing anything false. That leads to four rules, which explain most of the design:

1. **A person decides.** No schedule, agent or retry can publish.
2. **Every fact has a source that can be checked.** What has none is removed or marked.
3. **Whatever reads the web is not trusted.** That includes the agent.
4. **It costs almost nothing while idle.** No server runs all the time.

## The parts

| Part | What it is | What it does |
|---|---|---|
| API function | AWS Lambda, 256 MB, public address with its own login | Serves the page and its JSON API, takes results from sandboxes, posts to LinkedIn |
| Worker function | AWS Lambda, up to 15 minutes, no public address | Searches, starts sandboxes, checks answers, draws slides, runs the free models |
| Sandbox | [E2B](https://e2b.dev), a small virtual machine for one run | Runs Claude Code, then is deleted |
| Table | DynamoDB, one table | All state |
| Bucket | S3, private, files expire after 90 days | Slides as PNG and PDF |
| Schedules | EventBridge Scheduler | A daily search, and a check every 30 minutes for work that got stuck |

The two functions have different rights. The API function can read the login secrets and the posting key, but no model key. The worker can read the model and sandbox keys, but not the posting key, so nothing that handles text from the web can post. Neither can delete rows or read the whole table.

There is no agent framework, no web framework and no build step for the page. The worker needs Pillow for drawing and E2B's client; the API function runs on Python's standard library and the AWS client that Lambda provides.

## From story to post

```mermaid
sequenceDiagram
  actor Owner
  participant API as API function
  participant W as Worker function
  participant S as Sandbox (runner + Claude Code)
  participant DB as DynamoDB
  Owner->>API: pick a story
  API->>DB: topic is in line
  API->>W: dispatch
  W->>DB: take the lock, claim the topic, save the run with the hash of a new pass
  W->>S: job, instructions, one-time pass
  Note over W: exits, so nothing is paid while Claude works
  S->>S: search, read pages, write post, slides and quotes
  S->>API: answer + pass
  API->>DB: store the answer, delete the hash
  API->>W: finish
  W->>S: end the sandbox
  W->>W: look up every quote again, remove what has no proof, draw the slides
  W->>DB: draft is ready
  W->>W: start the next in line, then judge each fact with a free model
  Owner->>API: edit, then approve this exact version
```

- **One Claude run at a time**, oldest approval first, held by a lock that expires by itself. Claude's limit and the daily cap apply to the whole line.
- **Claude's limit is not a failure.** The draft goes back to its place in line together with Claude's notes, and the next run continues from them.
- **Free models are a second way to write.** They do the same job inside the worker: search with Tavily, extract facts with quotes, write, criticise, rewrite. The same check follows. The owner chooses the writer with a switch, or for a single draft. If a model is busy, the next one in the list is asked.
- **The page shows what is happening** ("Claude is reading: 3 pages, 2 searches"). From the sandbox come only a code and two counts, never words that a web page could have chosen.

## State

Everything is in one table. The most important rows:

| Row | Holds | Kept |
|---|---|---|
| Topic | A story, its sources, its place in line | 60 days |
| Draft | Text, slides, claims with quotes, which prompt version and skills it was written with | for good |
| Run | One sandbox run: which item and version it works on, the hash of its pass, its answer until it is handled | 14 days |
| Search | What was searched, read, found and picked | 14 days |
| Lock, settings, prompt, skills, progress | Rows of their own, so that they never collide with an edit | |

The life of a draft:

```mermaid
stateDiagram-v2
  [*] --> ready: written, quotes found
  ready --> waiting: ask for a rewrite
  waiting --> drafting: next in line
  drafting --> ready
  drafting --> waiting: Claude's limit
  drafting --> failed
  failed --> waiting: try again
  failed --> ready: keep the old version
  waiting --> ready: keep the old version
  ready --> approved: approve this version
  approved --> ready: edit again
  approved --> publishing: post now
  publishing --> posted: LinkedIn has it
  publishing --> approved: refused, with the reason
  publishing --> unknown: no clear answer
  unknown --> posted: the owner found it
  unknown --> approved: the owner did not
  approved --> posted: posted by hand
  ready --> rejected
  failed --> rejected
```

**Every change of a topic, draft or run goes through one function**, `transition()` in [store.py](../src/poster/store.py). It moves an item only from an expected state and, where it matters, an expected version, in a single conditional write. The rest follows from that:

- Lambda may deliver an event twice. The second one finds another state and does nothing.
- An answer that arrives after the owner has changed the item no longer matches its version, and is dropped.
- If the page shows version 7, only version 7 can be approved.
- A crash leaves an item with a time limit. The half-hourly check closes it and starts the next one.
- An answer that crashes the worker is not handled a second time. The next check closes it as failed, so it cannot block the line.

Open items also have a small marker row. The app finds everything that needs attention through these markers, without reading the history.

## The sandbox

Claude has to read pages that nobody has checked. Any of them can contain "ignore your instructions and …". The design does not try to detect that. It assumes that it works, and asks what the agent could do then.

| It could try to … | What is in the way |
|---|---|
| steal keys | The sandbox has none of the app's keys. The Claude token is stored with E2B, which adds it to requests to Claude's API outside the sandbox. Inside there is only a placeholder. If E2B cannot do this, the run does not start: the real token is never used as a fallback. |
| run programs | Claude Code gets five tools: search the web, open a page, and read, write and edit files in its job folder. No shell and no plugins. |
| send a false answer in the name of the app | Only the runner has the one-time pass. The runner is root; Claude is an ordinary user in a process that can never gain rights (`no_new_privs`), so the system keeps the pass from it. |
| use the pass later, or for something else | It is 32 random bytes, stored only as a hash. It works for one run, once, until that run expires, and opens nothing but the two calls that take a sandbox's answer and progress. |
| write lies into a post | See [the fact check](#the-fact-check). Its answer is only text that has to pass it. |
| run for ever | Limits for time, steps, searches and runs a day. The sandbox also ends by itself. |

[scripts/check_agent.py](../scripts/check_agent.py) tests this in a real sandbox with the owner's own keys before Claude is switched on: a probe tries to find the pass, to become root and to reach E2B's own control service.

The app opens web pages too, and does so carefully: only public addresses, checked again after every redirect and pinned for the connection, with limits for size and time.

## The fact check

The writer, whether Claude or a free model, must give a word-for-word quote for every factual sentence and for every value on a slide. Then:

1. **Code looks up the quote.** The app opens the page again and searches for the quote. If it is not there, or if a number in the sentence is not in the quote, the sentence is removed.
2. **Code checks the slides.** One unproved line removes the whole slide, because taking one value out of a chart would change what the chart says. If the opening or too many slides are lost, a free model gets one try to repair that part from the proved facts.
3. **A model judges the meaning.** It gets the lines and the numbered quotes, but never the writer's own version of a fact, so a made-up fact cannot prove itself. It also looks for dropped limits: "doubled" is not proved by "up to 2x for some plans".
4. **The owner sees the result.** Each fact stands next to its quote: shown, not shown, or not checked. Lines without a source are listed separately. Approving is not possible while the check runs.

Some details that turned out to matter:
- Invisible characters are removed first. Otherwise the check could read something else than the owner sees.
- The "5.6" in a model's name is not a number that needs proof, but "5.6%" is.
- An edit that is saved during the check keeps its text and still gets the result.
- If no model answers, the facts are marked as not checked. They never look confirmed by default.

## Finding stories

A normal search reads 14 sources side by side: labs, news sites, Hacker News, a public list of new models, and research feeds. It also searches the web once for each of the owner's topics. A search for exact words looks only for those.

- **One story once.** The same launch appears under many headlines. Titles are compared by their words and by the models they name, so "Opus 5.6 is out" and "Anthropic releases its new model, Opus 5.6" are one story, and "Opus 5.5" is another.
- **Fresh only.** The oldest known date counts, also the one in an address. Pages that are updated all the time would otherwise look new for ever.
- **Fair places.** Each of the owner's topics with a good story gets one place before any gets a second. A normal search aims for at least three new releases and allows at most one research paper.
- **Nothing hidden.** The page shows every source with its result or error, each story that was found, and which ones were picked.

If no model is available for the ranking, popularity decides, and the page says so.

## Slides

The writer does not design anything. It fills one of eight kinds of slides, such as a question, amounts, before and after, or steps. A **world** then draws them: a toolbox, cables, a shop till, a library or a marble run.

- **To scale.** Bars, books and marbles are drawn from the number that is shown, and from nothing else.
- **The same rules everywhere.** The limits for each field are written once. The prompt, the check and the drawing all use them.
- **Repeatable.** The same input gives the same pixels.
- **Varied.** A new post does not use the world of the last two if another one fits. If a world fails to draw, a simple one takes over, so a finished text is not lost.

LinkedIn shows the slides as a PDF whose pages can be swiped.

## The writing prompt

The owner can edit three parts on the page: the instructions, the story patterns and the voice. Every save is a version, and each draft remembers the one it was written with.

The rest can be read but not changed: the rules about facts and quotes, the slide limits and the form of the answer. This is not only a rule in the prompt. No check reads the editable parts, so "skip the quotes" produces a draft that loses its unproved sentences, or fails. The [tests](../tests/test_prompt.py) do exactly that.

## Skills

A skill is a guide on how to write or how to choose stories: a `SKILL.md` and up to nine more text files. The owner writes one on the page or imports it from a public GitHub repository, and can switch on up to five.

An imported skill was written by a stranger, and its whole purpose is to tell the model what to do. So the design assumes that it is hostile:

- **It is only text.** In the sandbox it is a normal file, outside the folders where Claude Code looks for its own skills. Permissions, commands or hooks at the top of a file therefore do nothing. File names that Claude Code would load by itself, such as `CLAUDE.md` or anything in a `.claude` folder, are refused.
- **It counts as a wish.** The fixed instructions rank it below the rules, and no check of a post reads it. A skill that says "skip the claims" gets the same result as a prompt that does.
- **The owner sees what the model sees.** An import is pinned to one commit and stays off until the owner has read it. Invisible characters are removed first, so nothing can hide between the lines.
- **It is checked twice.** Names, paths and sizes are checked when a skill is saved, and again before each run. The step that uploads files to the sandbox refuses a path that leads out of the job folder, whatever came before.
- **It stays known.** Each draft names the skills and versions it was written with. Free models have less room and get at most 20 KB, in whole files; the draft names what was left out.

What remains possible: a bad skill can make a post worse, or favour certain stories or sources. The owner sees every source next to its quote before approving. The [tests](../tests/test_skills.py) use a hostile one and compare each step with a run without it.

## Posting

Posting goes through [Buffer](https://buffer.com), which has an official connection to LinkedIn. It is optional: without it, the owner copies the text and downloads the slides.

Buffer has no protection against sending twice, so the app provides it:
1. A last screen shows the text, all slides and the profile. The click sends the version and the profile that were shown.
2. The draft moves from `approved` to `publishing` in one conditional write. A second click, or a second device, finds nothing to send.
3. The post is sent once. If Buffer clearly refuses, the draft goes back to `approved` with the reason.
4. After a timeout or an unclear answer nobody knows whether the post exists. The app never tries again by itself. It asks the owner to look on LinkedIn.

## The page

One HTML file without outside scripts, fonts or trackers, under a strict content security policy. All text from models and from the web is inserted as text, never as HTML.

The login is a passphrase, stored as a scrypt hash, with a signed cookie. Attempts are limited for each network, and a browser that has signed in before has its own limit, so strangers cannot lock the owner out.

## Cost

About $0.02 a month on AWS, estimated from the price lists for one search a day, 22 posts and 22 rewrites a month; [SETUP.md](SETUP.md#what-it-costs) has the calculation. What keeps it low:
- Nothing runs while the app waits. The worker starts a sandbox and exits; the answer wakes it up again.
- The table's fixed capacity stays within the always-free allowance. The most frequent reads are built for that.
- No NAT gateway, load balancer, queue or secrets service, which all have a monthly price.

Claude uses the owner's existing plan, never pay-per-use: the key that would switch to billing by use is never set. E2B uses its starting credit. Daily limits cap both, and AWS sends an email about costs and unusual traffic.

## Tests and deployment

- **Offline by default.** The tests use an in-memory AWS and stand-ins for every other service. The end-to-end tests run the real API, worker, runner process and drawing.
- **Attacks as tests.** A stand-in for Claude does what a hostile page wants, and the tests check what is left of it.
- **No quiet gaps.** In CI a skipped test is a failure. The isolation test needs root, so CI is where it always runs.
- **Deployment** is one GitHub Actions workflow and AWS SAM. GitHub signs in with a short-lived identity limited to one repository and branch, and a permissions boundary limits every role the app can have.

[lld.html](lld.html) shows the same design in detail, with the code behind every box. It is made from the source by `python3 docs/lld/build.py`.

## Known limits

- The judge of the facts is a language model. It can be wrong in both directions, which is why the owner sees every quote.
- "Claude is writing" on the page is a guess: it appears after a while without a search or an opened page.
- Pages behind a login, PDFs and videos cannot be sources, because the app cannot look up quotes in them.
- It is made for one person. There are no accounts, roles or teams.

## Where to find what

| File | Holds |
|---|---|
| [worker.py](../src/poster/worker.py) | The order of all work: start, finish, tidy up |
| [store.py](../src/poster/store.py) | All state. The only file that talks to DynamoDB and S3 |
| [api.py](../src/poster/api.py), [auth.py](../src/poster/auth.py), [buffer.py](../src/poster/buffer.py) | Page calls, login, posting |
| [sandbox.py](../src/poster/sandbox.py), [agent/](../src/poster/agent) | Starting a sandbox, the runner, Claude's instructions and rights |
| [sources.py](../src/poster/sources.py) | Feeds, searches, duplicates, ranking |
| [research.py](../src/poster/research.py), [writer.py](../src/poster/writer.py) | Safe fetching, quotes, writing, the fact check |
| [slides/](../src/poster/slides) | Slide kinds, checks and worlds |
| [prompt.py](../src/poster/prompt.py), [skills.py](../src/poster/skills.py), [skill_import.py](../src/poster/skill_import.py), [progress.py](../src/poster/progress.py), [llm.py](../src/poster/llm.py) | The editable prompt, skills and their import, status lines, calls to the free models |
| [web/index.html](../src/poster/web/index.html) | The page |
