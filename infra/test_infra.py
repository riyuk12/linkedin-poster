"""Checks on the deployment files. No network: the deploy test talks to a fake AWS on this machine."""

import ast
import base64
import graphlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
SETUP = (ROOT / "docs/SETUP.md").read_text()
SRC = ROOT / "src/poster"
CODE = "\n".join(p.read_text() for p in sorted(SRC.rglob("*.py")))


class _Loader(yaml.SafeLoader):
    """Reads CloudFormation short forms such as !Ref as {"Ref": ...}."""


def _short_form(loader, tag, node):
    if isinstance(node, yaml.ScalarNode):
        return {tag: loader.construct_scalar(node)}
    if isinstance(node, yaml.SequenceNode):
        return {tag: loader.construct_sequence(node, deep=True)}
    return {tag: loader.construct_mapping(node, deep=True)}


_Loader.add_multi_constructor("!", _short_form)


def load(name):
    return yaml.load((ROOT / name).read_text(), _Loader)  # noqa: S506 - safe loader above


@pytest.fixture
def resources():
    return load("template.yaml")["Resources"]


# ---------- the deploy job ----------


class _FakeAws(BaseHTTPRequestHandler):
    """Accepts uploads, has no stack yet, and records then refuses the change set."""

    protocol_version = "HTTP/1.1"

    def _body(self):
        if "chunked" in self.headers.get("Transfer-Encoding", ""):
            data = b""
            while size := int(self.rfile.readline().split(b";")[0], 16):
                data += self.rfile.read(size)
                self.rfile.readline()
            self.rfile.readline()
            return data
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    def _answer(self, status, body=b""):
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("ETag", '"0"')
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self):
        self._answer(404)

    def do_GET(self):
        self._answer(404)

    def do_PUT(self):
        self._body()
        self.server.uploads.append(self.path)
        self._answer(200)

    def do_POST(self):
        form = {k: v[0] for k, v in parse_qs(self._body().decode()).items()}
        message = "Stopped by the test"
        if form.get("Action") == "DescribeStacks":
            message = f"Stack with id {form['StackName']} does not exist"
        elif form.get("Action") == "CreateChangeSet":
            self.server.change_sets.append(form)
        self._answer(
            400,
            f"<ErrorResponse><Error><Type>Sender</Type><Code>ValidationError</Code>"
            f"<Message>{message}</Message></Error></ErrorResponse>".encode(),
        )

    def log_message(self, *args):
        pass


@pytest.fixture
def fake_aws():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _FakeAws)
    server.uploads, server.change_sets = [], []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def _sam_folder():
    found = shutil.which("sam") or next((str(p) for p in ROOT.glob(".venv*/bin/sam")), None)
    if not found:
        if os.environ.get("CI"):
            pytest.fail("the SAM CLI must be installed in CI")
        pytest.skip("SAM CLI not installed")
    return str(Path(found).parent)


ACCOUNT = "111122223333"
ADDRESS = "https://abc123xyz.lambda-url.eu-west-2.on.aws"
ROLE = f"arn:aws:iam::{ACCOUNT}:role/linkedin-poster-github-deploy"


def _deploy_step(name):
    return next(s for s in load(".github/workflows/ci.yml")["jobs"]["deploy"]["steps"] if s.get("name") == name)


def _assert_nothing_private(text):
    """The repository is public, and so is everything a run prints."""
    for private in (ACCOUNT, "abc123xyz", "lambda-url", "arn:", "linkedin-poster-artifacts", "linkedin-poster-imagesbucket"):
        assert private not in text, private


def _run_with(tmp_path, script, tools, **env):
    """Runs a step's script the way GitHub does, with our own programs in place of `sam`, `aws` and `curl`."""
    folder = tmp_path / "bin"
    folder.mkdir()
    for name, code in tools.items():
        (folder / name).write_text(f"#!/bin/bash\n{code}\n")
        (folder / name).chmod(0o755)
    env = {"PATH": f"{folder}:/usr/bin:/bin", "AWS_REGION": "eu-west-2", "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"), **env}
    result = subprocess.run(["bash", "-e", "-c", script], cwd=ROOT, capture_output=True, text=True, timeout=60, env=env)
    return result.returncode, result.stdout + result.stderr


