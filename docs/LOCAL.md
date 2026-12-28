# Run it on your own Mac

The whole app without AWS: the real page, worker, fact check and slides, with your own keys. It posts to LinkedIn only when you click **Post to LinkedIn now** on the page, never by itself.

## 1. Prepare once
In the Terminal, in the project folder:
```
uv venv .venv --python 3.13
uv pip install --python .venv/bin/python -r src/requirements.txt
```

## 2. Have your personal keys ready
Use **personal accounts only**, never work ones.

| Key | Where |
|---|---|
| Gemini | https://aistudio.google.com/apikey |
| OpenRouter | https://openrouter.ai/settings/keys |
| Tavily | https://app.tavily.com |

You need Gemini or OpenRouter; having both is better. Without Tavily many topics cannot be researched.

## 3. Start
```
.venv/bin/python scripts/run_local.py
```
- The first time it asks for each key. Nothing shows while you paste.
- It first asks whether to save the keys in `.local/keys.env`. With `y`, each key is saved there as soon as you enter it, as plain text that only your user can read. With `n` you enter them again next time.
- It prints an address and a passphrase. Open the address in your browser and sign in.
- **My topics** at the top is what gets searched. Add one and it is searched at once; **Search now** looks for all of them and reads the news sources. There is no daily search here.
- **Writing prompt** shows what tells the writer how to write. You can change it there; it counts from the next draft on, without a restart.
- **Skills** are guides on how to write posts or choose topics. Write one, upload `.md` files, or import a public folder from GitHub. An imported skill was written by somebody else: it stays off until you have read it to the end. Only text is used; scripts in a skill never run. The import asks GitHub without a login, which allows about 20 imports an hour.
- **What was searched** shows what the last search read, found and picked.
- Keep the Terminal window open while it works. **Ctrl+C** stops everything.

## With Claude
You need an E2B key and a token from `claude setup-token`, both personal. Check the sandbox first:
```
.venv/bin/python scripts/check_agent.py
```
It asks for the two keys and offers to save them; saved keys are not asked for again. When it has passed, start `run_local.py` as usual. Claude stays off until a check has passed.

Choose who writes with the **Writer** switch at the top of the page: Claude or Free models. No restart is needed, and what is being written is finished first. You can also choose the other writer for one draft only.

Claude works in an E2B sandbox and uses your Claude plan and a little E2B credit. The free models still check the facts, so their keys are needed too. The sandbox cannot reach your Mac: the program fetches the answer from it every few seconds. No port is opened to the internet. Keep the Mac awake while Claude works; Ctrl+C or closing the window also ends the sandbox.

## Posting to LinkedIn
This is optional and goes through [Buffer](https://buffer.com), which has a free plan. Use your personal accounts only.
1. In Buffer, connect your own LinkedIn profile, not a company page.
2. In Buffer under Settings, API, make a key with these permissions: `posts:read`, `posts:write`, `account:read`, `assets:write`. The free plan has one key.
3. Stop the program with Ctrl+C and start it again. It asks only for the new key, then shows your LinkedIn channels and asks which one to use.

After you approve a post, **Post to LinkedIn** shows the text, all slides, the title and your profile once more. Only the button there posts, and it posts right away for everyone to see. If no clear answer comes back, nothing is sent again: the page asks you to look on LinkedIn.

- To check the key without uploading or posting anything: `.venv/bin/python scripts/check_buffer.py`
- A Buffer key expires after the time you chose when you made it. Make a new one, delete the line `BUFFER_API_KEY` in `.local/keys.env` and start again.
- To choose another channel, delete the line `BUFFER_CHANNEL_ID`.

## Good to know
- Topics, drafts, slides and the page's passphrase are in `.local/` in the project folder. Git never sees it. They are still there after a restart.
- If you close the program while a draft is being written, that draft goes back in line and starts again next time.
- A key you skipped is not asked for again. To add or change one key, delete its line in `.local/keys.env`; to forget them all, delete the file. The next start asks again. To start from nothing, delete the folder `.local`.
- The free models have daily limits. If they are used up, a draft fails with a readable message; try again later.
- Another port: add `--port 8900`.
- To look at the page with made-up samples and no keys: `.venv/bin/python scripts/dev_server.py`, passphrase `demo`.
