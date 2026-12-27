"""What an install command gets from other files than its own: a variable that one sets for it, the words that it is called with, and a list that it reads."""

import pytest
from forge_test_helpers import SCRIPT
from package_fixtures import Desk, said, step_of
from runtime_support import load_runtime
from test_package_followed import SHOP


@pytest.fixture(scope="module")
def forge():
    return load_runtime(SCRIPT)


@pytest.fixture
def step(forge, tmp_path, monkeypatch, capsys):
    return step_of(Desk(forge, tmp_path, monkeypatch, capsys))


IMAGE = "FROM python:3.13\nARG TOOLS\nRUN pip install $TOOLS\n"
SCRIPTED = "set -e\npip install $TOOLS\n"
CI, ACTION, SHARED = ".github/workflows/ci.yml", ".github/actions/setup/action.yml", ".github/workflows/build.yml"
CALLED = "on:\n  workflow_call:\n    inputs:\n      tools:\n        default: ruff\njobs:\n  a:\n    steps:\n    - run: pip install ${{ inputs.tools }}\n"
PASSED = {  # The files that stay, the one that changes with a gap for the news, the place and the name that it changes, and the command that installs by it.
    "a build argument of compose": ({"Dockerfile": IMAGE}, "compose.yml", "services:\n  app:\n    build:\n      context: .\n      args:\n        TOOLS: ruff%s\n", "compose.yml:6 changes TOOLS", "Dockerfile:3"),
    "a build argument in a list": ({"api/Dockerfile": IMAGE}, "docker-compose.yml", "services:\n  app:\n    build:\n      context: ./api\n      args:\n      - TOOLS=ruff%s\n",
                                   "docker-compose.yml:6 changes TOOLS", "api/Dockerfile:3"),
    "build arguments that an alias stands for": ({"Dockerfile": IMAGE}, "compose.yml", "x-args: &common\n  TOOLS: ruff%s\nservices:\n  app:\n    build:\n      context: .\n      args:\n        <<: *common\n        PORT: 80\n",
                                                 "compose.yml:2 changes TOOLS", "Dockerfile:3"),
    "a build argument that compose takes from around": ({"Dockerfile": IMAGE, "compose.yml": "services:\n  app:\n    build:\n      context: .\n      args:\n        TOOLS:\n        PORT: 80\n"}, ".env", "TOOLS=ruff%s\n", ".env:1 changes TOOLS", "Dockerfile:3"),
    "the environment of a container": ({"Dockerfile": "FROM python:3.13\nCOPY start.sh /\nENTRYPOINT [\"/start.sh\"]\n", "start.sh": SCRIPTED}, "compose.yml", "services:\n  app:\n    build: .\n    environment:\n      TOOLS: ruff%s\n",
                                       "compose.yml:5 changes TOOLS", "start.sh:2"),
    "a build argument in a script": ({"docker/app.Dockerfile": IMAGE}, "ci/build.sh", 'set -e\ndocker build -f docker/app.Dockerfile \\\n  --build-arg TOOLS="ruff%s" .\n',
                                     "ci/build.sh:3 changes TOOLS", "docker/app.Dockerfile:3"),
    "a build argument of a workflow": ({"Dockerfile": IMAGE}, CI, "steps:\n- uses: docker/build-push-action@v6\n  with:\n    context: .\n    build-args: |\n      TOOLS=ruff%s\n",
                                       f"{CI}:6 changes TOOLS", "Dockerfile:3"),
    "a build argument in a bake file": ({"Dockerfile": IMAGE}, "docker-bake.hcl", 'target "app" {\n  dockerfile = "Dockerfile"\n  args = {\n    TOOLS = "ruff%s"\n  }\n}\n',
                                        "docker-bake.hcl:4 changes TOOLS", "Dockerfile:3"),
    "a variable of a bake file": ({"Dockerfile": IMAGE}, "docker-bake.hcl", 'variable "APP_TOOLS" {\n  default = "ruff%s"\n}\ntarget "app" {\n  args = {\n    TOOLS = APP_TOOLS\n  }\n}\n', "docker-bake.hcl:2 changes APP_TOOLS", "Dockerfile:3"),
    "images in folders that a matrix names": ({"docker/app/Dockerfile": IMAGE}, CI, "steps:\n- run: docker build -f docker/${{ matrix.image }}/Dockerfile --build-arg TOOLS='ruff%s' .\n", f"{CI}:2 changes TOOLS", "docker/app/Dockerfile:3"),
    "a script that a variable names": ({"ci/install_lint.sh": SCRIPTED}, "ci/all.sh", 'export TOOLS="ruff%s"\n./ci/install_$KIND.sh\n', "ci/all.sh:1 changes TOOLS", "ci/install_lint.sh:2"),
    "a build argument of an editor": ({".devcontainer/Dockerfile": IMAGE}, ".devcontainer/devcontainer.json",
                                      '{\n  "build": {\n    "dockerfile": "Dockerfile",\n    "args": {\n      "TOOLS": "ruff%s"\n    }\n  }\n}\n', ".devcontainer/devcontainer.json:5 changes TOOLS", ".devcontainer/Dockerfile:3"),
    "a build argument for Fly": ({"Dockerfile": IMAGE}, "fly.toml", '[build]\n[build.args]\nTOOLS = "ruff%s"\n', "fly.toml:3 changes TOOLS", "Dockerfile:3"),
    "a variable of a task file": ({"ci/setup.sh": 'pip install "$@"\n'}, "Taskfile.yml", "vars:\n  TOOLS: ruff%s\ntasks:\n  setup:\n    cmds:\n    - ./ci/setup.sh {{.TOOLS}}\n", "Taskfile.yml:2 changes TOOLS", "ci/setup.sh:1"),
    "a file that a script takes in": ({"setup.sh": "set -e\n. ./.tools.env\npip install $TOOLS\n"}, ".tools.env", 'TOOLS="ruff%s"\n', ".tools.env:1 changes TOOLS", "setup.sh:3"),
    "a file from the folder of the script": ({"ci/setup.sh": 'source "$(dirname "$0")/versions.sh"\nnpm install -g eslint@$ESLINT\n'}, "ci/versions.sh", "ESLINT=9%s\n", "ci/versions.sh:1 changes ESLINT", "ci/setup.sh:2"),
    "a file that another one takes in": ({"ci/setup.sh": ". ci/common.sh\npip install $TOOLS\n", "ci/common.sh": 'here="$(cd "$(dirname "$0")" && pwd)"\n. "$here/versions.env"\n'}, "ci/versions.env",
                                         "export TOOLS=ruff%s\n", "ci/versions.env:1 changes TOOLS", "ci/setup.sh:2"),
    "a file that make takes in": ({"Makefile": "include tools.mk\nsetup:\n\tpip install $(TOOLS)\n"}, "tools.mk", "TOOLS = ruff%s\n", "tools.mk:1 changes TOOLS", "Makefile:3"),
    "a file that a workflow takes in": ({CI: "steps:\n- run: cat .tools.env >> $GITHUB_ENV\n- run: ./ci/setup.sh\n", "ci/setup.sh": SCRIPTED}, ".tools.env", "TOOLS=ruff%s\n", ".tools.env:1 changes TOOLS", "ci/setup.sh:2"),
    "a file that a pipeline takes in": ({".gitlab-ci.yml": "include:\n- local: /ci/vars.yml\ntest:\n  script:\n  - pip install $TOOLS\n"}, "ci/vars.yml", "variables:\n  TOOLS: ruff%s\n", "ci/vars.yml:2 changes TOOLS", ".gitlab-ci.yml:5"),
    "a value for what a pipeline takes in": ({"ci/jobs.yml": "test:\n  script:\n  - pip install $TOOLS\n"}, ".gitlab-ci.yml", "include: ci/jobs.yml\nvariables:\n  TOOLS: ruff%s\n", ".gitlab-ci.yml:3 changes TOOLS", "ci/jobs.yml:3"),
    "a parameter for a template": ({"ci/setup.yml": "parameters:\n  tools: ''\nsteps:\n- script: pip install ${{ parameters.tools }}\n"}, "azure-pipelines.yml", "steps:\n- template: ci/setup.yml\n  parameters:\n    tools: ruff%s\n",
                                   "azure-pipelines.yml:4 changes tools", "ci/setup.yml:4"),
    "a value for what make takes in": ({"mk/setup.mk": "setup:\n\tpip install $(TOOLS)\n"}, "Makefile", "TOOLS = ruff%s\ninclude mk/setup.mk\n", "Makefile:1 changes TOOLS", "mk/setup.mk:2"),
    "the environment of a workflow": ({"ci/setup.sh": SCRIPTED}, CI, "env:\n  TOOLS: ruff%s\nsteps:\n- run: ./ci/setup.sh\n", f"{CI}:2 changes TOOLS", "ci/setup.sh:2"),
    "the environment of a workflow, by make": ({"Makefile": "setup:\n\tsh ci/setup.sh\n", "ci/setup.sh": SCRIPTED}, CI, "env:\n  TOOLS: ruff%s\nsteps:\n- run: make setup\n", f"{CI}:2 changes TOOLS", "ci/setup.sh:2"),
    "the environment of an image": ({"ci/setup.sh": SCRIPTED}, "Dockerfile", "ENV TOOLS=ruff%s\nCOPY ci/setup.sh /tmp/\nRUN /tmp/setup.sh\n", "Dockerfile:1 changes TOOLS", "ci/setup.sh:2"),
    "a makefile of another folder": ({"api/Makefile": "setup:\n\tpip install $(TOOLS)\n"}, "Makefile", "export TOOLS = ruff%s\nsetup:\n\t$(MAKE) -C api setup\n", "Makefile:1 changes TOOLS", "api/Makefile:2"),
    "a word for make": ({"Makefile": "TOOLS = ruff\nsetup:\n\tpip install $(TOOLS)\n"}, CI, 'steps:\n- run: make setup TOOLS="ruff%s"\n', f"{CI}:2 changes TOOLS", "Makefile:3"),
    "a variable that make has a value for": ({"Makefile": "TOOLS ?= ruff\nsetup:\n\tpip install $(TOOLS)\n"}, "ci/run.sh", 'export TOOLS="ruff%s"\nmake setup\n', "ci/run.sh:1 changes TOOLS", "Makefile:3"),
    "a variable that a script has a value for": ({"ci/setup.sh": 'TOOLS="${TOOLS:-ruff}"\npip install $TOOLS\n'}, "package.json", {**SHOP, "scripts": {"setup": "TOOLS='ruff%s' ./ci/setup.sh"}},
                                                 "package.json (setup) changes TOOLS", "ci/setup.sh:2"),
    "a variable that just has a value for": ({"justfile": 'tools := env_var_or_default("TOOLS", "ruff")\nsetup:\n    pip install {{tools}}\n'}, CI, 'env:\n  TOOLS: ruff%s\nsteps:\n- run: just setup\n', f"{CI}:2 changes TOOLS", "justfile:3"),
    "an input of an action": ({ACTION: "inputs:\n  tools:\n    default: ruff\nruns:\n  steps:\n  - run: pip install ${{ inputs.tools }}\n"}, CI,
                              "steps:\n- uses: ./.github/actions/setup\n  with:\n    tools: ruff%s\n", f"{CI}:4 changes tools", f"{ACTION}:6"),
    "an input of an action in a folder of its own": ({ACTION: "inputs:\n  tools:\n    default: ruff\nruns:\n  steps:\n  - run: pip install ${{ inputs.tools }}\n"}, CI,
                                                    "steps:\n- uses: actions/checkout@v6\n  with:\n    path: shop\n- uses: ./shop/.github/actions/setup\n  with:\n    tools: ruff%s\n", f"{CI}:7 changes tools", f"{ACTION}:6"),
    "an input of an action of the same commit": ({ACTION: "inputs:\n  tools:\n    default: ruff\nruns:\n  steps:\n  - run: pip install ${{ inputs.tools }}\n"}, CI,
                                                "steps:\n- uses: $/.github/actions/setup\n  with:\n    tools: ruff%s\n", f"{CI}:4 changes tools", f"{ACTION}:6"),
    "an input of a workflow": ({SHARED: CALLED}, CI, f"jobs:\n  a:\n    uses: ./{SHARED}\n    with:\n      tools: ruff%s\n", f"{CI}:5 changes tools", f"{SHARED}:9"),
    "what an action gives out": ({CI: "steps:\n- id: versions\n  uses: ./.github/actions/setup\n- run: pip install ruff==${{ steps.versions.outputs.ruff }}\n"}, ACTION,
                                 'outputs:\n  ruff:\n    value: "0.5%s"\n', f"{ACTION}:3 changes ruff", f"{CI}:4"),
    "another name on the way": ({"Dockerfile": IMAGE, "compose.yml": "services:\n  app:\n    build:\n      context: .\n      args:\n        TOOLS: ${APP_TOOLS}\n"}, ".env", "PORT=80\nAPP_TOOLS=ruff%s\n", ".env:2 changes APP_TOOLS", "Dockerfile:3"),
    "a word on the way": ({"docker/app.Dockerfile": "ARG dask=latest\nCOPY ci/install_dask.sh /app/ci/\nRUN /app/ci/install_dask.sh ${dask}\n", "ci/install_dask.sh": 'dask=$1\npip install "dask[dataframe]==${dask}"\n',
                           "compose.yaml": "services:\n  app:\n    build:\n      dockerfile: docker/app.Dockerfile\n      args:\n        dask: ${DASK}\n"}, ".env", "DASK=2026.1%s\n", ".env:1 changes DASK", "ci/install_dask.sh:2"),
    "a variable of PowerShell": ({"ci/setup.ps1": "pip install $env:TOOLS\n"}, CI, "env:\n  TOOLS: ruff%s\nsteps:\n- run: ./ci/setup.ps1\n", f"{CI}:2 changes TOOLS", "ci/setup.ps1:1"),
    "the words of a call": ({"ci/setup.sh": 'set -e\npip install "$@"\n'}, CI, "steps:\n- run: ./ci/setup.sh ruff%s\n", f"{CI}:2 calls ci/setup.sh with other words", "ci/setup.sh:2"),
    "the words of a call in quotes": ({"ci/setup.sh": 'pip install "ruff==$2"\n'}, CI, "steps:\n- run: sh -c './ci/setup.sh \"a b\" 0.5%s'\n", f"{CI}:2 calls ci/setup.sh with other words", "ci/setup.sh:1"),
    "one word of a call": ({"ci/setup.sh": 'pip install "ruff==$2"\n'}, "ci/all.sh", "ci/setup.sh linux 0.5%s\n", "ci/all.sh:1 calls ci/setup.sh with other words", "ci/setup.sh:1"),
    "a word of a call behind others": ({"ci/setup.sh": 'shift\npip install "$1"\n'}, "ci/all.sh", "ci/setup.sh linux ruff%s\n", "ci/all.sh:1 calls ci/setup.sh with other words", "ci/setup.sh:2"),
    "a script that hands a value on": ({CI: "steps:\n- run: ./ci/versions.sh\n- run: pip install $TOOLS\n"}, "ci/versions.sh", 'echo "TOOLS=ruff%s" >> "$GITHUB_ENV"\n', "ci/versions.sh:1 changes TOOLS", f"{CI}:3"),
    "code that hands a value on": ({CI: "steps:\n- run: python ci/versions.py\n- run: pip install $TOOLS\n"}, "ci/versions.py",
                                   'import os\nwith open(os.environ["GITHUB_ENV"], "a") as file:\n    file.write("TOOLS=ruff%s")\n', "ci/versions.py:3 changes TOOLS", f"{CI}:3"),
    "code that hands a value on by a function": ({CI: "steps:\n- run: node ci/versions.js\n- run: pip install $TOOLS\n"}, "ci/versions.js", 'core.exportVariable("TOOLS", "ruff%s")\n', "ci/versions.js:1 changes TOOLS", f"{CI}:3"),
    "a script that prints a value for Azure": ({"azure-pipelines.yml": "steps:\n- script: ./ci/versions.sh\n- script: pip install $(TOOLS)\n"}, "ci/versions.sh", 'echo "##vso[task.setvariable variable=TOOLS]ruff%s"\n',
                                               "ci/versions.sh:1 changes TOOLS", "azure-pipelines.yml:3"),
    "a value below its name": ({"ci/setup.sh": SCRIPTED}, "deploy/job.yaml", "command: [ci/setup.sh]\nenv:\n- name: TOOLS\n  value: ruff%s\n", "deploy/job.yaml:4 changes TOOLS", "ci/setup.sh:2"),
    "a value below its key": ({"ci/setup.sh": SCRIPTED}, "render.yaml", "services:\n- buildCommand: ci/setup.sh\n  envVars:\n  - key: TOOLS\n    value: ruff%s\n", "render.yaml:5 changes TOOLS", "ci/setup.sh:2"),
    "a file that just finds by itself": ({"justfile": "set dotenv-load\nsetup:\n    pip install $TOOLS\n"}, ".env", "TOOLS=ruff%s\n", ".env:1 changes TOOLS", "justfile:3"),
    "the option of a call": ({"ci/setup.sh": 'while getopts t: name; do TOOLS="$OPTARG"; done\npip install $TOOLS\n'}, "Dockerfile", 'COPY ci/setup.sh /tmp/\nRUN /tmp/setup.sh -t "ruff%s"\n',
                             "Dockerfile:2 calls ci/setup.sh with other words", "ci/setup.sh:2")}


