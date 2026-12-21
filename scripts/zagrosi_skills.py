#!/usr/bin/env python3
"""Import a private package exclusively from a complete, SHA-256-bound manifest."""
from __future__ import annotations

import builtins
import hashlib
import importlib.abc
import importlib.util
import os
import json
import keyword
import re
import signal
import stat
import sys
from pathlib import Path, PurePosixPath
from types import MappingProxyType


_SOURCE_LIMIT = 16 * 1024 * 1024


def _regular_bytes(descriptor: int, path: Path) -> bytes:
    with os.fdopen(descriptor, "rb") as source:
        before = os.fstat(source.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > _SOURCE_LIMIT:
            raise ImportError(f"Not a bounded single-link regular source: {path}")
        data = source.read(_SOURCE_LIMIT + 1)
        after = os.fstat(source.fileno())
        def signature(item):
            return (item.st_dev, item.st_ino, item.st_size, item.st_mtime_ns, item.st_ctime_ns)
        if len(data) > _SOURCE_LIMIT or signature(before) != signature(after):
            raise ImportError(f"Source changed while reading: {path}")
        return data


def _read_source(path: Path) -> bytes:
    strict = all(hasattr(os, flag) for flag in ("O_CLOEXEC", "O_NOFOLLOW", "O_DIRECTORY")) and os.open in os.supports_dir_fd
    if not strict:
        chain = (path, *path.parents)
        before = [item.lstat() for item in chain]
        if any(stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400 for info in before):
            raise ImportError(f"Linked source path: {path}")
        data = _regular_bytes(os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)), path)
        after = [item.lstat() for item in chain]
        def identity(info):
            return (info.st_dev, info.st_ino, info.st_mode, getattr(info, "st_file_attributes", 0))
        if list(map(identity, before)) != list(map(identity, after)):
            raise ImportError(f"Source path changed while reading: {path}")
        return data
    flags = os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW
    directory = os.open(path.anchor, flags | os.O_DIRECTORY)
    try:
        for part in path.parts[1:-1]:
            child = os.open(part, flags | os.O_DIRECTORY, dir_fd=directory)
            os.close(directory)
            directory = child
        return _regular_bytes(os.open(path.name, flags | os.O_NONBLOCK, dir_fd=directory), path)
    finally:
        os.close(directory)