# What the real tools print, on both outputs.
LEAKY_SAM = f"""echo "Uploading to app/1 to linkedin-poster-artifacts-{ACCOUNT}-eu-west-2"
echo "Key PageUrl Value {ADDRESS}/"; echo "arn:aws:cloudformation:eu-west-2:{ACCOUNT}:changeSet/x" >&2
echo "CREATE_FAILED   AWS::S3::Bucket   ImagesBucket   linkedin-poster-imagesbucket-9x already exists"
echo "An error occurred (AccessDenied) when calling the PutObject operation: User: arn:aws:sts::{ACCOUNT}:x" >&2
"""


@pytest.mark.parametrize("code", [0, 1])
def test_deploy_prints_nothing_private(tmp_path, code):
    status, output = _run_with(tmp_path, _deploy_step("Deploy")["run"], {"sam": LEAKY_SAM + f"exit {code}"}, ROLE_ARN=ROLE)
    assert status == code
    _assert_nothing_private(output)
    if code:
        assert "(AccessDenied) when calling the PutObject operation" in output  # still says what went wrong
        assert re.search(r"CREATE_FAILED +AWS::S3::Bucket +ImagesBucket$", output, re.M)
    else:
        assert output == "Deployed.\n"


@pytest.mark.parametrize("answer, code", [("200", 1), ("401", 1), ("000", 1), (None, 1), ("right", 0)])
def test_smoke_step_never_shows_the_address(tmp_path, answer, code):
    aws = f"echo {ADDRESS}/" if answer else f"echo 'User: arn:aws:sts::{ACCOUNT}:x may not' >&2; exit 254"
    # Like the real one: with -S it names the address when something goes wrong.
    curl = f"""for last; do :; done
for arg; do [[ $arg == -[!-]*S* || $arg == -S* ]] && echo "curl: (6) Could not resolve host: $last" >&2; done
while [ $# -gt 1 ]; do [ "$1" = -o ] && echo '<html>' > "$2"; shift; done
{'[[ "$1" == */api/* ]] && printf 401 || printf 200' if answer == "right" else f"printf {answer}"}"""
    status, output = _run_with(tmp_path, _deploy_step("Smoke test")["run"], {"aws": aws, "curl": curl, "sleep": ""})
    assert status == code, output
    lines = output.splitlines()
    if answer:
        assert lines.pop(0) == f"::add-mask::{ADDRESS}"  # GitHub hides this line's value, and the address from here on
    _assert_nothing_private("\n".join(lines))
    if code == 0:
        summary = (tmp_path / "summary").read_text()
        assert "CloudFormation > Stacks > linkedin-poster > Outputs > PageUrl" in summary
        _assert_nothing_private(summary)


@pytest.mark.parametrize("value, code", [(ROLE, 0), ("", 1), (f"{ACCOUNT}", 1)])
def test_account_is_masked_first_and_a_missing_secret_is_explained(tmp_path, value, code):
    first = load(".github/workflows/ci.yml")["jobs"]["deploy"]["steps"][0]
    status, output = _run_with(tmp_path, first["run"], {}, ROLE_ARN=value)
    assert status == code
    assert output == (f"::add-mask::{ACCOUNT}\n" if code == 0 else output)
    assert code == 0 or ("step 10" in output and ACCOUNT not in output)