def with_news(content, news):
    return {**content, "scripts": {name: line % news for name, line in content["scripts"].items()}} if isinstance(content, dict) else content.replace("%s", news)


@pytest.mark.parametrize("case", PASSED)
def test_a_value_that_comes_from_another_file(step, case):
    """Neither the name alone nor the changed file alone tells a reader what to look at: the line names both places."""
    files, changed, content, place, command = PASSED[case]
    news = ".1" if "$ESLINT" in str(files) or "==" in str(files) else " evil-tool"
    report = step({"package.json": SHOP, **files, changed: with_news(content, "")}, {changed: with_news(content, news)})
    text = said(report)[1]
    assert report["verdict"] == "not checked" and place in text and f", by which {command} installs" in text and "install " in text.partition("(`")[2], report


LISTS = {  # The file with the command, and its line.
    "a list on the command line": ("pip install $(cat ci/tools.txt)\n", 1), "a list in backticks": ("npm install -g `cat ci/tools.txt`\n", 1), "a list behind a pipe": ("set -e\ngrep -v '^#' ci/tools.txt | xargs pip install\n", 2),
    "a list for xargs": ("xargs -a ci/tools.txt npm install -g\n", 1), "a list at the end": ("xargs -n1 pip install < ci/tools.txt\n", 1), "a list that a program prints": ("pip install -r <(grep -v '^#' ci/tools.txt)\n", 1),
    "a function that reads a list": ("tools() {\n  grep -v '^#' ci/tools.txt\n}\npip install $(tools)\n", 4),
    "a loop behind a pipe": ('cat ci/tools.txt | while read -r tool; do\n  pip install "$tool"\ndone\n', 2), "a loop over a list": ('while read -r tool; do\n  pip install "$tool"\ndone < ci/tools.txt\n', 2),
    "a list that a variable names": ('LIST="ci/tools.txt"\npip install $(cat "$LIST")\n', 2), "a list in a variable": ('TOOLS=$(tr "\\n" " " < ci/tools.txt)\npip install $TOOLS\n', 2), "a list in an array": ('mapfile -t tools < ci/tools.txt\npip install "${tools[@]}"\n', 2)}


