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
    "forge/actions.py": "99b791ff62ba146b5f1008e4c46991e4e0857b9e38e409d5153d44b38fdd1672",
    "forge/architecture.py": "d8c92e50c3caba8aa639c202c843ea67f22be084462a9ae1950019862f8d59dd",
    "forge/artifacts.py": "c880c0c6cafc42b490e66f7c4031e21be8b7c6f064595063161468f9548f8fb0",
    "forge/attestation.py": "1f4138b09955a29588f49f7669c034bec2e133873b7a99ef3e8b2ec9eec7423e",
    "forge/attestation_records.py": "980f5ecfa1eb9233de2d0168046646d1414b0ff374e7b0f41a85756eecf3f373",
    "forge/authority.py": "dc3b592eeb2deba8e5778887f68c1435c4b04a7b215bc6b7f028c8a995563b41",
    "forge/automatic_updates.py": "1083e58ab9f8bd8c5297236034cd91b7cfccc6865b8c8af178d76beb2693f4d1",
    "forge/build_measurements.py": "440956cc86552279da3eb4c0bb0f1724ac036c418ba419cab55b00dfaac4e231",
    "forge/capabilities.py": "adb9ac48b66ac2b4985c96fc7ebc937fcf78bf157cf707c2fb79e9c056af522f",
    "forge/certificate.py": "d51d694596a6dd657519996c88890158355a6494b9b7510e89733f3b6fcff4dc",
    "forge/change_snapshot.py": "3b0bcc249b2c33ac5e0e787e003def2ab4e19b6a62a506b2cdbb2282a63b5710",
    "forge/child_process.py": "eb9d2fc2a5b629a6d6fab96940e5c0baa935c78eb5dc2f53effe77eec7dfaf95",
    "forge/cli.py": "300757d15cde463e8e26abd8a11c41250c36323982114da8664dccdd1862955c",
    "forge/codex_config.py": "07ead450d2e93a79cb5167a92af2b03e41bfa5ad6c315429314bff3cbfa4386f",
    "forge/command_args.py": "26db27a341349180d6b9c029be7cf5c1da3108ed14252929d9b2065b32f7a92c",
    "forge/compatibility.py": "2180a7e6242cbd4bc62a395acc478babac4a9101f4ecbc9b15e94527bee038f4",
    "forge/context.py": "707f5bf8f6ce2a47b14fcf44262e59b4350fa0f4f9bea9d617d6e728b2c0c490",
    "forge/context_links.py": "30710002f073d10d868d48435588d1a67c170124357e8d2bc0baec7bd1fd77ce",
    "forge/debt.py": "acf563476ca3d0e9f5c48f6e8be56a4a4618ee3b3119272e8abf86ad631b25ac",
    "forge/debugging.py": "41089855b401abbeb9bfd108fd79183d308173f7644deb836f239a25bb473336",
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
    "forge/direct.py": "d3ab72aa55869b931fb429f0c55a2532984682086e4cc4bdede35fd29559de6e",
    "forge/doctor.py": "dd969b8faa320b1725fa8f0b325d322141c93882cd42326611d4ff9bd3922cfe",
    "forge/evaluations.py": "fc77f143e244a90f355b8a4490e3bd4b43aa217cdd1f38149a1b14e5e83b0f71",
    "forge/event_intake.py": "870f4d387ed4a869a22ad5851c8c01e8b7abdd2d746265d0f0b6c60e1e45de96",
    "forge/evidence.py": "34772c78fda9f3749f944202604a2df4f914523cbc1c5336a6b11e3edd5aec86",
    "forge/example_rounds.py": "80ea2347f2d6273cf2434b14602931869417c619fd16248bb2849cf5405617e8",
    "forge/exhibits.py": "28d99e95e51e2b8904949cc983279bd21b8119906c893bbcd7e88cc821134ea5",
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
    "forge/help_project.py": "161e48a5db9ede5429028dd5d587aa93db4d9cca4842d75727393e328eb33aa2",
    "forge/hooks.py": "17c749b4253b6f6f27d5f05dc71e5469a36e53f72b759df2885d6c4282fc7dc9",
    "forge/hosts.py": "81a63b099751a6066022cbf9b70f7665b00fe4e61b8b9b5a48ba71323a7a717c",
    "forge/impact.py": "b73516988ff0e2ebef31c2e4dbb8a68140caca757d65191e5e8de3b01470f7d3",
    "forge/installation.py": "3d72369622855fa1c3a7125d90568fe3d9c510c31302ca17fe072a50dbfe62ac",
    "forge/integrity.py": "7dd421f775f2336a5774bd6a7a54a89067f5850c1ec310652d26fe7e81fa07db",
    "forge/journeys.py": "d355153214bde32d4b8589cfbb0de622884566849ea603f3c166bedb4c426f08",
    "forge/json_schema.py": "757717230e0640caab7832260b31a5f0f5ccb8f77215aded9eed8437b0f74971",
    "forge/ledger.py": "b5c20d132e2e4903ddd357de3db64ecc65c22105ca6d770482bf5ae0e2ae2129",
    "forge/lessons.py": "dd7a463f3d9244f9b3b7b0a140536c21666446c6bf8c02e10d82a38c935b6fab",
    "forge/locks.py": "6e397a9f89373971dcac166c0fb71b14f8e736acac26d49ad99903fbcc9c7ff1",
    "forge/markdown.py": "4142cde8376145fe43c3ad8b31fec40706c98bcc68bd65366fcaea4af02d65a9",
    "forge/models.py": "e5d323db12a99ab56fdb9cfae4cbb14130c6b71ef2cd6e10b270f5bc7cd155d8",
    "forge/mutable_inputs.py": "187f1e3e491d172c9013ca5f099cd153c1ec4190f2c92d2218d0e867eda0cf53",
    "forge/mutants.py": "1ed8a0e9b9dddf1797637b0a56e2b9d591b1897e4b4c44215fe307a9b1167df7",
    "forge/mutation.py": "e9b47a0c3c1961690b0523158048940f165529db1eeeecab26276a440758cfa2",
    "forge/mutation_plan.py": "3326e81d19ba318c8ded3a603f0dd224e6386c5bb73614a732212c50136669fe",
    "forge/mutation_stryker.py": "605b4b3408175b3d7403804d084df659eaf011f6af108ac790059eb0606a9d2e",
    "forge/outcomes.py": "5b6f1e5b167c7c8aa01848f618e0ed7dceed25c960360f0de0de5f94d2951df7",
    "forge/output.py": "01e564077df6d79052e5e60f856cda106379220b5607364fbffef0efbd4a3583",
    "forge/ownership.py": "5bd6dceb29dc38eeda347540c36536987d4c162ffe1ccfa31591fdd90ee449a9",
    "forge/performance.py": "9295a997978d1c71428ec8e2107cf92ad172e4bdd4707c57b9e0c64983589d6d",
    "forge/pinners.py": "6f5948c2d379fea95f67b6d1b5a6833c257e0c71101145ddb3b12a820afb4da3",
    "forge/planning_contract.py": "7bf858390efe3b7f1496e3e240c1ff1c8f37c1fe625eb83e1d787b17f446c959",
    "forge/planning_snapshot.py": "4e38bb61e6c601cfdea492c1aa74e485792592f9b6594db58ce3fd2d3635d32e",
    "forge/planning_tools.py": "3f4d599e49f380c08282d3239411ab2cb3f322e1d9c94ad39dd3cf6f3c37f38d",
    "forge/plugin_cache.py": "78a040cf3839b0c9db92525d11fcfd208e6a548b5160a8572210fab0ff33d399",
    "forge/policy.py": "065d9fbda0157a9a9504fa6690df342e5451607c6b167aef93a600f18d3848c6",
    "forge/prevention.py": "4fceedfa0ec797fe8671d54e4e2f58e6ebdb9943cbe74d52093b853ec2bef1da",
    "forge/probe_runner.py": "e394d0764e1083c3a5adc12ac8010f2f15b32d3a286777f7461af846856400d5",
    "forge/processes.py": "c9dbfda15593d10f7904749252fe3bf05beb069cd3565a9a884ee52e2bd10e66",
    "forge/projects.py": "41f8f009826ef9061e2d10082e2d0fa7adb7d2d8b7083e1706652a40b27e1ab7",
    "forge/prompts.py": "10b2ee336c87a68e570d53cb658401a4190240e8fbf707c4600d3dd353db3c6c",
    "forge/proof_inputs.py": "e058457e35dbf0c66915bfa1d518449f8940cdaf3e4c36b4fb3fb32ebfce0323",
    "forge/properties.py": "23b55d50ee8acbdc03d692a08510b441cd9a5c79f0824f9bb94a43a3c3a5724e",
    "forge/provenance.py": "bc4df29ea19c8fcd49ea010c6690f77644b749cdfbda414198b973d0f284a795",
    "forge/provider_antigravity.py": "5da278d70399ee4c77a9d7d778ecca34cae4ecc99cdea43c87d0dd17eaad7d8f",
    "forge/provider_http.py": "4d80af14184153e68961911c0868aaff8fda85e7e029c48c76936a7fcf471a0a",
    "forge/provider_ollama.py": "0dbc335b6198297fa3c933a660002fa4a16d8850d2073243ebb3219f89301980",
    "forge/provider_output.py": "1fa6f05fb6857c93c76807dc4a6db8def26c3ba53a64cd8781029ad02523ba60",
    "forge/provider_preflight.py": "4269496bcb25ac507d5fcef3eeeb51aafce1bd007acada4c8e2a2a6ef9033a23",
    "forge/providers.py": "eccb837969282618661e91788d0657aee090f113adb169e1edf671cd8c86eceb",
    "forge/quality.py": "68ee40afb7527f875e6d71d21226045c755911ce663eff2d88d526e5fdc32d75",
    "forge/reanchor.py": "3ad887442483c08a7047ee6fe79a871766f0f295e05cb440a3c136a12ca2ea86",
    "forge/recovery.py": "e3ccfd05e6f5d8177be70dcfa0a111c0665c2da876979c3c0437b56edbb1a667",
    "forge/red_runs.py": "74eaa12b8d88721da4f58b606ad5424e6362a9a4f77fc5a25bc22213b2ac9985",
    "forge/rehearsal.py": "2219ed587e7302d3172b4b4d9dae11cd192644f6eac0f7898ef813edfcef7a16",
    "forge/resume.py": "f7b4135efdc01c7e22a5eabc99990aca95e2f246d06cefc1ac085a8219a2b173",
    "forge/review_diff.py": "177e700a5fab790bc617f4df777dda21264b204e38064607f4a1ec1a681705a0",
    "forge/review_findings.py": "7ccdb7f26943045bd6079c5ac93b4eece2f89a3d2165af8dca6601e2acc9e2ca",
    "forge/review_map.py": "465e319ea4a1fd490e2fb50aa0487828addc9b1eef796eb6c06164827d932e5b",
    "forge/review_packet.py": "53b5b288d7d2da80ff0bbe83546b0b13c88b882989ccd1faf584b175c306d020",
    "forge/routing.py": "ae695275fcfa317740ae5a86b2507104f5fd2a8779df8c9cad39829c4f0e284c",
    "forge/rule_briefs.py": "f45daa28c3c2f3c29945ff47a071269f2ad9884e15452c073230f227467abb79",
    "forge/rule_sources.py": "8bd3c6b22811cfabd75d674017c2b671c5a5691f17e91b3eb43f417c5fea463f",
    "forge/rules.py": "2ff00c2ac0c6261a5dc10ea6d5a3a81d8e452d3d7cf6e7d6bf9230c07627ea1e",
    "forge/scheduling.py": "36085c7cb319c276179b91cee745ca9577d837f20768bcb5e71aba798eff995c",
    "forge/scoring.py": "c1ed88e4b34b59f0c951334f797f9577296d0a41e56d75132d6280d547155296",
    "forge/sealed.py": "d4ef5d5b4c999c3e1546cf41e67f148af69669df478449d6cfe927e3b3644feb",
    "forge/section_groups.py": "601b5bc793fed45477d7cba502c5a008af318045e06f1067821ab87fa0425d61",
    "forge/sections.py": "f236e0929ae1da8ebbca485e4298dc25595b51d97ebdf261ca69611fa6d72959",
    "forge/secure_io.py": "2c529854508436ff083d3a01c1ad97de4b5e5a532c1365b28a173c0cd0401108",
    "forge/session.py": "87d35fb6a68e016f6480d7fa083842022f535e4c5385529202498f71b4bbbc02",
    "forge/sources.py": "685f39268bd6d9eeb977a851571ee62e5cfa85c128eebbd36ed4f03e47947f97",
    "forge/stable_update/__init__.py": "d5653e1f10d102baf2fe62e636d87b8547c4af98f11598af591e06561c6b6b9b",
    "forge/stable_update/claude_updater.py": "0cce34934a6fce3b71ee0ac40ce714a3ec19904349437f58ec15f65d22beca3d",
    "forge/stable_update/codex_updater.py": "5487c19b728c0869b0436d67717f6f9868e73daf5451a4e0279107e67cb221b0",
    "forge/stable_update/common.py": "aee63980271c77d442eb324ed5b115ba5f114f76c22e5c286c130261019d18b9",
    "forge/stable_update/update.py": "e33ae0b645a275ca002b6bfa289773340f1515f91608373d9e90bceefb851930",
    "forge/state.py": "41b719a3e081fc0beaff0f4b207f28b1d816e4d30248ea4de0e9d1291c036bb6",
    "forge/state_first.py": "83d5cd40b162016b984c4503593189e78322a6596db11ff08d88319e25bdc1f4",
    "forge/status.py": "f5f1d84f96362c4dbf09fdc8a327516a99a8bd5140b38c10fccf56fa0ad495fe",
    "forge/storage.py": "e9b33c95cf02451327bf2eca2737db85aab8fd8b2ca78052fff8e4b55713f3f7",
    "forge/team.py": "1e9440ff7906e47a4d6eb56db9f6bb229b2ce5997d9a4365eb1ed334251f410a",
    "forge/team_cli.py": "549154caa03bd39ea4e030ccfebb1759cd41bfb70e66766e73d6e0481dee27f0",
    "forge/team_config.py": "eaef3ea50082df7fc4a5ca7207d1990fd525fe13a4379d741c42d0dce5b673a4",
    "forge/team_dependencies.py": "60219c09be982e843f2e65c1bd9de0036d7a9938f9ad2742e273dbcd5f936b72",
    "forge/team_git.py": "0e0cc1489f5d60b89f2893f0bab1bc84b426c228074caf6eca6deb9ef84c52ee",
    "forge/team_inbox.py": "1af61db39498803c56ec459c20581cae4472070aea9a343ad4e6ea66189715d0",
    "forge/team_plans.py": "aec6833684b9c04b8f38ffdd04901cd6bf2e974d4a38613769daf7f1c9996438",
    "forge/team_state.py": "d8b558b05472e775be7b5b53b9c44e44e003a8e07cac912c3ac6971a98193a39",
    "forge/team_workflow.py": "7e512fadcc133510256663d5bfcdcb614ecddc374a92028cf7bedb36fa6e18b4",
    "forge/traceability.py": "30a9d61f074921d7cd900952405739081771b5218703293baba044c8ac2e7ea4",
    "forge/transaction_io.py": "1dad8fe6dab8d7d59b4bd12f9bbbd44200d7f661d8d1cc58c43b7cf93524a467",
    "forge/transaction_state.py": "1ee1194d0816d63b3c4afae1ffd21408ed6251a013a50eea934f894a87fc3c8b",
    "forge/unit12_adapter.py": "e46f06441ddce35225be69ea559ce910b9b71c5fa5d0c5f0e98677fd8298ba36",
    "forge/usage.py": "11d22d29a7236c59355af5276077f8dfef0d63d29a7ccb23190746b0f35a9b82",
    "forge/validation.py": "1e3e795f6f0756c5dff70a0ce9b3f21d850089bf69410cee7cac59083207069e",
    "forge/verification.py": "9e950a87f539703db7fbeb7b80b26bf2897baaefcb9e50ccf82bb2fd5bdc7d63",
    "forge/verification_allowance.py": "a380e9271095e919b98ecd24d77e68e01e252897e613190810db6e09ef050c28",
    "forge/why.py": "1e33d0ecc70815fcb605d97a04d2c0039ddaa799e89577d4eec2bb1aa46e288b",
    "forge/workflows.py": "d51dfa9a15fc851d07cde038122e08c19e9254bacff6b56573207cc13dd313eb",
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
