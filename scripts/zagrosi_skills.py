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
import shutil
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
    "forge/changes/__init__.py": "b70c0deea4fcaa0c4429a7f3d7f88342537633fbc190121c0f536e3ca9df84ed",
    "forge/changes/change_snapshot.py": "8c80a1f283063f66a5fad23a99bf02797afa33ccdcc1abd5de4cd5183177dfe1",
    "forge/changes/diffs.py": "d801d58e5704c36150bae7e5bf7428fdd3675fe9a3e5501b65690b1024cd461c",
    "forge/changes/git_listing.py": "6b91f15cbb792dd7345e96d842a1c1740e0a975a4edabbe6f1e6570d9a26bd35",
    "forge/changes/impact.py": "65597179067ade689cab4834282d0ff63758ae3a018f8186d7885342d3b3b737",
    "forge/changes/integrity.py": "17a8ea1c18c4431138db9e65bb7c15c78baa6ceba5b2c4c4ce65c9760d2b6592",
    "forge/changes/leftovers.py": "c992803050b725940ae724eb1e54f6b9e4d6468ac56151e20584dfd875e05866",
    "forge/changes/provenance.py": "ba776e474e91ff198c764524f749f2fb7022af6950c4b01f1863567b5c4281b9",
    "forge/changes/why.py": "96398c23ad2299f12672d6136a5aa22fba79a943a0dbba32a2337f04be100da7",
    "forge/checks/__init__.py": "60c4c0d5e6d3431a25b64c49e2f299f7abb7ac23bda5d8049e3b3731e56d667c",
    "forge/checks/before_runs.py": "45c96242b6c564a80d5befd055515700acce857a69df787011bf68276ac550ca",
    "forge/checks/compatibility.py": "7d12b15d208c84221536c9f2697a5025c1c88cce865cb7afc614d050f276f376",
    "forge/checks/debt.py": "daa4455f063984d287d62cf0dca8680d61d1d0e943cfad7586ad8fad7a405335",
    "forge/checks/differential.py": "7e8f85c21407a5c828cdda26bd8aad9d74224c05251e1397d73cc5d7d5f1f49e",
    "forge/checks/mutable_inputs.py": "303904cef67b0eb463a838f69b3535bd38f22644101cb74b5eb9916c0e6e5a83",
    "forge/checks/own_change.py": "2293989fa82fe7493a7f1894ae5ccd99a9ec8cdcd5eb6bc05f062617004f6e72",
    "forge/checks/performance.py": "ec7487f2ff0cd2fea2d051d2856035699f1b77b8608cfd52abe0a5b3cf178e38",
    "forge/checks/probe_runner.py": "e394d0764e1083c3a5adc12ac8010f2f15b32d3a286777f7461af846856400d5",
    "forge/checks/reanchor.py": "1b27e66c9032d887b07c8f6024b92b88c40ae1068685a215770a6fa2307e1a95",
    "forge/checks/red_runs.py": "6d9ec062ecf620b67dcfcb6fa2c40b5eb5fc4614e6487fd12042308821df4a4b",
    "forge/checks/run_counts.py": "029761c15ef8e202e5bab06eeefd64e1cb555b98ebc977232d1e63cf94e54998",
    "forge/checks/verification.py": "71864d771fd8fb96252b1f10b1cebdcaaab27d3916cc994aa5a47ca0246a79b8",
    "forge/checks/verification_allowance.py": "cdb9ce3f4086e3ffbb1c466d7be96d2c0b9c06bff83b05a0050289035a10ec27",
    "forge/cli.py": "5e8569111da2c20b3e2795932c791ff6f87462d5fc62db7963e48cc030ec4ebc",
    "forge/core/__init__.py": "b5c64fa5a71cf4dc8eea53814e239bdc1efc364e3efb1b2fd5b50d9189eff309",
    "forge/core/child_process.py": "2cbb1577ee387ef892842b4ca4707a91ff82f0cceda73e50ae6da53c5874ba89",
    "forge/core/command_args.py": "76b73c48a61ab5950d5d949b6c473514046e4ccc5c3db5361bf50d0c29024266",
    "forge/core/markdown.py": "f711988df1e824e48469671eefc2f8602624bf1bf46e10cad0615a6e7b230503",
    "forge/core/models.py": "e5d323db12a99ab56fdb9cfae4cbb14130c6b71ef2cd6e10b270f5bc7cd155d8",
    "forge/core/output.py": "825710d6eeb80c8f90c63601078db12162223e4efd7bdb9ab068d04c0edbac6d",
    "forge/core/policy.py": "0bc2884c56119b45523d1ee15bd0a45f3a03a9359c30cea1b4d2cd3dbdd96420",
    "forge/core/quality.py": "68ee40afb7527f875e6d71d21226045c755911ce663eff2d88d526e5fdc32d75",
    "forge/core/redaction.py": "76cd39d200fc2212eff852913d02b486f7fe6557055f04aa7d5d32fdd57cb446",
    "forge/core/session.py": "87d35fb6a68e016f6480d7fa083842022f535e4c5385529202498f71b4bbbc02",
    "forge/core/storage.py": "a3ef9ca5520801d8670a1af5063b21ad150827676c58d8063d157099e7920ad4",
    "forge/delivery/__init__.py": "ca634a47d0df4bad55f675010b7775b1da6b2abbdd0d310cbf3ee6bba426c9f0",
    "forge/delivery/attestation.py": "fb2651a6f069be6ed4fed01cdd7f5b65c2bd398d8c6d6eb79e372f1c05f97544",
    "forge/delivery/attestation_records.py": "885aafa029050cd3ecad37b5e6d0eb1f86da3529406e7867a447e1a48cdd9595",
    "forge/delivery/certificate.py": "f55b832ca9726c97c34b94c1dc44f18c591588c611ff84627e55b154edd2b331",
    "forge/delivery/delivery.py": "863b8105a90f12c06016dde7956905618f09803e0ec442c418f35ed62a78f805",
    "forge/delivery/delivery_artifacts.py": "dc83b921f38e57c1cc06d373577be7b31c3cab016f6c547bedbe1f71bc0bc84c",
    "forge/delivery/delivery_cli.py": "2ed058b977fc5016070033b5eb4649b437ab3d9e0402439a99a7b725344fd676",
    "forge/delivery/delivery_group.py": "661188eec8e6266adcd7fe72ac074edab60d9abe102d3778bbc5d0cb869fc627",
    "forge/delivery/delivery_stages.py": "5eab03617d69891d7dcb0c35b0899feaf423519ccf4f420c86e203bdf46d9704",
    "forge/delivery/delivery_summary.py": "a46369c41c72586654850b357d220c820d7e8c12668ccc9d27a9965126235232",
    "forge/delivery/delivery_sync.py": "9f079bad04ba89e6e7b4b5b4c0eb0faa0e6ee68626f0d3b3b0059300c97b6db4",
    "forge/delivery/event_intake.py": "3eedcc93ac9d9b21f0ab300831d6700368b627e89635d2e0a0ec92a9a171b30d",
    "forge/delivery/experiments.py": "a6092b256daa956ac96888dd4cf8226740c3fd8523927d4c965b5df8654ce8ee",
    "forge/delivery/json_schema.py": "3d039bc58accacf940466da5412ab4fafe4827611a66128fa870a61aa3d96685",
    "forge/delivery/outcomes.py": "64378b1fb95af219146c32e1aaa2b1dad942d459f9518eb4030d9eea6a11bf25",
    "forge/design/__init__.py": "a663005c7566638608eee3bca2ff361fa784632261df74aca4a00b0164eef995",
    "forge/design/browser.py": "8ca8d942552ff28c6be2acac93e0204d21777dc0bdce9da38edc86e2ec4d91b7",
    "forge/design/design.py": "3fe13748d365d147ad840ee9e4847bf3c921d172400b4adf961afaa6ef850d48",
    "forge/design/design_check.py": "c2423a4fcf61ed7de3928b7c160037e5dd0a0a95730ce8340d9242e535967b57",
    "forge/design/design_cli.py": "4293914c7f04091dbd4639e53a9d7dfce0048e301b99ad60c1975eb50c8f00a9",
    "forge/design/design_look.py": "80800bd77a15fc468da48fc7856a4a6babf3375b26dda1668db908edb8e26dcd",
    "forge/design/design_pictures.py": "6b89c16204916caa2230ba67798f03abc2d7036a2d8954b0e454b86b53540b1a",
    "forge/design/design_plan.py": "1ed95784480b9e2e8606876d91e5139dfb7253497dfb113efc4114026791db1d",
    "forge/design/design_type.py": "7359528279bc5bfb28be746d8191b74d07537fdaf8595db730f87502f6bbc850",
    "forge/design/design_words.py": "480e86a3540686cea5b42517ffa459fb757a705aafd717e897d1586191b1a6ca",
    "forge/detached/__init__.py": "2e492a626dd1310ff51f8fea032f4af2fe41e05ae69d695c68aa87cae781cef0",
    "forge/detached/authority.py": "d30fb4cfc4b424243933cf849addd5e1e6e64466a97314172a14cbd6675196a3",
    "forge/detached/detached_authority.py": "1d26d0cfed317d8d3fe93ed82c0ddb90af4bf0b3e672e1afaccf4e7ab917435c",
    "forge/detached/detached_context.py": "45af930f8016774f23adfbc18bb8c16aec9b6510573af003d08bfcb668d3631d",
    "forge/detached/detached_contract.py": "bb8123cdc0b687b5664ce454a7c3c4d9690211a30f97a737ddab054ee5548b5a",
    "forge/detached/detached_progress.py": "6b842fffd3372d3350955183885957da7edc9a7a515bc4e6304412afeb6dcc5d",
    "forge/detached/detached_record.py": "fd1b5f6ddac202f940e4afe13a5b417a18d80b522a033dc8142430cca4866293",
    "forge/detached/detached_setup.py": "c53d993ef7f2d15ea63924620c81610799aab266022575a21716f7d19d18e1dd",
    "forge/detached/detached_state.py": "c8c0f939ce8edc514d08c8bc0ad9e9faea33ebfe40006022e9cff7336a5126bc",
    "forge/detached/handoff.py": "db0c3c0ac7e7bc0304dfec825be3ae65951a3d6707627946e4497746ed2cf0be",
    "forge/detached/handoff_host.py": "e518796ea2b8fe74e84e13d6157735e831aadace3173a59316cb7279947d00ef",
    "forge/detached/handoff_wire.py": "dc158265940fef98d071f4b4d2355aebc5d6d5a3a5182dee49d9220fc50d90fb",
    "forge/detached/locks.py": "3faaee1b0daa72f432c72eb582b340085d36268ad168703b8a89d10a144fac24",
    "forge/detached/pinners.py": "651fdc24d133b8af0f404657a08d7e4307e505587898e6a1734b84660ed80743",
    "forge/detached/planning_snapshot.py": "ab2218d4e122731b7fcf988bee92903a986badc89cc273592df23f2ff01abf32",
    "forge/detached/processes.py": "12e07dcceeeebba7a6270d3f2c0cbea3d6eb6cf758d55356ba3c182b93b1289a",
    "forge/detached/recovery.py": "a9c8b7bb35373ac3b82bdd0684002d5f7c9d60ba72429d41aecaec3e7368dd35",
    "forge/detached/secure_io.py": "72adc2feaef79f95a67410092bdfe20e6d8eb88177e1b35be290ae7444e22fba",
    "forge/detached/sources.py": "0a3aa0e63ae32883666904e23235dfda8b8afc4a041978140694476b6ed17cc0",
    "forge/detached/transaction_io.py": "031dfa7c31d9d48d3117e48f65519a3fb87c123729a4d65f95ffb24603128fdd",
    "forge/detached/transaction_state.py": "1a5eed4954646ef218b05e045d765ba2d891e7b2af8c3c4969cbb96dff55be48",
    "forge/detached/unit12_adapter.py": "055988f51456772c1fb4c4251ca5e8d1374445b577132273db3c8c76309ba327",
    "forge/guard/__init__.py": "feac4ef2a00aa094f9e02806cf9beab520621297d503e5510266e18c08729106",
    "forge/guard/guard_data.py": "668397c1c19cc3560c82212c980c467b10c8ff2b4ccf2c9a8e5c52bcde5fbe4f",
    "forge/guard/guard_shell.py": "f6002e67909ddaf07b466e4824af035a58ad115d62cafb0c375173045a50c5a0",
    "forge/guard/guardrails.py": "a1ac66955beef87e7082ada61984fe833c70906e89defc447caf99e1a37ba32d",
    "forge/hooks/__init__.py": "9913cb6f067e5b29cb0caa945be70544c7f03b0716e5afc6269ea2c721474937",
    "forge/hooks/finish_check.py": "4dd17f142a1bf674518f27e35e8e4b47547675b1bc4ca3dcfe5152ca82023827",
    "forge/hooks/hook_calls.py": "5dfe9cec9c06b1a75f1bc6b0ebd65406cec25993b7a4c2c3aec1046a13c457b3",
    "forge/hooks/hooks.py": "b96d75256e53881c9a99cf589dc571117d46de86fc374b431fe69716ab2ad604",
    "forge/hooks/rule_briefs.py": "a3010d945f0dda1b8ee08f25ab0c889f3fc70e489c386fcc7c052578cfa4a4c6",
    "forge/implement/__init__.py": "675f86ffac4baa687afdc845ce5654eed0c8fda7d1a9509bdec0dc75322917e3",
    "forge/implement/actions.py": "be69940e6fd802fbf6dfad22b8c8464de9e16b5a18e1837b0d38ac45ba4f40dc",
    "forge/implement/build_measurements.py": "4b96bc00810143c06d525b074c75944b1abcb39e74720787b0d4e808894e8e69",
    "forge/implement/carried.py": "5b29450e1b8eaea09ae681d92aa6fce3324a247d0070f5e11406854328585965",
    "forge/implement/debugging.py": "084aa08a6b81d0691ad50eb628377aafa095aec1d5d879e023b31d2c2d1c9d7a",
    "forge/implement/direct.py": "09e30ec9f0da1c74a79b7be4a5184c64c599f5b025b4fe85697223e5e8262b95",
    "forge/implement/resume.py": "0d90cd6a99a2a8d6fabc4a90d539e0cf702d7d3831c693033ea77853108368ad",
    "forge/implement/scheduling.py": "a6532ddb94d3f28c9f8892ee098c7afef3ff40d1577231f813663beeeb320229",
    "forge/implement/state.py": "54ffdf4d5be6855bae21e7164ee310da81996de32d022a9d7981ed2ed6b42233",
    "forge/implement/state_first.py": "e768a5183d11fb8eaf14d624c20a8815b615beb8055818ceb5880e337bf54f33",
    "forge/implement/status.py": "3a9d4a7e7ac43c4748b3d7e56685f12f659c9a5ce648fc4a78e29eeb223ff0d5",
    "forge/implement/usage.py": "677bdefc551ca24e938e15c460e053c1eff94d19f09cd870f515e0effe7c9bc4",
    "forge/implement/workflows.py": "d1e1f4ae4410d9594dacba390b3c9555e90e260dde90932f8b7732aa4180d065",
    "forge/install/__init__.py": "91bb36016c8aed47f91387d20420610732a17add2acffa6e9601974fc2910766",
    "forge/install/automatic_updates.py": "01a7775275052e65828b7a1b3e2fe17feeecf4615f5ebab6416238d8b7bec86e",
    "forge/install/capabilities.py": "4cbb8144c2ba4956cdcc31c0797a19fd94ce5813d3e4814cea62dcea6f385b3c",
    "forge/install/codex_config.py": "6f7c71c5adfef9d2f9b841e43409b48156ac541ac165531286ac9e7306782d89",
    "forge/install/doctor.py": "25c0f876b14c4a97163c02b43f712c4e859503a6de5159d1ffb0bf8f5358cba0",
    "forge/install/hosts.py": "eab7e185aafbbb121a7cc424f25d3d9d9d7b4bf57d7d533a82f5124db38210cd",
    "forge/install/installation.py": "af1bd9b15f931c6a761545734b4dc8f535ceae19dbfc06167793443a2d8120e1",
    "forge/install/plugin_cache.py": "0232e974521404bafbc934d280a8c1f294d4d52a9ade7e779df20a451941a884",
    "forge/plan/__init__.py": "3f741006f9adb19234843d3abcd579c66911903a66cd79dfdaefcd4950040597",
    "forge/plan/artifacts.py": "64806365b2b9fed01ca244e74ee4684705222f5b5c6ea035985893148c1424b4",
    "forge/plan/context.py": "6f71c20b5ca0c1a96d65948c6146ef1a4a330247b805e2983860ed6d60310f04",
    "forge/plan/context_links.py": "542edbb49d4f74fcbc01e7c5e24d086bd09cab13dac7f987b0960bf6a4647a9c",
    "forge/plan/decisions.py": "2bdd17c52588ab1568bc9e7d44e98682ef0d3d8b48401439e64a771d56b9699b",
    "forge/plan/evaluations.py": "aa53073c3607e6a92620741d797fa234dc9b81b4655b839b8af407ecddc0a268",
    "forge/plan/evidence.py": "a168b659cf042f94bfe4a5d751bbd00a735bb9787e2f738a6df3db2acca83972",
    "forge/plan/example_rounds.py": "c64fe0e528f3726e6acb5781942f3f9656c5dae789c26040a9cc0671f8a8304d",
    "forge/plan/flights.py": "d31f56d1ceb994956c9078fb8d5c688925339111fb42264f43ec502b0d5b01b4",
    "forge/plan/gates.py": "4042237878d8baa9ece22de5f37ab51e6dd2adef55dfe2a02f29b27ddc398100",
    "forge/plan/ownership.py": "10f40f73141405ba58271fb1f68f496e501e0eb85d1dd8483b21cf68bc751f9c",
    "forge/plan/planning_contract.py": "32844a833c1bfbf0159dd7966bff9b028e58863430705055e72954dd2ce019db",
    "forge/plan/planning_tools.py": "f1f78181a755038624ee0720d8ae6333c2760c7c7da93557c4e01a46a6c1ccde",
    "forge/plan/prompts.py": "6d966378bdfaaaa550cc27294ad4bae84c688302ce06b8430fcc242f33d7827c",
    "forge/plan/scoring.py": "6bfec987ae37a01fc270c619b384950e07f49916abf7e73f377c90a1f8177f55",
    "forge/plan/sections.py": "a7b319f80aab8c27e83e930287ee2b97ff19d99be2a12ce50792c30caed50ff5",
    "forge/plan/traceability.py": "2e263e600efc1d456c1444bed68e2f28349257c8184e5d442cb051041257a788",
    "forge/plan/validation.py": "30ece685d180b10dfc55f50a378bb385a64ff506e654c354f9355342329af348",
    "forge/project/__init__.py": "3bb69d71df1ae54e853ec26854ac741672d98a419de5568844d41b62afd7e207",
    "forge/project/architecture.py": "bfcb96daf9185fbc6bc01b83069a4b27244891c43537a6768a92a5f0a2e6e75f",
    "forge/project/brief.py": "dc334fa8dd1eea38f68874f310e2cb6e7f449f83bb29def3a7d6786b29be78f0",
    "forge/project/features.py": "fb823291a8daf13c04e85cbf43598011a4147f7645ecdc4bcc543c16beefff19",
    "forge/project/handover.py": "ee13f86910d4008cc11b3646e13acb06ec73a7f149186b94a5246dc61620482d",
    "forge/project/help_project.py": "764c4f0b731358a04ea3128576a5a23ca82302f735a31b56c412ccd2023394d4",
    "forge/project/journeys.py": "dff5432df34c639ecce87627507ff2984c750b92fadd4f1f6f84189d7edae6ce",
    "forge/project/ledger.py": "f48c4cadb1abb98b7ac7cfea093611051515b3934d77610d09efc89213df5e6b",
    "forge/project/lessons.py": "fabf0d8d44f74a2861869e003af90af1e3359e96da04afa83660aa25e4222181",
    "forge/project/projects.py": "6f4d77a0e4ebcbfedc3b649afa39794c4f07e2474bac190dbc64284c5197d2af",
    "forge/project/rule_sources.py": "02ff1d357f809404888c9c0cb50c9a29156cdbe441c78e888b13608e4343c19a",
    "forge/project/rules.py": "30842ec09882831b2b65e80d77177dfff6e85b1fd3180379b0caa8f7e47c3d11",
    "forge/pull_requests/__init__.py": "b8f1b2d73b444b543f5560f66f409b58e0adbf4b80562e6e44b54c2263681b2e",
    "forge/pull_requests/merge_case.py": "87ecfc9a559cd1f29ca93195884502d5477c9c3e70a1cde704926953ce1082a2",
    "forge/pull_requests/merge_leads.py": "8ffd5b1eabf5751e432d11f22b140bc25809cefc643fbae7e13265834eb7a349",
    "forge/pull_requests/merge_loss.py": "8cca88f6b9022afc041010f5457fe573322633e62c18fa2c5ecbd779270fc625",
    "forge/pull_requests/pr_conflicts.py": "adb4946cadc9306d55a0ec1c6345b818727d77126e2b93d97f4b9b86cc9cb688",
    "forge/pull_requests/pr_ready.py": "82a08053da8f394e73f888183588757df2de05b6568db6560051f895f5ea802d",
    "forge/pull_requests/pr_split.py": "5df39ebd1241ac702b54210691bfa5b7f579962ee81a4385bae0146ec8274aa1",
    "forge/pull_requests/pull_requests.py": "ef123e42b3b2f4dea07a01bc5fab0374eaec5fc86145669f093340cd76ba99b0",
    "forge/pull_requests/rehearsal.py": "418501372df60ffc3f2fd762a6f3e72f157aec46996d75ce798915a18fc5f7b7",
    "forge/review/__init__.py": "df976001aefcc42600dc0dc3352b048c80ded2fc4034f8b7897a3a03c2f820fb",
    "forge/review/doc_check.py": "3c026faa53adb3ce6cfb11513863f3f96cf6dd21af5bbbd23065aa81e4437918",
    "forge/review/exhibits.py": "e31af44fdbfae6aca36c51f314450a7aefc19bfe81fc16282a338607f13f43f8",
    "forge/review/prevention.py": "c21c1ff47207c7479d6850f3db86a134177a3734805cd9e6d63c8f54bdc2a12d",
    "forge/review/provider_antigravity.py": "5da278d70399ee4c77a9d7d778ecca34cae4ecc99cdea43c87d0dd17eaad7d8f",
    "forge/review/provider_http.py": "a07f23d2191b74e3a5e17d40a9c3a456d96bf4d7d4db9b48eae811c959ec75ee",
    "forge/review/provider_ollama.py": "0dbc335b6198297fa3c933a660002fa4a16d8850d2073243ebb3219f89301980",
    "forge/review/provider_output.py": "1fa6f05fb6857c93c76807dc4a6db8def26c3ba53a64cd8781029ad02523ba60",
    "forge/review/provider_preflight.py": "4269496bcb25ac507d5fcef3eeeb51aafce1bd007acada4c8e2a2a6ef9033a23",
    "forge/review/providers.py": "0f0f04fc7da5f55d7ecdcd1db0d2f08f2a034488073aa3b33284b39f506f2080",
    "forge/review/review_diff.py": "4a7424918c70fa1f7366bad3dbfff1f8aaac870c1a52cfc9c3e785ad3e6df2ab",
    "forge/review/review_findings.py": "274eecd9ccb88862b1bc45a506ab8b755cc2ba32ebde943824a2cbe2624bbe75",
    "forge/review/review_map.py": "c9e6b9a058ebfa64585b4e74920ba947e2b67d81b9e9425a70aa16d9b55c655d",
    "forge/review/review_packet.py": "39dc9c8a50f0919a989c3178e19ef589008ca73d1583740ca163fe48497ef35b",
    "forge/review/routing.py": "cafe070debe02073828ce2810d6b02e9c6c60e72ddec57853ce8a0bc4f7e2e3e",
    "forge/security/__init__.py": "ff10fe9767629fa4775ee7117d20f14312b0f5c6ba06a5a6bb6df5c1f90f1450",
    "forge/security/security_data.py": "e9029ebea2bcd5efd50c63f39fbcd5edce346fba29844d7b00ea1d5692159cf3",
    "forge/security/security_doors.py": "a96e5b22a15e8af39e31245026c9b3e2b949c7e0944f9671186f668b6b72ccae",
    "forge/security/security_scan.py": "f8f13246b9790438cf39dc5af5c2c8faf3f1df6c7cdfd0c25101d0c237d5e777",
    "forge/security/security_sheet.py": "6766d5a0709e133e85d410c485fd387c94a69b9329dc1125b331cc4d4cba80c9",
    "forge/stable_update/__init__.py": "d5653e1f10d102baf2fe62e636d87b8547c4af98f11598af591e06561c6b6b9b",
    "forge/stable_update/claude_updater.py": "0cce34934a6fce3b71ee0ac40ce714a3ec19904349437f58ec15f65d22beca3d",
    "forge/stable_update/codex_updater.py": "5487c19b728c0869b0436d67717f6f9868e73daf5451a4e0279107e67cb221b0",
    "forge/stable_update/common.py": "aee63980271c77d442eb324ed5b115ba5f114f76c22e5c286c130261019d18b9",
    "forge/stable_update/update.py": "e33ae0b645a275ca002b6bfa289773340f1515f91608373d9e90bceefb851930",
    "forge/team/__init__.py": "c7b9b54c49069cab2596525a4674a0a42106709eada91eb321e8fedecbd253e0",
    "forge/team/group_evidence.py": "c297046cbbd2e1045af8ee76aa8138158fbaf8d3a34bc68370616ed28d36b856",
    "forge/team/section_groups.py": "bebdfe3ffb568f4095ee1b49b76d1c3fcd8a010959e5121131594a166001a013",
    "forge/team/team.py": "56f0c8e3794652b35cd3e46801d52a9d9d4688519fbb848a73b3207752537fb2",
    "forge/team/team_cli.py": "abb5240e3d020eb16df0668c03ca2059a1de5916243b32b86a80aa991f387e69",
    "forge/team/team_config.py": "5253331480a58a9a45388fbcb914d4555a4b6a709151d3d4725af6d3d405bcf7",
    "forge/team/team_dependencies.py": "60219c09be982e843f2e65c1bd9de0036d7a9938f9ad2742e273dbcd5f936b72",
    "forge/team/team_git.py": "0447b9352e34a84be82e229ab22ce57d7e4d858fb1713c90d252b873e2c4c2ed",
    "forge/team/team_inbox.py": "1af61db39498803c56ec459c20581cae4472070aea9a343ad4e6ea66189715d0",
    "forge/team/team_plans.py": "5029499c47252dcb9614c10170b65e2a5ae32720dd7cc8c81d44fd03e303c8dc",
    "forge/team/team_state.py": "d8b558b05472e775be7b5b53b9c44e44e003a8e07cac912c3ac6971a98193a39",
    "forge/team/team_workflow.py": "5ca98d2ee69da14dc439ea06537697b805588ad8f5de92e6686616258e0a935d",
    "forge/testing/__init__.py": "2d1a488ee3e5250d03f8a23e2228ee4deaa3d313061b00264cad98f57b789874",
    "forge/testing/line_mutants.py": "63be8e6442d64735a8f1ca2a2a28ff23a2ce7671c46054e81f0528f1731ae243",
    "forge/testing/mutants.py": "1ed8a0e9b9dddf1797637b0a56e2b9d591b1897e4b4c44215fe307a9b1167df7",
    "forge/testing/mutation.py": "55dc0cc9187f4789ebf27a54a37ceea93c43c8ede37d3942473ac859922c8f2e",
    "forge/testing/mutation_gaps.py": "1b3d6451a099dca432660713ac5c56f24127791fe91e5f88e53bbf8d69b61931",
    "forge/testing/mutation_plan.py": "e9accbcecd31fa2c92a5c8949f8e03d7296fa12e5f8a44944e8c5e5e41a401ad",
    "forge/testing/mutation_stryker.py": "f383eb1275ee817f9a32947a39c671ffb056e7c29f9f7b1439b2f41279c5fce5",
    "forge/testing/mutation_workspace.py": "90c416739331b9b33d380d22081252ad558d08efa7edd07c9aa8b9d05d5b8eca",
    "forge/testing/proof_inputs.py": "180ce07c048bc65c127ae6acd132e4db02b28cd74f28cf755941730faf784c95",
    "forge/testing/properties.py": "95fff61cceccd95eae1ac85fac18245e8da20aa46da5e8c9ac5bc9e1f4d6ea51",
    "forge/testing/sealed.py": "5c6d4e8d729e6f0c2d8a60e602cb86156a0309c12d2038baba750806be869a99",
    "forge/testing/wrong_versions.py": "b57f931e714606438724a2b01356f8da5f4ea436ca467dd545f1592354b5b311",
    "forge/undo/__init__.py": "d8c78c53fa9f53c82bc2e021388d379140ba407bcab183c42be9c0cc23c610c4",
    "forge/undo/lost_files.py": "63741ca34af878e93e0230dbb483f033f4f73faa4954609edf37dad2149a3229",
    "forge/undo/undo.py": "18de4a17a68ebfa3a18664d525759fa4ead829df451578d3e31a985086cd2a6c"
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