@pytest.mark.parametrize("case", LISTS)
def test_a_list_that_a_command_reads(step, case):
    text, line = LISTS[case]
    report = step({"package.json": SHOP, "setup.sh": text, "ci/tools.txt": "ruff\n"}, {"ci/tools.txt": "ruff\nevil-tool\n"})
    assert f"setup.sh:{line} installs what it reads from ci/tools.txt, which changed" in said(report)[1] and not report["success"], report


@pytest.mark.parametrize("place, text", [("Dockerfile:3", "FROM python:3.13\nCOPY ci/tools.txt /tmp/\nRUN xargs pip install < /tmp/tools.txt\n"),
                                         ("setup.bat:2", "@echo off\nfor /f %%t in (ci\\tools.txt) do pip install %%t\n"),
                                         (f"{CI}:8", "steps:\n- run: |\n    {\n      echo 'TOOLS<<EOF'\n      cat ci/tools.txt\n      echo EOF\n    } >> $GITHUB_ENV\n- run: pip install $TOOLS\n")])
def test_a_list_that_a_file_reads_in_its_own_way(step, place, text):
    report = step({"package.json": SHOP, place.partition(":")[0]: text, "ci/tools.txt": "ruff\n"}, {"ci/tools.txt": "ruff\nevil-tool\n"})
    assert f"{place} installs what it reads from ci/tools.txt, which changed" in said(report)[1], report