def test_a_strangers_pull_request_gets_nothing():
    text = (ROOT / ".github/workflows/ci.yml").read_text()
    workflow = load(".github/workflows/ci.yml")
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert "pull_request_target" not in code and "workflow_run" not in code
    assert workflow["permissions"] == {"contents": "read"}
    check, deploy = workflow["jobs"]["check"], workflow["jobs"]["deploy"]
    assert "permissions" not in check and "secrets." not in json.dumps(check)
    assert deploy["permissions"] == {"contents": "read", "id-token": "write"}
    only_main = "github.ref == 'refs/heads/main' && github.event_name != 'pull_request'"
    keep = next(s for s in check["steps"] if "upload-artifact" in s.get("uses", ""))
    assert deploy["if"].startswith(only_main) and keep["if"].startswith(only_main)
    assert keep["with"]["retention-days"] == 1 and keep["with"]["path"] == ".aws-sam/build"
    assert set(re.findall(r"vars\.(\w+)", code)) == {"AWS_REGION"}  # variables are printed in the log
    assert set(re.findall(r"secrets\.(\w+)", code)) == {"AWS_DEPLOY_ROLE_ARN"}
    assert "secrets." not in json.dumps(deploy.get("env", {}))
    assert all(re.search(r"@[0-9a-f]{40}$", s["uses"]) for job in (check, deploy) for s in job["steps"] if "uses" in s)
    signin = next(s for s in deploy["steps"] if "configure-aws-credentials" in s.get("uses", ""))
    assert signin["with"]["mask-aws-account-id"] is True


def test_aws_trusts_only_the_main_branch_of_this_repository():
    trust = load("infra/bootstrap.yaml")["Resources"]["DeployRole"]["Properties"]["AssumeRolePolicyDocument"]["Statement"]
    assert len(trust) == 1 and set(trust[0]["Condition"]) == {"StringEquals"}  # no patterns
    subjects = trust[0]["Condition"]["StringEquals"]["token.actions.githubusercontent.com:sub"]["If"][1:]
    for subject in subjects:
        assert subject["Sub"].startswith("repo:${GitHubOwner}") and subject["Sub"].endswith(":ref:refs/heads/main")


def test_deploy_step_sends_our_settings_to_cloudformation(tmp_path, fake_aws):
    """Runs the deploy step's own script with the real SAM CLI and fake credentials."""
    path = f"{_sam_folder()}{os.pathsep}{os.environ['PATH']}"
    script = _deploy_step("Deploy")["run"]

    # What the job has on disk: the repository's settings and the downloaded build.
    (tmp_path / "infra").mkdir()
    shutil.copy(ROOT / "infra/deploy.sh", tmp_path / "infra")
    shutil.copy(ROOT / "samconfig.toml", tmp_path)
    shutil.copy(ROOT / "template.yaml", tmp_path)
    build = tmp_path / ".aws-sam/build"
    (build / "App").mkdir(parents=True)
    (build / "App/app.py").write_text("")
    built = (ROOT / "template.yaml").read_text().replace("CodeUri: src/", "CodeUri: App")
    assert "CodeUri: App" in built
    (build / "template.yaml").write_text(built)

    result = subprocess.run(
        ["bash", "-e", "-c", script],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
        env={
            "PATH": path,
            "HOME": str(tmp_path),
            "LANG": "en_US.UTF-8",
            "SAM_CLI_TELEMETRY": "0",
            "AWS_ENDPOINT_URL": f"http://127.0.0.1:{fake_aws.server_port}",
            "AWS_ACCESS_KEY_ID": "testing",
            "AWS_SECRET_ACCESS_KEY": "testing",
            "AWS_CONFIG_FILE": os.devnull,
            "AWS_SHARED_CREDENTIALS_FILE": os.devnull,
            "AWS_EC2_METADATA_DISABLED": "true",
            "AWS_REGION": "eu-west-2",
            "ROLE_ARN": "arn:aws:iam::111122223333:role/linkedin-poster-github-deploy",
        },
    )

    output = result.stdout + result.stderr
    assert fake_aws.change_sets, output
    sent = fake_aws.change_sets[0]
    assert sent["StackName"] == "linkedin-poster"
    assert sent["RoleARN"] == "arn:aws:iam::111122223333:role/linkedin-poster-cloudformation"
    assert sent["Capabilities.member.1"] == "CAPABILITY_NAMED_IAM"
    bucket = "/linkedin-poster-artifacts-111122223333-eu-west-2/app/"
    assert fake_aws.uploads and all(p.startswith(bucket) for p in fake_aws.uploads)

    given = {
        sent[f"Parameters.member.{n}.ParameterKey"]: sent.get(f"Parameters.member.{n}.ParameterValue")
        for n in range(1, 30)
        if f"Parameters.member.{n}.ParameterKey" in sent
    }
    settings = re.findall(r'^  "(\w+)=(.*)",$', (ROOT / "samconfig.toml").read_text(), re.M)
    assert settings
    assert {name: given.get(name) for name, _ in settings} == dict(settings)
    assert result.returncode == 1 and "CloudFormation > Stacks > linkedin-poster > Events" in output  # our fake refuses it
    _assert_nothing_private(output)


