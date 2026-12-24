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
    "forge/changes/change_range.py": "2791148476c912383a6546673c5d227b014015960ac7d4e9acd19c087339f8d5",
    "forge/changes/change_snapshot.py": "359491fb0d5d546dba38158b44b512847cef024eb158d51f99d02f35c343d100",
    "forge/changes/changed_file.py": "c84ae4815411e8f2efdfd5abe789fb0fa749544880cca2bc1d1a977ae5e8d455",
    "forge/changes/changes_cli.py": "6863856a542164cbde1006cc87d184c6e4373fff669eacbec38940321fd39456",
    "forge/changes/copied_code.py": "289dc370504429c21689ab2805902fe469b150f94edb26a40ca9eb556d3d2979",
    "forge/changes/diffs.py": "57c2a124fff6cedb4ab6182debacc3bc72aedd60e2f09621e76851f06106db66",
    "forge/changes/git_listing.py": "a070d2d37728002e154aef257dbfa9ccfe2ec580b722a867d1f3029f94659ce8",
    "forge/changes/impact.py": "ab7a52e5f765273326df8a6771884d611dbbc6387211ab00bf465d834391e0d2",
    "forge/changes/integrity.py": "ac00c7b4b5499bad2941f8af60e7721a006cd56682c8aad816d44ec376dff160",
    "forge/changes/leftover_code.py": "0405984140bf86efb28ae2cab25e1812064eac0670a967b0d76d08fea594bbc8",
    "forge/changes/leftover_comments.py": "767b3986399cf5fedde9869e37457d5835e1049330392af4d4c6b89f9bf76c2c",
    "forge/changes/leftover_files.py": "ab8a869ca3264e82b82658feec3d601990fce9561c117b314b764e01198aef00",
    "forge/changes/leftovers.py": "91df6714621dc5723040535ad52f27846813e3160d056c7e7428a8de15686ba6",
    "forge/changes/provenance.py": "c68dcceb3bacaded4d73e8d1e20217f626bdc43d26d0e26efed38af1629dbea0",
    "forge/changes/why.py": "a132f1e5f76a8d9278b2772725df2cc6bd8b35f128b838ae21326fd773d05163",
    "forge/checks/__init__.py": "60c4c0d5e6d3431a25b64c49e2f299f7abb7ac23bda5d8049e3b3731e56d667c",
    "forge/checks/before_runs.py": "94defda471551c5a3e6be0d9fb65c9d53b79285fe506f64b8287c3f18771b709",
    "forge/checks/checks_cli.py": "b6c888733a33203b0fa0ef574637c413b4a5d327e24480e5b458a70aee29d528",
    "forge/checks/compatibility.py": "e9036cb78ccf3eb1fb2a2c66746ca487dd73e4b828718c8ba600e0ce04c40b76",
    "forge/checks/debt.py": "71d210142527f604b412b1d0a8d86294b6e884fe693ed7a8275b09dc61e6e28d",
    "forge/checks/differential.py": "91d90d5ce8c3afbe74b5bda2d0da3228662e3144422cf218640be5ac41bd4960",
    "forge/checks/moved_commands.py": "a3126045cde9fbdd7e9ff38233c5071a39ccb4905dc8c60c998931024822cb08",
    "forge/checks/mutable_inputs.py": "c0414b6b51a26b0cbe0a5728e96280f2a33e04cace2842868886933c435d4464",
    "forge/checks/own_change.py": "621ed84387a136549135daab753952b706976fc4ef9497597921c91d2f31d589",
    "forge/checks/performance.py": "7e316525017e79a057e026c104c47de5964105aaadbbc2b92226689f9df4ccbb",
    "forge/checks/probe_runner.py": "e394d0764e1083c3a5adc12ac8010f2f15b32d3a286777f7461af846856400d5",
    "forge/checks/reanchor.py": "afde93df98209a491d6f1c1344db8072622f12eba9574933ac9fd82a42094240",
    "forge/checks/red_runs.py": "a0dc8c5d45a6375e0331f05c354f0980f59f751c9203ad6388083d4dafb54f4a",
    "forge/checks/run_counts.py": "029761c15ef8e202e5bab06eeefd64e1cb555b98ebc977232d1e63cf94e54998",
    "forge/checks/verification.py": "b0b43c158d409cfd4e89a5555510061b36c0ff6ddc0a6686f5ce572ec68d87af",
    "forge/checks/verification_allowance.py": "32807eef99c3d3fc314384eef7b38b3bc8dd6a0efe2b238beef53fde3706779b",
    "forge/cli.py": "be3df2e0d03ad5a935a0fd7572ac4436c1d5e67bfc890a9f347b45604e301e6c",
    "forge/core/__init__.py": "2a3b69fb8b7a031947b747a9304c8d4623a70e2c396741c33663d3d86434a44e",
    "forge/core/agent_view.py": "d44ad7f14904f30f046e37876981be61930e7e195cc0fe88d581588d7e72d941",
    "forge/core/child_process.py": "88eca8552cab2d924fcaeb68022238e3d1c3332f701436f835ac6dd9e842c000",
    "forge/core/command_args.py": "0ef88105c7e39f78b858a5f57936c15a4882ed50bb4d6ba6fc6ade6da8a36a5f",
    "forge/core/command_catalog.py": "61ce7fc4c7484f292f458408c7535c5cea5ea9b452babb9b8e19a5c01f415fea",
    "forge/core/diagnostics.py": "c64e17223795d5a3ad4208ee8c357a55084fe08776bde325e351566ae2e1bbc4",
    "forge/core/evidence_text.py": "c5a73e531fb1a7c7476dbf5b7025205c6ae8659549b31fe8e5ed8e98d74c2755",
    "forge/core/git_files.py": "6effd6d5b16cb46d011d96c9baaacf1d5c3e1be10b3c9a82bdb64c0240a3b6a8",
    "forge/core/markdown.py": "61f681bb15ce17e36d45a77a904eb316a6130f508eb25f3a0d76c32d4c05f96e",
    "forge/core/markdown_layout.py": "40bd1ff271b9c4a996c2bf7cfaab555a31630875b21cac813c612fae2f77ef37",
    "forge/core/model_names.py": "d7e41901fac1ef9f614f6b14462053a7faf314cf5103e54414596e28fe9e8219",
    "forge/core/models.py": "d559705fa0ef6b19824fefd243e938417edca6748a43a467425bdf9c51977e23",
    "forge/core/output.py": "0a3dc4cd237490203416f7c81f147f0d753a153f680ec0ee157aff8c17301213",
    "forge/core/plan_blocks.py": "9bde41573c53b803124c39b6c582012bef7d179f56cf5bdba5b4e491e2868fa7",
    "forge/core/policy.py": "fda46a0373725442a52f2a1c513efbc3056ae2f84b4dbcc39951c2ee0f238b38",
    "forge/core/quality.py": "ac168003ffe0423dace11041a79ccac69576aac308f3802d3bd9c75f3ff2b148",
    "forge/core/quality_profiles.py": "3d74a4c6a2178e1e538802da5330bc3b4ecdefc43f96b3faa6ac6a96610657eb",
    "forge/core/readable.py": "d6e0cee4a2a376f6bdf1c2d0dc05dcf8bf4c7ff1b8bf369ec011d7bf31f323c2",
    "forge/core/readable_flight.py": "86d136460620e3c4d74775641a13a45e0b6b82859742fe9500de78297d066960",
    "forge/core/readable_run.py": "46ccf1a66c9d87882a5a9a019d39f626d162e4fc98cc9c5c7e1a485f2562f86e",
    "forge/core/recognize_tests.py": "eb1944d0f56aa33b5d75539eb2dc134152cde4772f91ec47e6dc6d52ab1ea131",
    "forge/core/redaction.py": "76cd39d200fc2212eff852913d02b486f7fe6557055f04aa7d5d32fdd57cb446",
    "forge/core/session.py": "ebe10974347b029a042e5557117c9db28e3d8dc3cb0fc948de473300415b54c2",
    "forge/core/shared_options.py": "61711a18a4b76f9f2155df7c942fc92e6e95f2939fa3f2bcc6f451385fa9298b",
    "forge/core/storage.py": "5d3fc36b3a4a2304684b346479b358b451e0ab544893ce97664c24ab482e144b",
    "forge/core/term_groups.py": "b0e575a428e347755bb7b1cf7654dcbd325636fa92b841bc35b050931ae486a6",
    "forge/core/throwaway.py": "310d39cd2bcdbce9038fb02599167d35b99964995ec9ed5abd8127c4012c282d",
    "forge/core/word_budgets.py": "1979e92dc703d54baa89593db3ff040d71cfc7ad0c868d475b5208b178c33d33",
    "forge/core/wording.py": "5a4e894206d0303ec9af7c3b2efb3fd6af3d1e804f9a289183feab1544f6bad2",
    "forge/delivery/__init__.py": "60b2ab1a2aeb16ce850bbcf9dc8c151a734dd0ba33e139e969848afe4714ed1b",
    "forge/delivery/attestation.py": "f8023884a1ab5b156f2bf50960b84fbae296d119c6e0d3b4de137aace628327c",
    "forge/delivery/attestation_records.py": "36398d2530cebfb3331301baff81ff13577442001ccd7c4b1dd4043c4e9a2a2a",
    "forge/delivery/certificate.py": "20e5df88aa91120a1f3e597270da8ca53034d86dbde78be6aa8627f80e42f11f",
    "forge/delivery/delivery.py": "4ad475c4884d8c57ee29a688e35230bb8ed59d1a820721d0e637379494699d50",
    "forge/delivery/delivery_artifacts.py": "dc83b921f38e57c1cc06d373577be7b31c3cab016f6c547bedbe1f71bc0bc84c",
    "forge/delivery/delivery_cli.py": "57e0238b37ff819c01995241300fd9ffb4b79dc7c0bbaec6a89acd7b9013ca96",
    "forge/delivery/delivery_group.py": "661188eec8e6266adcd7fe72ac074edab60d9abe102d3778bbc5d0cb869fc627",
    "forge/delivery/delivery_stages.py": "5eab03617d69891d7dcb0c35b0899feaf423519ccf4f420c86e203bdf46d9704",
    "forge/delivery/delivery_summary.py": "a46369c41c72586654850b357d220c820d7e8c12668ccc9d27a9965126235232",
    "forge/delivery/delivery_sync.py": "9f079bad04ba89e6e7b4b5b4c0eb0faa0e6ee68626f0d3b3b0059300c97b6db4",
    "forge/delivery/event_intake.py": "d7644c74b7eb8c2174b130bc8123c13d268eda821323fff0d5c4d7ad89edbf02",
    "forge/delivery/experiments.py": "a6092b256daa956ac96888dd4cf8226740c3fd8523927d4c965b5df8654ce8ee",
    "forge/delivery/json_schema.py": "d9f7fbb1727127f4d6d8cd9b55fe9332219f4c6d9262ff17cfbb412353b1bcfe",
    "forge/delivery/outcomes.py": "2b8bad1c2e2999ac990470d40a913cc774f0b8c1b2bc40ab6f03a6df29378b38",
    "forge/design/__init__.py": "0173fb99deffa88f512195ea2eda0bc0746f20d87cbc2abe0cd627b2a2e2a89c",
    "forge/design/browser.py": "47610e2c47e5bfbb385154586090ba2a0e047e0182ed2638da11c7ff87b51557",
    "forge/design/design.py": "3517422335c357517f4ce226bf9ed9110033e52c2bb62d5f48a7526942f6c455",
    "forge/design/design_check.py": "c2423a4fcf61ed7de3928b7c160037e5dd0a0a95730ce8340d9242e535967b57",
    "forge/design/design_cli.py": "767130dfc5da2f2fddd023d9860baad1eb5b9648cc1d3c76e61c65b4385b28b1",
    "forge/design/design_look.py": "80800bd77a15fc468da48fc7856a4a6babf3375b26dda1668db908edb8e26dcd",
    "forge/design/design_pictures.py": "6b89c16204916caa2230ba67798f03abc2d7036a2d8954b0e454b86b53540b1a",
    "forge/design/design_plan.py": "1ed95784480b9e2e8606876d91e5139dfb7253497dfb113efc4114026791db1d",
    "forge/design/design_type.py": "037e7019cfe9772fae237f53b0e4ff2b8374a4eaef69598fe36eb5df143812a9",
    "forge/design/design_words.py": "480e86a3540686cea5b42517ffa459fb757a705aafd717e897d1586191b1a6ca",
    "forge/design/typefaces.py": "273299ae84ac64586c6dee632f8489bc5beaa0b72ccfe5798fa3b89cc6079487",
    "forge/detached/__init__.py": "168eb6ef79a4e763bcfb8d297454658078c9130ee6215df698dc5c0bbf6b65b0",
    "forge/detached/authority.py": "e23e62484b4c59a0194bd49aa088c1f8538a2bc7b6e6f26d201ffa68d72b9558",
    "forge/detached/detached_authority.py": "005263502fdee323b2ee310df4c3125232d3c4eaeef022b5fd16a8c01e3c5580",
    "forge/detached/detached_cli.py": "6332e2315bd045032a60f29027bd1fe5b3b88ae41081aed3d6e5f7fe2bfab458",
    "forge/detached/detached_context.py": "b5681464d8dd466780fefd0cbfe1c510084a3a1632514d1bd4e8e0955d19fb06",
    "forge/detached/detached_contract.py": "0f835012fdd8bd78807bb803b8859af77897425f893179f1f39b727aca313eac",
    "forge/detached/detached_progress.py": "7f18b4bc277ce6459bdade86df3cb7258f562420f264b705ed9a45c1890331e1",
    "forge/detached/detached_record.py": "54ecf2a307b733ed9c019b163e99c26c5c6aa7f39608e3e3ca2ad7adcac32530",
    "forge/detached/detached_setup.py": "ff4182bf1c27817c989fdc44dd1e5a65da23b954302c6b76949724bbf3bb9784",
    "forge/detached/detached_state.py": "2ebb063d8088e8d5b1e46a65fd581928db503a299868e897818b0e3cdaaefea6",
    "forge/detached/handoff.py": "ac0bc0f7c4416ea446bb9bb88d3487856090f6ef6468672e34a69579a6a66573",
    "forge/detached/handoff_host.py": "dc2cf63f76a42d45f10fdea492d6502f714844a8154ea1c0fdb7f9a2b7c502c3",
    "forge/detached/handoff_wire.py": "7a98c6b0586848cbc3ba4b4be816ecb0db5a70ef9d469efbe90f4afebe45a446",
    "forge/detached/locks.py": "d78f6960a7c51b741df163758032d2e21f049ae4ed4ea8039d1d6c7447537cb9",
    "forge/detached/pinners.py": "6ef7482ad5ffdca30686725a382dbacad5bc7d5c88bdce61d2bce9aa240d07fb",
    "forge/detached/planning_snapshot.py": "d0ecbc0f94df8ccf499e665c8b508d8bb0d11722803400b95139bfd28b64ae2d",
    "forge/detached/processes.py": "a04e84044b0edbc30ae2befcbd9772a72e1075bac5993bae22117a26aa18290e",
    "forge/detached/recovery.py": "7221b25c4d656888fd1b3ea3d829f1c2d9a0bc4507d06b4a1b2ca83a5a2e4649",
    "forge/detached/secure_io.py": "423b4a54f0f71a13c0231d877ff6189b20530f6d0a6a357bd8ad99e7b766a97f",
    "forge/detached/sources.py": "79c332795ebc336b9009cb6429c6291cc6065b187f1c2f1c4d1383793ee3b001",
    "forge/detached/transaction_io.py": "fe9486ee699f30f77b8b49fb09480009b6a3b5492b24c6fa14c21f97655c0be6",
    "forge/detached/transaction_state.py": "0483a8a61c34add850a872717590575409db24813af947bf78ab03852130287f",
    "forge/detached/unit12_adapter.py": "1b51a650381436058329ac489070cfcde4ef5b9855dac5962a091b818d9f7a0a",
    "forge/guard/__init__.py": "edc203b516c7f48a1242c8608600864f7a87ab8e7b6566ffe6f78d783edab0f6",
    "forge/guard/guard_binary.py": "8c7c710d6ca3d28b583191a57c3ba03a2cc0d0c6883655d31747edbc159f35cc",
    "forge/guard/guard_config.py": "b1d4b1fae6216b305ad8ae398faaa96290d89daa1eab35c719a0fa31b2ec88d8",
    "forge/guard/guard_context.py": "6e5fd7ff81faca23b1ec44ace6345b1533bde9ec31b92723625f0a424766d85c",
    "forge/guard/guard_copies.py": "1f33ff129d00233d926d05be95eff721b2d4fc7e9a0366830d9f9f8a8d47a026",
    "forge/guard/guard_curl.py": "c10e1d83cd57ddd4da6d7792e2b179a68ee769e21b4758b83d8d39ac6efd0c79",
    "forge/guard/guard_data.py": "f9f763784a69d74fca97960d4aadf07f5a975266f00de6c57c7de9c4821bdc8d",
    "forge/guard/guard_delete.py": "6677526ef3360fcb9e31993a2e0f16850d6b588500042ebbe34c820eba62d3e6",
    "forge/guard/guard_edits.py": "996379f5a7f955ec7425de14857d807d3a7565ab6de81363fc534b26073e3661",
    "forge/guard/guard_fetch.py": "9da7363341346f92e89a1252cc8900ba2b2158468669bdd345db54ae66c20d51",
    "forge/guard/guard_files.py": "710d59fd66e819031b361eb47d5b2a62d6eeaa2f15e2b8b37ab97125e1af7b83",
    "forge/guard/guard_find.py": "4922e1136081e01e9116f9ee80c500a50cbfc6d3368370f5b435a7d360078819",
    "forge/guard/guard_git.py": "d0d6737f50f746d0e53631d2e64caaf68f2cf56f129753c84ca83401dad2e788",
    "forge/guard/guard_git_options.py": "2cad43428534ff61056c8bbfab002e8ad690d56a1edce2de3e6cf5a73dfe6abb",
    "forge/guard/guard_powershell.py": "4c51aae8faf56ee0b24a1ea57e596189a7cd695594ace614fdb875cafcc88f60",
    "forge/guard/guard_push.py": "86fedbf502fa3582ee1272b085b572b11df2a5a93ea5e6cb1f7e75dab9393f9b",
    "forge/guard/guard_push_targets.py": "54ee2c7a94e714de34017b1e60b17678270de655f0e0520717052504302f2d80",
    "forge/guard/guard_replay.py": "28672ee5acec21c173c7c8ec59e1cee37fd1640280acf354c4bad28256fe0838",
    "forge/guard/guard_rewrites.py": "d356c0f48ea277d7fc081a78607b22a27fce0380120725df822c1c1388719425",
    "forge/guard/guard_secrets.py": "7146cb0c1f09a22dfb572de895d8407c0fa1fef692f76e6c7f68188182655d87",
    "forge/guard/guard_tamper.py": "a8462913a291cb1a7c66ff2dd0e905be2c65a188bd25a8077c8ffc03acb68e73",
    "forge/guard/guard_text.py": "04a0d209d1255ecf2a8da737938670d49b954f70e87ed3d47e900864c55d9577",
    "forge/guard/guard_wget.py": "6e543565a063394deada7af332696ad47d74f908f37407d62cd47726dda96c50",
    "forge/guard/guardrails.py": "85d037a2936a262ede7ce89e82be9af4d67f04eba3667bf79c010499cf27f107",
    "forge/guard/shell_effects.py": "367da4617f2f786751844931895e60d25b092c3884618c5168c832f0335b9241",
    "forge/guard/shell_expansion.py": "4750126e2c9b6eaebe8cf98bed1b523d54455fa5ed5402b1f0f8618ececb388b",
    "forge/guard/shell_globs.py": "468ed5ad12cac199ca34fd32079274d6d8bde2931d08bfe1693c0a62251a2bd9",
    "forge/guard/shell_options.py": "14e3e73cb9111aa0cb7b3e2be9508a83e9a00667a1c95cfe03153142ca3f12dc",
    "forge/guard/shell_parse.py": "6e7437ea2f7cf61b7e6a681330b5888e9399a9b99970baefff48aef1e2550c47",
    "forge/guard/shell_paths.py": "e2c91c9223214bfd27d5d970f5ea0930d5d3fd40b76df6f308194414d9ed8159",
    "forge/guard/shell_printf.py": "46ff4962e1a1d2bf0cf4070a1c24c6ba2d3f1e7992bdff96d2a14f839b706bdd",
    "forge/guard/shell_reader.py": "c7096a332d7806934f62cba73fc19d8eeb185d61a54ef6003171d911346f1e10",
    "forge/guard/shell_scopes.py": "8f0832e2e00495fc01ebeadf07fb9d40ab2b6ec37ed0716fb7de3098712b10d3",
    "forge/guard/shell_state.py": "1dd7b39a5dfe34da68b80f7f0223de8723fb7762c467160c1899829fedde08a0",
    "forge/guard/shell_targets.py": "efc42185ce8a462e6fafe72ca49f8e888207d06001e8cf230d181f3063885dc7",
    "forge/guard/shell_windows.py": "eb662c92959c90ce5ea7cc3b71efa1cb646b9993ddfe72acbbf2310024eef946",
    "forge/guard/shell_words.py": "bb06bd198611f6e0a1d6cc2f9a0ef57eb13d126ea0356416a1964fa6b0d4363e",
    "forge/guard/shell_wrappers.py": "01c6b615eef5aeb1b031b1918d9e24606dad2454350882d5e10507c3a6c58b68",
    "forge/guard/wipe_addresses.py": "c1c8ba4073f1aa502deb85020ec1c152d2e67004e0f6b8b0e850f1207ca8d208",
    "forge/guard/wipe_calls.py": "3bd4250b36ff7a5584ab2cbf81a9b78b887a39995206826023f3b22f7a88f11c",
    "forge/guard/wipe_places.py": "3a0f3791435acd64bb4664907b8b710c7d6b3160610f509586e21d14cacb77d2",
    "forge/guard/wipe_settings.py": "5201c3defc1a8dd8f8e98772940135d8bbe1c9e691c690f76254da27777a03a9",
    "forge/guard/wipe_tools.py": "b7885ed8984fffa7d845b59c41f471a8569cca9c7882755a83d964cece15bdce",
    "forge/hooks/__init__.py": "4562aabd31cffcc8bc7518c070e001cdb4567db38cc51b0c33ba14a5d9e79103",
    "forge/hooks/context_hooks.py": "7916f1d62264d4a1373fc5e903aa9a578d084b43bb9d5cd1d35713ffe8f7a346",
    "forge/hooks/finish_check.py": "fa54201b6d918f1a11ca024478c0ea6acaa424591797a6a033d04e226a66d72a",
    "forge/hooks/helper_allowlist.py": "830195f2b5de0712df6b27c41524c681781a93ac0ccbb4b85cd46e6a7166eee1",
    "forge/hooks/hook_calls.py": "5dfe9cec9c06b1a75f1bc6b0ebd65406cec25993b7a4c2c3aec1046a13c457b3",
    "forge/hooks/hook_entries.py": "83ff59e9c1815bf88e89afa8b6cc68fcd5e99d68f213652d76373ed1c5daca48",
    "forge/hooks/hook_install.py": "7e50bdcada9b56624a75c41f16622214a3d1609ebb34c9ff8fb2d80f1e1348c6",
    "forge/hooks/hook_launcher.py": "81688dd0b5d2dce504036ceed909c2aaf1823c63d29de1acca0c371d8e864ca7",
    "forge/hooks/hook_run.py": "573305e1706fef40c342dcfe873805f81c1d9a73e760d81a8ca0a03b48b5c536",
    "forge/hooks/hook_self_test.py": "a7bf1ae2e39e6ce9ebcd4c37f0bcb5b3eb15cd7d100469856a7f88f5c9255b8b",
    "forge/hooks/hook_settings.py": "c126e306413574c6a14f12f127c02085f57d29071b0189da7105f3a39c1f9f8a",
    "forge/hooks/hook_table.py": "1daa4318e87e5c91f970b6b7ffd8e60b038abac6cf61c5e9355db6691631e11e",
    "forge/hooks/hooks.py": "c7fb1430b3372e870604702335e4b6a622b1719e3e4bb2db5c0cdb9cab9ba820",
    "forge/hooks/hooks_cli.py": "6aa4f60db93f398404282a07e7cf6b4f5bc84eb7e506000212de5fae83fef749",
    "forge/hooks/resume_brief.py": "3710534f7571e286e6c9bc0e778bb7446b48aa1d014ce7a9c404eae40b6d59af",
    "forge/hooks/rule_briefs.py": "eb21298cced972b439d38b5418accb9473e9a30cd5494dad0245ce1aae18ac80",
    "forge/hooks/stop_gate.py": "493b4a980ff39fbfb991363b0fcb5783a09b650086162eac5c5a5a63dda571d0",
    "forge/implement/__init__.py": "1fbb453c8314f4c5fbc4e9faf02020fc9493c24fc708fb6fcbad6718e94cb0d4",
    "forge/implement/actions.py": "81246a4a7fe691fba5f403571d62b52b425d03f85fd3502427b0801fb3c92209",
    "forge/implement/build_measurements.py": "2c730a6c8db8bcaaddce61e5d82a16e8f8e3cb4764b1360a41450c42d9647eba",
    "forge/implement/carried.py": "8fce4d704f7c412936013c93c662da7da88cc32ae99403d57f878d80dd94c671",
    "forge/implement/debugging.py": "e94f21bf0ea844befc39d3e4dda296c47978c6a1e884f23704c0102139eef5a6",
    "forge/implement/direct.py": "88ab30a60a61928f7ca18e2215bd7f71deffd65800410354736daae826c20d61",
    "forge/implement/implement_cli.py": "3cdb04cfbaf522428305ea1bd7c8590f3185ff9d15aac3cf8d9319fe5469d2a9",
    "forge/implement/implement_setup.py": "76d17af2d81a36259ea61c5793b2f39ac47526ee5f60905ae3e15799a30642d5",
    "forge/implement/record_section.py": "85376d951de6192b360cf51f757f492fa392355a1178dcd5a62269601e099f72",
    "forge/implement/resume.py": "d0e566048d444f33bc02cdf58b80a702ed9caeb4c9a50da0748b2bef3926330b",
    "forge/implement/scheduling.py": "f2c5edb8532b9c1c23f5e5b383620368a9df682bb929255be65e380e5a683f18",
    "forge/implement/session_links.py": "9d1bba0fcd8ac9857ecbfdd4e59b317686121443b7d9a890295dcfe3934b14b9",
    "forge/implement/state.py": "684d153cd872b4aaa361701672e2f4f474504ca63d03584c981fdba64aa91265",
    "forge/implement/state_first.py": "18374f17e6bfafd242f72bb54e48b22501c56466fd4a8ce56cdea1bd6a0bb86d",
    "forge/implement/status.py": "d9dc1c379d88ad29d825be3d4d06a4d9205142b5077dad0383cd0077a3d97921",
    "forge/implement/usage.py": "5b5ad6337eeaf9963e4805e9ece81bbfe19a2fc159af5ae4127143c1ca5d2c07",
    "forge/install/__init__.py": "7db8061e26b27e3ea6326cb2de5db4388cbe673f2051c45318e39a397b27e3ce",
    "forge/install/automatic_updates.py": "6012223e66f2ee6cceb4271f1ee0c8984b3d7342a0dfe981093a16934565b498",
    "forge/install/capabilities.py": "a51475fb46961d4774fcbf7ca63a4089ed5ed939c6aee2d121519608e34013e3",
    "forge/install/codex_config.py": "6f7c71c5adfef9d2f9b841e43409b48156ac541ac165531286ac9e7306782d89",
    "forge/install/doctor.py": "431b47182d3da69b69208ec69dcd3544e62ea7f5032bcbf9a8fb7835c577b002",
    "forge/install/hosts.py": "a1624f2967a5c082a31dcd0c0b6aac1eeafb9c4b4b85477bd624d4087623ce4e",
    "forge/install/install_cli.py": "3dd80d82086bb24a1ae2ba7be2532fdd03182aaf7696d960527a0592cf2e99ae",
    "forge/install/installation.py": "4788ea3aeb2358e1b7dbbe62f93b852da75c5b4189be556fc85bc87064c44c46",
    "forge/install/plugin_cache.py": "08b395da7c9c813dd4fcdb798bf4e952d4c3d54521b085c31ca71d211b95d43e",
    "forge/plan/__init__.py": "536a7f06d2cced472887d0227aa4bd2c9527246b0ea64ce47b99b48c81f08466",
    "forge/plan/artifacts.py": "47e2b25c40fadc209840e5f1bc9776fe2bc53fde4554cb91c97aca060965d85b",
    "forge/plan/context.py": "16cee0bd0876efb9608f179818cf52843a4f3216377144979a4551feb71955a3",
    "forge/plan/context_links.py": "19996146ec2f351c59882d3d0c31c8473f62d83bd5a610a333719d06ec9a7319",
    "forge/plan/decisions.py": "4b3f6642a5c0f8f79d4168523e3ec6accdb5692b44c1c05d976c42ea76c58253",
    "forge/plan/evaluations.py": "60b1a1d6ae194bbea8a094f62e0392eb520ad63148e50b99321df28c791def98",
    "forge/plan/evidence.py": "aa3d38ca9689bf25d7ce7ae484211cd8c20df31a27409682be9baaaa85235089",
    "forge/plan/example_rounds.py": "e952c5542e5ab5d7e9d578732798a41f9c264f055e7b1c8a787300e408ba50c2",
    "forge/plan/flights.py": "97afecb6439d5640a717c4b4f021f4649c8926a921653a97834d632c3cdb86b7",
    "forge/plan/gates.py": "6e57cde147a297fd4e9f6a27453466206143797cc00f3d06759302055f780a68",
    "forge/plan/ownership.py": "53dc0c44a89bac7d5ac17671ad4e53ba46e90bf6056d5ecfe94a0219fcacafef",
    "forge/plan/plan_cli.py": "aaa04b466a84afde2b91e8c405f511b3d005de903e186bc3a099bdb81b9faefe",
    "forge/plan/plan_setup.py": "29da36a17f3399febba9c37d5617d98672c9bff42a8dcf7c58994ce65056f68d",
    "forge/plan/planning_contract.py": "7a7ef4785df466f7a431de33c9fbd0b60ba3c23ed31e9c8261667860c0aca837",
    "forge/plan/planning_tools.py": "c710aeba439923ee68bb2ccbaf979d5c372725f3d9072b0fa00c52729ffed609",
    "forge/plan/prompt_texts.py": "6ea1af0e1af8e576eaf57927cc29ee0de1e3c7f6d94b620a46504870104ce0fe",
    "forge/plan/prompts.py": "488927fc5404de3778dba404330e8ff6569e3c162d3b3ff96f9acbcf5a44061d",
    "forge/plan/scoring.py": "f8a76043ff25ef60a1c69d72cfc853201b2af3d502e321d0cbf1a086469e495b",
    "forge/plan/sections.py": "a2508954b9b8d1a71c5b979dffde33dacb486980ec42fe5c8733a6c35cd9f00c",
    "forge/plan/traceability.py": "363ccdabb9acfb0a1fadb33cc82b7725b229191219e8d4e6b55564f9b11648b4",
    "forge/plan/validation.py": "61e6b894bb57e5c4be35e46472da9f9b4cdbedaf78681b9bdf98051f086fc570",
    "forge/project/__init__.py": "3bb69d71df1ae54e853ec26854ac741672d98a419de5568844d41b62afd7e207",
    "forge/project/architecture.py": "121cf0d72c7c0a0ac7772954fb881af3434ec1ee5c78794027c1e788b4fea21c",
    "forge/project/brief.py": "901f96bc12a561f985dd71cfa4dfe8d5afc66f8624d1da069546a1eaf95ca4d0",
    "forge/project/features.py": "484fab4d734f198b14aecf2483763c33a28c002e16892879b760385bcf89996b",
    "forge/project/handover.py": "84a56c4dfeb096c3f1a0c1fceb2ad1d9a6e3070329b6227092d058d201ae9356",
    "forge/project/help_project.py": "c6276e39f02933a509364e275e5a4c3f85156087738502d792d7d8510bb17105",
    "forge/project/journeys.py": "049bdebf2c74503c35913fde2232933bc92f3d5bf93444729b8a03b994654232",
    "forge/project/ledger.py": "a9b895802526b54373e4eb89d90174f8dcc68e770aa6a1d674b3373acbedc0d4",
    "forge/project/ledger_steps.py": "2f41cb5903bc937923de8f421146163f965581605dca2586b15d50b86e0320cb",
    "forge/project/ledger_text.py": "1187c7e97c9b38a7c065b55f25660037ad9641de1d9c6f05b28a98c705c66333",
    "forge/project/lesson_commands.py": "e31a4e9fe8964aa3b2c0e4416088bbce6f79ca4db0645654a0f7a49915c680cc",
    "forge/project/lessons.py": "650584a55437b25d58593a872552aff0c17fead9657e15f7fc8a530261665772",
    "forge/project/project_cli.py": "69d7a97d9ba27355e108df33dd334a4478596a89e57de8ea226a5b752e08ea28",
    "forge/project/project_reverify.py": "5276dc60c82f9df37fbf2448f0fc3404cdda15dcb350ffe95de86bf2b8b8f2af",
    "forge/project/project_setup.py": "19d4c0ae9420a1872a1d39bb71ebf7a76a5a9bb0287bfa0de73b04545667c954",
    "forge/project/projects.py": "a082b6a8bbbb7f9c08d288ea3720f101e9c4a949c67b6c77583855044b6134ab",
    "forge/project/rule_gate.py": "2327df91ad143f947517db6149b4776f0fcf948479795419ef5d784967ea8fa3",
    "forge/project/rule_globs.py": "64cf3b34b73fba3d4ec44ecd5a8efa5471f11ee12eb2663c2260b5a71e4204c2",
    "forge/project/rule_header.py": "60105f331e9cc63ab3b037cf50274129477dd3ed7cdada66736b61250aaf4e9a",
    "forge/project/rule_limits.py": "692c2eaef4683b6203b13107992be3e166a9f852a640e0aa40db4e9335e3e85e",
    "forge/project/rule_matching.py": "7c1e317e32fbe9da42e5f5f8c04d5f5dd9b5593605ec7ba22055b55b5f35a9c6",
    "forge/project/rule_scope.py": "81ba9ac1ca033b450b3a3e5cbdd69366b0777dc440b624acea6da4f1e7767c61",
    "forge/project/rule_sources.py": "b258015a3c7976d636ac7efdbdc315e460c7e09b0a8003f793efe1a63ad9090a",
    "forge/project/rule_verdicts.py": "36f1a9fe7fd5fb212a0f9318b1f0955050ce8234398f48b4a33a394e03e3eddf",
    "forge/project/rules.py": "c9eab84202faaaeac12bb557055dfce4bfb97771126bd5ba8f05040204bd425f",
    "forge/project/unit_evidence.py": "89bfbd4300c5a140805e73b68dd9eee7f745500be12bf6da583bef43efa7bd55",
    "forge/pull_requests/__init__.py": "93f34d3f79c014e980d23276c3ad2ac94108b7e3acacaecf46da3ab3a9a6c649",
    "forge/pull_requests/merge_case.py": "43ab124476fd10804085410f0f4f550f097c00be2d6a5591ae89ad6e3fd44919",
    "forge/pull_requests/merge_leads.py": "213cf3dc27a895cff29f791c6fc3ed2099271cfa4cd506a6b146208af8a27fe1",
    "forge/pull_requests/merge_loss.py": "9f18ee2259d1a970cef90387e7bf5983add32521ee0a0aa96392ce1a49288dba",
    "forge/pull_requests/pr_conflicts.py": "5d711abb3923b125c008ab556d803ed16aa40ab1def750701224bd87d0eab9b2",
    "forge/pull_requests/pr_ready.py": "abb2d76fc55c047c0ae2f74c8a06ef14c6b4b53f0b898e9c1e7dfa5861fca633",
    "forge/pull_requests/pr_split.py": "5d7852f07c4367b47355e23e996fa333e4b6fb9586b202fe95759c5544a175e8",
    "forge/pull_requests/pull_requests.py": "785ce2bfd0129e64d1664143d13eee7444725fddcd6634b0b3d00be3c5c2cce6",
    "forge/pull_requests/pull_requests_cli.py": "f534e3b6479a460cec9cb49f1f14e5e001e86009896fe8ad079af5ba05b7b0eb",
    "forge/pull_requests/rehearsal.py": "6e6e872cb6a6c9a000a5ad937ff9e3bce3a84ad8ecc4a80ac15b54a8c049989b",
    "forge/review/__init__.py": "b425294a15d7fef0fc525b8c1cecd3de659feb3d4410037886d810ffd90a45cd",
    "forge/review/doc_check.py": "9b9e97a468d7b1f8d662424b345d5710d8421404126b0987383467844adeb091",
    "forge/review/exhibits.py": "e31af44fdbfae6aca36c51f314450a7aefc19bfe81fc16282a338607f13f43f8",
    "forge/review/prevention.py": "25a73890762f9429ddfd7fd8cb568053792faaa671239ac7eb3dbb9fc055b537",
    "forge/review/provider_antigravity.py": "5da278d70399ee4c77a9d7d778ecca34cae4ecc99cdea43c87d0dd17eaad7d8f",
    "forge/review/provider_http.py": "a07f23d2191b74e3a5e17d40a9c3a456d96bf4d7d4db9b48eae811c959ec75ee",
    "forge/review/provider_ollama.py": "0dbc335b6198297fa3c933a660002fa4a16d8850d2073243ebb3219f89301980",
    "forge/review/provider_output.py": "21cc386b59139f0ce20283988cf9a57d52bc427c10e7608e16adcc972b385672",
    "forge/review/provider_preflight.py": "11ceb98c28ef3215753505b0a13cfa012c9d0e0a86abb1c5b26db9b59ce6c665",
    "forge/review/providers.py": "9ee3866d3f74e50b250e4f2ce597cf59bb2b1e919be5f153bbe29335559c1678",
    "forge/review/review_cli.py": "8e7daed4577c3f0954a841c281a16e7c1951fae0af5de4f41ff71124de1afbe9",
    "forge/review/review_diff.py": "720133c5cb235b6cf9a558ce9b0bf1aec3a573f0f06aa237bdaa95eda103baf2",
    "forge/review/review_findings.py": "a876057a5860fd273c82b92e113be8a8ad58188e12aad8679f75e39a6e60e252",
    "forge/review/review_map.py": "dd91f4c63fb1bb6c73d2a21026ce01e8355518431b8bd9fdfe9ff250431ada43",
    "forge/review/review_packet.py": "1c5889bcb828736a293e89b4d8b0199a50844f2b7344a8426501c3e9d363ef61",
    "forge/review/routing.py": "7f23de5d341cb9562642ddb8d4a7477072645799bf579f777ef4b01daf877931",
    "forge/security/__init__.py": "46f0e5770df9fccae1354273271b28b6a40b4b840a56ace7f6e5f75ab967e940",
    "forge/security/caller_checks.py": "3dc129d93cc20a7682328d16afc1cb127a4cd84a6667a1b4a58201ea7277fd14",
    "forge/security/go_routes.py": "db003d944e9e27ba7f85b901dba82dfae802ab8eee4c8f91d917fd59591b2026",
    "forge/security/project_code.py": "86d3d5fb798d9201b9189a768d34a26b5e0c31d86a117d7fe503fdd4d0bc8fa8",
    "forge/security/python_routes.py": "86833a39f8caa7c706d6902c1b10fe79643e98e62c80707cedf8e4c14aa2b762",
    "forge/security/route_files.py": "deba3621fabaa4ddcd952d66428b21dbe7704a4015c141ebfd547d6e6de3df1a",
    "forge/security/rust_routes.py": "76f3acd9663408bca54cc664a2493c7c62f12aa60a128aae68f05e0f24435eda",
    "forge/security/scanned_code.py": "aa12eaa11024b33b69d16316e74278c6fce5a101a327e251d0f15e31998e4eeb",
    "forge/security/script_routes.py": "3a3dda5d689cc9db33038672c18a4f6507347c341ba1e3764d062d131401d8fa",
    "forge/security/security_cli.py": "56103703d71453def79d44ba4bbcc8fd7130a69d3072e7c5a3401f274d427fc2",
    "forge/security/security_data.py": "69209319843dc5f459667d4db2bb81d31d5ed8b039e26580bda34ff9823a5f3b",
    "forge/security/security_doors.py": "ea2a396bc08f09809dd7f5999e6b1752dbd8c9fdccff04d31c20a7e5eb120803",
    "forge/security/security_scan.py": "a0a26333dcb9933768e4e923059004a426070e3c257331f3ee341d6daa50d691",
    "forge/security/security_sheet.py": "01f73ac6b6b9d7788d56277dda0c8da77fd564b7e9119179d099073f8e0971ed",
    "forge/security/shared_checks.py": "e7a01d71907d046ae7467c4bd2f556cd1b6f290b72807c8d8fcd61f62566a907",
    "forge/security/unread_routes.py": "59b743a76effb3e20de7a24e91c7ce54a0bdfd35223b7f6cb65e262c912c54dd",
    "forge/stable_update/__init__.py": "d5653e1f10d102baf2fe62e636d87b8547c4af98f11598af591e06561c6b6b9b",
    "forge/stable_update/claude_updater.py": "0cce34934a6fce3b71ee0ac40ce714a3ec19904349437f58ec15f65d22beca3d",
    "forge/stable_update/codex_updater.py": "5487c19b728c0869b0436d67717f6f9868e73daf5451a4e0279107e67cb221b0",
    "forge/stable_update/common.py": "aee63980271c77d442eb324ed5b115ba5f114f76c22e5c286c130261019d18b9",
    "forge/stable_update/update.py": "e33ae0b645a275ca002b6bfa289773340f1515f91608373d9e90bceefb851930",
    "forge/team/__init__.py": "f94399e1006e6dca681d10b8df111266ca57575db76aeba36aa729c1359574a8",
    "forge/team/command_guard.py": "bd1de0a4049609be1049d86388bb88dc8f287f976925bf5eeec39a05cffa213f",
    "forge/team/group_evidence.py": "231114051e611ee27542ffacecaeeeeaa68d1c3811dbafb0b43579bc1c70be27",
    "forge/team/section_groups.py": "afb0f689f43d0fe7322f716b10de0ca305fc5a7ed871b2f2f45226148534d819",
    "forge/team/team.py": "e76ac8141ec378f1adbb20a70675e64ea650eff539b1ced4196b09ac3d8a5b64",
    "forge/team/team_cli.py": "e2ed3bc334a8ce0b228cc0ede23c3b8ab49bea8d3db0019656941885bf590dd8",
    "forge/team/team_commands.py": "f6b73a4ead92ad923f13133b1bda69ff2b0ff0feaa36a921d70a5c25d18f1d79",
    "forge/team/team_config.py": "caa8716753ad64cca292ef2673568313b8052bf7a93f97798ac8a9644e0cc7af",
    "forge/team/team_dependencies.py": "045cde1acd9ac406826f7d081990a0561c4e4f1ac960d3b5b7e89a857412cf45",
    "forge/team/team_git.py": "077316614c712936778568955529fb954d9d593f1b2a0209cd3e804fe1bf333d",
    "forge/team/team_inbox.py": "b61c237f417009215715f98d309bde79810d83463f1579e8d4b26c2f2eca2d7b",
    "forge/team/team_plans.py": "2af8584ffa879535c2677ef1cfeef7da365efe814d8cd0999cf30101a1c9ae87",
    "forge/team/team_state.py": "cc44d9ed9d0327f23e827320b0208728cc7d87334e8fc6feef0ea86a360864b5",
    "forge/team/team_workflow.py": "4c9a87514875156a9bca93f285a6acbaac229f35f4fce05e921cbe0690aa8724",
    "forge/testing/__init__.py": "2d1a488ee3e5250d03f8a23e2228ee4deaa3d313061b00264cad98f57b789874",
    "forge/testing/changed_sources.py": "ef373b3d5f86c527b80428327755bd1e3dd124322573fdc4e57ad5ddea3f4bdd",
    "forge/testing/line_mutants.py": "63be8e6442d64735a8f1ca2a2a28ff23a2ce7671c46054e81f0528f1731ae243",
    "forge/testing/mutants.py": "e76a8a69d008ba3c2e40d3549543f0fe80e992d51c56ae452d07dee7871ebe85",
    "forge/testing/mutation.py": "71507c90f5b50e39367ac05a26b9e603ad0602e1bf7e728cb9c715c256f75110",
    "forge/testing/mutation_builtin.py": "243cbc42df9fc69d3291bb1bb9834672f7039e693dc0ac6dcb8b6b81bf6ebc24",
    "forge/testing/mutation_gaps.py": "e05af717165f73d343710b99ea04cd1d29773e09c567586a6d5f57c4cb49fb14",
    "forge/testing/mutation_gate.py": "402c227fe350449955ce4ad2dc41fa1e7fd426f37ff186adbf13a4b26731ad3c",
    "forge/testing/mutation_plan.py": "cdbb4f6469691bdb0c3351bf6294307917a399eda9a377e411fe910b2aa8af48",
    "forge/testing/mutation_reports.py": "2d6b7df7f0fb3c4248c62130a1529b825f437c26273d58e9f408fb69b4e39c9f",
    "forge/testing/mutation_score.py": "85f324d722bb95af5dc5e5fcc6c102cc46c17d0586d513902db405d8483bb2e8",
    "forge/testing/mutation_stryker.py": "f383eb1275ee817f9a32947a39c671ffb056e7c29f9f7b1439b2f41279c5fce5",
    "forge/testing/mutation_workspace.py": "c7f1f42406287619b79437873053abe54327e25894beb9e816e0e84f82d22557",
    "forge/testing/project_copy.py": "725c99176cd8455022860b4bd9dceda15ee9e439e3d87f4defae6f9aaa972529",
    "forge/testing/proof_inputs.py": "180ce07c048bc65c127ae6acd132e4db02b28cd74f28cf755941730faf784c95",
    "forge/testing/properties.py": "abe9736686b5217f07bdd354f942929489d52e872cd81ace42ab52fb286ae731",
    "forge/testing/sealed.py": "2bad7cedabe9e1d12b8c1b6a0270d8ce03aa8e35b94da335ed0664a176bb81fd",
    "forge/testing/testing_cli.py": "540ed5ad3e6bffe6728324b48c0b277088ec298a80922ae93b0b9ab87b6d6f3a",
    "forge/testing/wrong_versions.py": "b57f931e714606438724a2b01356f8da5f4ea436ca467dd545f1592354b5b311",
    "forge/undo/__init__.py": "fe6ef0900ae8b8caa428de906ae850b0f64d3d11eb415fa9401914cdaf20deb6",
    "forge/undo/lost_files.py": "b7645ef4b6a347710eafb4a8a13bb985c64e44fa5848e3e3ce28fb0bc37aa204",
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
