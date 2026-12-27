"""The files a stranger starts from agree with each other: the compose file and the hll both run the *published image*, building from source is an explicit
override, and CI builds that image and pushes it to GHCR (DESIGN-extract.md)."""
import json
import re
from pathlib import Path

import pytest
import yaml
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

HERE = Path(__file__).resolve()
IMAGE = "ghcr.io/travisboettcher/pip-world:latest"
WORKFLOWS = ("ci.yml", "image.yml", "mutation.yml", "gate3.yml")


def find_root() -> Path | None:
    for p in HERE.parents:
        for base in (p / "public", p):
            if (base / "docker-compose.yml").is_file() and (base / "pip-world.hll").is_file():
                return base
    return None


ROOT = find_root()
pytestmark = pytest.mark.skipif(ROOT is None, reason="the public files are not part of this checkout")


def load(rel: str) -> dict:
    return yaml.safe_load((ROOT / rel).read_text())


def workflow(name: str) -> dict:
    wf = load(f".github/workflows/{name}")
    wf["on"] = wf.pop(True, wf.get("on"))             # YAML 1.1 reads a bare `on` as true
    return wf


def steps(wf: dict, job: str) -> list[dict]:
    return wf["jobs"][job]["steps"]


def test_the_default_compose_runs_the_published_image_and_does_not_build():
    svc = load("docker-compose.yml")["services"]["pip-world"]
    assert svc["image"] == IMAGE and "build" not in svc
    assert svc["ports"] == ["127.0.0.1:8000:8000"]


def test_the_hll_names_the_same_image():
    hll = (ROOT / "pip-world.hll").read_text()
    assert re.findall(r'^\s*image\s+"([^"]+)"', hll, re.M) == [IMAGE] and "build" not in re.sub(r"#.*", "", hll)


def test_building_from_source_is_an_explicit_override_of_the_same_service():
    override = load("docker-compose.build.yml")
    assert override == {"services": {"pip-world": {"build": "."}, "pip-runner": {"build": "."}}}


def test_the_module_runner_has_no_network_and_shares_only_its_socket():
    services = load("docker-compose.yml")["services"]
    runner, engine = services["pip-runner"], services["pip-world"]
    assert runner["image"] == IMAGE and runner["command"] == ["python", "-m", "app.runner_service"]
    assert runner["network_mode"] == "none" and "ports" not in runner and runner["read_only"] is True and runner["cap_drop"] == ["ALL"]
    assert runner["user"] == "65534:65534" and runner["volumes"] == ["pip-runner-socket:/run/pip-runner"]
    assert "pip-runner-socket:/run/pip-runner" in engine["volumes"]


def test_the_readme_starts_from_the_image_and_says_how_to_build_instead():
    readme = (ROOT / "README.md").read_text()
    quick = readme.split("## Quick start")[1].split("```sh")[1].split("```")[0]            # the commands a newcomer copies
    assert "docker compose up -d" in quick and "--build" not in quick
    assert "docker-compose.build.yml" in readme and "hllc build pip-world.hll --out docker-compose.yml" in readme
    assert IMAGE.rsplit(":", 1)[0] in readme


def test_ci_runs_the_tests_on_pushes_and_pull_requests_and_proves_the_image_builds():
    wf = workflow("ci.yml")
    assert set(wf["on"]) >= {"push", "pull_request"}
    matrix = wf["jobs"]["test"]["strategy"]["matrix"]["tz"]
    assert len(matrix) >= 5 and "UTC" in matrix and wf["jobs"]["test"]["env"]["TZ"] == "${{ matrix.tz }}"     # the suite runs under several local clocks
    run = " ".join(s.get("run", "") for s in steps(wf, "test"))
    assert "pytest" in run and "-r requirements-dev.lock" in run                       # the pinned set, the same every run
    build = steps(wf, "image")
    push = [s for s in build if str(s.get("uses", "")).startswith("docker/build-push-action")]
    assert push and push[0]["with"]["push"] is False                                  # CI only proves it builds