def bootstrap(manifest: dict[str, str], cli_path: Path, namespace: str):
    """Validate all sources, then lazily execute only their verified byte snapshots."""
    forbidden = set(sys.stdlib_module_names) | set(sys.builtin_module_names) | set(dir(builtins))
    identifier = re.compile(r"[A-Za-z_][A-Za-z_0-9]*\Z")
    if not isinstance(namespace, str) or not identifier.fullmatch(namespace) or namespace in forbidden or keyword.iskeyword(namespace):
        raise ImportError("Invalid or shadowing package namespace")
    if any(name == namespace or name.startswith(namespace + ".") for name in sys.modules):
        raise ImportError(f"Package namespace already exists: {namespace}")
    if not isinstance(manifest, dict) or not manifest:
        raise ImportError("An explicit nonempty source manifest is required")
    cli_path = Path(os.path.abspath(cli_path))
    try:
        source_root = cli_path.resolve(strict=True).parent
    except (OSError, RuntimeError) as exc:
        raise ImportError("Cannot resolve the runtime source directory") from exc
    modules, hashes, root = {}, {}, None
    for relative, digest in dict(manifest).items():
        if not isinstance(relative, str) or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ImportError("Invalid source manifest entry")
        path = PurePosixPath(relative)
        if path.is_absolute() or str(path) != relative or ".." in path.parts or len(path.parts) < 2 or path.suffix != ".py":
            raise ImportError(f"Invalid source path: {relative}")
        parts = (*path.parts[:-1], path.stem)
        package = parts[-1] == "__init__"
        names = parts[:-1] if package else parts
        if any(not identifier.fullmatch(name) or name in forbidden or keyword.iskeyword(name) or name.startswith("__") for name in names):
            raise ImportError(f"Invalid or shadowing module path: {relative}")
        if root is None:
            root = names[0]
        if names[0] != root:
            raise ImportError("All modules must belong to one package directory")
        name = ".".join((namespace, *names[1:]))
        if name in modules or name in {namespace + ".CLI_PATH", namespace + ".MODULE_NAMES", namespace + ".verify_sources"}:
            raise ImportError(f"Module name collision: {name}")
        modules[name] = (source_root / relative, package)
        hashes[name] = digest
    if namespace not in modules or not modules[namespace][1]:
        raise ImportError("Package __init__.py is missing")
    for name in modules:
        if name != namespace and (name.rpartition(".")[0] not in modules or not modules[name.rpartition(".")[0]][1]):
            raise ImportError(f"Parent package is missing: {name}")

    def verify_sources():
        checked = {}
        for name, (path, _) in modules.items():
            try:
                data = _read_source(path)
            except OSError as exc:
                raise ImportError(f"Cannot safely read source: {path}") from exc
            if hashlib.sha256(data).hexdigest() != hashes[name]:
                raise ImportError(f"Source digest mismatch: {path}")
            checked[name] = data
        return checked

    sources = verify_sources()  # Nothing is compiled or executed before this completes.

    class BoundModules(importlib.abc.MetaPathFinder, importlib.abc.Loader):
        def find_spec(self, fullname, path=None, target=None):
            if fullname != namespace and not fullname.startswith(namespace + "."):
                return None
            if fullname not in modules:
                raise ModuleNotFoundError(f"Unbound module: {fullname}", name=fullname)
            filename, package = modules[fullname]
            return importlib.util.spec_from_loader(fullname, self, origin=str(filename), is_package=package)

        def create_module(self, spec):
            return None

        def exec_module(self, module):
            path, package = modules[module.__name__]
            module.__file__, module.__cached__ = str(path), None
            if package:
                module.__path__ = []
            if module.__name__ == namespace:
                module.CLI_PATH = cli_path
                module.MODULE_NAMES = MappingProxyType({path.relative_to(source_root).as_posix(): name for name, (path, _) in modules.items()})
                module.verify_sources = verify_sources
            exec(compile(sources[module.__name__], str(path), "exec", dont_inherit=True), module.__dict__)

    finder = BoundModules()
    package = importlib.util.module_from_spec(finder.find_spec(namespace))
    if sys.modules.setdefault(namespace, package) is not package:
        raise ImportError(f"Package namespace already exists: {namespace}")
    sys.meta_path.insert(0, finder)
    try:
        finder.exec_module(package)
    except BaseException:
        sys.meta_path.remove(finder)
        for name in list(sys.modules):
            if name == namespace or name.startswith(namespace + "."):
                del sys.modules[name]
        raise
    return package