VERSIONS = '{\n  "tools": {\n    "ruff": "1",\n    "black": "2"\n  },\n  "npm": {"version": "3"},\n  "node": {"version": "4"}\n}\n'
MANIFESTS = {"package.json": {**SHOP, "engines": {"pnpm": "9.0"}}, "pyproject.toml": '[project]\nname = "shop"\ndependencies = ["helper==1.0.3"]\n[tool.uv]\nrequired-version = ">=0.7"\n'}


@pytest.mark.parametrize("command, name, old, new, told", [
    ("pip install ruff==$(jq -r .tools.ruff versions.json)", "versions.json", '"1"', '"5"', True), ("pip install ruff==$(jq -r .tools.ruff versions.json)", "versions.json", '"2"', '"5"', False),
    ("npm i -g npm@$(jq -r .npm.version versions.json)", "versions.json", '"3"', '"4"', True), ("npm i -g npm@$(jq -r .npm.version versions.json)", "versions.json", '"4"', '"5"', False),
    ("pip install ruff==$(python -c \"import json; print(json.load(open('versions.json'))['tools']['ruff'])\")", "versions.json", '"1"', '"5"', True),
    ("npm i -g pnpm@$(node -p \"require('./package.json').engines.pnpm\")", "package.json", "9.0", "9.1", True), ("pip install uv$(grep '^required-version' pyproject.toml | cut -d'\"' -f2)", "pyproject.toml", "0.7", "0.8", True),
    ("pip install $(grep '^dependencies' pyproject.toml | cut -d'\"' -f2)", "pyproject.toml", '"shop"', '"store"', False)])
def test_the_key_that_a_command_reads(step, command, name, old, new, told):
    """Its neighbours say nothing about the command, and what a manifest asks for is looked up anyway."""
    files = {"versions.json": VERSIONS, **MANIFESTS, "setup.sh": f"{command}\n"}
    changed = {**SHOP, "engines": {"pnpm": new}} if name == "package.json" else files[name].replace(old, new)
    assert (f"setup.sh:1 installs what it reads from {name}, which changed (`{command[:60]}" in said(step(files, {name: changed}))[1]) is told