# ---------- the template fits together, and fits the code ----------


def _mentions(value):
    """Names that a piece of the template refers to through !Ref, !GetAtt or !Sub."""
    if isinstance(value, list):
        return {name for item in value for name in _mentions(item)}
    if not isinstance(value, dict):
        return set()
    found = set()
    for key, inner in value.items():
        if key == "Ref":
            found.add(inner)
        elif key == "GetAtt":
            found.add(inner.split(".")[0])
        elif key == "Sub":
            found |= {name.split(".")[0] for name in re.findall(r"\$\{([^}]+)\}", inner)}
        else:
            found |= _mentions(inner)
    return found


def test_no_two_resources_wait_for_each_other(resources):
    """The linter misses this, because SAM adds the address resource later. AWS would refuse the deploy."""
    needs = {name: _mentions(resource) & {*resources, "ApiFunctionUrl"} for name, resource in resources.items()}
    needs["ApiFunctionUrl"] = {"ApiFunction"}
    assert "ApiFunctionUrl" in needs["WorkerFunction"]
    list(graphlib.TopologicalSorter(needs).static_order())  # raises CycleError


def _variables(function):
    own = load("template.yaml")["Resources"][function]["Properties"]["Environment"]["Variables"]
    return {**load("template.yaml")["Globals"]["Function"]["Environment"]["Variables"], **own}


def test_each_function_knows_how_to_reach_the_other(resources):
    worker, api = _variables("WorkerFunction"), _variables("ApiFunction")
    assert worker["API_URL"] == {"GetAtt": "ApiFunctionUrl.FunctionUrl"}
    assert "WORKER_FUNCTION_NAME" not in worker and "API_URL" not in api
    name = resources["WorkerFunction"]["Properties"]["FunctionName"]["Sub"]
    assert api["WORKER_FUNCTION_NAME"] == {"Sub": name}
    may_start = [s for s in _statements(resources, "ApiRole") if s["Action"] == "lambda:InvokeFunction"]
    assert len(may_start) == 1 and may_start[0]["Resource"]["Sub"].endswith(f":function:{name}")


def test_code_and_template_use_the_same_variable_names():
    given = {*_variables("WorkerFunction"), *_variables("ApiFunction")}
    read = set(re.findall(r"""\benv\(\s*["']([A-Z_]+)["']""", CODE))
    assert read - {"AWS_REGION", "AWS_DEFAULT_REGION"} <= given  # Lambda sets these two itself
    assert {name for name in given if f'"{name}"' not in CODE} == set()