# BEGIN RUNTIME MANIFEST
RUNTIME_MANIFEST = {
    "forge/__init__.py": "f6b2a10e6ee7118cac49c823f53216f5952058d206db18bf681db53864afa73f",
    "forge/actions.py": "4ae179677a0e2ad9d85260632e6158568aceb0c1577ddcd482a8b0a847d668c0",
    "forge/architecture.py": "d8c92e50c3caba8aa639c202c843ea67f22be084462a9ae1950019862f8d59dd",
    "forge/artifacts.py": "30dd3e19da898dab5dfd574f6c4d99b9dcddab6c5946b3cf36da8f946d204dda",
    "forge/attestation.py": "ca91f8ad474826e2de02f9a734aca195dd71bc096f06cb0fcb5343308f216a88",
    "forge/attestation_records.py": "5b2c1867a3a30b698b5848eb77267af63c9f23ee34a61af88568abbca7245b16",
    "forge/authority.py": "dc3b592eeb2deba8e5778887f68c1435c4b04a7b215bc6b7f028c8a995563b41",
    "forge/automatic_updates.py": "260624a62d25cf8363018256ebf828c7ca6193769a30fac35025e8e29db71203",
    "forge/build_measurements.py": "4ddb862923fc6b76ca40bd27fc0e7bca689a252a1cb70956ebf5e240289dcad4",
    "forge/capabilities.py": "adb9ac48b66ac2b4985c96fc7ebc937fcf78bf157cf707c2fb79e9c056af522f",
    "forge/certificate.py": "3c5930305a02bd8772fb7a6656d37f230e2ab19b8f7ad7991a6b406170825482",
    "forge/change_snapshot.py": "3b0bcc249b2c33ac5e0e787e003def2ab4e19b6a62a506b2cdbb2282a63b5710",
    "forge/child_process.py": "eb9d2fc2a5b629a6d6fab96940e5c0baa935c78eb5dc2f53effe77eec7dfaf95",
    "forge/cli.py": "d4f900d1d77373d930a80054031d0dc09c51969af254eac9decf2c48a731e924",
    "forge/codex_config.py": "c88a739c5aaf2cc2902ad5eef6ecaf60c844966a9a46ac7c3a95ca67feee1ce6",
    "forge/command_args.py": "26db27a341349180d6b9c029be7cf5c1da3108ed14252929d9b2065b32f7a92c",
    "forge/compatibility.py": "c937f1a5b5787e6cc60a543159cda679f7b823bfae764642faf6b851af17a668",
    "forge/context.py": "707f5bf8f6ce2a47b14fcf44262e59b4350fa0f4f9bea9d617d6e728b2c0c490",
    "forge/context_links.py": "0273d567712d7b5fafad1ea921f0d9230cd563f4f4eff2752f7a14071dca7fcb",
    "forge/debt.py": "acf563476ca3d0e9f5c48f6e8be56a4a4618ee3b3119272e8abf86ad631b25ac",
    "forge/debugging.py": "fe4da30c2286e8abb4e801fe4917c8a2d0e63d0e6a7f1596db74330464232cdc",
    "forge/decisions.py": "a1ad84882a26a4e0bf0b55bca6573b9eb847c9ef705c87f0fb4eb42c013ee104",
    "forge/delivery.py": "836bc1fb6fd465b50435c7e9555aa27b2470ac9be6ef8d99d2cf5e9acda4b360",
    "forge/delivery_artifacts.py": "7195dcb682cb51143e90dfd630ee8d1ad9f6cb8866204b4b31b37b52532c5169",
    "forge/delivery_cli.py": "812b110ecafa468c14406afe0106448a452fe5e3f4e3dbed36b34cc8344fff4c",
    "forge/delivery_group.py": "78b09f71ec06fc621089ef9ea6518f1d9562538a37cedef8352a8f977cba62f1",
    "forge/delivery_stages.py": "ba7e340ccd293b1fa8b265ab742b8bb32a7a1b7afae38d7faf12fde16fa6de95",
    "forge/delivery_summary.py": "a46369c41c72586654850b357d220c820d7e8c12668ccc9d27a9965126235232",
    "forge/delivery_sync.py": "b1da63d9d3cebfe524f1c4e81612f1861c8e0192fab8cc9a3844ee2a8d85e9da",
    "forge/detached_authority.py": "64af8bc7521a0d4f21c1aca0099fb34aaed157b7a64400243e2f8ba6920a8536",
    "forge/detached_context.py": "0ecc75152bd3a1ab8004869eb0e442593ead9c0f6b9a10ea1656dca0482f8fc9",
    "forge/detached_contract.py": "e7b1cf792a0a372013b57d117a2b2c060b8933e1cc61d7287c597daf88f82c6f",
    "forge/detached_progress.py": "5956d9bda2fc712556e57137e58e18973662651ffabe39a5ff31ce76c907f800",
    "forge/detached_record.py": "abf498bad1d7d4f014f5d41df9c422dfa0723df8b8047278209e36c300665a3b",
    "forge/detached_setup.py": "38d68994c6eb081110e808deea3bc75ce77544c9100bc0ad6e52531aafa520c4",
    "forge/detached_state.py": "e10cc0434b466ee3e0d275a90772a9f12021c574fd90115d134f4e41cae6b1e8",
    "forge/differential.py": "587cfc5bee6bb5d61015fcdff42246f91b2cdf0b860c4f13f828a30da273050e",
    "forge/diffs.py": "a3cc25333af21fb22ad092869e2864e285dfeadb83728fce1b1da540e6d74a99",
    "forge/direct.py": "2142dfb7037a90dc62af834d014a5749f893e9be382db2d5b0efda8a50756003",
    "forge/doctor.py": "79654fe85a30e9155b622040ae1c5f2eb21c8c706738c2d455a4d143578153f5",
    "forge/evaluations.py": "bb279082dd18fc469ccd01c89a8da8440b12296c60fbb5c9ae4e83ff2c9053bc",
    "forge/event_intake.py": "870f4d387ed4a869a22ad5851c8c01e8b7abdd2d746265d0f0b6c60e1e45de96",
    "forge/evidence.py": "34772c78fda9f3749f944202604a2df4f914523cbc1c5336a6b11e3edd5aec86",
    "forge/example_rounds.py": "aa2f1ea53804a29b043827a10b284c10a8052abeb3f52e7dfbc22842569a98bd",
    "forge/exhibits.py": "c7994f8b43f1d5cb2928b00b16a01657aa2de7bd653ee1f5af519f7643108ad8",
    "forge/experiments.py": "a6092b256daa956ac96888dd4cf8226740c3fd8523927d4c965b5df8654ce8ee",
    "forge/features.py": "6fe00d988da4a070cf504f4f72d223120ad2242a3cae9d31ebd496f602bb2ab8",
    "forge/flights.py": "de06f346bdd67b098c5cd39e23dbcaa836241b2931a3b9965891b3da8e4113c4",
    "forge/gates.py": "5fbd9a87344e780bde5b8c990038c0ccec3e8dbb39286e94525878a9b294f3aa",
    "forge/group_evidence.py": "f633b27d85f0c322af1bd3d9d3bad8c51213266b1e0a6738754bc9a5890e4113",
    "forge/guard_shell.py": "59b5599c258f23006780b0e26101f855ddd87fec25047079874332b5a9caeb80",
    "forge/guardrails.py": "4ce25475a2c085e1384aa233367e1774c6b12a83e216306c8101aeaf258562ea",
    "forge/handoff.py": "24161c84f4c9c3df75201ea50958198ab65ec63b4ff567992571b3f6fef241da",
    "forge/handoff_host.py": "e47298e46bdaeb336e6537436cf3c77ce63ce98ab797e3ff1a26749d1a7d023f",
    "forge/handoff_wire.py": "43477d8cc74aa8c015e6f5780ee3daade133182291ce84a99acf0725952bbed0",
    "forge/help_project.py": "076d70e4cb8a42d5a4eaeadebdc58823b856e079fa81381c4833175157ecead9",
    "forge/hooks.py": "749d3bd0afa9be29aac80952f45432f55019de207f423f8329d796e44eaf5e75",
    "forge/hosts.py": "ed3ba20717ae29d37f8694bacdb2d574d2805ec26d323c3c81a12d831a31ad38",
    "forge/impact.py": "b73516988ff0e2ebef31c2e4dbb8a68140caca757d65191e5e8de3b01470f7d3",
    "forge/installation.py": "51ec8e8266a9d687db80aa815062a9c1dff2606e5de046ca830ef26db61bb31f",
    "forge/integrity.py": "7dd421f775f2336a5774bd6a7a54a89067f5850c1ec310652d26fe7e81fa07db",
    "forge/journeys.py": "605c0ef93b4664b0bce64bf59b7f8ae2f5d4b89482122e1dff9b91a07b8bd68a",
    "forge/json_schema.py": "757717230e0640caab7832260b31a5f0f5ccb8f77215aded9eed8437b0f74971",
    "forge/ledger.py": "69fb9c1f290c305c76e06362026838f8bd52d26640f591fa8f82dd86d01a1309",
    "forge/lessons.py": "dd7a463f3d9244f9b3b7b0a140536c21666446c6bf8c02e10d82a38c935b6fab",
    "forge/locks.py": "6e397a9f89373971dcac166c0fb71b14f8e736acac26d49ad99903fbcc9c7ff1",
    "forge/markdown.py": "4142cde8376145fe43c3ad8b31fec40706c98bcc68bd65366fcaea4af02d65a9",
    "forge/models.py": "e5d323db12a99ab56fdb9cfae4cbb14130c6b71ef2cd6e10b270f5bc7cd155d8",
    "forge/mutable_inputs.py": "278f280812e2e9899cd30e2e511bc808f60a7e19e7bebcbf8eecbd3b16fff5fb",
    "forge/mutants.py": "1ed8a0e9b9dddf1797637b0a56e2b9d591b1897e4b4c44215fe307a9b1167df7",
    "forge/mutation.py": "e9b47a0c3c1961690b0523158048940f165529db1eeeecab26276a440758cfa2",
    "forge/mutation_plan.py": "8dc620ed84dbecf3be9627b27f388915432b1f5b6c49e0056907e8b7dc6e075f",
    "forge/mutation_stryker.py": "605b4b3408175b3d7403804d084df659eaf011f6af108ac790059eb0606a9d2e",
    "forge/outcomes.py": "5b6f1e5b167c7c8aa01848f618e0ed7dceed25c960360f0de0de5f94d2951df7",
    "forge/output.py": "b727e6eff86c9c5cca9f662ce7364b7dc5588d0a9410ebb08e6faf4a194990c3",
    "forge/ownership.py": "5bd6dceb29dc38eeda347540c36536987d4c162ffe1ccfa31591fdd90ee449a9",
    "forge/performance.py": "9295a997978d1c71428ec8e2107cf92ad172e4bdd4707c57b9e0c64983589d6d",
    "forge/pinners.py": "6f5948c2d379fea95f67b6d1b5a6833c257e0c71101145ddb3b12a820afb4da3",
    "forge/planning_contract.py": "d031c6284f3afb22f294f12b2da1fe3f2396fab3a1d2268c49b4270fed4a74ea",
    "forge/planning_snapshot.py": "4e38bb61e6c601cfdea492c1aa74e485792592f9b6594db58ce3fd2d3635d32e",
    "forge/planning_tools.py": "3f4d599e49f380c08282d3239411ab2cb3f322e1d9c94ad39dd3cf6f3c37f38d",
    "forge/plugin_cache.py": "78a040cf3839b0c9db92525d11fcfd208e6a548b5160a8572210fab0ff33d399",
    "forge/policy.py": "cd870e9756a055ba375973756e3dee0580a48a112d895c3ff39f7213fe3cc983",
    "forge/prevention.py": "b35ae3d3dfd98fd4b13e693d63abe321db664306f729a3edb45d7cb30ac87f3f",
    "forge/probe_runner.py": "e394d0764e1083c3a5adc12ac8010f2f15b32d3a286777f7461af846856400d5",
    "forge/processes.py": "c9dbfda15593d10f7904749252fe3bf05beb069cd3565a9a884ee52e2bd10e66",
    "forge/projects.py": "781cc868b4be71e2451d9db0d8e23103b05b5b4b84b283e0b2d87cea4d9805be",
    "forge/prompts.py": "10b2ee336c87a68e570d53cb658401a4190240e8fbf707c4600d3dd353db3c6c",
    "forge/proof_inputs.py": "e058457e35dbf0c66915bfa1d518449f8940cdaf3e4c36b4fb3fb32ebfce0323",
    "forge/properties.py": "23b55d50ee8acbdc03d692a08510b441cd9a5c79f0824f9bb94a43a3c3a5724e",
    "forge/provenance.py": "c28374dd4c5878e9573de37fbbe17a6f371018f1977047927724ba77eff86fd7",
    "forge/provider_antigravity.py": "5da278d70399ee4c77a9d7d778ecca34cae4ecc99cdea43c87d0dd17eaad7d8f",
    "forge/provider_http.py": "4d80af14184153e68961911c0868aaff8fda85e7e029c48c76936a7fcf471a0a",
    "forge/provider_ollama.py": "0dbc335b6198297fa3c933a660002fa4a16d8850d2073243ebb3219f89301980",
    "forge/provider_output.py": "1fa6f05fb6857c93c76807dc4a6db8def26c3ba53a64cd8781029ad02523ba60",
    "forge/provider_preflight.py": "4269496bcb25ac507d5fcef3eeeb51aafce1bd007acada4c8e2a2a6ef9033a23",
    "forge/providers.py": "d988b5308f95c9f4bca4fae1574c67c40779c46210055682dd4d8e8e1c31e31f",
    "forge/quality.py": "68ee40afb7527f875e6d71d21226045c755911ce663eff2d88d526e5fdc32d75",
    "forge/reanchor.py": "5805e28cb189d285f558e1cf4eb1f95e53187abb7186ecf5e291cb73e7b812e0",
    "forge/recovery.py": "e3ccfd05e6f5d8177be70dcfa0a111c0665c2da876979c3c0437b56edbb1a667",
    "forge/red_runs.py": "334e36699e66c6a1b61b8637e7c4664a5039eb824c9bebf561322dbcf41f2806",
    "forge/rehearsal.py": "2219ed587e7302d3172b4b4d9dae11cd192644f6eac0f7898ef813edfcef7a16",
    "forge/resume.py": "5873187aa3f6cb1cfca4d34aa4edb4233a947feb4c247df069e0023cd1523d41",
    "forge/review_diff.py": "6668e87a17a008dffbd278a07e5459da91486f34f21dc3aa4898c4c7cb054253",
    "forge/review_findings.py": "9c1fb3dde8f8a9bbbc914036ece3dd253fe48b8b5e9d429ab2c9da755a625333",
    "forge/review_map.py": "465e319ea4a1fd490e2fb50aa0487828addc9b1eef796eb6c06164827d932e5b",
    "forge/review_packet.py": "761156408b7716650f0597be9a9efcee5f4082e2013722a2ee28546e25aa4cde",
    "forge/routing.py": "2bc97ec055d4d8e55b962cfe71f7b6380029398f25364727f90cb0fea83fd306",
    "forge/rule_briefs.py": "f45daa28c3c2f3c29945ff47a071269f2ad9884e15452c073230f227467abb79",
    "forge/rule_sources.py": "c01b67f0841ee74ce1a1f4f1646bbdddf75fdd1cc502e8a21a80f77ecb174aaf",
    "forge/rules.py": "5961d233b1a79d1074f6c38462e3df4beb34e34f82b95151a8740101540e80bd",
    "forge/scheduling.py": "27e64c89f429cf94da30948c0b297bf190d7e04df89aba791e9a9ddff1272d43",
    "forge/scoring.py": "c72d275098a316bf386876a6e416da56669d0b23c48b04a56f5a1e14f472d377",
    "forge/sealed.py": "0e9974c543e1fa108034161490fd2da0515718f37d4e764674d699faff1d6543",
    "forge/section_groups.py": "1bdafea898f4db9b6dcfcaca1c87bb8b4bd30c9413347961f69d6ecd9ae3177d",
    "forge/sections.py": "b6527b1a60ede90cc6a890d8e1e1b5c41f7364b2367fa35a513e10bcdd4104b0",
    "forge/secure_io.py": "2c529854508436ff083d3a01c1ad97de4b5e5a532c1365b28a173c0cd0401108",
    "forge/session.py": "87d35fb6a68e016f6480d7fa083842022f535e4c5385529202498f71b4bbbc02",
    "forge/sources.py": "7fd4e183f6ff4f117a0f1388e384ee1815546de01c1bded650ce87ecf29f9024",
    "forge/stable_update/__init__.py": "d5653e1f10d102baf2fe62e636d87b8547c4af98f11598af591e06561c6b6b9b",
    "forge/stable_update/claude_updater.py": "4fa5c23b1760f10b737013f3f9cd7c04877e7cc421f70bd21c610a27d0dfafd5",
    "forge/stable_update/codex_updater.py": "d7300e322ee2763b4f461dcb9a32c689a57833a4e4c799f0f83c3ff1952ebf74",
    "forge/stable_update/common.py": "6ce3d8ca269ff77a723eb95b9aff00027f69b4117db06091fc2149f65d56cc7f",
    "forge/stable_update/update.py": "153498cadf3c4333339d6cd0d34680913127ad890d8d1051208ed4dc2d4bbb67",
    "forge/state.py": "2291bd2f3c168267a70127150a1dad77aa30613cd90165ca9bb3b07b33f2db6d",
    "forge/state_first.py": "b4b98a679fa99b867fa091917cd7fed8ea966e61f53756240c53b7fb2f30aa41",
    "forge/status.py": "98bec443fb685e9278bf8116cab9746a6afab513340624eb0a9b5891688c15a1",
    "forge/storage.py": "5b9022961ae27aad8ececea7785f775cdb3a0be412af0e7e9764adc6f5962f51",
    "forge/team.py": "b5c159af077ca959c43ab5a2cda24bce0fb49900e2132c003676d3f160da3a5d",
    "forge/team_cli.py": "13c9d3c324265b7f2a50bc2d0780399be18f61a2570233e200c3439db17bd41e",
    "forge/team_config.py": "eaef3ea50082df7fc4a5ca7207d1990fd525fe13a4379d741c42d0dce5b673a4",
    "forge/team_dependencies.py": "60219c09be982e843f2e65c1bd9de0036d7a9938f9ad2742e273dbcd5f936b72",
    "forge/team_git.py": "0e0cc1489f5d60b89f2893f0bab1bc84b426c228074caf6eca6deb9ef84c52ee",
    "forge/team_inbox.py": "1af61db39498803c56ec459c20581cae4472070aea9a343ad4e6ea66189715d0",
    "forge/team_plans.py": "84ce5c3908640e9319985f5b571dd3dcd86bd7351535eb7cd70630a246b528ea",
    "forge/team_state.py": "d8b558b05472e775be7b5b53b9c44e44e003a8e07cac912c3ac6971a98193a39",
    "forge/team_workflow.py": "656704c0af559a89e1547b35de42607ed73c23a942f5e13c34f6898ef02f49c6",
    "forge/traceability.py": "30a9d61f074921d7cd900952405739081771b5218703293baba044c8ac2e7ea4",
    "forge/transaction_io.py": "1dad8fe6dab8d7d59b4bd12f9bbbd44200d7f661d8d1cc58c43b7cf93524a467",
    "forge/transaction_state.py": "1ee1194d0816d63b3c4afae1ffd21408ed6251a013a50eea934f894a87fc3c8b",
    "forge/unit12_adapter.py": "e46f06441ddce35225be69ea559ce910b9b71c5fa5d0c5f0e98677fd8298ba36",
    "forge/usage.py": "66875a8ea2c37f66e4317912d3ec9cbc7de8baafb3db3bdbe89d88f2399765b1",
    "forge/validation.py": "1e3e795f6f0756c5dff70a0ce9b3f21d850089bf69410cee7cac59083207069e",
    "forge/verification.py": "9e950a87f539703db7fbeb7b80b26bf2897baaefcb9e50ccf82bb2fd5bdc7d63",
    "forge/verification_allowance.py": "07076368c39ca63a49fafd0d94b04ee135f6b9188f98fee90e67d5a871f3895a",
    "forge/why.py": "bb9dfb29efe97f392955270e6a6868c1731298ebdb1826ecb09ae268ecd7303f",
    "forge/workflows.py": "7e78ee48f0662d674ca608cca929d94ec5a5fa9703c5fa4d51c9da2d92bc02b1",
    "forge/wrong_versions.py": "26d9053e54dcfb4ad6eeb8624223126ef9e3956b224d130acfa0ee6f52fde567"
}
# END RUNTIME MANIFEST