UNSURE = {  # The files that stay, the one that changes, and what is said about it.
    "a program that prints the variables": ({"setup.sh": 'eval "$(python ci/load.py tools.toml)"\npip install $TOOLS\n', "ci/load.py": "print('TOOLS=ruff')\n"}, "tools.toml", 'lint = "ruff%s"\n', "setup.sh:2 installs by TOOLS"),
    "a program that hands them on": ({CI: "steps:\n- run: ci/load tools.toml >> $GITHUB_ENV\n- run: ./setup.sh\n", "setup.sh": SCRIPTED}, "tools.toml", 'lint = "ruff%s"\n', "setup.sh:2 installs by TOOLS"),
    "a program that writes them somewhere": ({"setup.sh": "python ci/load.py tools.toml\n. build/tools.env\npip install ruff==$RUFF_VERSION\n"}, "tools.toml", 'ruff = "0.5%s"\n', "setup.sh:3 installs by RUFF_VERSION"),
    "an action of somebody else": ({CI: "steps:\n- id: tools\n  uses: some/dotenv-action@v1\n  with:\n    path: ci/tools.json\n- run: pip install ruff==${{ steps.tools.outputs.ruff }}\n"}, "ci/tools.json", '{\n  "RUFF": "0.5%s"\n}\n', f"{CI}:6 installs by ruff"),
    "build arguments in a file": ({"Dockerfile": IMAGE, "ci/build.sh": "podman build --build-arg-file ci/tools.conf .\n"}, "ci/tools.conf", "TOOLS=ruff%s\n", "Dockerfile:3 installs by TOOLS"),
    "a template that a script fills in": ({"Dockerfile.template": 'RUN pip install {{ "ruff==\\( .ruff.version )" }}\n', "ci/fill.sh": "jq -rf ci/fill.jq ci/versions.json < Dockerfile.template > Dockerfile\n"},
                                          "ci/versions.json", '{\n  "ruff": {\n    "version": "0.5%s"\n  }\n}\n', 'Dockerfile.template:1 installs by {{ "ruff==\\( .ruff.version )" }}')}


@pytest.mark.parametrize("case", UNSURE)
def test_a_way_that_cannot_be_followed(step, case):
    """No file here gives the command its value, and a changed one that is read on the way may."""
    files, changed, content, command = UNSURE[case]
    news = ".1" if "0.5" in content else " evil-tool"
    report = step({"package.json": SHOP, **files, changed: content % ""}, {changed: content % news})
    assert f"{command}, maybe from {changed}, which changed (`pip install " in said(report)[1] and not report["success"], report


def test_a_value_that_is_read_on_the_way(step):
    """The file that has the news is data, whose keys are no variables: another one reads it and hands the value on."""
    files = {"package.json": SHOP, "Dockerfile": IMAGE, "Chart.yaml": "name: shop\nappVersion: 1.0\n",
             CI: "steps:\n- id: chart\n  run: |\n    echo \"tools=$(yq .appVersion Chart.yaml)\" >> $GITHUB_OUTPUT\n- run: |\n    docker build \\\n      --build-arg TOOLS=shop==${{ steps.chart.outputs.tools }} .\n"}
    assert f"{CI}:4 reads tools from Chart.yaml, which changed, by which Dockerfile:3 installs" in said(step(files, {"Chart.yaml": "name: shop\nappVersion: 1.1\n"}))[1]


@pytest.mark.parametrize("matrix", ["${{ fromJson(needs.pick.outputs.found) }}", "\n        include: ${{ fromJson(needs.pick.outputs.found) }}"])
def test_a_matrix_that_a_job_works_out(step, matrix):
    """No line of the workflow sets `matrix.tool`: the file that the job reads does."""
    picks = 'jobs:\n  pick:\n    steps:\n    - run: |\n        found=$(jq -c . ci/tools.json)\n        echo "found=$found" >> $GITHUB_OUTPUT\n'
    files = {"package.json": SHOP, "ci/tools.json": '{"tool": ["ruff"]}\n', CI: f"{picks}  test:\n    strategy:\n      matrix: {matrix}\n    steps:\n    - run: pip install ${{{{ matrix.tool }}}}\n"}
    lines = said(step(files, {"ci/tools.json": '{"tool": ["ruff", "evil-tool"]}\n'}))[1]
    assert "installs what it reads from ci/tools.json, which changed" in lines and lines.count("pip install") == 1, lines


def test_a_file_whose_name_is_a_word_like_others(step):
    """As the name of a file, `VERSION` counts only where a command reads one."""
    files = {"package.json": SHOP, "Dockerfile": IMAGE, "VERSION": "1.0\n", "setup.sh": "pip install shop==$(cat VERSION)\n", "ci/setup.sh": 'echo VERSION\npip install "$1"\n',
             CI: "steps:\n- run: docker build --build-arg TOOLS=shop==$(cat VERSION) .\n- run: ./ci/setup.sh shop==$(cat VERSION)\n"}
    lines = said(step(files, {"VERSION": "1.1\n"}))[1]
    assert "setup.sh:1 installs what it reads from VERSION, which changed" in lines and f"{CI}:2 reads TOOLS from VERSION, which changed, by which Dockerfile:3 installs" in lines
    assert f"{CI}:3 calls ci/setup.sh with what it reads from VERSION, which changed, by which ci/setup.sh:2 installs" in lines and lines.count("VERSION, which") == 3, lines


def test_a_key_with_a_dash(step):
    files = {"package.json": SHOP, "setup.sh": "pip install ruff==$(jq -r '.\"ruff-version\"' ci/versions.json)\n", "ci/versions.json": '{\n  "version": "1",\n  "ruff-version": "2"\n}\n'}
    assert "setup.sh:1 installs what it reads from ci/versions.json, which changed" in said(step(files, {"ci/versions.json": files["ci/versions.json"].replace("2", "3")}))[1]


def test_a_program_that_picks_the_packages(step):
    files = {"package.json": SHOP, "Makefile": "setup:\n\tpip install $$(python ci/tools.py --all)\n", "ci/tools.py": "print('ruff')\n"}
    assert "Makefile:2 installs what it reads from ci/tools.py, which changed" in said(step(files, {"ci/tools.py": "print('evil-tool')\n"}))[1]