def test_agent_limits_have_the_agreed_defaults():
    parameters = load("template.yaml")["Parameters"]
    agreed = {
        "AGENT_MODE": "claude",
        "CLAUDE_MODEL_RESEARCH": "haiku",
        "CLAUDE_MODEL_DRAFT": "sonnet",
        "DRAFT_MINUTES": 30,
        "RESEARCH_MINUTES": 20,
        "MAX_SEARCHES": 5,
        "MAX_RUNS_PER_DAY": 15,
    }
    for function in ("WorkerFunction", "ApiFunction"):
        variables = _variables(function)
        assert {name: parameters[variables[name]["Ref"]]["Default"] for name in agreed} == agreed
    # E2B's free plan stops a sandbox after 60 minutes, and it lives 5 minutes longer than its run.
    assert parameters["DraftMinutes"]["MaxValue"] == parameters["ResearchMinutes"]["MaxValue"] == 55


def test_a_check_runs_every_30_minutes(resources):
    tick = resources["Tick"]["Properties"]
    assert (tick["ScheduleExpression"], tick["State"]) == ("rate(30 minutes)", "ENABLED")
    assert tick["Target"]["Input"] == '{"action":"tick"}'
    assert tick["Target"]["Arn"] == {"GetAtt": "WorkerFunction.Arn"}


# ---------- rights ----------

WORKER_SECRETS = {"openrouter_api_key", "gemini_api_key", "tavily_api_key", "e2b_api_key", "claude_code_oauth_token"}
BUFFER_SECRETS = {"buffer_api_key", "buffer_channel_id"}
API_SECRETS = {"page_passphrase_hash", "session_secret"} | BUFFER_SECRETS


def _statements(resources, role):
    return [s for p in resources[role]["Properties"]["Policies"] for s in p["PolicyDocument"]["Statement"]]


@pytest.mark.parametrize("role, allowed", [("WorkerRole", WORKER_SECRETS), ("ApiRole", API_SECRETS)])
def test_each_function_reads_only_its_own_secrets(resources, role, allowed):
    def names(values):
        return {value["Sub"].partition(":parameter/linkedin-poster/")[2] for value in values}

    reads = [s for s in _statements(resources, role) if "ssm:GetParameter" in s["Action"]]
    decrypts = [s for s in _statements(resources, role) if "kms:Decrypt" in s["Action"]]
    assert len(reads) == len(decrypts) == 1
    assert names(reads[0]["Resource"]) == allowed
    assert names(decrypts[0]["Condition"]["StringEquals"]["kms:EncryptionContext:PARAMETER_ARN"]) == allowed


def _imports(module):
    """Every module of the app that this one loads, directly or through another."""
    found, todo = set(), [module]
    while todo:
        name = todo.pop()
        path = next((p for p in (SRC / f"{name}.py", SRC / name / "__init__.py") if p.is_file()), None)
        if name in found or not path:
            continue
        found.add(name)
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                own = node.level or (node.module or "").split(".")[0] == "poster"
                parts = [part for part in (node.module or "").split(".") if part and part != "poster"]
                todo += (parts[:1] or [alias.name for alias in node.names]) if own else []
            elif isinstance(node, ast.Import):
                todo += [alias.name.split(".")[1] for alias in node.names if alias.name.startswith("poster.")]
    return found


def test_only_the_owners_click_can_post(resources):
    """The worker has neither the Buffer key nor the code that posts, and no schedule calls the function that has."""
    worker = json.dumps([resources["WorkerRole"], resources["WorkerFunction"]]).lower()
    assert "buffer" not in worker
    loaded = _imports("worker")
    assert {"worker", "store", "sources", "writer"} <= loaded  # the check itself works
    assert "buffer" not in loaded and "api" not in loaded
    targets = [r["Properties"]["Target"]["Arn"] for r in resources.values() if r["Type"] == "AWS::Scheduler::Schedule"]
    assert targets and all(target == {"GetAtt": "WorkerFunction.Arn"} for target in targets)


def test_the_function_that_posts_can_read_the_slides_and_has_time(resources):
    reads = [s for s in _statements(resources, "ApiRole") if "s3:GetObject" in s["Action"]]
    assert [s["Resource"] for s in reads] == [{"Sub": "${ImagesBucket.Arn}/*"}]
    assert resources["ApiFunction"]["Properties"]["Timeout"] >= 60