def test_the_image_workflow_pushes_to_ghcr_on_main_and_on_version_tags():
    wf = workflow("image.yml")
    assert wf["on"]["push"]["branches"] == ["main"] and wf["on"]["push"]["tags"] == ["v*"]
    assert "pytest" in " ".join(s.get("run", "") for s in steps(wf, "test"))             # the tests gate the push
    job = wf["jobs"]["publish"]
    assert job["needs"] == ["test", "gate3"] and job["permissions"] == {"contents": "read", "packages": "write"}
    uses = [str(s.get("uses", "")) for s in job["steps"]]
    assert any(u.startswith("docker/login-action") for u in uses) and any(u.startswith("docker/build-push-action") for u in uses)
    login = next(s for s in job["steps"] if str(s.get("uses", "")).startswith("docker/login-action"))
    assert login["with"]["registry"] == "ghcr.io" and login["with"]["password"] == "${{ secrets.GITHUB_TOKEN }}"
    meta = next(s for s in job["steps"] if str(s.get("uses", "")).startswith("docker/metadata-action"))
    assert meta["with"]["images"] == "ghcr.io/${{ github.repository }}"
    assert "type=raw,value=latest,enable={{is_default_branch}}" in meta["with"]["tags"] and "type=semver,pattern={{version}}" in meta["with"]["tags"]
    push = next(s for s in job["steps"] if str(s.get("uses", "")).startswith("docker/build-push-action"))
    assert push["with"]["push"] is True and push["with"]["platforms"] == "linux/amd64"


def pinned(lock: str) -> dict:
    """A lockfile's packages: name -> version (uv pip compile's output, hashes and markers aside)."""
    out = {}
    for line in (ROOT / lock).read_text().splitlines():
        if m := re.match(r"^([A-Za-z0-9][\w.-]*)(\[[^\]]*\])?==([^\s;\\]+)", line):
            out[canonicalize_name(m.group(1))] = m.group(3)
    return out


def wanted(source: str) -> list[Requirement]:
    """What a hand-edited requirements file asks for, following `-r` includes."""
    reqs = []
    for line in (ROOT / source).read_text().splitlines():
        line = line.split("#")[0].strip()
        if line.startswith("-r "):
            reqs += wanted(line[3:].strip())
        elif line:
            reqs.append(Requirement(line))
    return reqs


@pytest.mark.parametrize("source,lock", [("requirements.txt", "requirements.lock"), ("requirements-dev.txt", "requirements-dev.lock")])
def test_each_lock_pins_everything_its_source_asks_for(source, lock):
    """A dependency added to a source but not locked would never be installed (the image and CI install from the locks)."""
    locked = pinned(lock)
    assert locked and (ROOT / lock).read_text().count("--hash=sha256:") >= len(locked)
    for req in wanted(source):
        name = canonicalize_name(req.name)
        assert name in locked, f"{req.name} is in {source} but not in {lock}: regenerate it (see the top of {lock})"
        assert req.specifier.contains(locked[name], prereleases=True), f"{lock} pins {req.name}=={locked[name]}, outside {req}"


def test_the_image_and_every_workflow_install_from_the_hashed_locks():
    assert re.search(r"^RUN pip install --no-cache-dir --require-hashes -r requirements\.lock$", (ROOT / "Dockerfile").read_text(), re.M)
    assert "requirements.lock" in {ln[1:] for ln in (ROOT / ".dockerignore").read_text().splitlines() if ln.startswith("!")}
    for name in WORKFLOWS:
        for job, spec in workflow(name)["jobs"].items():
            for s in spec.get("steps", []):
                if "pip install" in s.get("run", ""):
                    assert "requirements.txt" not in s["run"] and "requirements-dev.txt" not in s["run"], (name, job, s["run"])


def test_ci_lints_scans_and_audits_every_change():
    """Gate 0 and the Gate 1 audit (docs/AUDIT-test-lattice.md): the same hooks as pre-commit, types, SAST, the dependencies' known
    vulnerabilities, secrets in the whole history, and the built image's fixable HIGH/CRITICAL findings, each failing the run."""
    jobs = workflow("ci.yml")["jobs"]
    run = lambda job: " ".join(s.get("run", "") for s in jobs[job]["steps"])          # noqa: E731
    assert "pre-commit run --all-files" in run("lint") and re.search(r"\bmypy\b", run("lint"))
    assert "semgrep scan" in run("sast") and "--error" in run("sast") and "p/python" in run("sast")
    assert "pip-audit" in run("audit") and "-r requirements.lock" in run("audit") and "-r requirements-dev.lock" in run("audit")
    secrets = next(s for s in jobs["secrets"]["steps"] if "gitleaks" in s.get("run", ""))
    assert " git " in secrets["run"] and any(s.get("with", {}).get("fetch-depth") == 0 for s in jobs["secrets"]["steps"])   # all of history
    trivy = next(s["run"] for s in jobs["image"]["steps"] if "trivy" in s.get("run", ""))
    assert "--exit-code 1" in trivy and "--severity HIGH,CRITICAL" in trivy and "--ignore-unfixed" in trivy
    build = next(s for s in jobs["image"]["steps"] if str(s.get("uses", "")).startswith("docker/build-push-action"))
    assert build["with"]["load"] is True and build["with"]["tags"] in trivy                       # it scans the image just built