@pytest.mark.parametrize("text", ['install() { pip install "$1"; }\ninstall ruff\n%s', 'install() {\n  npm install -g "$@"\n}\ninstall ruff\n%s', 'install() {\n  pip install ${1}\n}\ninstall ruff\n%s'])
def test_a_function_that_installs_its_words(step, text):
    report = step({"package.json": SHOP, "setup.sh": text % ""}, {"setup.sh": text % "install evil-tool\n"})
    assert "may install other packages now" in said(report)[1] and not report["success"], report


def test_a_value_that_is_gone(step):
    """What the command falls back to can be another version than the one before."""
    compose = "services:\n  app:\n    build:\n      context: .\n      args:\n        PORT: 80\n        TOOLS: ruff==0.5\n"
    files = {"package.json": SHOP, "Dockerfile": IMAGE.replace("ARG TOOLS", "ARG TOOLS=ruff"), "compose.yml": compose, "ci/setup.sh": '[ -f .tools.env ] && . ./.tools.env\npip install ${LINT:-ruff}\n', ".tools.env": "LINT=ruff==0.5\n"}
    report = step(files, {"compose.yml": compose.replace("        TOOLS: ruff==0.5\n", "")}, gone=(".tools.env",))
    assert "compose.yml no longer sets TOOLS, by which Dockerfile:3 installs" in said(report)[1] and ".tools.env no longer sets LINT, by which ci/setup.sh:2 installs" in said(report)[1], report