def test_guide_creates_exactly_the_secrets_the_app_reads():
    in_guide = set(re.findall(r"^ *\| `/linkedin-poster/(\w+)` \|", SETUP, re.M))
    assert in_guide == WORKER_SECRETS | API_SECRETS
    assert set(re.findall(r"""\bsecret\(\s*["'](\w+)["']""", CODE)) <= in_guide


def test_code_calls_only_the_table_actions_it_may_use(resources):
    used = set(re.findall(r"\.((?:batch_|transact_)\w+|(?:get|put|update|delete)_item|query|scan)\(", CODE))
    assert used
    needed = {"dynamodb:" + "".join(part.title() for part in name.split("_")) for name in used}
    for role in ("WorkerRole", "ApiRole"):
        allowed = {a for s in _statements(resources, role) for a in s["Action"] if a.startswith("dynamodb:")}
        assert needed <= allowed, role


# ---------- cost ----------


def test_table_reads_keep_up_with_the_page_and_stay_free(resources):
    units = resources["Table"]["Properties"]["ProvisionedThroughput"]
    assert 20 <= units["ReadCapacityUnits"] <= 25  # two open pages use about 8 a second; 25 are free
    assert 10 <= units["WriteCapacityUnits"] <= 25  # a stored agent result can take 300
    assert f"{units['ReadCapacityUnits']} read and {units['WriteCapacityUnits']} write units" in SETUP


def test_heavy_page_traffic_sends_an_email(resources):
    alarms = [r["Properties"] for r in resources.values() if r["Type"] == "AWS::CloudWatch::Alarm"]
    watching = [
        a
        for a in alarms
        if a["MetricName"] == "Invocations" and a["Dimensions"] == [{"Name": "FunctionName", "Value": {"Ref": "ApiFunction"}}]
    ]
    assert len(watching) == 1
    alarm = watching[0]
    assert (alarm["Namespace"], alarm["Statistic"], alarm["Period"]) == ("AWS/Lambda", "Sum", 300)
    assert alarm["Threshold"] == 1000
    assert alarm["AlarmActions"][0]["Sub"].endswith(":linkedin-poster-alerts")
    assert len(alarms) <= 10  # always-free allowance
    assert f"{len(alarms)} alarms" in SETUP


# ---------- the guide ----------


def test_guide_has_an_emergency_stop():
    section = SETUP.split("## Emergency stop", 1)[1].split("\n## ", 1)[0]
    assert "linkedin-poster-api" in section
    assert "**Reserve concurrency**, enter `0`" in section
    assert "**AWS_IAM**" in section  # the way out if a new account refuses the reservation


def test_guide_checks_the_claude_account_before_making_the_token():
    before, _, after = SETUP.partition("claude setup-token")
    assert after
    section = before.rsplit("\n## ", 1)[1]
    assert "work" in section and "personal" in section and "private" in section
    assert "usage credits" in SETUP.lower()


def _step(number):
    return re.search(rf"^## {number}\. .*?(?=^## )", SETUP, re.M | re.S).group()


def test_guide_keeps_a_beginner_out_of_the_work_accounts():
    assert "one private browser window" in SETUP.split("## 1. ", 1)[0]
    assert "**account ID**" in _step(6) and "advanced" in _step(6)
    for number in (8, 9):  # where the first stack and the secrets are made
        assert "account ID at the top right is the one from step 6" in _step(number)
    assert "personal** Google account" in _step(1)
    assert "claude.ai/settings/claude-code" in _step(3)


