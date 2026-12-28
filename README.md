# LinkedIn poster

A personal tool that finds AI news, writes LinkedIn posts with illustrated slides, and shows the source of every fact. Nothing is published until I have read it, approved it and clicked the button.

![A draft on the review page: the post with its first slide, and next to it every fact with its quote. One quote is marked as not showing what the post says.](docs/images/review.png)

*Every topic, post and number in the pictures is an invented sample.*

## What it does

1. **Finds stories.** Every day it searches the web for my topics and reads 14 public feeds and lists. It ranks the stories and merges the same news from several sites into one.
2. **Writes a draft.** Claude Code researches the story I pick in a throwaway sandbox and writes the post and its slides. Free models can do it instead, with one switch on the page.
3. **Checks it.** The app opens every cited page again and looks for each quote, word for word. A second model then judges whether the quote really says what the post says.
4. **Draws the slides.** Code draws them, not an image model. Charts are to scale, and their numbers must come from a source.
5. **Waits for me.** I edit, ask for a rewrite, reject or approve. Only an approved post can go to LinkedIn, and only with my click.

| | |
|---|---|
| ![Topics: a ranked list of stories, and the story that is open with why it matters and its sources](docs/images/topics.png) | ![Three phone screens: Claude is reading, how a draft was made step by step, and the last question before posting](docs/images/phone.png) |

One story, told in eight slides:

![Eight slides of one story, drawn with marbles, funnels and glass tubes](docs/images/story.png)

The same story in five illustrated "worlds". In each one the objects are the chart: tape measures, cables, receipts, books, marbles.

![The first and the fourth slide of the same story in five different styles](docs/images/worlds.png)

## How it works

```mermaid
flowchart TB
  me(["Me, on a private page"])
  subgraph aws["AWS"]
    api["API Lambda<br/>page and JSON API"]
    cron["EventBridge<br/>daily search, check every 30 min"]
    worker["Worker Lambda<br/>checks facts, draws slides,<br/>runs the free models"]
    store[("DynamoDB: all state<br/>S3: slides and PDF")]
  end
  subgraph box["E2B sandbox, deleted after each run"]
    runner["Runner<br/>holds the one-time pass"]
    claude["Claude Code<br/>search, pages, own folder, no shell"]
  end
  linkedin["LinkedIn, through Buffer"]
  free["Free models<br/>Gemini, OpenRouter"]
  web["Web pages (untrusted)"]

  me <-->|"pick, edit, approve"| api
  api -->|"only after my click"| linkedin
  api -->|starts| worker
  cron --> worker
  api <--> store
  worker <--> store
  worker -->|"job + one-time pass"| runner
  runner -->|"answer + pass"| api
  runner --> claude
  claude <--> web
  worker -->|"opens cited pages again"| web
  worker --> free
```

## The interesting parts

- **An agent that has nothing to steal.** Claude reads unknown web pages, so it is treated as if one of them had taken it over. Its sandbox holds no AWS, model or login keys. Even its own Claude token is only a placeholder there: the sandbox provider adds the real one to requests on their way out. It has no shell, and it runs as an ordinary user who can never become root. ([sandbox.py](src/poster/sandbox.py), [runner.py](src/poster/agent/runner.py))
- **A one-time pass.** The sandbox hands in its answer with a random pass that works once, for that run only, and expires with it. The database keeps only its hash. Claude cannot read the pass: a test tries it with a real unprivileged process, and a live check tries it again in a real sandbox. ([api.py](src/poster/api.py), [test_agent_runner.py](tests/test_agent_runner.py))
- **Facts need quotes.** A sentence goes if its quote is not on the page or its number is not in the quote. Then a model that sees only the quotes judges each line. It catches a post that says "doubled" where the source says "up to 2x". What it doubts is marked for me. ([research.py](src/poster/research.py), [writer.py](src/poster/writer.py))
- **A state machine without surprises.** Each change is a conditional write tied to the version it was based on. So a repeated event does nothing, a late answer never overwrites newer work, and I approve exactly the text I saw. ([store.py](src/poster/store.py), [worker.py](src/poster/worker.py))
- **Posting at most once.** The first click takes the draft, so a second one finds nothing to send. If no clear answer comes back, the app does not try again: it asks me to look on LinkedIn. Only the page's function can read the posting key; the worker and the agent cannot. ([api.py](src/poster/api.py), [buffer.py](src/poster/buffer.py))
- **About 2 cents a month on AWS.** Two Lambda functions, one table and one bucket, nearly all within the always-free limits. This is an estimate from the price lists, [worked out here](docs/SETUP.md#what-it-costs). Claude runs on a Pro plan I already have, and the sandboxes on E2B's starting credit.

More about each of these, and why it is built this way: **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**. To read the code along the diagrams, download [docs/lld.html](docs/lld.html) and open it in a browser.

## Tests

More than 1,100 tests run offline, without any key. They include:
- the whole path from picking a topic to a finished draft, with the real runner as its own process and a stand-in for Claude
- agents that obey hostile pages and hostile skills: false quotes, invisible characters, links, invented experience
- the page in a real browser, above all the approval steps
- every slide kind in every world: nothing clipped, enough contrast, values to scale

In CI a skipped test counts as a failure, so no safety check can quietly stop running. Deploys use short-lived AWS credentials; GitHub stores no AWS key.

## Run it

You need [uv](https://docs.astral.sh/uv/), which also fetches Python 3.13.

```sh
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -r src/requirements.txt --group dev

.venv/bin/python scripts/dev_server.py        # the page with sample data, no keys; passphrase: demo
.venv/bin/python -m pytest -q                 # the tests; the page tests need Google Chrome
.venv/bin/python -m ruff check src tests infra scripts
```

- **With real news and your own keys, on your Mac:** [docs/LOCAL.md](docs/LOCAL.md), which uses `scripts/run_local.py`. No AWS account is needed.
- **On AWS, with Claude:** [docs/SETUP.md](docs/SETUP.md). First, `scripts/check_agent.py` tests the sandbox with your own keys; Claude should stay off until it passes.
- **Settings:** the writer, the writing prompt and skills (guides for the writer, your own or from GitHub) are changed on the page. Search time, models and limits are in `samconfig.toml`.

## About this project

I built this for myself; it has one user. It was made with [Claude Code](https://claude.com/claude-code): I decided what it does and how it behaves, and Claude Code agents wrote the code and the tests.

What the tests cannot show: whether a model writes a *good* post, or whether a judge that is itself a model catches every overstatement. That is why the last step is a person who reads it.

## Licence

[MIT](LICENSE). The fonts in [src/poster/fonts](src/poster/fonts) are not covered by it: each keeps its own SIL Open Font License, and the licence files are next to them.