_runtime = None


def selects_handoff(raw_args: list[str]) -> bool:
    """Whether argparse would run implement-evidence-handoff: top-level options take no values."""
    for index, arg in enumerate(raw_args):
        if arg == "--":
            return raw_args[index + 1:index + 2] == ["implement-evidence-handoff"]
        if not arg.startswith("-"):
            return arg == "implement-evidence-handoff"
    return False


def exact_handoff_cli_shape(raw_args: list[str]) -> bool:
    if len(raw_args) != 5 or raw_args[0] != "implement-evidence-handoff":
        return False
    pairs: dict[str, str] = {}
    for offset in (1, 3):
        option = raw_args[offset]
        value = raw_args[offset + 1]
        if option not in {"--implementation-root", "--section"} or option in pairs or not value:
            return False
        pairs[option] = value
    return set(pairs) == {"--implementation-root", "--section"} and pairs["--section"] in {"S26", "S28"}



def load_runtime():
    global _runtime
    if _runtime is None:
        package = bootstrap(RUNTIME_MANIFEST, Path(__file__).absolute(), __name__ + "_runtime")
        package.exact_handoff_cli_shape = exact_handoff_cli_shape
        package.selects_handoff = selects_handoff
        _runtime = package
    return _runtime


GUARD_INPUT_LIMIT = 32 * 1024 * 1024  # The guard reads at most this much of an event.