def test_mutation_testing_runs_nightly_on_what_changed_and_is_gated():
    """The 95% mutation gate (CLAUDE.md) in CI: too slow for every PR, so nightly and on demand, on GitHub's runners (never the
    shared host), scoped to the engine modules changed since the last run, with mutmut's workers capped."""
    wf = workflow("mutation.yml")
    on = wf.get("on", wf.get(True))                                                      # (YAML 1.1 reads a bare `on:` as true)
    assert "schedule" in on and "workflow_dispatch" in on and "push" not in on and "pull_request" not in on
    (job,) = wf["jobs"].values()
    run = " ".join(s.get("run", "") for s in job["steps"])
    assert "scripts/mutation_scope.py" in run and "--max-children" in run and "mutmut run" in run
    assert "scripts/mutation-gate.sh" in run and "-r requirements-dev.lock" in run
    assert any(s.get("with", {}).get("fetch-depth") == 0 for s in job["steps"])            # the history it scopes by


def test_dependabot_watches_pip_the_actions_and_the_image():
    updates = {u["package-ecosystem"]: u for u in load(".github/dependabot.yml")["updates"]}
    assert set(updates) == {"pip", "github-actions", "docker"} and all(u["directory"] == "/" for u in updates.values())


def test_every_action_is_pinned_to_a_major_version():
    for name in WORKFLOWS:
        for job in workflow(name)["jobs"].values():
            for s in job.get("steps", []):
                if "uses" in s:
                    assert re.fullmatch(r"[\w./-]+@v\d+", s["uses"]), s["uses"]


def test_the_new_repo_ignores_secrets_and_builds_from_only_what_the_dockerfile_copies():
    ignored = (ROOT / ".gitignore").read_text().splitlines()
    assert {".env", ".venv/", "mutants/", "__pycache__/"} <= set(ignored)
    dockerfile = next((p / "Dockerfile" for p in (ROOT, ROOT.parent / "brain", ROOT.parent) if (p / "Dockerfile").is_file()), None)
    copied = {m.group(1).rstrip("/").split("/")[0] for m in re.finditer(r"^COPY\s+(\S+)\s", dockerfile.read_text(), re.M)}
    allowed = {ln[1:].rstrip("/") for ln in (ROOT / ".dockerignore").read_text().splitlines() if ln.startswith("!")}
    assert copied <= allowed and (ROOT / ".dockerignore").read_text().splitlines().count("*") == 1      # everything else is left out
    assert "Dockerfile" in allowed


def test_the_new_repos_claude_md_assumes_nothing_about_the_homelab_layout():
    text = (ROOT / "CLAUDE.md").read_text()
    for needle in ("../", "brain/", "cd brain", "agent_world.hll", "homelab"):
        assert needle not in text, needle
    assert "pip-world.hll" in text and "docs/DESIGN-" in text


def test_nothing_in_the_public_files_still_carries_the_old_name():
    for rel in ("docker-compose.yml", "docker-compose.build.yml", "pip-world.hll", "README.md", "CLAUDE.md", ".github/workflows/image.yml", ".github/workflows/ci.yml"):
        assert "agent-world" not in (ROOT / rel).read_text(), rel
    assert not (ROOT / "agent-world.hll").exists()


def test_the_image_is_checked_every_two_seconds_while_it_starts_so_a_proxy_picks_it_up_at_once():
    """Docker's first probe otherwise waits a whole interval, and a proxy that only routes to healthy containers answers 404 for that long."""
    line = next(l for l in (ROOT / "Dockerfile").read_text().splitlines() if l.startswith("HEALTHCHECK"))
    opts = dict(re.findall(r"--([a-z-]+)=(\S+)", line))
    assert opts["start-interval"] == "2s" and opts["start-period"] == "30s" and opts["interval"] == "30s"