QUIET = {  # The files before, and what changes in them.
    "an image beside it with the same argument": ({"a/Dockerfile": IMAGE.replace("ARG TOOLS", "ARG TOOLS=ruff"), "b/Dockerfile": IMAGE.replace("ARG TOOLS", "ARG TOOLS=ruff"), CI: "steps:\n- run: docker build a\n- run: docker build b\n"},
                                                  {"a/Dockerfile": "FROM python:3.13\nARG TOOLS=ruff==1\nRUN echo $TOOLS\n"}),
    "a name that the file sets itself": ({"ci/setup.sh": "TOOLS=ruff\npip install $TOOLS\n", CI: "env:\n  TOOLS: a\nsteps:\n- run: ./ci/setup.sh\n"}, {CI: "env:\n  TOOLS: b\nsteps:\n- run: ./ci/setup.sh\n"}),
    "a name that what a file takes in sets itself": ({"mk/setup.mk": "TOOLS = ruff\nsetup:\n\tpip install $(TOOLS)\n", "Makefile": "TOOLS = a\ninclude mk/setup.mk\n"}, {"Makefile": "TOOLS = b\ninclude mk/setup.mk\n"}),
    "a name of a file that nothing leads to": ({"ci/setup.sh": SCRIPTED, "other/run.sh": "TOOLS=a\n"}, {"other/run.sh": "TOOLS=b\n"}),
    "another name of the same file": ({"ci/setup.sh": SCRIPTED, CI: "env:\n  PORT: 80\n  TOOLS: ruff\nsteps:\n- run: ./ci/setup.sh\n"}, {CI: "env:\n  PORT: 81\n  # Checked today.\n  TOOLS: ruff\nsteps:\n- run: ./ci/setup.sh\n- run: ls\n"}),
    "an environment that no image gets": ({"Dockerfile": "ARG TOOLS=ruff\nRUN pip install $TOOLS\n", CI: "env:\n  TOOLS: a\nsteps:\n- run: docker build .\n"}, {CI: "env:\n  TOOLS: b\nsteps:\n- run: docker build .\n"}),
    "code with the same name": ({"ci/setup.sh": "python tools.py\n" + SCRIPTED, "tools.py": "TOOLS = 'a'\n"}, {"tools.py": "TOOLS = 'b'\n"}),
    "a text for people": ({"ci/setup.sh": "# See README.md.\n" + SCRIPTED, "README.md": "TOOLS=a ./ci/setup.sh a\n"}, {"README.md": "TOOLS=b ./ci/setup.sh b\n"}),
    "a script beside it": ({"ci/build.sh": "TOOLS=a\n", "ci/setup.sh": SCRIPTED, CI: "steps:\n- run: ./ci/build.sh\n- run: ./ci/setup.sh\n"}, {"ci/build.sh": "TOOLS=b\n"}),
    "words for a script that installs without them": ({"ci/setup.sh": "pip install ruff\necho $1\n", CI: "steps:\n- run: ./ci/setup.sh a\n"}, {CI: "steps:\n- run: ./ci/setup.sh b\n"}),
    "a list that is read already": ({"ci/setup.sh": "pip install $(grep -v '^#' requirements.txt)\n", "requirements.txt": "helper==1.0.3\n"}, {"requirements.txt": "# Sorted.\nhelper==1.0.3\n"}),
    "a key of a manifest with the same name": ({"ci/setup.sh": "grep '^requires' pyproject.toml\npip install ruff==$version\n", "pyproject.toml": '[project]\nname = "shop"\nversion = "1"\n'}, {"pyproject.toml": '[project]\nname = "shop"\nversion = "2"\n'}),
    "paths that a workflow only lists": ({"ci/setup.sh": SCRIPTED, CI: "on:\n  push:\n    paths:\n    - ci/setup.sh\nenv:\n  TOOLS: a\n"}, {CI: "on:\n  push:\n    paths:\n    - ci/setup.sh\nenv:\n  TOOLS: b\n"}),
    "a job with the name of a value": ({"ci/setup.sh": 'pip install "$1"\n', CI: "jobs:\n  tool:\n    strategy:\n      matrix:\n        tool: [ruff]\n    steps:\n    - uses: actions/checkout@v5\n    - run: ./ci/setup.sh ${{ matrix.tool }}\n"},
                                       {CI: "jobs:\n  tool:\n    strategy:\n      matrix:\n        tool: [ruff]\n    steps:\n    - uses: actions/checkout@v6\n    - run: ./ci/setup.sh ${{ matrix.tool }}\n"}),
    "a workflow that another one only names": ({SHARED: CALLED, CI: f"env:\n  tools: a\nsteps:\n- run: cat {SHARED}\n"}, {CI: f"env:\n  tools: b\nsteps:\n- run: cat {SHARED}\n"}),
    "the interpreter for a package": ({"ci/setup.sh": 'pipx install ${PYTHON:+--python "$PYTHON"} ruff\n', CI: "env:\n  PYTHON: a\nsteps:\n- run: ./ci/setup.sh\n"}, {CI: "env:\n  PYTHON: b\nsteps:\n- run: ./ci/setup.sh\n"}),
    "the environment of a container for its image": ({"Dockerfile": "ARG TOOLS=ruff\nRUN pip install $TOOLS\n", "compose.yml": "services:\n  app:\n    build: .\n    environment:\n      TOOLS: a\n"},
                                                    {"compose.yml": "services:\n  app:\n    build: .\n    environment:\n      TOOLS: b\n"}),
    "a value that an action keeps": ({CI: "steps:\n- uses: ./.github/actions/setup\n- run: pip install $TOOLS\n", ACTION: "runs:\n  steps:\n  - run: echo $TOOLS\n    env:\n      TOOLS: a\n"}, {ACTION: "runs:\n  steps:\n  - run: echo $TOOLS\n    env:\n      TOOLS: b\n"}),
    "a variable that no image is given": ({"Dockerfile": "RUN pip install $TOOLS\n", CI: "env:\n  TOOLS: a\nsteps:\n- run: docker build .\n"}, {CI: "env:\n  TOOLS: b\nsteps:\n- run: docker build .\n"}),
    "another key of the same file": ({"ci/setup.sh": "pip install ruff==$(jq -r .ruff ci/versions.json)\n", "ci/versions.json": '{\n  "black": "1",\n  "ruff": "2"\n}\n'}, {"ci/versions.json": '{\n  "black": "3",\n  "ruff": "2"\n}\n'}),
    "another key with a part of the name": ({"ci/setup.sh": "pip install ruff==$(jq -r '.\"ruff-version\"' ci/versions.json)\n", "ci/versions.json": '{\n  "version": "1",\n  "ruff-version": "2"\n}\n'},
                                             {"ci/versions.json": '{\n  "version": "3",\n  "ruff-version": "2"\n}\n'}),
    "a file with the name of a key": ({CI: "steps:\n- run: pip install $(cat ci/tools.txt)\n", "ci/tools.txt": "ruff\n", "run": "a\n"}, {"run": "b\n"}),
    "a list of who looks after a script": ({"ci/setup.sh": 'pip install "$1"\n', "CODEOWNERS": "/ci/setup.sh @one\n", CI: "steps:\n- run: cat CODEOWNERS\n"}, {"CODEOWNERS": "/ci/setup.sh @two\n"}),
    "another word of the same call": ({"ci/setup.sh": 'echo "$1"\npip install "$2"\n', "ci/all.sh": "ci/setup.sh linux ruff\n"}, {"ci/all.sh": "ci/setup.sh mac ruff\n"}),
    "the first word of another script": ({"ci/setup.sh": 'pip install "$1"\n', "ci/all.sh": 'echo "$1"\nci/setup.sh ruff\n', CI: "steps:\n- run: ./ci/all.sh a\n"}, {CI: "steps:\n- run: ./ci/all.sh b\n"}),
    "a script of another place": ({"ci/setup.sh": SCRIPTED, CI: "env:\n  TOOLS: a\nsteps:\n- run: curl https://example.com/ci/setup.sh | sh\n"}, {CI: "env:\n  TOOLS: b\nsteps:\n- run: curl https://example.com/ci/setup.sh | sh\n"}),
    "a folder of the computer": ({"ci/setup.sh": "npm install $TMPDIR/app.tgz\n", CI: "env:\n  TMPDIR: /tmp/a\nsteps:\n- run: ./ci/setup.sh\n"}, {CI: "env:\n  TMPDIR: /tmp/b\nsteps:\n- run: ./ci/setup.sh\n"}),
    "a value from outside beside another file": ({"ci/setup.sh": ". ci/tools.env\nmypy --config-file ci/mypy.ini\npip install $EXTRA ruff==$RUFF_VERSION\n", "ci/tools.env": "PORT=80\n", "ci/mypy.ini": "python_version = 3.12\n"},
                                                  {"ci/tools.env": "PORT=81\n", "ci/mypy.ini": "python_version = 3.13\n"}),
    "a list that lost a line": ({"ci/setup.sh": "pip install $(cat ci/tools.txt)\n", "ci/tools.txt": "ruff\nblack\n"}, {"ci/tools.txt": "ruff\n"}),
    "a list that a command only names": ({"ci/setup.sh": "TOOLS='{\"from\": \"ci/tools.txt\"}'\npip install $TOOLS\n", "ci/tools.txt": "a\n"}, {"ci/tools.txt": "b\n"}),
    "a file that a test gets": ({"Makefile": "test:\n\tuv run --with ruff pytest $(cat tests/some.txt)\n", "tests/some.txt": "a\n"}, {"tests/some.txt": "b\n"})}


@pytest.mark.parametrize("case", QUIET)
def test_a_change_that_no_command_installs_by(step, case):
    before, after = QUIET[case]
    assert said(step({"package.json": SHOP, **before}, after)) == ({}, "")


def test_a_call_without_its_words(step):
    """The script falls back to a value of its own, which can be another version."""
    files = {"package.json": SHOP, "ci/setup.sh": 'pip install "ruff==${1:-0.4}"\n', CI: "steps:\n- run: ./ci/setup.sh 0.5\n"}
    assert f"{CI}:2 calls ci/setup.sh with other words, by which ci/setup.sh:1 installs" in said(step(files, {CI: "steps:\n- run: ./ci/setup.sh\n"}))[1]