BRIEF_RUNS = (["hooks", "run", "brief"], ["hooks", "run", "brief-reset"])


def guard_unavailable() -> int:
    """The guard's answer while the runtime fails its integrity check: a deny for every PreToolUse call, so a
    changed install never lets calls through unchecked, and nothing for other events. It logs nothing."""
    try:
        event = json.loads(sys.stdin.buffer.read(GUARD_INPUT_LIMIT + 1))
    except ValueError:  # Unreadable input is denied, as the guard denies it.
        event = None
    fields = event if isinstance(event, dict) else {}
    name, tool = fields.get("hook_event_name"), fields.get("tool_name")
    if isinstance(name, str) and name != "PreToolUse":
        return 0
    reason = (f"nicodeen guardrails denied this {tool if isinstance(tool, str) else 'tool'} call:\n- guard-error: "
              "the guard could not load, because nicodeen's runtime files fail their integrity check. To allow: the "
              "user reinstalls nicodeen, or in a nicodeen checkout runs python3 tools/update_runtime_manifest.py.")
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": reason}}))
    return 0


def main(argv: list[str] | None = None) -> int:
    raw_args = list(sys.argv[1:] if argv is None else argv)
    handoff = selects_handoff(raw_args)
    if handoff and not exact_handoff_cli_shape(raw_args):
        return 2
    try:
        package = load_runtime()
    except ImportError as exc:
        if handoff:
            payload = {
                "schema": "zagrosi-privileged-evidence-handoff-error-v1",
                "purpose": "zagrosi_privileged_evidence_handoff_error",
                "section": raw_args[raw_args.index("--section") + 1],
                "status": "failed", "closed_error_code": "HANDOFF_AUTHORITY_INVALID",
            }
            code = 5
        elif raw_args[:3] == ["hooks", "run", "guard"]:
            return guard_unavailable()
        elif raw_args[:3] in BRIEF_RUNS:  # No answer: hosts report exit 1 and go on.
            print(f"nicodeen {raw_args[2]} hook: nicodeen's runtime files fail their integrity check ({exc}); "
                  "reinstall nicodeen, or in a nicodeen checkout run python3 tools/update_runtime_manifest.py.",
                  file=sys.stderr)
            return 1
        else:
            payload = {"success": False, "error_code": "implement-source-drift",
                       "message": "nicodeen runtime sources failed integrity verification. Restore the complete plugin bundle."}
            code = 1
        print(json.dumps(payload, sort_keys=True, separators=(",", ":")))
        return code
    if raw_args[:3] == ["hooks", "run", "guard"]:  # Hosts run it before each matched tool call; keep it light.
        return importlib.import_module(package.MODULE_NAMES["forge/hooks.py"]).run_guard(raw_args[3:])
    if raw_args[:3] in BRIEF_RUNS:  # Hosts run it after each matched Read, Bash or apply_patch call; keep it light too.
        return importlib.import_module(package.MODULE_NAMES["forge/hooks.py"]).run_brief(raw_args[2:])
    cli = importlib.import_module(package.MODULE_NAMES["forge/cli.py"])
    return cli.main(raw_args)


class HostStop(BaseException):
    """SIGTERM from the host; unlike SystemExit, in-process gates cannot record it as a result."""


def run_program() -> int:
    """Run main() as a program, unwinding on SIGTERM so execute() stops its own child group."""
    def stop(signum: int, _frame: object) -> None:
        raise HostStop(128 + signum)

    signal.signal(signal.SIGTERM, stop)
    try:
        return main()
    except HostStop as stopped:
        return stopped.args[0]


if __name__ == "__main__":
    sys.exit(run_program())