def test_the_image_carries_the_standard_library_compiled_for_the_sandbox():
    """Each module hook is a fresh interpreter in a read-only container: what isn't compiled in the image is compiled again every time."""
    lines = (ROOT / "Dockerfile").read_text().splitlines()
    step = next(i for i, l in enumerate(lines) if l.startswith("RUN python -m compileall"))
    assert 'sysconfig.get_path("stdlib")' in lines[step] and step < lines.index("USER agent")


def test_ci_runs_the_built_image_as_a_stack_and_tests_and_scans_it():
    """Gate 2 (docs/AUDIT-test-lattice.md): the image CI builds, started as it ships, then the service tests and ZAP's baseline scan of
    the owner's and the public view, and the stack always taken down."""
    job = workflow("ci.yml")["jobs"]["service"]
    build = next(s for s in job["steps"] if str(s.get("uses", "")).startswith("docker/build-push-action"))
    assert build["with"]["load"] is True and build["with"]["push"] is False and build["with"]["tags"] == job["env"]["PIPCI_IMAGE"]
    runs = [s.get("run", "") for s in job["steps"]]
    up = next(i for i, r in enumerate(runs) if "-f ci/compose.yml up --wait" in r)
    tests = next(i for i, r in enumerate(runs) if "pytest" in r and "-m service" in r)
    scans = [r for r in runs if "ci/zap-baseline.sh" in r]
    assert up < tests and job["env"]["PIPCI_URL"].startswith("http://127.0.0.1:")
    assert any("http://engine:8000/" in r for r in scans) and any("http://public.pipci.test:8000/" in r for r in scans)
    down = job["steps"][-1]
    assert "-f ci/compose.yml down -v" in down["run"] and down["if"] == "always()"
    assert all(" -p pipci " in r for r in runs if "ci/compose.yml" in r)            # one project name, nothing shared with a deployment


def test_the_ci_stack_runs_the_sandbox_as_shipped_and_names_nothing_on_the_host():
    ci, shipped = load("ci/compose.yml"), load("docker-compose.yml")["services"]
    engine, runner = ci["services"]["engine"], ci["services"]["runner"]
    for key in ("command", "network_mode", "read_only", "tmpfs", "cap_drop", "security_opt", "pids_limit", "mem_limit", "cpus", "user"):
        assert runner[key] == shipped["pip-runner"][key], key
    assert engine["image"] == runner["image"] and engine["environment"]["LLM_BACKEND"] == "fake"
    socket_volume = next(v.split(":")[0] for v in runner["volumes"] if v.endswith(":/run/pip-runner"))
    assert f"{socket_volume}:/run/pip-runner" in engine["volumes"]
    assert engine["environment"]["MODULE_RUNNER"] == "unix:///run/pip-runner/runner.sock"
    assert all(p.startswith("127.0.0.1:") for p in engine["ports"])
    assert not any("container_name" in s for s in ci["services"].values())
    assert not set(ci["volumes"]) & set(load("docker-compose.yml")["volumes"])
    assert "public.pipci.test" in engine["networks"]["default"]["aliases"] and engine["environment"]["PUBLIC_HOSTS"] == "public.pipci.test"


def test_a_release_is_published_only_after_gate_3_passes_and_main_does_not_wait_for_it():
    """Gate 3 (docs/AUDIT-test-lattice.md) is pre-production: a v* tag's image is published only once Gate 3 passed on it; main's
    :latest publishes once the tests pass (Gate 2 in CI covers every change)."""
    jobs = workflow("image.yml")["jobs"]
    gate3, publish = jobs["gate3"], jobs["publish"]
    assert gate3["uses"] == "./.github/workflows/gate3.yml" and gate3["if"] == "startsWith(github.ref, 'refs/tags/v')"
    cond = " ".join(publish["if"].split())
    assert "needs.test.result == 'success'" in cond and "!cancelled()" in cond
    assert "needs.gate3.result == 'success'" in cond                                   # a tag: Gate 3 passed
    assert "needs.gate3.result == 'skipped' && !startsWith(github.ref, 'refs/tags/')" in cond    # skipped only counts off a tag
    assert "failure" not in cond and "always()" not in cond