def test_the_order_is_local_run_then_claude_check_then_deploy():
    readme = (ROOT / "README.md").read_text()
    assert "run_local.py" in _step(2) and "LOCAL.md" in _step(2)
    assert "scripts/check_agent.py" in _step(5)
    assert "infra/bootstrap.yaml" in _step(8)
    assert 0 < readme.index("docs/LOCAL.md") < readme.index("scripts/check_agent.py")
    for name in ("docs/LOCAL.md", "scripts/run_local.py", "scripts/check_agent.py"):
        assert (ROOT / name).exists()


def test_git_ignores_the_folder_with_local_keys():
    assert ".local/" in (ROOT / ".gitignore").read_text().splitlines()


def test_guide_prepares_a_public_repository():
    step = _step(7)
    assert "public" in step and "must be **private**" not in SETUP
    for private in ("keys", "passphrase", "address of your page", "AWS account ID", "`.env`", "`.local/`", "employer"):
        assert private in step, private
    assert "**Require approval for all external contributors**" in step
    assert "**Block force pushes**" in step and "**Restrict deletions**" in step
    assert "| Secret | `AWS_DEPLOY_ROLE_ARN` |" in _step(10) and "| Variable | `AWS_REGION` |" in _step(10)
    assert "**Outputs**" in _section("11. First deploy and first run") and "`PageUrl`" in _section("11. First deploy and first run")
    assert 0 < step.index("git config user.email") < step.index("git add") < step.index("git status\n") < step.index("git commit")


def test_guide_does_not_say_that_a_deploy_loads_a_changed_secret():
    row = next(line for line in SETUP.splitlines() if line.startswith("| You changed a secret"))
    for text in (_section("Once a year: renew the Claude token"), _section("Once a year: renew the Buffer key"), row):
        assert "Wait 5 minutes" in text
        assert "workflow" not in text


def _section(title):
    return SETUP.split(f"\n## {title}\n", 1)[1].split("\n## ", 1)[0]


def test_guide_connects_the_personal_profile_with_a_key_that_can_post_slides():
    section = _section("Connect LinkedIn")
    assert "your own profile, not a company page" in section and "work LinkedIn" in section
    assert set(re.findall(r"`(\w+:\w+)`", section)) == {"posts:read", "posts:write", "account:read", "assets:write"}
    assert "**1 year**" in section  # Buffer suggests 30 days
    assert "first real test" in section
    assert BUFFER_SECRETS == set(re.findall(r"`/linkedin-poster/(\w+)`", section))
    assert _section("Every 60 days: reconnect LinkedIn") and _section("Stop posting to LinkedIn")
    assert not BUFFER_SECRETS & set(re.findall(r"/linkedin-poster/(\w+)", _step(9)))  # the app works without them


def test_guide_switches_the_writer_on_the_page_not_with_a_deploy():
    """AgentMode says whether Claude is possible. Who writes is chosen on the page."""
    pause = next(line for line in _section("Pause").splitlines() if line.startswith("- **Claude and E2B:**"))
    stop, switch = _section("Stop Claude and E2B"), "set **Writer** to **Free models**"
    assert switch in pause and "samconfig" not in pause
    assert 0 < stop.index(switch) < stop.index("AgentMode=free")
    assert "without a deploy" in _section("11. First deploy and first run")
    assert "not what is used" in load("template.yaml")["Parameters"]["AgentMode"]["Description"]


def test_guide_uses_the_names_that_are_on_the_page():
    page = (SRC / "web/index.html").read_text()
    for name in ("Topics", "Drafts", "My topics", "Search now", "Writer", "Claude", "Free models", "How this was made",
                 "Writing prompt", "Post to LinkedIn", "I posted it", "It was posted", "It was not"):  # fmt: skip
        assert f"**{name}**" in SETUP, name
        assert re.search(rf"""["'>]{re.escape(name)}["'<]""", page), name