# Hooks that answer without the other commands' parsers, by the function of forge/hooks/hooks.py that runs them.
LIGHT_RUNS = {"brief": "run_brief", "brief-reset": "run_brief", "undo": "run_undo", "undo-command": "run_undo",
              "check-start": "run_check", "check": "run_check"}


def light_run(raw_args: list[str]) -> str | None:
    return LIGHT_RUNS.get(raw_args[2]) if raw_args[:2] == ["hooks", "run"] and len(raw_args) > 2 else None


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
        elif light_run(raw_args):  # No answer: hosts report exit 1 and go on.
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
        return importlib.import_module(package.MODULE_NAMES["forge/hooks/hooks.py"]).run_guard(raw_args[3:])
    if runner := light_run(raw_args):  # Hosts run these on every matched call or prompt too.
        return getattr(importlib.import_module(package.MODULE_NAMES["forge/hooks/hooks.py"]), runner)(raw_args[2:])
    cli = importlib.import_module(package.MODULE_NAMES["forge/cli.py"])
    return cli.main(raw_args)


# What a hook's launcher does when the hook crashes, for the Python that takes over: read the event, say why, and exit 2
# from the guard, which blocks the call.
RELAY = ("import os,runpy,sys;sys.argv=sys.argv[1:];sys.excepthook=lambda kind,error,trace:(print('nicodeen',sys.argv[3],"
         "'hook failed:',kind.__name__+':',error,file=sys.stderr,flush=True),sys.stdin and sys.stdin.buffer.read(),"
         "os._exit(1+(sys.argv[3]=='guard')));runpy.run_path(sys.argv[0],run_name='__main__')")