def test_gate_3_runs_nightly_on_demand_and_for_a_release_within_its_budget():
    wf = workflow("gate3.yml")
    assert {"schedule", "workflow_dispatch", "workflow_call"} <= set(wf["on"]) and "push" not in wf["on"]
    (job,) = wf["jobs"].values()
    assert job["timeout-minutes"] <= 30 and job["env"]["PIPCI_IMAGE"] == "pip-world:ci"
    build = next(s for s in job["steps"] if str(s.get("uses", "")).startswith("docker/build-push-action"))
    assert build["with"]["load"] is True and build["with"]["push"] is False and build["with"]["tags"] == job["env"]["PIPCI_IMAGE"]
    runs = [s.get("run", "") for s in job["steps"]]
    compose = job["env"]["COMPOSE"]
    assert compose == "docker compose -p pipci3 -f ci/compose.yml -f ci/compose.gate3.yml"       # its own project: nothing shared
    order = [next(i for i, r in enumerate(runs) if needle in r) for needle in
             ("$COMPOSE up --wait", "ci/gate3-tests.sh", "ci/zap-full-scan.sh", "ci/k6-load.sh", "$COMPOSE logs")]
    assert order == sorted(order), order                                                 # the stack, then each cell, then the logs
    verify = next(s for s in job["steps"] if s.get("env", {}).get("GATE3_MARK") == "verify")
    assert job["steps"].index(verify) > order[-1] and verify["run"] == "ci/gate3-tests.sh" and verify["if"] == "${{ !cancelled() }}"
    scans = " ".join(r for r in runs if "ci/zap-full-scan.sh" in r)
    assert "http://engine:8000/" in scans and "http://public.pipci.test:8000/" in scans
    upload = next(s for s in job["steps"] if str(s.get("uses", "")).startswith("actions/upload-artifact"))
    assert "gate3-reports/" in upload["with"]["path"] and upload["if"] == "${{ !cancelled() }}"
    down = job["steps"][-1]
    assert down["run"] == "$COMPOSE down -v" and down["if"] == "always()"


def test_the_gate_3_stack_adds_the_second_world_with_json_logs_and_names_nothing_on_the_host():
    base, extra = load("ci/compose.yml"), load("ci/compose.gate3.yml")
    ashfall, engine = extra["services"]["ashfall-engine"], base["services"]["engine"]
    assert extra["services"]["engine"]["environment"]["LOG_FORMAT"] == "json" and ashfall["environment"]["LOG_FORMAT"] == "json"
    assert ashfall["image"] == engine["image"] and ashfall["environment"]["WORLD_PACK"] == "/srv/worlds/ashfall"
    first = {**engine["environment"], **extra["services"]["engine"]["environment"]}
    assert {k: v for k, v in ashfall["environment"].items() if k not in ("WORLD_PACK", "PUBLIC_HOSTS")} == \
        {k: v for k, v in first.items() if k != "PUBLIC_HOSTS"}                                   # paced and sealed off as the first
    assert "runner-socket:/run/pip-runner" in ashfall["volumes"]                                  # the one sandbox, as deployed
    assert all(p.startswith("127.0.0.1:") for p in ashfall["ports"]) and "container_name" not in ashfall
    assert ashfall["environment"]["PUBLIC_HOSTS"] in ashfall["networks"]["default"]["aliases"]
    assert not set(extra["volumes"]) & set(load("docker-compose.yml")["volumes"])


def test_lighthouse_audits_the_owner_and_the_public_page_at_gate_2_and_asserts_its_budgets():
    """Gate 2's Lighthouse CI (docs/AUDIT-test-lattice.md): in the service job, on the stack it already runs, failing on a missed budget."""
    job = workflow("ci.yml")["jobs"]["service"]
    runs = [s.get("run", "") for s in job["steps"]]
    lh = next(i for i, r in enumerate(runs) if "ci/lighthouse.sh" in r)
    up = next(i for i, r in enumerate(runs) if "-f ci/compose.yml up --wait" in r)
    assert up < lh < len(runs) - 1
    assert "patrickhulce/lhci-client:" in (ROOT / "ci/lighthouse.sh").read_text()
    rc = json.loads((ROOT / "ci/lighthouserc.json").read_text())["ci"]
    assert set(rc["collect"]["url"]) == {"http://engine:8000/ui/", "http://public.pipci.test:8000/ui/"}
    matrix = rc["assert"]["assertMatrix"]
    assert {m["matchingUrlPattern"] for m in matrix} == {"^http://engine:8000/", r"^http://public\.pipci\.test:8000/"}
    for m in matrix:                                                                               # each page, every category
        budgets = m["assertions"]
        assert {f"categories:{c}" for c in ("accessibility", "performance", "best-practices", "seo")} <= set(budgets)
        assert all(level == "error" for level, _ in budgets.values())                             # asserted, not only reported
        assert budgets["categories:accessibility"][1]["minScore"] >= 0.9