def test_links_inside_the_guide_work():
    titles = re.findall(r"^#+ (.+)$", SETUP, re.M)
    anchors = {re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-") for title in titles}
    links = set(re.findall(r"\]\(#([^)]+)\)", SETUP))
    assert links and links <= anchors
    cited = {int(number) for number in re.findall(r"\[(\d+)\](?!\()", SETUP)}
    listed = [int(number) for number in re.findall(r"^(\d+)\. <https", SETUP.rsplit("\nSources:\n", 1)[1], re.M)]
    assert listed == list(range(1, len(listed) + 1)) and cited == set(listed)


def test_guide_says_how_to_get_uv_before_using_it():
    assert "https://docs.astral.sh/uv/getting-started/installation/" in SETUP.split("uv run", 1)[0]


# ---------- the smoke test ----------


class _Page(BaseHTTPRequestHandler):
    """Serves the real page and API code the way a function URL does."""

    def do_GET(self):
        self._answer()

    def do_POST(self):
        self._answer(self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode())

    def _answer(self, body=""):
        from poster import api

        context = {"http": {"method": self.command, "path": self.path, "sourceIp": "127.0.0.1"}}
        event = {"version": "2.0", "rawPath": self.path, "headers": {}, "cookies": [], "requestContext": context, "body": body}
        answer = api.handler(event, None)
        body = answer.get("body", "").encode()
        if answer.get("isBase64Encoded"):
            body = base64.b64decode(body)
        status = answer["statusCode"]
        if self.path == self.server.open_path:
            status = 200
        self.server.encodings.append(answer["headers"].get("Content-Encoding"))
        self.send_response(status)
        for name, value in answer["headers"].items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.mark.parametrize("open_path", [None, "/api/topics", "/api/agent/result"])
def test_smoke_test_reads_the_gzipped_page_and_checks_the_login(monkeypatch, open_path):
    monkeypatch.setenv("SECRET_SESSION_SECRET", "x" * 64)
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Page)
    server.open_path, server.encodings = open_path, []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/"
        result = subprocess.run([ROOT / "infra/smoke_test.sh", url], capture_output=True, text=True, timeout=60)
    finally:
        server.shutdown()
        server.server_close()
    assert server.encodings[0] == "gzip"
    if open_path:
        assert result.returncode == 1 and "expected 401" in result.stdout
    else:
        assert result.returncode == 0, result.stdout + result.stderr


# ---------- no silent skips in CI ----------


@pytest.mark.parametrize(
    "body",
    [
        "import pytest\npytest.importorskip('no_such_package')\ndef test_a(): pass\n",
        "import pytest\n@pytest.fixture\ndef chrome(): pytest.skip('no Chrome')\ndef test_a(chrome): pass\n",
    ],
    ids=["missing-package", "missing-chrome"],
)
def test_ci_fails_when_a_test_is_skipped(tmp_path, body):
    steps = load(".github/workflows/ci.yml")["jobs"]["check"]["steps"]
    command = next(s["run"] for s in steps if s.get("name") == "Tests").split()
    assert command[:3] == ["python", "-m", "pytest"]
    (tmp_path / "test_sample.py").write_text("def test_ok(): pass\n")
    (tmp_path / "test_skipped.py").write_text(body)
    run = [sys.executable, *command[1:], "-p", "no:cacheprovider", "--rootdir", str(tmp_path), str(tmp_path)]
    result = subprocess.run(run, cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "not allowed in CI" in result.stdout


def test_ci_installs_the_browser_driver():
    assert re.search(r'^  "playwright==[\d.]+",$', (ROOT / "pyproject.toml").read_text(), re.M)


def test_both_deploy_roles_may_expand_the_sam_template():
    """AWS checks this for the role that CloudFormation uses too. Without it the very first deploy fails."""
    text = (ROOT / "infra" / "bootstrap.yaml").read_text()
    for start, end in (("  DeployRole:\n", "  CloudFormationRole:\n"), ("  CloudFormationRole:\n", "  AppBoundary:\n")):
        role = text[text.index(start):text.index(end)]
        assert "Action: cloudformation:CreateChangeSet" in role and "aws:transform/Serverless-2016-10-31" in role