def newer_python() -> str | None:
    """The newest Python from 3.11 on. Programs started from macOS's Dock see a short PATH, so installers' folders count too."""
    places = [place for place in os.environ.get("PATH", "").split(os.pathsep) if os.path.isabs(place)]
    places += ["/opt/homebrew/bin", "/usr/local/bin", os.path.expanduser("~/.local/bin")]
    found = (shutil.which(f"python3.{minor}", path=os.pathsep.join(places)) for minor in range(20, 10, -1))
    return next(filter(None, found), None)


def leave_old_python(raw_args: list[str]) -> int | None:
    """Go on in a newer Python when this one is too old, as macOS's own python3 is, or say what to install."""
    if sys.version_info >= (3, 11):
        return None
    script, hook = os.path.abspath(__file__), raw_args[:2] == ["hooks", "run"]
    if os.name != "nt" and (python := newer_python()):
        os.execv(python, [python, *(["-I", "-c", RELAY] if hook else []), script, *raw_args])
    message = (f"nicodeen needs Python 3.11 or newer, and {sys.executable or 'this one'} is {sys.version.split()[0]}. "
               + ("Run it with `py -3`, or install a newer one from python.org." if os.name == "nt" else
                  "Install a newer one, such as with `brew install python` or `uv python install`, then try again."))
    if hook:  # The launcher prints it, and the guard blocks.
        raise RuntimeError(message)
    print(json.dumps({"success": False, "error_code": "python-too-old", "message": message}))
    return 1


