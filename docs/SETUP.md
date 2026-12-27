# Setup

Do the steps in order: first try the app on your Mac (steps 1 and 2), then test Claude (steps 3 to 5), then deploy to AWS (steps 6 to 11). AWS should cost about $0.02 a month ([details](#what-it-costs)). Claude runs on the Pro plan you already pay for, and E2B on its free starting credit.

**You need:**
- a Mac, using its Terminal app
- git (run `git --version`; the Mac offers to install it if it is missing)
- uv, which runs this project's Python: follow <https://docs.astral.sh/uv/getting-started/installation/>, then open a new Terminal window and check that `uv --version` works
- a **personal** Claude Pro plan, and Claude Code on this Mac: check `claude --version`, or install it from <https://code.claude.com/docs/en/setup>
- a payment card for the AWS account

**Optional: deploy first without Claude and E2B.** Skip steps 3 to 5, leave out the two parameters marked "Claude and E2B" in step 9, and set `AgentMode=free` in `samconfig.toml` before you deploy. The page then offers only the free models. To add Claude later, see [Turn Claude on later](#turn-claude-on-later).

**Optional: let the app post for you.** Without this you copy the text, download the slides and post by hand. See [Connect LinkedIn](#connect-linkedin). You can do it at any time.

**Do steps 1 to 10 in one private browser window**, and leave it open until you are done. Your normal window may be signed in to work accounts at AWS, Google, GitHub or Claude. A private window starts signed out of all of them, so you sign in to each one with your personal account.

## 1. Get the free keys

These serve the free models, which take over when Claude is not available. Use personal accounts, and do not add billing to any of them. For Gemini, first check the picture at the top right: it must be your **personal** Google account.

| Key | Where |
|---|---|
| OpenRouter | <https://openrouter.ai/settings/keys> |
| Gemini | <https://aistudio.google.com/apikey> |
| Tavily | <https://app.tavily.com> |

## 2. Try the app on your Mac

Follow [LOCAL.md](LOCAL.md). It runs the real app with `scripts/run_local.py` and the free models, without AWS and without Claude, so you can see topics, drafts and slides before you set up anything else. Come back here when you have seen a draft.

## 3. Make a token for your personal Claude plan

**Check the account first.** This Mac may be signed in to a **work** Claude account. The token belongs to whichever account approves it in the browser. With the wrong one, this app would run on your employer's plan.

1. In the private window, sign in at <https://claude.ai> with your **personal** account. In **Settings**, check that the email and the Pro plan are yours.
2. In the same window open **Settings > Usage** and turn **usage credits** off (they used to be called "extra usage"). Check that auto-reload is off too. Claude then stops at your plan's limit instead of charging you [1], and the app waits until the limit resets.
3. In Terminal, run:

   ```sh
   claude setup-token
   ```

4. Your normal browser may open, possibly with the work account. **Do not approve anything there.** Copy the sign-in address from Terminal (press `c`, or select it) and open it in the private window.
5. Before you approve, check that the page shows your personal account. If it shows a company, close it and start again.
6. If the browser shows a code, paste it into Terminal.
7. Terminal shows the token once. Keep it for steps 5 and 9, for example in your password manager. Do not put it in your shell settings or in a file yourself. Step 5 can save it for you in `.local/`, which git never sees.
8. In the private window open <https://claude.ai/settings/claude-code> and check that a new token is listed there. If it is not, the token may belong to another account. Do not use it: sign in to that account, revoke it on the same page, and start step 3 again.

The token works for **one year** [2]. Set a reminder for 11 months from now ([how to renew](#once-a-year-renew-the-claude-token)). Making it does not change which account Claude Code uses on this Mac.

## 4. Create an E2B account

E2B runs Claude Code in a small, separate computer (a sandbox) that is deleted after each run.

1. Sign up at <https://console.e2b.dev/sign-up> with your personal email. You get $100 of credit once, and no card is needed [3].
2. E2B asks some accounts to verify with a one-time $5 card payment. It stays on your account as credit, but you cannot get it back [3]. If you do not want that, use `AgentMode=free`.
3. Open <https://console.e2b.dev/?tab=limits> and set a monthly spending limit, for example $15. Without a card E2B simply stops when the credit is used up [4]. With a card this limit is what protects you.
4. Open <https://console.e2b.dev/?tab=keys> and create an API key.

You do not have to store the Claude token at E2B yourself. The app saves it there as an encrypted project secret. E2B adds it to requests to Claude from outside the sandbox, so the agent, which reads unknown web pages, never sees it.

## 5. Test Claude in a sandbox

This starts one E2B sandbox with your own keys, runs one very small Claude job in it and ends it. It takes a few minutes and uses a little of your E2B credit and Claude plan. It does not touch AWS. From this project's folder, run:

```sh
uv run --no-project --python 3.13 --with-requirements src/requirements.txt scripts/check_agent.py
```

Paste the E2B key and the Claude token when it asks; they stay hidden. It prints a `PASS` or `FAIL` line for each check, then the sandbox time and its cost. **Use `AgentMode=claude` only if the last line says `All checks passed`.** Otherwise set `AgentMode=free` in `samconfig.toml`: the page then keeps Claude switched off, and the rest of the app works without any of this.

| Line with `FAIL` | What to do |
|---|---|
| `E2B takes the key and keeps the Claude token as a project secret` | If it says `AuthenticationException`: check the E2B key. If it says `SecretException`: E2B probably does not offer project secrets to your account. Ask E2B support (<support@e2b.dev>) and stay on `AgentMode=free` until they turn them on. The app never puts the real token in a sandbox instead. |
| `Isolation: Claude's user cannot reach the pass, the runner or root`, or `Isolation test works` | Stay on `AgentMode=free`. A web page could otherwise trick the agent into sending the app a false result. |
| `Claude signs in through E2B's secret and answers` | Repeat step 3 to make a new token. |
| `Claude answered` | Your plan's limit is reached, or Claude took too long. Try again later. |
| `The sandbox is ended` | End it yourself in the E2B console, or it uses credit until its time limit. |
| Any other line | Stay on `AgentMode=free` and run the check again later. |

The check records its result for your Mac. Claude stays off there until the check has passed. If the sandbox code changes later, `scripts/run_local.py` reminds you to run it again. AWS does not see this result: there `AgentMode` decides, so set it yourself.

After a pass you can also let Claude write a draft on your Mac before you deploy: see "With Claude" in [LOCAL.md](LOCAL.md#with-claude).

## 6. Create a personal AWS account

1. Sign up with your personal email at <https://signin.aws.amazon.com/signup?request_type=register>. This is the sign-up that AWS calls **advanced**. Do not use the newer one that lets you sign in with Google or GitHub: it has no root user and does not let you choose the region [15], so the next steps would not fit.
2. Turn on two-step sign-in for the root user: account menu > **Security credentials** > **Assign MFA device**.
3. **Upgrade to the Paid plan** (Billing and Cost Management > **Upgrade plan**) within 6 months. A Free plan account closes when its 6 months or its credits run out [5]. The always-free allowances stay on the Paid plan.
4. Open the account menu at the top right and write down the 12-digit **account ID**. You compare it in steps 8, 9 and 10.
5. Pick a region near you in the top-right menu, for example `eu-west-2`. Use this **same region in every step below**.

## 7. Push the code and note four values

The repository can be **public**. Then everybody can read its files, its whole history, and the logs, summaries and build files of every run. The workflow is made for that: it never shows the address of your page, your AWS account ID, roles or buckets.

**What must stay out of it:**
- keys, tokens, the page passphrase and its hash, the session secret, and the files `.env` and `.local/`
- the address of your page, your AWS account ID, and names or ARNs from the AWS console, also in issues and screenshots
- your own writing samples and notes that are not meant for everybody: put them on the page under **Writing prompt**, not in `src/poster/voice.md`
- anything from your employer: code, documents, names, keys

Your commits show the email address from `git config user.email` to everybody. GitHub offers a no-reply address for this under **Settings** > **Emails** [22].

1. On GitHub, signed in to your **personal** account, open the repository for this project or create one. Keep it **private** until you have looked at it in point 4.
2. In Terminal, in this project's folder, check that these show your personal email and your personal GitHub account:

   ```sh
   git config user.email
   git remote -v
   ```

3. Commit everything first, because a push sends only what is committed. Read the list that `git status` prints: nothing from the list above may be in it.

   ```sh
   git add --all
   git status
   git commit -m "LinkedIn poster"
   git push origin main
   ```

4. Look through the files on GitHub once more. Then make the repository public under **Settings** > **General** > **Danger Zone** > **Change visibility**. You cannot take back what somebody has already copied.
5. Under **Settings** > **Actions** > **General**:
   - **Approval for running fork pull request workflows from contributors:** choose **Require approval for all external contributors** [23], and save. Nothing from a stranger then runs before you allow it.
   - **Workflow permissions:** choose **Read repository contents and packages permissions**, leave the box about pull requests empty, and save.
6. Protect `main`: under **Settings** > **Rules** > **Rulesets** create a branch ruleset, set it to **Active**, choose the default branch as target, and keep **Restrict deletions** and **Block force pushes** ticked.
   Give nobody else write access: whatever reaches `main` is deployed to your AWS account, also when you merge a pull request.
7. Open **Actions** > the latest **CI and deploy** run > **Summary**. Keep the four values shown there for step 8; they are public anyway. The deploy job is skipped for now; that is expected.

A pull request from a stranger cannot deploy. GitHub gives it no secrets, the deploy job runs only on `main`, and AWS accepts only the `main` branch of this one repository. Before you merge one, read every changed line, above all in `.github/`, `infra/`, `template.yaml`, `pyproject.toml` and `src/requirements.txt`.

## 8. Launch the one-time AWS setup

**Check that the account ID at the top right is the one from step 6.** If not, sign out and sign in to your personal AWS account.

1. In the AWS console open **CloudFormation** > **Create stack** > **With new resources**.
2. Choose **Upload a template file** and select `infra/bootstrap.yaml`.
3. Stack name: `linkedin-poster-bootstrap`.
4. Fill in the four GitHub values and your email. Leave the rest as it is.
5. Tick the box about IAM resources with custom names, then **Submit**. Wait for `CREATE_COMPLETE`.
6. Open the **Outputs** tab and keep both values for step 10.
7. Click the confirmation link in the email from AWS, or failure and heavy-traffic alerts will not arrive. Cost alerts need no confirmation.

If it fails because the GitHub provider already exists, delete the stack and repeat with **CreateGitHubProvider** set to `false`.

## 9. Save the secrets in AWS

First make two values in Terminal, from this project's folder:

```sh
uv run --no-project --python 3.13 scripts/hash_passphrase.py   # choose the page passphrase; prints its hash
openssl rand -hex 32                                           # prints a session secret
```

**Check again that the account ID at the top right is the one from step 6.** Your keys must not end up in another AWS account.

Then open **Systems Manager** > **Parameter Store** > **Create parameter** and create these seven. For each one choose tier **Standard**, type **SecureString**, and keep the suggested KMS key (`alias/aws/ssm`).

| Name | Value |
|---|---|
| `/linkedin-poster/openrouter_api_key` | OpenRouter key |
| `/linkedin-poster/gemini_api_key` | Gemini key |
| `/linkedin-poster/tavily_api_key` | Tavily key |
| `/linkedin-poster/e2b_api_key` | E2B key (Claude and E2B) |
| `/linkedin-poster/claude_code_oauth_token` | The Claude token from step 3 (Claude and E2B) |
| `/linkedin-poster/page_passphrase_hash` | The hash, not the passphrase |
| `/linkedin-poster/session_secret` | The session secret |

## 10. Tell GitHub where to deploy

In the repository open **Settings** > **Secrets and variables** > **Actions**. Add one value on the **Secrets** tab and one on the **Variables** tab:

| Tab | Name | Value |
|---|---|---|
| Secret | `AWS_DEPLOY_ROLE_ARN` | `DeployRoleArn` from the stack outputs |
| Variable | `AWS_REGION` | `Region` from the stack outputs |

The 12-digit number in `DeployRoleArn` must be your account ID from step 6. Do not swap the tabs: GitHub hides secrets in its public logs, but shows variables. The role is not a key, and no AWS key is stored in GitHub.

## 11. First deploy and first run

1. Optional: set your timezone and search time in `samconfig.toml`. Commit and push. In a public repository everybody can read both.
2. If you changed nothing, open **Actions** > **CI and deploy** > **Run workflow** on `main`.
3. When it is green, get the address of your page from AWS, because GitHub does not show it: in the AWS console open **CloudFormation** > **Stacks** > `linkedin-poster` > **Outputs** and copy `PageUrl`. Bookmark it, keep it to yourself, and log in with your passphrase.
4. At the top of the **Topics** screen is **My topics**, the list of what gets searched. Add yours and remove what you do not want. Adding one searches it at once, or right after the search that is running. **Search now** searches the whole list and reads the news sources; with Claude on, this can take up to 20 minutes. When Claude does them, the daily search, **Search now** and each draft or redraft count towards the 15 Claude runs a day (`MaxRunsPerDay`). Searching a single topic never does: the free models do that.
5. Check the account once more: on <https://claude.ai>, signed in with your **personal** account, **Settings > Usage** must have gone up. If it has not, the token belongs to another account. Sign in to that account, revoke the token at <https://claude.ai/settings/claude-code>, then repeat step 3.
6. Pick a topic. **Writer**, at the top of **Topics** and of **Drafts**, decides who writes: **Claude** or **Free models**. You can change it at any time without a deploy; it counts from the next run on. Drafts are written one at a time, each in up to 30 minutes, and a line under each shows what is happening. On a finished draft, **How this was made** shows the same steps.
   To change how posts are written, or to add samples of your own posts, open **Writing prompt**.
7. Approve the draft, copy the text, download the slides (PDF) and post both on LinkedIn yourself. Then choose **I posted it**. If you want a button for this, [connect LinkedIn](#connect-linkedin).

## Connect LinkedIn

Optional. The app can post an approved draft for you through Buffer, a service that is allowed to post on LinkedIn. It posts only when you click **Post to LinkedIn** and confirm on the last screen, never by itself. By Buffer's own documentation the Free plan is enough.

**Use your personal accounts.** Do these steps in a private browser window, so that you are not signed in to a work LinkedIn or Buffer account.

1. In the private window, sign in at <https://www.linkedin.com> and check that it is your own profile.
2. In the same window, sign up at <https://buffer.com> with your personal email and stay on the **Free** plan.
3. In Buffer, connect LinkedIn as a channel. When it asks what to connect, choose **your own profile, not a company page** [17].
4. Open <https://publish.buffer.com/settings/api> and create a key (**Personal Access** > **New Key**) [18]:
   - **Permissions:** keep only `posts:read`, `posts:write`, `account:read` and `assets:write`. Buffer ticks all of them at first.
   - **Expiration:** choose **1 year**. Buffer suggests 30 days, and then posting would stop after a month.
   - Buffer shows the key once. Keep it in your password manager.

   The Free plan allows one key [19]. If you already have one, choose **Regenerate** on it. The old key stops working at once, and keys made before 3 December 2026 cannot upload slides [20].
5. From this project's folder, run:

   ```sh
   uv run --no-project --python 3.13 --with-requirements src/requirements.txt scripts/check_buffer.py
   ```

   It shows the connected account and its LinkedIn channels, and posts nothing. Check that the channel is your own profile, and copy the value after `buffer_channel_id:`.
6. **On your Mac:** start `scripts/run_local.py` again. It asks for the Buffer key and which channel to use. Posts from your Mac are real posts too.
7. **On AWS:** check that the account ID at the top right is the one from step 6 of this guide. Then create two more parameters as in step 9, tier **Standard**, type **SecureString**. You do not need to deploy again.

   | Name | Value |
   |---|---|
   | `/linkedin-poster/buffer_api_key` | Buffer key |
   | `/linkedin-poster/buffer_channel_id` | The value from `check_buffer.py` |

8. Set two reminders: every 55 days to [reconnect LinkedIn](#every-60-days-reconnect-linkedin), and in 11 months to [renew the Buffer key](#once-a-year-renew-the-buffer-key).

**Your first post is also the first real test.** Buffer's documentation describes posts with a PDF, but this app has not yet sent one from a Free plan to a personal profile. Choose a draft that you are happy to make public, post it, and look at it on LinkedIn. If Buffer refuses it, the app shows the reason and you can still post by hand.

## Every 60 days: reconnect LinkedIn

LinkedIn lets Buffer in for 60 days at a time [21]. After that nothing is posted until you renew it:

1. In the private window, sign in to LinkedIn and Buffer with your personal accounts.
2. In Buffer click your picture at the bottom left, open **Channels** and choose **Refresh** next to your LinkedIn profile.
3. Sign in to LinkedIn if it asks, and allow access.

The key and the channel ID stay the same.

## Once a year: renew the Buffer key

1. At <https://publish.buffer.com/settings/api> choose **Regenerate** on the key, with the same four permissions and **1 year**. The old key stops working at once.
2. In **Parameter Store** open `/linkedin-poster/buffer_api_key` > **Edit**, paste the new key and save. Wait 5 minutes.
3. On your Mac, delete the line with the Buffer key in `.local/keys.env`. `scripts/run_local.py` then asks for the new one.

## Turn Claude on later

`AgentMode` says whether Claude can be chosen at all. If you deployed with `AgentMode=free`, do this once:

1. Do steps 3, 4 and 5.
2. Create the two missing parameters from step 9.
3. Set `AgentMode=claude` in `samconfig.toml`, commit and push.
4. When the deploy is green, set **Writer** to **Claude** on the page. From then on you switch there.

## Once a year: renew the Claude token

1. Repeat step 3.
2. In **Parameter Store** open `/linkedin-poster/claude_code_oauth_token` > **Edit**, paste the new token and save.
3. Wait 5 minutes. The app then uses the new token; you do not need to deploy.
4. Revoke the old token at <https://claude.ai/settings/claude-code>.

## Emergency stop

Use this if you get the `linkedin-poster-api-traffic` email and the traffic is not yours, or if costs rise unexpectedly.

1. In the AWS console open **Lambda** > **Functions** > `linkedin-poster-api` > **Configuration** > **Concurrency** > **Edit**.
2. Choose **Reserve concurrency**, enter `0` and save. The page stops answering at once.
3. If AWS refuses that, open **Configuration** > **Function URL** > **Edit**, set the auth type to **AWS_IAM** and save. Visitors then get an error and the function does not run.

To start again, choose **Use unreserved account concurrency**, or set the auth type back to **NONE**. The page address stays the same.

While the page is stopped, the daily search still starts and sandboxes cannot deliver their results. If you leave it stopped for longer, also [pause](#pause) the daily search.

## Stop Claude and E2B

**Usually the page is enough:** set **Writer** to **Free models**. Drafts that wait for Claude move to them too. A run that has already started still finishes.

To cut Claude and E2B off at once:
1. On the page, set **Writer** to **Free models**, so that nothing new fails.
2. E2B: delete the API key at <https://console.e2b.dev/?tab=keys>. The app cannot start new sandboxes. Kill any sandbox that is still running in the E2B console; otherwise it stops by itself within an hour.
3. Claude: signed in with your personal account, open <https://claude.ai/settings/claude-code> and revoke the token.

If Claude should stay off for good, also set `AgentMode=free` in `samconfig.toml` and push. The page then does not offer it any more.

## Stop posting to LinkedIn

Delete the key at <https://publish.buffer.com/settings/api>. The app cannot post any more, and everything else keeps working. To also end Buffer's access to your profile, remove the LinkedIn channel in Buffer.

## Pause

- **Daily search:** set `DiscoverEnabled=false` in `samconfig.toml` and push. To stop it at once, use **EventBridge** > **Schedules** > `linkedin-poster-daily-search` > **Disable**.
- **Claude and E2B:** set **Writer** to **Free models** on the page. No deploy is needed.
- **Fewer runs:** lower `MaxRunsPerDay` in `samconfig.toml` and push.

Leave the schedule `linkedin-poster-tick` on. Every 30 minutes it closes runs that got stuck and starts the next waiting draft.

## Delete everything

Keep this order: AWS needs the bootstrap stack to delete the app stack.

1. GitHub: delete the variable `AWS_REGION` and the secret `AWS_DEPLOY_ROLE_ARN`, so nothing deploys again.
2. CloudFormation: delete the stack `linkedin-poster`.
3. Your data is kept on purpose. Delete the DynamoDB table `linkedin-poster-Table-...`, then empty and delete the S3 bucket `linkedin-poster-imagesbucket-...`.
4. Parameter Store: delete all `/linkedin-poster/` parameters.
5. S3: empty the bucket `linkedin-poster-artifacts-...`.
6. CloudFormation: delete the stack `linkedin-poster-bootstrap`. This also removes the cost alerts.
7. E2B: delete the project secret `linkedin-poster-claude-token`, then the API key.
8. Claude: revoke the token (see [Stop Claude and E2B](#stop-claude-and-e2b)).
9. Revoke the OpenRouter, Gemini and Tavily keys.
10. Buffer, if you connected it: delete the key and the LinkedIn channel (see [Stop posting to LinkedIn](#stop-posting-to-linkedin)).

If you delete only the app stack and deploy again, it starts with a new, empty table and bucket. Delete the old table first: two tables together go over the free allowance and cost about $1.40 a month.

## If something goes wrong

| What you see | What to do |
|---|---|
| Deploy says `Not authorized to perform sts:AssumeRoleWithWebIdentity` | Compare the four GitHub values in the bootstrap stack's **Parameters** with the run **Summary**, then update the stack. Renaming the repository changes them. |
| A deploy failed and the log says little | That is on purpose: the log is public. In the AWS console open **CloudFormation** > **Stacks** > `linkedin-poster` > **Events**. The first red line has the reason. |
| The very first deploy failed | In CloudFormation read the first red event. Delete the stack `linkedin-poster` and any leftover table and image bucket (step 3 of "Delete everything"), then run the workflow again. |
| A later deploy ends in `UPDATE_ROLLBACK_FAILED` | The old code package may have expired (they are kept 30 days). Use **Stack actions** > **Continue update rollback**, skip the two functions, then deploy again. |
| Email about worker errors | **CloudWatch** > **Log groups** > `/aws/lambda/linkedin-poster-worker`. |
| You changed a secret and nothing happened | Wait 5 minutes: the app keeps secrets in memory that long. Deploying again does not help. |
| Somebody may know your passphrase | If LinkedIn is connected, first [stop posting](#stop-posting-to-linkedin): the passphrase is enough to post as you. Then make a new passphrase hash (step 9) and save it in **Parameter Store**. After 5 minutes the old passphrase stops working and every browser has to log in again. |
| A draft is waiting for Claude | Your plan's limit is reached. It continues by itself after the reset. To go on now, set **Writer** to **Free models** on the page. |
| A draft is waiting because E2B is not available | Check the credit, the spending limit and the API key in the E2B console. |
| A draft waits until tomorrow | `MaxRunsPerDay` is reached. It starts again at midnight UTC. |
| Posting is refused | Read the reason on the draft. Most often LinkedIn's 60 days are over: [reconnect it](#every-60-days-reconnect-linkedin). If the key is refused, it has expired: [renew it](#once-a-year-renew-the-buffer-key). If the upload is refused, the key lacks `assets:write`: regenerate it with all four permissions. |
| It is unclear whether a post went out | Look at your LinkedIn profile and in Buffer first. Then choose **It was posted** or **It was not**. The app never sends it a second time by itself. |
| Every Claude run fails | Set **Writer** to **Free models** on the page for now. The token has expired or was revoked. [Renew it](#once-a-year-renew-the-claude-token), then repeat step 5. |

## What it costs

Expected on AWS: **about $0.02 a month**, before tax. AWS prices checked 2026-12-24 for US East (N. Virginia); other regions differ slightly. Assumes one search a day, 22 posts and 22 redrafts a month, and 10 deploys.

| Service | Monthly use | Always-free allowance | Cost |
|---|---|---|---|
| Lambda | At most 140,000 GB-seconds, even if every search and draft used the free models and took the full 15 minutes | 400,000 GB-seconds, 1M requests [6] | $0 |
| DynamoDB | 20 read and 10 write units, under 1 GB | 25 and 25 units per region, 25 GB [7] | $0 |
| S3 | About 0.8 GB: 5 MB for each draft or redraft, kept for 90 days, and code packages | None that lasts, only sign-up credits [8] | about $0.02 (about $0.06 with 5 drafts a day) |
| CloudWatch | 2 alarms, a few MB of logs | 10 alarm metrics, 5 GB of logs [9] | $0 |
| EventBridge Scheduler | About 1,520 starts | 14M [10] | $0 |
| Parameter Store | 9 standard parameters | No charge for standard ones [11] | $0 |
| KMS | A few thousand requests, up to about 20,000 if the page stays open day and night | 20,000 requests [12] | $0 |
| SNS | A few emails | 1,000 emails [13] | $0 |
| Budgets | 1 budget with email alerts | Free [14] | $0 |

Outside AWS:

| Service | Cost |
|---|---|
| Claude | Nothing on top of your Pro plan while usage credits are off. The app shares the plan's limits with your own use of Claude. |
| E2B | About $0.13 an hour for a sandbox with 2 processors and 2 GB of memory (prices checked 2026-12-26 [3]), taken from the $100 credit. The example above uses at most 33 hours a month, so the credit lasts about 2 years. With 5 drafts a day that each take the full 30 minutes, it lasts about 9 months. |
| OpenRouter, Gemini, Tavily | $0 while no billing is added. |
| Buffer | $0 on the Free plan: 1 key and 1,000 requests in 30 days for one channel [19]. |
| GitHub Actions | $0 for a public repository. A private one gets $12 of run time a month for free [16], about 2,000 minutes; one push uses 35 minutes at most. |

The page address is public, although the data behind it needs your passphrase. Heavy unwanted traffic could cost money, so there are two warnings:
- **Traffic:** an email within minutes when the page gets more than 1,000 calls in 5 minutes.
- **Cost:** an email at $0.50 and at $1. These can arrive hours late.

Neither stops the spending. The [emergency stop](#emergency-stop) does.

Sources:
1. <https://support.claude.com/en/articles/12429409-manage-usage-credits-for-paid-claude-plans>
2. <https://code.claude.com/docs/en/authentication#generate-a-long-lived-token>
3. <https://e2b.dev/pricing>
4. <https://docs.e2b.dev/billing>
5. <https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/free-tier-plans.html>
6. <https://aws.amazon.com/lambda/pricing/>
7. <https://aws.amazon.com/dynamodb/pricing/provisioned/>
8. <https://aws.amazon.com/s3/pricing/>
9. <https://aws.amazon.com/cloudwatch/pricing/>
10. <https://aws.amazon.com/eventbridge/pricing/>
11. <https://aws.amazon.com/systems-manager/pricing/>
12. <https://aws.amazon.com/kms/pricing/>
13. <https://aws.amazon.com/sns/pricing/>
14. <https://aws.amazon.com/aws-cost-management/aws-budgets/pricing/>
15. <https://docs.aws.amazon.com/accounts/latest/reference/sign-up-for-aws.html>
16. <https://docs.github.com/en/billing/concepts/product-billing/github-actions>
17. <https://support.buffer.com/article/560-using-linkedin-with-buffer>
18. <https://support.buffer.com/article/984-how-to-create-your-buffer-api-key>
19. <https://developers.buffer.com/guides/api-limits.html>
20. <https://developers.buffer.com/guides/authentication.html#key-permissions-and-scope>
21. <https://support.buffer.com/article/552-best-practices-for-keeping-your-social-channels-connected>
22. <https://docs.github.com/en/account-and-profile/how-tos/email-preferences/setting-your-commit-email-address>
23. <https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/enabling-features-for-your-repository/managing-github-actions-settings-for-a-repository>
