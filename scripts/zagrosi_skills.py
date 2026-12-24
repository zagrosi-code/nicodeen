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


def _unlinked(*paths: Path) -> list[tuple]:
    """What tells each path from another one put in its place. A link among them is refused."""
    identities = []
    for path in paths:
        info = path.lstat()
        attributes = getattr(info, "st_file_attributes", 0)
        if stat.S_ISLNK(info.st_mode) or attributes & 0x400:
            raise ImportError(f"Linked source path: {path}")
        identities.append((info.st_dev, info.st_ino, info.st_mode, attributes))
    return identities


def _read_sources(folder: Path, names) -> dict[str, bytes]:
    """A folder's files. The way to it is walked once for all of them, from the root down, and no link is followed."""
    strict = all(hasattr(os, flag) for flag in ("O_CLOEXEC", "O_NOFOLLOW", "O_DIRECTORY")) and os.open in os.supports_dir_fd
    if not strict:
        way = _unlinked(folder, *folder.parents)
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
        sources = {}
        for path in (folder / name for name in names):
            before = _unlinked(path)
            sources[path.name] = _regular_bytes(os.open(path, flags), path)
            if _unlinked(path) != before:
                raise ImportError(f"Source path changed while reading: {path}")
        if _unlinked(folder, *folder.parents) != way:
            raise ImportError(f"Source path changed while reading: {folder}")
        return sources
    flags = os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW
    directory = os.open(folder.anchor, flags | os.O_DIRECTORY)
    try:
        for part in folder.parts[1:]:
            child = os.open(part, flags | os.O_DIRECTORY, dir_fd=directory)
            os.close(directory)
            directory = child
        return {name: _regular_bytes(os.open(name, flags | os.O_NONBLOCK, dir_fd=directory), folder / name) for name in names}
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
    modules, hashes, folders, root = {}, {}, {}, None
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
        folders.setdefault(modules[name][0].parent, {})[path.name] = name
    if namespace not in modules or not modules[namespace][1]:
        raise ImportError("Package __init__.py is missing")
    for name in modules:
        if name != namespace and (name.rpartition(".")[0] not in modules or not modules[name.rpartition(".")[0]][1]):
            raise ImportError(f"Parent package is missing: {name}")

    def verify_sources():
        checked = {}
        for folder, names in folders.items():
            try:
                sources = _read_sources(folder, names)
            except OSError as exc:
                raise ImportError(f"Cannot safely read the sources in {folder}: {exc}") from exc
            for file, data in sources.items():
                if hashlib.sha256(data).hexdigest() != hashes[names[file]]:
                    raise ImportError(f"Source digest mismatch: {folder / file}")
                checked[names[file]] = data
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
    "forge/changes/changes_cli.py": "6863856a542164cbde1006cc87d184c6e4373fff669eacbec38940321fd39456",
    "forge/changes/diffs.py": "ff9ad86223dbabe5811405007b6415dc4784de4dcb37efcb3ae2d4e851d8752c",
    "forge/changes/git_listing.py": "a070d2d37728002e154aef257dbfa9ccfe2ec580b722a867d1f3029f94659ce8",
    "forge/changes/impact.py": "14e8bbdb89aa94d073946741e3938ce27e03d6e85258277fb2920f7c6199d446",
    "forge/changes/integrity.py": "17a8ea1c18c4431138db9e65bb7c15c78baa6ceba5b2c4c4ce65c9760d2b6592",
    "forge/changes/leftovers.py": "1a515b71d04d49db7352f2501c3302d71fd192a6c9105449e9b5545eaea8c617",
    "forge/changes/provenance.py": "ba776e474e91ff198c764524f749f2fb7022af6950c4b01f1863567b5c4281b9",
    "forge/changes/why.py": "a132f1e5f76a8d9278b2772725df2cc6bd8b35f128b838ae21326fd773d05163",
    "forge/checks/__init__.py": "60c4c0d5e6d3431a25b64c49e2f299f7abb7ac23bda5d8049e3b3731e56d667c",
    "forge/checks/before_runs.py": "e64c9501323ac6b73cbdb9be429c32d1aecb4db74f964844dfa78ffe2149ac64",
    "forge/checks/checks_cli.py": "b6c888733a33203b0fa0ef574637c413b4a5d327e24480e5b458a70aee29d528",
    "forge/checks/compatibility.py": "22373d1b3e761348db814b92eadbeb07b45b35726408b7e4dea36ebd541419df",
    "forge/checks/debt.py": "daa4455f063984d287d62cf0dca8680d61d1d0e943cfad7586ad8fad7a405335",
    "forge/checks/differential.py": "768b8cfc688c3b798f335e7a98ccd17cde3a70d57a4bce0201a674a19a1e18f5",
    "forge/checks/mutable_inputs.py": "c0414b6b51a26b0cbe0a5728e96280f2a33e04cace2842868886933c435d4464",
    "forge/checks/own_change.py": "9cf4d5255ebb1e328634b1041bf16cd47251db484ab92f1d5f313298c3248f33",
    "forge/checks/performance.py": "ec7487f2ff0cd2fea2d051d2856035699f1b77b8608cfd52abe0a5b3cf178e38",
    "forge/checks/probe_runner.py": "e394d0764e1083c3a5adc12ac8010f2f15b32d3a286777f7461af846856400d5",
    "forge/checks/reanchor.py": "1b27e66c9032d887b07c8f6024b92b88c40ae1068685a215770a6fa2307e1a95",
    "forge/checks/red_runs.py": "6d9ec062ecf620b67dcfcb6fa2c40b5eb5fc4614e6487fd12042308821df4a4b",
    "forge/checks/run_counts.py": "029761c15ef8e202e5bab06eeefd64e1cb555b98ebc977232d1e63cf94e54998",
    "forge/checks/verification.py": "9afc60824433e16d172e62e40a6e21032f31300996f9f865dda56b1fa9f82a65",
    "forge/checks/verification_allowance.py": "32807eef99c3d3fc314384eef7b38b3bc8dd6a0efe2b238beef53fde3706779b",
    "forge/cli.py": "be3df2e0d03ad5a935a0fd7572ac4436c1d5e67bfc890a9f347b45604e301e6c",
    "forge/core/__init__.py": "b5c64fa5a71cf4dc8eea53814e239bdc1efc364e3efb1b2fd5b50d9189eff309",
    "forge/core/agent_view.py": "d44ad7f14904f30f046e37876981be61930e7e195cc0fe88d581588d7e72d941",
    "forge/core/child_process.py": "88eca8552cab2d924fcaeb68022238e3d1c3332f701436f835ac6dd9e842c000",
    "forge/core/command_args.py": "c92aaaa42954e347f37802b56ccfc49a34653d1d4b1ef9b914ce71bd515b4ae9",
    "forge/core/command_catalog.py": "61ce7fc4c7484f292f458408c7535c5cea5ea9b452babb9b8e19a5c01f415fea",
    "forge/core/diagnostics.py": "c64e17223795d5a3ad4208ee8c357a55084fe08776bde325e351566ae2e1bbc4",
    "forge/core/markdown.py": "a3dadafe84e3860cfeb3d75ca544f1de940d1cad01dcbf394459afd019548fd3",
    "forge/core/model_names.py": "d7e41901fac1ef9f614f6b14462053a7faf314cf5103e54414596e28fe9e8219",
    "forge/core/models.py": "93b6e03af6de50b488e08971709000da302014e992ea50faaeee5331bb6fe300",
    "forge/core/output.py": "0a3dc4cd237490203416f7c81f147f0d753a153f680ec0ee157aff8c17301213",
    "forge/core/policy.py": "0b70f9f4498b14d5d041a78ea2b01e622fbb460e0516c73cea8a474d27c1b731",
    "forge/core/quality.py": "5d71f8efe1a27003f8e8eb6cecd2d62843eb2a356d0530c502274d9f1b22e69b",
    "forge/core/quality_profiles.py": "3d74a4c6a2178e1e538802da5330bc3b4ecdefc43f96b3faa6ac6a96610657eb",
    "forge/core/readable.py": "d6e0cee4a2a376f6bdf1c2d0dc05dcf8bf4c7ff1b8bf369ec011d7bf31f323c2",
    "forge/core/readable_flight.py": "86d136460620e3c4d74775641a13a45e0b6b82859742fe9500de78297d066960",
    "forge/core/readable_run.py": "46ccf1a66c9d87882a5a9a019d39f626d162e4fc98cc9c5c7e1a485f2562f86e",
    "forge/core/redaction.py": "76cd39d200fc2212eff852913d02b486f7fe6557055f04aa7d5d32fdd57cb446",
    "forge/core/session.py": "ebe10974347b029a042e5557117c9db28e3d8dc3cb0fc948de473300415b54c2",
    "forge/core/shared_options.py": "61711a18a4b76f9f2155df7c942fc92e6e95f2939fa3f2bcc6f451385fa9298b",
    "forge/core/storage.py": "5d3fc36b3a4a2304684b346479b358b451e0ab544893ce97664c24ab482e144b",
    "forge/core/term_groups.py": "b0e575a428e347755bb7b1cf7654dcbd325636fa92b841bc35b050931ae486a6",
    "forge/core/word_budgets.py": "86eec34457affe1c0e5a6b88c23389623d9f32b36a2a4809b6df48954e063e7d",
    "forge/core/wording.py": "2d1c5ac0d21dfb1710b9f62e94fe73c963e214d67d8fcc27f62b16e1b06c84df",
    "forge/delivery/__init__.py": "ca634a47d0df4bad55f675010b7775b1da6b2abbdd0d310cbf3ee6bba426c9f0",
    "forge/delivery/attestation.py": "f8023884a1ab5b156f2bf50960b84fbae296d119c6e0d3b4de137aace628327c",
    "forge/delivery/attestation_records.py": "885aafa029050cd3ecad37b5e6d0eb1f86da3529406e7867a447e1a48cdd9595",
    "forge/delivery/certificate.py": "20e5df88aa91120a1f3e597270da8ca53034d86dbde78be6aa8627f80e42f11f",
    "forge/delivery/delivery.py": "4ad475c4884d8c57ee29a688e35230bb8ed59d1a820721d0e637379494699d50",
    "forge/delivery/delivery_artifacts.py": "dc83b921f38e57c1cc06d373577be7b31c3cab016f6c547bedbe1f71bc0bc84c",
    "forge/delivery/delivery_cli.py": "57e0238b37ff819c01995241300fd9ffb4b79dc7c0bbaec6a89acd7b9013ca96",
    "forge/delivery/delivery_group.py": "661188eec8e6266adcd7fe72ac074edab60d9abe102d3778bbc5d0cb869fc627",
    "forge/delivery/delivery_stages.py": "5eab03617d69891d7dcb0c35b0899feaf423519ccf4f420c86e203bdf46d9704",
    "forge/delivery/delivery_summary.py": "a46369c41c72586654850b357d220c820d7e8c12668ccc9d27a9965126235232",
    "forge/delivery/delivery_sync.py": "9f079bad04ba89e6e7b4b5b4c0eb0faa0e6ee68626f0d3b3b0059300c97b6db4",
    "forge/delivery/event_intake.py": "3eedcc93ac9d9b21f0ab300831d6700368b627e89635d2e0a0ec92a9a171b30d",
    "forge/delivery/experiments.py": "a6092b256daa956ac96888dd4cf8226740c3fd8523927d4c965b5df8654ce8ee",
    "forge/delivery/json_schema.py": "d9f7fbb1727127f4d6d8cd9b55fe9332219f4c6d9262ff17cfbb412353b1bcfe",
    "forge/delivery/outcomes.py": "2b8bad1c2e2999ac990470d40a913cc774f0b8c1b2bc40ab6f03a6df29378b38",
    "forge/design/__init__.py": "a663005c7566638608eee3bca2ff361fa784632261df74aca4a00b0164eef995",
    "forge/design/browser.py": "8ca8d942552ff28c6be2acac93e0204d21777dc0bdce9da38edc86e2ec4d91b7",
    "forge/design/design.py": "3517422335c357517f4ce226bf9ed9110033e52c2bb62d5f48a7526942f6c455",
    "forge/design/design_check.py": "c2423a4fcf61ed7de3928b7c160037e5dd0a0a95730ce8340d9242e535967b57",
    "forge/design/design_cli.py": "767130dfc5da2f2fddd023d9860baad1eb5b9648cc1d3c76e61c65b4385b28b1",
    "forge/design/design_look.py": "80800bd77a15fc468da48fc7856a4a6babf3375b26dda1668db908edb8e26dcd",
    "forge/design/design_pictures.py": "6b89c16204916caa2230ba67798f03abc2d7036a2d8954b0e454b86b53540b1a",
    "forge/design/design_plan.py": "1ed95784480b9e2e8606876d91e5139dfb7253497dfb113efc4114026791db1d",
    "forge/design/design_type.py": "037e7019cfe9772fae237f53b0e4ff2b8374a4eaef69598fe36eb5df143812a9",
    "forge/design/design_words.py": "480e86a3540686cea5b42517ffa459fb757a705aafd717e897d1586191b1a6ca",
    "forge/design/typefaces.py": "273299ae84ac64586c6dee632f8489bc5beaa0b72ccfe5798fa3b89cc6079487",
    "forge/detached/__init__.py": "3811e750001c728ec6a8bf8e7664055b08123dda53b61f189d62807fedf379fc",
    "forge/detached/authority.py": "937b7526bdc4fa076ad559787e57d35cc415b44f4d21777d0b083899d99c451a",
    "forge/detached/detached_authority.py": "005263502fdee323b2ee310df4c3125232d3c4eaeef022b5fd16a8c01e3c5580",
    "forge/detached/detached_cli.py": "6332e2315bd045032a60f29027bd1fe5b3b88ae41081aed3d6e5f7fe2bfab458",
    "forge/detached/detached_context.py": "b5681464d8dd466780fefd0cbfe1c510084a3a1632514d1bd4e8e0955d19fb06",
    "forge/detached/detached_contract.py": "fcc1b7904e5fe4edb97d98f2b0d6078e2a5781e652028d518992139b2dcbf17a",
    "forge/detached/detached_progress.py": "7f18b4bc277ce6459bdade86df3cb7258f562420f264b705ed9a45c1890331e1",
    "forge/detached/detached_record.py": "65266376febdbae73472dbcebeb9fb385adaebeb4ff53b6584d2993b28ead6eb",
    "forge/detached/detached_setup.py": "ff4182bf1c27817c989fdc44dd1e5a65da23b954302c6b76949724bbf3bb9784",
    "forge/detached/detached_state.py": "6a8ccaa6d1af0a5b58087a1478aafa4094c220e67a34f90d3bdf86634773160b",
    "forge/detached/handoff.py": "ac0bc0f7c4416ea446bb9bb88d3487856090f6ef6468672e34a69579a6a66573",
    "forge/detached/handoff_host.py": "dc2cf63f76a42d45f10fdea492d6502f714844a8154ea1c0fdb7f9a2b7c502c3",
    "forge/detached/handoff_wire.py": "7a98c6b0586848cbc3ba4b4be816ecb0db5a70ef9d469efbe90f4afebe45a446",
    "forge/detached/locks.py": "0f4cfbd8c8ce08e7b4c98365768207dc70972193305dd10832a19d0f327c756e",
    "forge/detached/pinners.py": "6ef7482ad5ffdca30686725a382dbacad5bc7d5c88bdce61d2bce9aa240d07fb",
    "forge/detached/planning_snapshot.py": "dc33931c168b1580f00c6b19b3f569fd0ae348a5b2fc914d2764433d41e9dc13",
    "forge/detached/processes.py": "197329819a75b1abefe8eb707f79389746c6e7cb6e5dc7651a1a5ed6e626cb81",
    "forge/detached/recovery.py": "7221b25c4d656888fd1b3ea3d829f1c2d9a0bc4507d06b4a1b2ca83a5a2e4649",
    "forge/detached/secure_io.py": "fd0ba09f79dc8b755ccda367a8dfea5a9974f6f9d3984e772c9a2916d31d4b04",
    "forge/detached/sources.py": "8f7901319fd9ad9a16f51958eb9d307ea4346ba1f14974cb84fb1d0d3e13d129",
    "forge/detached/transaction_io.py": "fe9486ee699f30f77b8b49fb09480009b6a3b5492b24c6fa14c21f97655c0be6",
    "forge/detached/transaction_state.py": "a69a1e01f2cc3ba5e3b07c8421d49f0064ae3664a919f33a4a8cf94c2b55a637",
    "forge/detached/unit12_adapter.py": "e9cbe39864673016af512f9a58cef3fc3c1c591d0118561ce99e1424fd22a911",
    "forge/guard/__init__.py": "edc203b516c7f48a1242c8608600864f7a87ab8e7b6566ffe6f78d783edab0f6",
    "forge/guard/guard_binary.py": "d0052f52d93307cfcb32b935602f9f2097f0cf23a1110caafb126511594c0338",
    "forge/guard/guard_config.py": "b1d4b1fae6216b305ad8ae398faaa96290d89daa1eab35c719a0fa31b2ec88d8",
    "forge/guard/guard_context.py": "ce3749c2675a5166addb02e7447b0806bcef8314410096d52b16ceafef685308",
    "forge/guard/guard_copies.py": "1f33ff129d00233d926d05be95eff721b2d4fc7e9a0366830d9f9f8a8d47a026",
    "forge/guard/guard_curl.py": "c10e1d83cd57ddd4da6d7792e2b179a68ee769e21b4758b83d8d39ac6efd0c79",
    "forge/guard/guard_data.py": "f9f763784a69d74fca97960d4aadf07f5a975266f00de6c57c7de9c4821bdc8d",
    "forge/guard/guard_delete.py": "6677526ef3360fcb9e31993a2e0f16850d6b588500042ebbe34c820eba62d3e6",
    "forge/guard/guard_edits.py": "996379f5a7f955ec7425de14857d807d3a7565ab6de81363fc534b26073e3661",
    "forge/guard/guard_fetch.py": "4b61c085b4b12d2693160f0505afd6b5f80bfbf75623f1e9be4dce511c217178",
    "forge/guard/guard_files.py": "710d59fd66e819031b361eb47d5b2a62d6eeaa2f15e2b8b37ab97125e1af7b83",
    "forge/guard/guard_find.py": "4922e1136081e01e9116f9ee80c500a50cbfc6d3368370f5b435a7d360078819",
    "forge/guard/guard_git.py": "ec47eccafa2b53d375a9551411ce55744fc11c33db7046846e1709b13fa70b29",
    "forge/guard/guard_git_options.py": "ad9df26cdb1ddd60e5c6f36965f28889652212d26229690c338b1e0e926ef5b3",
    "forge/guard/guard_powershell.py": "4c51aae8faf56ee0b24a1ea57e596189a7cd695594ace614fdb875cafcc88f60",
    "forge/guard/guard_push.py": "86fedbf502fa3582ee1272b085b572b11df2a5a93ea5e6cb1f7e75dab9393f9b",
    "forge/guard/guard_push_targets.py": "54ee2c7a94e714de34017b1e60b17678270de655f0e0520717052504302f2d80",
    "forge/guard/guard_replay.py": "28672ee5acec21c173c7c8ec59e1cee37fd1640280acf354c4bad28256fe0838",
    "forge/guard/guard_rewrites.py": "7ff5de55ab8cc99e245957ef78f0eb4a13830399e2729a52ca6601e71c251fad",
    "forge/guard/guard_secrets.py": "069a0c056d905f2cb0965914f7ff648d126f40ca22dd7bb818b159c6189efae9",
    "forge/guard/guard_tamper.py": "2b94818291d3127e953722d9c7c3b2e77c7d6833630bfa7a526d52a9f899c735",
    "forge/guard/guard_text.py": "0f80bcdf059a89529bfc7202a2c0492f4e84db894dedc0857ade21ad153674ba",
    "forge/guard/guard_wget.py": "6e543565a063394deada7af332696ad47d74f908f37407d62cd47726dda96c50",
    "forge/guard/guardrails.py": "85d037a2936a262ede7ce89e82be9af4d67f04eba3667bf79c010499cf27f107",
    "forge/guard/shell_effects.py": "367da4617f2f786751844931895e60d25b092c3884618c5168c832f0335b9241",
    "forge/guard/shell_expansion.py": "5d11c42fee3ce6e55e03fe398d310b31dc37f7b4b92f9d60266676290cd62c08",
    "forge/guard/shell_globs.py": "468ed5ad12cac199ca34fd32079274d6d8bde2931d08bfe1693c0a62251a2bd9",
    "forge/guard/shell_options.py": "4716b0797145ed66e6e98e2189025f1a4798e7ddd5119bb38a79f9b30ec04dd0",
    "forge/guard/shell_parse.py": "6e7437ea2f7cf61b7e6a681330b5888e9399a9b99970baefff48aef1e2550c47",
    "forge/guard/shell_paths.py": "e2c91c9223214bfd27d5d970f5ea0930d5d3fd40b76df6f308194414d9ed8159",
    "forge/guard/shell_printf.py": "46ff4962e1a1d2bf0cf4070a1c24c6ba2d3f1e7992bdff96d2a14f839b706bdd",
    "forge/guard/shell_reader.py": "c7096a332d7806934f62cba73fc19d8eeb185d61a54ef6003171d911346f1e10",
    "forge/guard/shell_scopes.py": "8f0832e2e00495fc01ebeadf07fb9d40ab2b6ec37ed0716fb7de3098712b10d3",
    "forge/guard/shell_state.py": "56b07dd840034b5f558e7819a0160ddbf9b99634d114831bdf136fb11b478c77",
    "forge/guard/shell_targets.py": "efc42185ce8a462e6fafe72ca49f8e888207d06001e8cf230d181f3063885dc7",
    "forge/guard/shell_windows.py": "eb662c92959c90ce5ea7cc3b71efa1cb646b9993ddfe72acbbf2310024eef946",
    "forge/guard/shell_words.py": "bb06bd198611f6e0a1d6cc2f9a0ef57eb13d126ea0356416a1964fa6b0d4363e",
    "forge/guard/shell_wrappers.py": "01c6b615eef5aeb1b031b1918d9e24606dad2454350882d5e10507c3a6c58b68",
    "forge/guard/wipe_addresses.py": "c1c8ba4073f1aa502deb85020ec1c152d2e67004e0f6b8b0e850f1207ca8d208",
    "forge/guard/wipe_calls.py": "8aa3264c26c73610efe98e509f9c2e6313083ccca46c3ea31c5f93bb932d2b7b",
    "forge/guard/wipe_places.py": "3a0f3791435acd64bb4664907b8b710c7d6b3160610f509586e21d14cacb77d2",
    "forge/guard/wipe_settings.py": "5201c3defc1a8dd8f8e98772940135d8bbe1c9e691c690f76254da27777a03a9",
    "forge/guard/wipe_tools.py": "b7885ed8984fffa7d845b59c41f471a8569cca9c7882755a83d964cece15bdce",
    "forge/hooks/__init__.py": "3b965f30c1b2c54422612c013e191819ea7873243bfc776fc59b0bdcde354c74",
    "forge/hooks/context_hooks.py": "7916f1d62264d4a1373fc5e903aa9a578d084b43bb9d5cd1d35713ffe8f7a346",
    "forge/hooks/finish_check.py": "b7ddda633aab72178f7b2aef988327708063223f64d238470607e271fcd53d09",
    "forge/hooks/helper_allowlist.py": "830195f2b5de0712df6b27c41524c681781a93ac0ccbb4b85cd46e6a7166eee1",
    "forge/hooks/hook_calls.py": "5dfe9cec9c06b1a75f1bc6b0ebd65406cec25993b7a4c2c3aec1046a13c457b3",
    "forge/hooks/hook_entries.py": "83ff59e9c1815bf88e89afa8b6cc68fcd5e99d68f213652d76373ed1c5daca48",
    "forge/hooks/hook_install.py": "7e50bdcada9b56624a75c41f16622214a3d1609ebb34c9ff8fb2d80f1e1348c6",
    "forge/hooks/hook_launcher.py": "81688dd0b5d2dce504036ceed909c2aaf1823c63d29de1acca0c371d8e864ca7",
    "forge/hooks/hook_run.py": "573305e1706fef40c342dcfe873805f81c1d9a73e760d81a8ca0a03b48b5c536",
    "forge/hooks/hook_self_test.py": "06d95ee3c238494976fcae50cdd37d5157e99a508a7d7b3c4659978cb399a6b7",
    "forge/hooks/hook_settings.py": "c126e306413574c6a14f12f127c02085f57d29071b0189da7105f3a39c1f9f8a",
    "forge/hooks/hook_table.py": "1daa4318e87e5c91f970b6b7ffd8e60b038abac6cf61c5e9355db6691631e11e",
    "forge/hooks/hooks.py": "c7fb1430b3372e870604702335e4b6a622b1719e3e4bb2db5c0cdb9cab9ba820",
    "forge/hooks/hooks_cli.py": "6aa4f60db93f398404282a07e7cf6b4f5bc84eb7e506000212de5fae83fef749",
    "forge/hooks/resume_brief.py": "3710534f7571e286e6c9bc0e778bb7446b48aa1d014ce7a9c404eae40b6d59af",
    "forge/hooks/rule_briefs.py": "e4c755fbe3b628553ed6ce5645b60dd61683f45f7a03417dc73b27ca5e3a68b3",
    "forge/hooks/stop_gate.py": "493b4a980ff39fbfb991363b0fcb5783a09b650086162eac5c5a5a63dda571d0",
    "forge/implement/__init__.py": "1fbb453c8314f4c5fbc4e9faf02020fc9493c24fc708fb6fcbad6718e94cb0d4",
    "forge/implement/actions.py": "81246a4a7fe691fba5f403571d62b52b425d03f85fd3502427b0801fb3c92209",
    "forge/implement/build_measurements.py": "2c730a6c8db8bcaaddce61e5d82a16e8f8e3cb4764b1360a41450c42d9647eba",
    "forge/implement/carried.py": "0b5d3f737093d904273405e600f3a12cf3501d6678288c7f57cdf29f62978b9a",
    "forge/implement/debugging.py": "e94f21bf0ea844befc39d3e4dda296c47978c6a1e884f23704c0102139eef5a6",
    "forge/implement/direct.py": "703702f6eec7e96d0c97cfab70fc7453ee4200c20a9b87774e341b639653768d",
    "forge/implement/implement_cli.py": "cd610726faaf63858ae25fce18dc8af87f9c813b7c94c3dfc48abb0277a5fe07",
    "forge/implement/implement_setup.py": "5f7604808b63e5d764e5718ddc4b1629acff48616f90e9168b6b13b2688843c4",
    "forge/implement/record_section.py": "b6d38e083cf475edd886e30300667a040758affa9056110089e848d91ad22eea",
    "forge/implement/resume.py": "4c0fa8f51955e7acd6f51c091dd763b9ada7ce7aae7d3b179be92a487f42b2ac",
    "forge/implement/scheduling.py": "f2c5edb8532b9c1c23f5e5b383620368a9df682bb929255be65e380e5a683f18",
    "forge/implement/session_links.py": "9d1bba0fcd8ac9857ecbfdd4e59b317686121443b7d9a890295dcfe3934b14b9",
    "forge/implement/state.py": "74cc706c4c9ea6bba6b82d6d4d64515691ecace5e3b4445b7df9fd716c4c0aa8",
    "forge/implement/state_first.py": "f1cb67c12438ac80b166ee42ac1beb66bfb0740307001eda7453622769081a21",
    "forge/implement/status.py": "420d778509b4aa177fbb705467fe7c6607b6646c1281e21095c8d18b7f44181f",
    "forge/implement/usage.py": "ac9e34b14582b1c003759f3d7e4f07fc44f4d4687975ef4af47258781fbaad70",
    "forge/install/__init__.py": "91bb36016c8aed47f91387d20420610732a17add2acffa6e9601974fc2910766",
    "forge/install/automatic_updates.py": "01a7775275052e65828b7a1b3e2fe17feeecf4615f5ebab6416238d8b7bec86e",
    "forge/install/capabilities.py": "1de3891f3aa81040176414a3f74bb439173cac2ab8eefca77079cf6b3d259048",
    "forge/install/codex_config.py": "6f7c71c5adfef9d2f9b841e43409b48156ac541ac165531286ac9e7306782d89",
    "forge/install/doctor.py": "431b47182d3da69b69208ec69dcd3544e62ea7f5032bcbf9a8fb7835c577b002",
    "forge/install/hosts.py": "a1624f2967a5c082a31dcd0c0b6aac1eeafb9c4b4b85477bd624d4087623ce4e",
    "forge/install/install_cli.py": "5bed0510a5010d4c90541ad7bef9ab649314314dd79a6a51f1cc075e24fe023f",
    "forge/install/installation.py": "388fd129825c69f82bb22f97175900190eb7b5a74e929cc9363db32255baf164",
    "forge/install/plugin_cache.py": "08b395da7c9c813dd4fcdb798bf4e952d4c3d54521b085c31ca71d211b95d43e",
    "forge/plan/__init__.py": "536a7f06d2cced472887d0227aa4bd2c9527246b0ea64ce47b99b48c81f08466",
    "forge/plan/artifacts.py": "460cd1a3f53659745494f5f19746022c778b4821f6742c98d71ccae45ea80a69",
    "forge/plan/context.py": "b8c5494f5b8f90a79b27990c880616e0c6b340dbf1df4b825af9ed92ffe591cb",
    "forge/plan/context_links.py": "1e6a29347da535db3c8841e378e61f7522f0eaf02be7ec6fc32389f1e0d2a0b3",
    "forge/plan/decisions.py": "2bdd17c52588ab1568bc9e7d44e98682ef0d3d8b48401439e64a771d56b9699b",
    "forge/plan/evaluations.py": "328f201add81932f55857697fba0dc2f6deec5b13dec40a85cccc7767b20f924",
    "forge/plan/evidence.py": "7f110c39ab6c13b4a35e6dbbf53e04628a88f67e3ad126d1f59f26e4123a8c2b",
    "forge/plan/example_rounds.py": "1ddd7870eb0eb4cc2f2ff460bc062d7ff2b48162feb1a82f8b23944f356cef19",
    "forge/plan/flights.py": "46431b5aa99a6f8dd5f95eb86c8451defb7a44d0db8053dd030e0ba6b6af5c0e",
    "forge/plan/gates.py": "6e57cde147a297fd4e9f6a27453466206143797cc00f3d06759302055f780a68",
    "forge/plan/ownership.py": "f9b14b593e6314f61a03e049de86724fc5372a3eb56f6c3d5a77eeb672d609a0",
    "forge/plan/plan_cli.py": "a6dd98bb54941132a1b0c10ec9f0763da8f82c4ea8622ac2c40af4a8fda8b968",
    "forge/plan/plan_setup.py": "29da36a17f3399febba9c37d5617d98672c9bff42a8dcf7c58994ce65056f68d",
    "forge/plan/planning_contract.py": "bf346a9085fa7291efbadecdfd04691e6f7d4b2225d32d5106b1ec01ed754938",
    "forge/plan/planning_tools.py": "ab4c625fd55114755943e2a5f4840f87e657e66cd17a64e79b46abb7ebc740fe",
    "forge/plan/prompt_texts.py": "6ea1af0e1af8e576eaf57927cc29ee0de1e3c7f6d94b620a46504870104ce0fe",
    "forge/plan/prompts.py": "21a952641042ab8ecfaeb9c87d37bbde8fd8e6aef20128239cbc859daf1fcd00",
    "forge/plan/scoring.py": "aa23370321dfbcdbdd3b03ec48ae06dec14468425ee713a19eddf0ddc55c566b",
    "forge/plan/sections.py": "5f79320e9f2898ba1e61d19f664badbb32c65292f8d2ad70389100c6059922b7",
    "forge/plan/traceability.py": "69b4398c9af63b4e40ba4621241955102ba513f070f636b16cf224b55ea7ccaf",
    "forge/plan/validation.py": "e2bfcae4cb8077ae6bb196fa4c59d966393a1aefa8a1ea77bf35b9a16164e763",
    "forge/project/__init__.py": "3bb69d71df1ae54e853ec26854ac741672d98a419de5568844d41b62afd7e207",
    "forge/project/architecture.py": "2f641217dd39be8327b4ea990976f3076a8a0618d29dbd8e058478ec50d3c7cf",
    "forge/project/brief.py": "26574c5bc51d2b1a9b967cd11a1366f3dc76c6295c4e5730a3bce57a27d811c7",
    "forge/project/features.py": "54aea3998907c5fc83553247664ce2703f1ccd886584bf1deae00e1fde94b668",
    "forge/project/handover.py": "84a56c4dfeb096c3f1a0c1fceb2ad1d9a6e3070329b6227092d058d201ae9356",
    "forge/project/help_project.py": "c6276e39f02933a509364e275e5a4c3f85156087738502d792d7d8510bb17105",
    "forge/project/journeys.py": "dff5432df34c639ecce87627507ff2984c750b92fadd4f1f6f84189d7edae6ce",
    "forge/project/ledger.py": "6a8b0a01bb53644fd2b18ac691532a52d8a60a47aeeab05022dcf0bce30ea138",
    "forge/project/lessons.py": "10039d1dc6d2867b11b5d58d42b18e27ad832b1cd585fba346f7f98e361a8cca",
    "forge/project/project_cli.py": "5da043691561a4ff7381c7e76a2b74b14067d1bc3210ae3574fffe9e4f189034",
    "forge/project/project_setup.py": "232d5deb41b3435b7748906daab918f37d609ac0c1b204bf29eeb219e678a360",
    "forge/project/projects.py": "7f7bee37fe46e947911502ec223054a8eb07f32b5a0bac0ed00ccfd03ce33eca",
    "forge/project/rule_limits.py": "692c2eaef4683b6203b13107992be3e166a9f852a640e0aa40db4e9335e3e85e",
    "forge/project/rule_sources.py": "7180d4f96ab85bb5b820e521c5801560b8b41dfb5252a6b96f287fd615177079",
    "forge/project/rules.py": "c7f26b6d4c00dce82a149e8b97de638ddbb274f5ffc18c3cdaecc8725e0b9795",
    "forge/pull_requests/__init__.py": "b8f1b2d73b444b543f5560f66f409b58e0adbf4b80562e6e44b54c2263681b2e",
    "forge/pull_requests/merge_case.py": "87ecfc9a559cd1f29ca93195884502d5477c9c3e70a1cde704926953ce1082a2",
    "forge/pull_requests/merge_leads.py": "8ffd5b1eabf5751e432d11f22b140bc25809cefc643fbae7e13265834eb7a349",
    "forge/pull_requests/merge_loss.py": "8cca88f6b9022afc041010f5457fe573322633e62c18fa2c5ecbd779270fc625",
    "forge/pull_requests/pr_conflicts.py": "97cebac2741030256736c2a906e5620c08d285bff44b101431c1fbd1f7c9cbbe",
    "forge/pull_requests/pr_ready.py": "e0618630cba5eccb6886451380da083383cb54c833c142b5f6abc9e82de5e2fd",
    "forge/pull_requests/pr_split.py": "f3998375381cadf51120b3e79ab18154c67199041e068d674aece401f3aeee73",
    "forge/pull_requests/pull_requests.py": "3d6e61b5523bf64946e3dfe22685f23ba7fcdb1e8e3cd68dfec3990d4b9ba34c",
    "forge/pull_requests/pull_requests_cli.py": "f534e3b6479a460cec9cb49f1f14e5e001e86009896fe8ad079af5ba05b7b0eb",
    "forge/pull_requests/rehearsal.py": "418501372df60ffc3f2fd762a6f3e72f157aec46996d75ce798915a18fc5f7b7",
    "forge/review/__init__.py": "b425294a15d7fef0fc525b8c1cecd3de659feb3d4410037886d810ffd90a45cd",
    "forge/review/doc_check.py": "3e1bd6a916902d4da91d62bbd3334ac869c88949adfebc4347126d30ea796053",
    "forge/review/exhibits.py": "e31af44fdbfae6aca36c51f314450a7aefc19bfe81fc16282a338607f13f43f8",
    "forge/review/prevention.py": "03d1aadbb77d5d4618e81b57fc4695926a283e04fe3edd4ed5bb8a110b95409b",
    "forge/review/provider_antigravity.py": "5da278d70399ee4c77a9d7d778ecca34cae4ecc99cdea43c87d0dd17eaad7d8f",
    "forge/review/provider_http.py": "a07f23d2191b74e3a5e17d40a9c3a456d96bf4d7d4db9b48eae811c959ec75ee",
    "forge/review/provider_ollama.py": "0dbc335b6198297fa3c933a660002fa4a16d8850d2073243ebb3219f89301980",
    "forge/review/provider_output.py": "21cc386b59139f0ce20283988cf9a57d52bc427c10e7608e16adcc972b385672",
    "forge/review/provider_preflight.py": "11ceb98c28ef3215753505b0a13cfa012c9d0e0a86abb1c5b26db9b59ce6c665",
    "forge/review/providers.py": "0f0f04fc7da5f55d7ecdcd1db0d2f08f2a034488073aa3b33284b39f506f2080",
    "forge/review/review_cli.py": "8e7daed4577c3f0954a841c281a16e7c1951fae0af5de4f41ff71124de1afbe9",
    "forge/review/review_diff.py": "7aee33e14202d496923fde48dc78ecc765758231c7b97142a4676cd915424a9a",
    "forge/review/review_findings.py": "274eecd9ccb88862b1bc45a506ab8b755cc2ba32ebde943824a2cbe2624bbe75",
    "forge/review/review_map.py": "8bbbc03c3e183005399460376df6f4d5a07716f9e14bbc7d1c9acf009064edf7",
    "forge/review/review_packet.py": "ba9010a46bbffd163817bad782e7081932c26c89905bd4ba51fff21db7ccbf8b",
    "forge/review/routing.py": "7f23de5d341cb9562642ddb8d4a7477072645799bf579f777ef4b01daf877931",
    "forge/security/__init__.py": "ff10fe9767629fa4775ee7117d20f14312b0f5c6ba06a5a6bb6df5c1f90f1450",
    "forge/security/security_cli.py": "56103703d71453def79d44ba4bbcc8fd7130a69d3072e7c5a3401f274d427fc2",
    "forge/security/security_data.py": "e9029ebea2bcd5efd50c63f39fbcd5edce346fba29844d7b00ea1d5692159cf3",
    "forge/security/security_doors.py": "87800c48735d981bf5c74bbc469cde44007f3ab5cc02c104c156377fa5ed8320",
    "forge/security/security_scan.py": "8baebd26a73e2aa9f2ad1f2d5c5f668905d7b1f0c16152f5934fe5861af336c4",
    "forge/security/security_sheet.py": "6766d5a0709e133e85d410c485fd387c94a69b9329dc1125b331cc4d4cba80c9",
    "forge/stable_update/__init__.py": "d5653e1f10d102baf2fe62e636d87b8547c4af98f11598af591e06561c6b6b9b",
    "forge/stable_update/claude_updater.py": "0cce34934a6fce3b71ee0ac40ce714a3ec19904349437f58ec15f65d22beca3d",
    "forge/stable_update/codex_updater.py": "5487c19b728c0869b0436d67717f6f9868e73daf5451a4e0279107e67cb221b0",
    "forge/stable_update/common.py": "aee63980271c77d442eb324ed5b115ba5f114f76c22e5c286c130261019d18b9",
    "forge/stable_update/update.py": "e33ae0b645a275ca002b6bfa289773340f1515f91608373d9e90bceefb851930",
    "forge/team/__init__.py": "c7b9b54c49069cab2596525a4674a0a42106709eada91eb321e8fedecbd253e0",
    "forge/team/command_guard.py": "bd1de0a4049609be1049d86388bb88dc8f287f976925bf5eeec39a05cffa213f",
    "forge/team/group_evidence.py": "9375bb15b0986ce6d950e3ceddb3f13256b14789ac7d32e5ea929aa3615df0de",
    "forge/team/section_groups.py": "3dbd46e08c1046e7046a8cfdb8dd0f608615a0159f0b7c82c3154f5dcabdd7f3",
    "forge/team/team.py": "b0d17a59ebe88b693464d8b076f8d4107bcebbf1b0642fce6c22f8d2c8bdd21d",
    "forge/team/team_cli.py": "bbc444272c82cbc0edd764fe13694adcc60291e2dbf3ee95f5f0bb9b8f23cfa8",
    "forge/team/team_commands.py": "f6b73a4ead92ad923f13133b1bda69ff2b0ff0feaa36a921d70a5c25d18f1d79",
    "forge/team/team_config.py": "caa8716753ad64cca292ef2673568313b8052bf7a93f97798ac8a9644e0cc7af",
    "forge/team/team_dependencies.py": "045cde1acd9ac406826f7d081990a0561c4e4f1ac960d3b5b7e89a857412cf45",
    "forge/team/team_git.py": "077316614c712936778568955529fb954d9d593f1b2a0209cd3e804fe1bf333d",
    "forge/team/team_inbox.py": "b61c237f417009215715f98d309bde79810d83463f1579e8d4b26c2f2eca2d7b",
    "forge/team/team_plans.py": "1c8ffccc01cd2b513ef5bc72b5be0bdb1f98ab37d833a0ca0d486f715e67ab99",
    "forge/team/team_state.py": "cc44d9ed9d0327f23e827320b0208728cc7d87334e8fc6feef0ea86a360864b5",
    "forge/team/team_workflow.py": "87f1c3fd9b0e1c6372f116d301832ab42872ae8ebf710f5aa07bb41eefa780df",
    "forge/testing/__init__.py": "2d1a488ee3e5250d03f8a23e2228ee4deaa3d313061b00264cad98f57b789874",
    "forge/testing/line_mutants.py": "63be8e6442d64735a8f1ca2a2a28ff23a2ce7671c46054e81f0528f1731ae243",
    "forge/testing/mutants.py": "e76a8a69d008ba3c2e40d3549543f0fe80e992d51c56ae452d07dee7871ebe85",
    "forge/testing/mutation.py": "55dc0cc9187f4789ebf27a54a37ceea93c43c8ede37d3942473ac859922c8f2e",
    "forge/testing/mutation_gaps.py": "90750725fa8d8e8630ae39f347a76459972de5b74ca35452b888beff923920c4",
    "forge/testing/mutation_plan.py": "e9accbcecd31fa2c92a5c8949f8e03d7296fa12e5f8a44944e8c5e5e41a401ad",
    "forge/testing/mutation_stryker.py": "f383eb1275ee817f9a32947a39c671ffb056e7c29f9f7b1439b2f41279c5fce5",
    "forge/testing/mutation_workspace.py": "90c416739331b9b33d380d22081252ad558d08efa7edd07c9aa8b9d05d5b8eca",
    "forge/testing/proof_inputs.py": "180ce07c048bc65c127ae6acd132e4db02b28cd74f28cf755941730faf784c95",
    "forge/testing/properties.py": "7e864152fb453448be1778ceeb2e3336a5f624f6538fc7812b12c5cc8e98824e",
    "forge/testing/sealed.py": "b08b3eef32a139f278c34fbf9276b4e0e9ab1ccd6411d3f009b551b3241a3e26",
    "forge/testing/testing_cli.py": "540ed5ad3e6bffe6728324b48c0b277088ec298a80922ae93b0b9ab87b6d6f3a",
    "forge/testing/wrong_versions.py": "b57f931e714606438724a2b01356f8da5f4ea436ca467dd545f1592354b5b311",
    "forge/undo/__init__.py": "d8c78c53fa9f53c82bc2e021388d379140ba407bcab183c42be9c0cc23c610c4",
    "forge/undo/lost_files.py": "acf01b048440e4ab367aedb4d1002e0889ab412a54607e14abba408213f31cf1",
    "forge/undo/undo.py": "fffe1dd9b360eb8e8d0b60e5ba350775ff11a7df60b306822d65911bbbb65e2b",
    "forge/undo/undo_cli.py": "df69944cfbe633237f13bf18af67bd809197acf3c1932b6dfcf989b4e3d15c64",
    "forge/undo/undo_hooks.py": "ea6ab8c3eea0d9bcb7b6ac47e10db3fca6bbb41e6439cd6c70a5e7106043e7b8",
    "forge/undo/undo_marks.py": "1dfcc9539f81a7e8b66a95ef97e2645cf28860d9f7c303a9c6a884120834fae2",
    "forge/undo/undo_pick.py": "60ec753e4baadddb3f47705ba007c03ccfb15968fb6442105d72a8e4ef5ebb35",
    "forge/undo/undo_plan.py": "088502294b9e22973dc01fe067b391a5ada4ef7ac646e8513085a8e69cae3990",
    "forge/undo/undo_restore.py": "927bf7d794970ebcbd8534ac541013a49ee87e02d9b843af07cc449e3404929e",
    "forge/undo/undo_save.py": "f7691dfa1d2aabd896df3aa53467989dea747376bc3af8703d05d43f7acf3ef4",
    "forge/undo/undo_scan.py": "2853b4518f0feeaa16d9c0e4ceeb46377e79f588b03c4bbd2800c44b4f970f6c",
    "forge/undo/undo_store.py": "aa61653066dff0bc98302917eb047f20a8c189de2e7093e1a18a00dfd3a7a4ff"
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


# Hooks besides the guard that answer without the other commands' parsers.
LIGHT_HOOKS = ("brief", "brief-reset", "undo", "undo-command", "check-start", "check")


def light_run(raw_args: list[str]) -> bool:
    return raw_args[:2] == ["hooks", "run"] and len(raw_args) > 2 and raw_args[2] in LIGHT_HOOKS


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
        return importlib.import_module(package.MODULE_NAMES["forge/hooks/hook_run.py"]).run_guard(raw_args[3:])
    if light_run(raw_args):  # Hosts run these on every matched call or prompt too.
        return importlib.import_module(package.MODULE_NAMES["forge/hooks/hook_run.py"]).run_light(raw_args[2:])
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