class HostStop(BaseException):
    """SIGTERM from the host or SIGHUP from a closing terminal; unlike SystemExit, in-process gates cannot record it as a result."""


def run_program() -> int:
    """Run main() as a program, unwinding on SIGTERM and SIGHUP so execute() stops its own child group and no copy stays behind."""
    stops = [signal.SIGTERM]
    if hasattr(signal, "SIGHUP") and signal.getsignal(signal.SIGHUP) != signal.SIG_IGN:  # Windows has none, and nohup ignores it.
        stops.append(signal.SIGHUP)

    def stop(signum: int, _frame: object) -> None:
        for number in stops:  # A closing terminal says it more than once, which must not cut the clearing up short.
            signal.signal(number, signal.SIG_IGN)
        raise HostStop(128 + signum)

    if (code := leave_old_python(sys.argv[1:])) is not None:
        return code
    if os.name == "nt" and "PYTHONIOENCODING" not in os.environ:
        for stream in filter(None, (sys.stdout, sys.stderr)):  # Agents read a pipe as UTF-8. Windows gives it the region's code page.
            if not stream.isatty():
                stream.reconfigure(encoding="utf-8", errors=stream.errors)
    for number in stops:
        signal.signal(number, stop)
    try:
        return main()
    except HostStop as stopped:
        return stopped.args[0]


if __name__ == "__main__":
    sys.exit(run_program())