def test_a_value_that_only_moved(step):
    files = {"package.json": SHOP, "ci/setup.sh": "[ -f ci/tools.env ] && . ci/tools.env\n" + SCRIPTED, CI: "env:\n  TOOLS: ruff\nsteps:\n- run: ./ci/setup.sh\n"}
    assert said(step(files, {"ci/tools.env": "TOOLS: ruff\n", CI: "steps:\n- run: ./ci/setup.sh\n"})) == ({}, "")
    files = {"a.env": "TOOLS=ruff\n", "ci/setup.sh": SCRIPTED, CI: "steps:\n- run: cat a.env >> $GITHUB_ENV\n- run: ./ci/setup.sh\n"}
    assert said(step(files, {"b.env": files["a.env"], CI: files[CI].replace("a.env", "b.env")}, gone=["a.env"])) == ({}, "")


@pytest.mark.parametrize("both", ["echo $TOOLS\n", "pip install wheel\n"])
def test_values_that_two_files_swap(step, both):
    """Each script installs what only the other one did. What both of them call as well has no say in it."""
    files = {"package.json": SHOP, "a.env": "TOOLS=ruff\n", "b.env": "TOOLS=black\n", "say.sh": both, **{f"{name}.sh": f". ./{name}.env\n{SCRIPTED}./say.sh\n" for name in "ab"}}
    told = said(step(files, {"a.env": files["b.env"], "b.env": files["a.env"]}))[1]
    assert "a.env:1 changes TOOLS, by which a.sh:3 installs" in told and "b.env:1 changes TOOLS, by which b.sh:3 installs" in told


TAKES = ". ./tools.env\n"
STEPS = "jobs:\n  a:\n    steps:\n    - run: cat tools.env >> $GITHUB_ENV\n"
MADE = "include tools.env\nsetup:\n\tpip install $(TOOLS)\n"


@pytest.mark.parametrize("name, text, told", [
    ("setup.sh", TAKES + "pip install $TOOLS\nTOOLS=black\npip install $TOOLS\n", 2),
    ("setup.sh", TAKES + "./run.sh $TOOLS\nTOOLS=black\n", "run.sh:1"),
    ("setup.sh", TAKES + "TOOLS=black # ours\nif [ $CI ]; then\necho a\nfi\npip install $TOOLS\n", None),
    ("setup.sh", TAKES + "TOOLS=black\nMORE=\"$TOOLS a\"\npip install $MORE\n", None),
    ("setup.sh", TAKES + "TOOLS+=' black'\npip install $TOOLS\n", 3),
    ("setup.sh", TAKES + "if [ $CI ]; then\n  TOOLS=black\nfi\npip install $TOOLS\n", 5),
    ("setup.sh", TAKES + "if [ $CI ]; then\n  TOOLS=black\n  pip install $TOOLS\nfi\n", None),
    ("setup.sh", TAKES + "if [ $CI ]; then\nTOOLS=black\nif a; then b; fi\nelse\npip install $TOOLS\nfi\n", 6),  # Not everybody moves in what stands in a branch.
    ("setup.sh", TAKES + "case $1 in\na)\nTOOLS=black\n;;\nb)\npip install $TOOLS\n;;\nesac\n", 7),
    ("setup.sh", TAKES + "[ $CI ] && TOOLS=black\npip install $TOOLS\n", 3),
    ("setup.sh", TAKES + "TOOLS=black ./other.sh\npip install $TOOLS\n", 3),
    ("setup.ps1", TAKES + "$TOOLS = 'black'\npip install $TOOLS\n", None),
    ("setup.ps1", TAKES + "if ($CI) {\n$TOOLS = 'black'\n}\npip install $TOOLS\n", 5),
    ("Makefile", MADE + "TOOLS = black\n", None), ("Makefile", "TOOLS = black\n" + MADE, 4), ("Makefile", MADE + "TOOLS += black\n", 3),
    ("Makefile", MADE + "ifeq ($(CI),1)\nTOOLS = black\nendif\n", 3), ("Makefile", MADE + "lint: TOOLS = black\n", 3),
    (CI, STEPS + "    - run: pip install $TOOLS\n      env:\n        TOOLS: black\n", None),
    (CI, STEPS + "    - run: pip install $TOOLS\n    - env:\n        TOOLS: black\n      run: echo $TOOLS\n", 5),
    (CI, STEPS + "    - run: pip install $TOOLS\n  b:\n    env:\n      TOOLS: black\n", 5),
    (CI, STEPS + "    - run: |\n        TOOLS=black\n        pip install $TOOLS\n", None),
    (CI, STEPS + "    - run: |\n        TOOLS=black\n    - run: pip install $TOOLS\n", 7)])
def test_a_variable_that_is_set_again(step, name, text, told):
    """What a file takes in counts up to where it surely sets the variable itself, and that only for the branch, the step or the job in which it does."""
    report = said(step({"package.json": SHOP, "tools.env": "TOOLS=ruff\n", "run.sh": 'pip install "$1"\n', name: text}, {"tools.env": "TOOLS=evil-tool\n"}))[1]
    place = told if isinstance(told, str) else f"{name}:{told}"
    assert report == "" if told is None else f"tools.env:1 changes TOOLS, by which {place} installs (" in report, report


def test_the_same_words_each_time(step):
    names = [f"ci/{letter}.sh" for letter in "fedcba"]
    files = {"package.json": SHOP, "tools.env": "TOOLS=ruff\n", "setup.sh": ". ./tools.env\n" + "".join(f"./{name}\n" for name in names), **dict.fromkeys(names, SCRIPTED)}
    assert "by which ci/a.sh:2, ci/b.sh:2, ci/c.sh:2 and 3 more install (" in said(step(files, {"tools.env": "TOOLS=evil-tool\n"}))[1]
