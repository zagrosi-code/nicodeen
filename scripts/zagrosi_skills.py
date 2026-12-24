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
    "forge/actions.py": "a0354fde4fc2499d5f2272e8742299858d89b7e6aa987f68969b446706ed8fc6",
    "forge/adopt.py": "86d901d9ef84313f4b95bbd48cb3fb7252f753d387ec6d06052e6a79ae53c228",
    "forge/adopt_area.py": "747b5da7f67be3123a3e04c4fc9f736c47b7558e09b6e761eafcf280d4881ee3",
    "forge/adopt_check.py": "08632ae376fec997824c05847290f7e47362ca6cbfc75e770445b5890ab3f5a3",
    "forge/adopt_ledger.py": "978ff49b5ede201918e7e634cc5e888906880b6d2a893fbb3472bffc1307fc3c",
    "forge/adopt_lookup.py": "d1638dbba091027ab47153ebcd05f1e1ea8b29f85d9b7c6d6ee5389e52f5fdc7",
    "forge/adopt_mistakes.py": "cc9dd19e1447f322909f469379db2ab8d108710246fad594d293d75c8af7f056",
    "forge/adopt_proof.py": "cf1fd099df87a1dddfa4f8af774019d9609408c13d40cd3391b1a6d9f8ea5e06",
    "forge/adopt_rerun.py": "9714b323fd555ce8559fe32132cbbdb45f21e81a1508ad402343aedc25d2036b",
    "forge/adopt_structure.py": "62089d1b7253152fa55254730cb7f7b7aae4b5e72060ef4e997b4e2f3bc48fb9",
    "forge/adopt_survey.py": "14b11bee84ee0791dd174ea48c908a4248f2a0887a2bf89840f4902502ba4025",
    "forge/adopt_ways.py": "a8ce6a0d837c4ac4924478b5b2723bb5d11700d64ef1a46b23f6d36fb5a36ba4",
    "forge/adopted.py": "c4fe16091c69ee49c8b66181a17b834400041867f8e9fc3a5e3f4c97285ecb30",
    "forge/architecture.py": "d8c92e50c3caba8aa639c202c843ea67f22be084462a9ae1950019862f8d59dd",
    "forge/artifacts.py": "03b6f3ccf1e43cde33dc0acc62e850b80e792bb698df0eb4ff0ebf78c70b0178",
    "forge/attestation.py": "b0778409b5256dc9794716db2f90fd3b436fca051bd53d2618f3662c0d007e48",
    "forge/attestation_records.py": "7841860eade8fa93ae36f7338f02824c9606f2f6814efb18b1b360f04ae756ca",
    "forge/authority.py": "dc3b592eeb2deba8e5778887f68c1435c4b04a7b215bc6b7f028c8a995563b41",
    "forge/automatic_updates.py": "1083e58ab9f8bd8c5297236034cd91b7cfccc6865b8c8af178d76beb2693f4d1",
    "forge/before_runs.py": "fa6d25814459067662adc0dcc60c1d4e6fadbb0bf17f6cf249b3821f691b512d",
    "forge/brief.py": "b55917d42f27f2500717f335d4e0b1904405c82b2eeb66f02e25a83213fbf194",
    "forge/browser.py": "d4d2fe9e6d86e3e84775cc1bfea5fe782ad45420305620f790926d14b2026375",
    "forge/build_measurements.py": "cc7838a350e479f2ec998db32a4e0faef4a62c827b81cc8136c8e0d919eaa337",
    "forge/capabilities.py": "e46b9da5ea7d661dd391438f3a7a965dee131f041c5fc59ea2edc8b638aa18ee",
    "forge/carried.py": "803f59e03a2fd6a88a525832aaa22247dcbfbe5d1249d4b0628725ed4d2b6650",
    "forge/certificate.py": "3c5930305a02bd8772fb7a6656d37f230e2ab19b8f7ad7991a6b406170825482",
    "forge/change_snapshot.py": "b8047c72458e996283c6375b088aa86e87bc482ebac6d47ee63bb51554b41f15",
    "forge/child_process.py": "2cbb1577ee387ef892842b4ca4707a91ff82f0cceda73e50ae6da53c5874ba89",
    "forge/cli.py": "cf6a6884f1a21c796c40f0afb3f72c9bc902ee2728f3ec96f620fe096c5621e9",
    "forge/code_places.py": "d6b072b75972152ff13ce1eb763a2bf9176186e81ef7935c3b360fc696c1afd6",
    "forge/code_text.py": "484b42bb74c20e0c7c372ac9e00aa9e76b802ca3343bd22c832178befed45a39",
    "forge/code_uses.py": "b8e79a79d7bef2478a2bb8080636636572f2649dbc09d19b6e5e6bfeebfdd848",
    "forge/codex_config.py": "c88a739c5aaf2cc2902ad5eef6ecaf60c844966a9a46ac7c3a95ca67feee1ce6",
    "forge/command_args.py": "26db27a341349180d6b9c029be7cf5c1da3108ed14252929d9b2065b32f7a92c",
    "forge/compatibility.py": "a8c7a9d6f5127a74fb5b710019dddd306d41508b7e3f70d4a51d5d1f75a714c0",
    "forge/context.py": "707f5bf8f6ce2a47b14fcf44262e59b4350fa0f4f9bea9d617d6e728b2c0c490",
    "forge/context_links.py": "0273d567712d7b5fafad1ea921f0d9230cd563f4f4eff2752f7a14071dca7fcb",
    "forge/debt.py": "acf563476ca3d0e9f5c48f6e8be56a4a4618ee3b3119272e8abf86ad631b25ac",
    "forge/debugging.py": "d353002eb6b36c23f5e21bd72a1e2dcd1e10987482079a51f7588aa721fcf91d",
    "forge/decisions.py": "a1ad84882a26a4e0bf0b55bca6573b9eb847c9ef705c87f0fb4eb42c013ee104",
    "forge/delivery.py": "9784a9b8e3ed2055a78166897ef3bf1f00ecbf03dc68346d5d7718fa6233d992",
    "forge/delivery_artifacts.py": "7195dcb682cb51143e90dfd630ee8d1ad9f6cb8866204b4b31b37b52532c5169",
    "forge/delivery_cli.py": "812b110ecafa468c14406afe0106448a452fe5e3f4e3dbed36b34cc8344fff4c",
    "forge/delivery_group.py": "78b09f71ec06fc621089ef9ea6518f1d9562538a37cedef8352a8f977cba62f1",
    "forge/delivery_stages.py": "ba7e340ccd293b1fa8b265ab742b8bb32a7a1b7afae38d7faf12fde16fa6de95",
    "forge/delivery_summary.py": "a46369c41c72586654850b357d220c820d7e8c12668ccc9d27a9965126235232",
    "forge/delivery_sync.py": "b1da63d9d3cebfe524f1c4e81612f1861c8e0192fab8cc9a3844ee2a8d85e9da",
    "forge/design.py": "37c984bf991975f26e1908976493ff478ab49c28a4098cbf9b190aac7074c0fc",
    "forge/design_check.py": "dcebc0b5190d32fcaa1f41820b456defd004dc81134998d427f46c2699a28619",
    "forge/design_cli.py": "028c0fdc4d8502ef4ba0287e2953f69e2757f164289bebd056a96a543952db02",
    "forge/design_look.py": "80800bd77a15fc468da48fc7856a4a6babf3375b26dda1668db908edb8e26dcd",
    "forge/design_pictures.py": "fd48b47ebaefb93029d344d6807e2473f5f24d88af5c4436ac61c05d8c19dbe2",
    "forge/design_plan.py": "ca2badca353fdb9a362004ea1577a25da5f9ee52932fa395460b10823c830635",
    "forge/design_type.py": "7359528279bc5bfb28be746d8191b74d07537fdaf8595db730f87502f6bbc850",
    "forge/design_words.py": "480e86a3540686cea5b42517ffa459fb757a705aafd717e897d1586191b1a6ca",
    "forge/detached_authority.py": "64af8bc7521a0d4f21c1aca0099fb34aaed157b7a64400243e2f8ba6920a8536",
    "forge/detached_context.py": "0ecc75152bd3a1ab8004869eb0e442593ead9c0f6b9a10ea1656dca0482f8fc9",
    "forge/detached_contract.py": "e7b1cf792a0a372013b57d117a2b2c060b8933e1cc61d7287c597daf88f82c6f",
    "forge/detached_progress.py": "5956d9bda2fc712556e57137e58e18973662651ffabe39a5ff31ce76c907f800",
    "forge/detached_record.py": "abf498bad1d7d4f014f5d41df9c422dfa0723df8b8047278209e36c300665a3b",
    "forge/detached_setup.py": "38d68994c6eb081110e808deea3bc75ce77544c9100bc0ad6e52531aafa520c4",
    "forge/detached_state.py": "e10cc0434b466ee3e0d275a90772a9f12021c574fd90115d134f4e41cae6b1e8",
    "forge/differential.py": "8351a4ef82c3da4ccd4bcf000a9efd6bab745cf39a0824d6ea75e1fb5d0f3039",
    "forge/diffs.py": "ef13a5304451561557a09fc1072ab4692d720c8b8dba0aa5ea8138a974632030",
    "forge/direct.py": "7407024cb09a0c8859604374a875f4c5db0a39de3bd4f3187b72947416a56121",
    "forge/doc_check.py": "2a97d15ecbdaaa19af587192b9f2dba54941232a16114d926ceeae5629d7248b",
    "forge/doctor.py": "79654fe85a30e9155b622040ae1c5f2eb21c8c706738c2d455a4d143578153f5",
    "forge/evaluations.py": "10aa3b225ea2e8bfcb7b4efd9fff7f3201e327ebeca1c80fa424882d5c617d32",
    "forge/event_intake.py": "aa69f2cf836d58b23cb7aac455136c4682c90433318a2d8f45e93fdcc76b553b",
    "forge/evidence.py": "9408faa68106637df1430b5aa637117ae3cd0f3b4c3652e41cd4e46dc0a91de2",
    "forge/example_rounds.py": "c77a6304a325bc33348491d42dc08dec7baa5c34db6fb33d74536fe09f3ff16d",
    "forge/exhibits.py": "612c0d2c330c501bb1c89cbe3d2f1bc3eca1cafcfb92c8e2735934ee9970b1d4",
    "forge/experiments.py": "a6092b256daa956ac96888dd4cf8226740c3fd8523927d4c965b5df8654ce8ee",
    "forge/failed_tests.py": "ec181cbf8e17cade974e1abb4e5698e41461231a737106d9fdbf21797b594dff",
    "forge/features.py": "af183e0b6ed0915dcf7101eda02a11cbfa1339c3850aafef1202e8c658cbeb79",
    "forge/finish_check.py": "3616f159a19feb5172a7430a7d1b74bb05dac1965990e6f9e06bee533e43ae6f",
    "forge/flights.py": "486735fdfeb1578efe72671f0dffa549b26b594b4bbde4a8ea59660501374d33",
    "forge/gates.py": "b7966b997a678ed7640a1496dc6ce8a8327179633c0a3d735b90f71890b9ac86",
    "forge/git_listing.py": "2f9593dc13fd61fa4c51c5c299b8ca14e270f440d99a3bc96292bfe84c87c757",
    "forge/group_evidence.py": "f633b27d85f0c322af1bd3d9d3bad8c51213266b1e0a6738754bc9a5890e4113",
    "forge/guard_data.py": "668397c1c19cc3560c82212c980c467b10c8ff2b4ccf2c9a8e5c52bcde5fbe4f",
    "forge/guard_shell.py": "f6002e67909ddaf07b466e4824af035a58ad115d62cafb0c375173045a50c5a0",
    "forge/guardrails.py": "4f916104bf52809d70bd38834adf7099381a3416f12d47f0005fa3b31bf13998",
    "forge/handoff.py": "24161c84f4c9c3df75201ea50958198ab65ec63b4ff567992571b3f6fef241da",
    "forge/handoff_host.py": "e47298e46bdaeb336e6537436cf3c77ce63ce98ab797e3ff1a26749d1a7d023f",
    "forge/handoff_wire.py": "43477d8cc74aa8c015e6f5780ee3daade133182291ce84a99acf0725952bbed0",
    "forge/handover.py": "87f08ca2a12151ffa971028406b462032beb825aa5b30bb1ca65645a8a3d4ad7",
    "forge/help_project.py": "533e1684a650b5f2e99a57c525af98b1540f5fcfcf7d060b1aed618b40e89266",
    "forge/hook_calls.py": "6dadd11432aaabd879a49e8f13792f630650d08fcd3c6c9d8c3a181df96bdc30",
    "forge/hooks.py": "fd222a120ca82b38b2c61344546897eb0a961dc8c598e4f02465d7ce3999236e",
    "forge/hosts.py": "ed3ba20717ae29d37f8694bacdb2d574d2805ec26d323c3c81a12d831a31ad38",
    "forge/impact.py": "b73516988ff0e2ebef31c2e4dbb8a68140caca757d65191e5e8de3b01470f7d3",
    "forge/installation.py": "9063721d13209774bb9ba75fca9a2a8e53f5aea45c086a35d5cfb7df086c587c",
    "forge/integrity.py": "a2ab69db89fd026f7acd1d9c0025d41f2a62161be342ec1099f84427afd13612",
    "forge/journeys.py": "c017c5fc073c3ec21ae4eb4585cafebb391eb236e0344c7d0fd2c4a2518a48f6",
    "forge/json_schema.py": "757717230e0640caab7832260b31a5f0f5ccb8f77215aded9eed8437b0f74971",
    "forge/ledger.py": "0c0e8335e61ecd60563cd513f2ad27d7bb70aa9d240513852a078efc4daf1d8f",
    "forge/leftovers.py": "6b3ce95b391c036eef60432bb51b6444157e56d783eb7aeea797fc7e0f4f2b01",
    "forge/lessons.py": "b5470976a4b4fb01c5834eb15f9b1a0e75fe4d1d1eeab944f52e7ea444879758",
    "forge/line_mutants.py": "53ccb9baa288a925cfe18c291ac9227cefcd2d18d4848d58d77d10f73028cf6b",
    "forge/locks.py": "6e397a9f89373971dcac166c0fb71b14f8e736acac26d49ad99903fbcc9c7ff1",
    "forge/lost_files.py": "277e3dfe73138ea3e681b54b6e59ec5d24bf4e2fbeb569313064061e0ea0d590",
    "forge/markdown.py": "c084d215222b067c9ae79ccc9819d114be907e051aa2ffdbdeca6f11ff7c6545",
    "forge/merge_case.py": "856d315a401d52d02a08f1bb2ff2805c9cc4603afcb87ceff2682a8418bfea8c",
    "forge/merge_leads.py": "bf7f4783af74113a461460a4bb92631e5f0418fbfa86af0fd5330b356e49264e",
    "forge/merge_loss.py": "a2a0cbdc8a428276176a88a0faff138ba2dfe4c568fb5fc007993515e4d244c4",
    "forge/models.py": "e5d323db12a99ab56fdb9cfae4cbb14130c6b71ef2cd6e10b270f5bc7cd155d8",
    "forge/mutable_inputs.py": "029557ce645a86c048a5dd52e5de5aefdf52c3f80c99490ba29c6aa536c592c0",
    "forge/mutants.py": "1ed8a0e9b9dddf1797637b0a56e2b9d591b1897e4b4c44215fe307a9b1167df7",
    "forge/mutation.py": "daa90e0bb79ae2b9c575ce1d45b8dc717ddc980fe9845f1b03e767824044800e",
    "forge/mutation_gaps.py": "17796bfd50e4c8384939efeb33f83be08255b0eccd2983d80023b417ac6328e0",
    "forge/mutation_plan.py": "6327a566ddb39cebf75629cf844ed4f39eb96a6ff4de453a541a6bc63bef55d4",
    "forge/mutation_stryker.py": "82b92a75b977beaa7d0082cff2e8dab723e65a96aa805f10ab287c71d339e0a2",
    "forge/mutation_workspace.py": "2db98a18e37ee3a55091dfcee8b786068e27959c612051500204e9ce72176cdd",
    "forge/observed.py": "1b0ea34ed4123a1fdf126a6bc5e01d0f1bd883e1b0fe4661bb08d60ebe486a61",
    "forge/outcomes.py": "e5298421d866efb26d39f4ab734686c5d59faa24509a25d1d058a7e1b0fe84c1",
    "forge/output.py": "825710d6eeb80c8f90c63601078db12162223e4efd7bdb9ab068d04c0edbac6d",
    "forge/own_change.py": "f485c40793f4eb3a42421a1776be1d1458c47d0554b0dacda50f89c2793c6a72",
    "forge/ownership.py": "5bd6dceb29dc38eeda347540c36536987d4c162ffe1ccfa31591fdd90ee449a9",
    "forge/performance.py": "9295a997978d1c71428ec8e2107cf92ad172e4bdd4707c57b9e0c64983589d6d",
    "forge/pinners.py": "6f5948c2d379fea95f67b6d1b5a6833c257e0c71101145ddb3b12a820afb4da3",
    "forge/planning_contract.py": "d031c6284f3afb22f294f12b2da1fe3f2396fab3a1d2268c49b4270fed4a74ea",
    "forge/planning_snapshot.py": "4e38bb61e6c601cfdea492c1aa74e485792592f9b6594db58ce3fd2d3635d32e",
    "forge/planning_tools.py": "3f4d599e49f380c08282d3239411ab2cb3f322e1d9c94ad39dd3cf6f3c37f38d",
    "forge/plugin_cache.py": "ae44c854446f4c191eadc301d2ec9cd42adf46286fd2472b9083b3092daf6100",
    "forge/policy.py": "ad76423cba37c076c8a2d6827ab47c534f0f2bcb675e1bc92f1b2deec9e5d4c1",
    "forge/pr_conflicts.py": "ad3ff309715ae0c57c0d6e745a3f6538d4bde937a2eac116aaea50c2fbf14d94",
    "forge/pr_ready.py": "c5ed5fe74df4312d9d8f0553fb6fcb9075b25a7d49e16197379bc3699c3ffa81",
    "forge/pr_split.py": "6ad1291d5a028815dbeb73cb3854fe2d788aebb617c48edf02178491a221e533",
    "forge/prevention.py": "b35ae3d3dfd98fd4b13e693d63abe321db664306f729a3edb45d7cb30ac87f3f",
    "forge/probe_runner.py": "e394d0764e1083c3a5adc12ac8010f2f15b32d3a286777f7461af846856400d5",
    "forge/processes.py": "c9dbfda15593d10f7904749252fe3bf05beb069cd3565a9a884ee52e2bd10e66",
    "forge/projects.py": "7ad853cfabd14a1f535d87af08ec91d8ba043239ab6293fd9d6c063a48653ef2",
    "forge/prompts.py": "10b2ee336c87a68e570d53cb658401a4190240e8fbf707c4600d3dd353db3c6c",
    "forge/proof_inputs.py": "e058457e35dbf0c66915bfa1d518449f8940cdaf3e4c36b4fb3fb32ebfce0323",
    "forge/properties.py": "629ada46d5f6160150ec2c13fcdcfd7f6df2311cb4b165071982de8af6501dcb",
    "forge/provenance.py": "33a7dba29e8c89cc34846e2da41b920322667b191bf6a9d183573b20dec26daf",
    "forge/provider_antigravity.py": "5da278d70399ee4c77a9d7d778ecca34cae4ecc99cdea43c87d0dd17eaad7d8f",
    "forge/provider_http.py": "4d80af14184153e68961911c0868aaff8fda85e7e029c48c76936a7fcf471a0a",
    "forge/provider_ollama.py": "0dbc335b6198297fa3c933a660002fa4a16d8850d2073243ebb3219f89301980",
    "forge/provider_output.py": "1fa6f05fb6857c93c76807dc4a6db8def26c3ba53a64cd8781029ad02523ba60",
    "forge/provider_preflight.py": "4269496bcb25ac507d5fcef3eeeb51aafce1bd007acada4c8e2a2a6ef9033a23",
    "forge/providers.py": "65a0b5fb1859c1321bb7bd15d7e2f78ea51c6af9b99714efccffdced0418fe6d",
    "forge/pull_requests.py": "f7c902bff179a49e9b8bb9e19c94d79b68fa261faf130b038109124d98199e8f",
    "forge/quality.py": "68ee40afb7527f875e6d71d21226045c755911ce663eff2d88d526e5fdc32d75",
    "forge/reanchor.py": "cadd2532ebbda38f049ca1efde71da48e224ef6f7f69b95ab7ddf9f98c56bc25",
    "forge/recovery.py": "e3ccfd05e6f5d8177be70dcfa0a111c0665c2da876979c3c0437b56edbb1a667",
    "forge/red_runs.py": "c042e480780e0bf0ce23e48dc8aa64933c973f9b78aa96e855e3cf1dd551aa1f",
    "forge/rehearsal.py": "9a15472be8772294c4d43da5bbba9f8f6b01b399ea886932fb4dd2876a8f0677",
    "forge/resume.py": "5a41615b39a44af349ba59f2caad95ad9102f5eafdd3c70b2de26977af2fdb69",
    "forge/review_diff.py": "6668e87a17a008dffbd278a07e5459da91486f34f21dc3aa4898c4c7cb054253",
    "forge/review_findings.py": "b32dcdd6b9a4c1c889660240c1de363834de6c6b3791e693af3324c8a8745c4c",
    "forge/review_map.py": "33103faca1181539f0f8374593424ff3482d2ee8448729d18d8781054f71278f",
    "forge/review_packet.py": "761156408b7716650f0597be9a9efcee5f4082e2013722a2ee28546e25aa4cde",
    "forge/risky_mutants.py": "8178be8444a92e937a9734d46972687042d91c7d196fe825450a8d3bfde5d4ee",
    "forge/routing.py": "39d993d8d7a16a9bba6593b1797a2a0d1b8843d816f4d575999c2a1795dab9ce",
    "forge/rule_briefs.py": "e21d2099e23daeb591cd26b693f420fcfca950f4b64b8f7697fcfa508b0f89ca",
    "forge/rule_sources.py": "c01b67f0841ee74ce1a1f4f1646bbdddf75fdd1cc502e8a21a80f77ecb174aaf",
    "forge/rules.py": "405a82bd68e370a83815c747d65c1b9b86ad8f5826e7aa9e8ff276eb10b3406b",
    "forge/run_counts.py": "27af3a40df365b93478f5ef5ba73ae43495112b1d3649e7b2644d94719d0edae",
    "forge/scheduling.py": "3bc9a87a4ba0ae37859371e03a35ac743d39305d240fd968ec3ddee8bddd79b9",
    "forge/scoring.py": "c72d275098a316bf386876a6e416da56669d0b23c48b04a56f5a1e14f472d377",
    "forge/sealed.py": "98281817024cc3ba1f47567760a4dfe4e63e1343393b2bc6a92b232b63e1c110",
    "forge/section_groups.py": "27e2fd9c8fc14e0f7b7db36fdfdc926d10f6cbdb70f9c9d463002a18a620548b",
    "forge/sections.py": "b6527b1a60ede90cc6a890d8e1e1b5c41f7364b2367fa35a513e10bcdd4104b0",
    "forge/secure_io.py": "2c529854508436ff083d3a01c1ad97de4b5e5a532c1365b28a173c0cd0401108",
    "forge/security_data.py": "dd560cd9b6af06a3444c7096ff7302d3dd7c290f0e5a313e921d001a21e15789",
    "forge/security_doors.py": "8558ff2107ab27be3d687b4cf3ebcf1b8c0717c69c37332fd33b8c1d2e9a194f",
    "forge/security_scan.py": "9912b378b8029ba9d966a415b614877a5246a0ec00fda5f059793c973fdd6977",
    "forge/security_sheet.py": "c500db77ecd5401d3bb751185a4a185a871e535137a93a7f894b4622623ca2a8",
    "forge/session.py": "87d35fb6a68e016f6480d7fa083842022f535e4c5385529202498f71b4bbbc02",
    "forge/sources.py": "e5c3c31939dfa1511de138e87e53c8d8416623462403759ceceb871bb3319d67",
    "forge/stable_update/__init__.py": "d5653e1f10d102baf2fe62e636d87b8547c4af98f11598af591e06561c6b6b9b",
    "forge/stable_update/claude_updater.py": "0cce34934a6fce3b71ee0ac40ce714a3ec19904349437f58ec15f65d22beca3d",
    "forge/stable_update/codex_updater.py": "5487c19b728c0869b0436d67717f6f9868e73daf5451a4e0279107e67cb221b0",
    "forge/stable_update/common.py": "aee63980271c77d442eb324ed5b115ba5f114f76c22e5c286c130261019d18b9",
    "forge/stable_update/update.py": "e33ae0b645a275ca002b6bfa289773340f1515f91608373d9e90bceefb851930",
    "forge/state.py": "800ae96fa86257da5658d9cd7d3dd53ef80a814284ad7d93487a650accda546f",
    "forge/state_first.py": "6c2ac668a7efa92d39d06ba6fa5cfc6989386d845c380e087eec76c8f62ae6a2",
    "forge/status.py": "f67ada4be3bbce98cd5b4b0738185f7a44908d1918f36748760e9b1225441c01",
    "forge/storage.py": "35276d35019cedace71c68f0766f734c9df4c16a0f3d311794fae5282bfa3ae3",
    "forge/team.py": "07f31106380300a4d92d743fa115cdc7d6f42520ef6d86f7e4777f4629d1ad4d",
    "forge/team_cli.py": "6a4bd2428c0cdb36d8b40037028e4b6eccea16f8be79b8803e7ac9c7616a080c",
    "forge/team_config.py": "eaef3ea50082df7fc4a5ca7207d1990fd525fe13a4379d741c42d0dce5b673a4",
    "forge/team_dependencies.py": "60219c09be982e843f2e65c1bd9de0036d7a9938f9ad2742e273dbcd5f936b72",
    "forge/team_git.py": "e7c96c1ba13db30dab76496926d589a1f04d01a26ccb0c3f30bbef77b5455d19",
    "forge/team_inbox.py": "1af61db39498803c56ec459c20581cae4472070aea9a343ad4e6ea66189715d0",
    "forge/team_plans.py": "abc6865dc503e6cb70b95bab86a6dc4708cb7ab17f60ad988787cfc2dd1dfe58",
    "forge/team_state.py": "d8b558b05472e775be7b5b53b9c44e44e003a8e07cac912c3ac6971a98193a39",
    "forge/team_workflow.py": "656704c0af559a89e1547b35de42607ed73c23a942f5e13c34f6898ef02f49c6",
    "forge/traceability.py": "8168b9cc5823c991ea3b5700df7659877a8ac97527c7e53ee837bda7e72028fc",
    "forge/transaction_io.py": "1dad8fe6dab8d7d59b4bd12f9bbbd44200d7f661d8d1cc58c43b7cf93524a467",
    "forge/transaction_state.py": "1ee1194d0816d63b3c4afae1ffd21408ed6251a013a50eea934f894a87fc3c8b",
    "forge/undo.py": "bf646913fd582f15c2963b223f806fd51bc90c73bfa69ef8323bf6ce44c2b862",
    "forge/unit12_adapter.py": "e46f06441ddce35225be69ea559ce910b9b71c5fa5d0c5f0e98677fd8298ba36",
    "forge/usage.py": "854e1c272fdb630ad74946919a6b3bd5a324e83dde4b30fc9445e4252701aa19",
    "forge/validation.py": "9b007b116b33d050d091953a07a33263028e86d646bd7fb1b60be38dd42018af",
    "forge/verification.py": "52616a4ef4626e4e2d3aeeaddc66b1e23c29a3981074e5afae4962278dc33b4c",
    "forge/verification_allowance.py": "078bdd93280b7759c716caf8e5da9b8ca2f59e646b1632974b52769f8074a33a",
    "forge/way.py": "cd0459b4c129fafb135bba758d7c0f3f7f36939ed9df4253122a411ed1c63156",
    "forge/way_commands.py": "cb0c2fcd706259444707be41a5fcf85c642b41c7ac09078c08c77b9040860259",
    "forge/way_patterns.py": "270eb5dea81ebe76c0ccf647870edd6d92ea5006159e5060b8094c4a1b0b2815",
    "forge/why.py": "4cda7e0547834b9c1119a92f9462f2d78fd2afda4e7f2181f916e22a78007122",
    "forge/workflows.py": "37e2a2469a84a9117dc6ec6122c0033333669f78390bcf32e208f57cc0dac733",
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


# Hooks that answer without the other commands' parsers, by the function of forge/hooks.py that runs them.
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
        return importlib.import_module(package.MODULE_NAMES["forge/hooks.py"]).run_guard(raw_args[3:])
    if runner := light_run(raw_args):  # Hosts run these on every matched call or prompt too.
        return getattr(importlib.import_module(package.MODULE_NAMES["forge/hooks.py"]), runner)(raw_args[2:])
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
