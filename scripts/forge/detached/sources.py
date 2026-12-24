"""Hashes of nicodeen's tests, tool and skill that a detached run is bound to. The test manifest is generated."""

from __future__ import annotations

from pathlib import Path
from typing import Any
import argparse
import os
import re

from .. import CLI_PATH, verify_sources
from ..core import models as _models
from ..core import policy as _policy
from ..core import storage as _storage
from . import detached_contract as _detached_contract
from . import handoff_wire as _handoff_wire
from . import secure_io as _secure_io

# BEGIN TEST MANIFEST
TEST_MANIFEST = {
    "attestation_support.py": "c5074c563f06e2dddf9ed5e1d35d8feec642497660ea0defc43000231cae2b0c",
    "carried_support.py": "c553239592116c90dd307f699042822200e71a6494e8d3a4a75ab16db7bee26e",
    "conftest.py": "d1299a2c4d781ffd8aa1547c9d384e43eb7d24295539b2c23ee7a49a3740b710",
    "design_support.py": "1d2cdd289383fc89f07887d1bb8b2c4ba474c828d4786f0dac22811ed621dfcd",
    "detached_test_support.py": "5deabb6b1dadbc155d450981e2836e730574f41f83e3feb53d7d462681467295",
    "fault_injection_support.py": "88c11d5af142b0854165ae626225e0be91c42c27b5890c31790dcabd230326f6",
    "forge_test_helpers.py": "8482a3ce2f4775131438a4bb64f57f79e5a6f0d1e23d8954f6df566dba4df211",
    "guard_support.py": "373544f74763e465eaa222202b674ab1bb2681a326d4ff7ff2bec05b03851e27",
    "package_fixtures.py": "24d41dbdc1a9de2f727c740a9744576c25edf221399dd8aa304763003b330861",
    "runtime_support.py": "510b3161a64d0aadbfa5f7ab9e8c306e54309b9d042f205383949f0a5203a80b",
    "test_acceptance_journeys.py": "e0253db8f0d0d3c8d2ea810a5d7715fd43593a367369c3132c274554240cc03b",
    "test_activation_order.py": "c085635775089cca3fb006a6b1b4cb637bb5af76245108c133d4bbfe651345fb",
    "test_adapter_loading.py": "37f498de3c3edc8b34d52292e24c6c2f9b351747241df7a30105d9d2f693f03e",
    "test_additional_hosts.py": "61fec93432dab4f89b3019aaffc5953468e179735ce1ca006ea4754fa6f92851",
    "test_antigravity_host.py": "f65f1d5e0d195e4a08dfc5d5d8cdc1a5261730bd692bb0c4b543cbff19f2d1c5",
    "test_antigravity_reviewer.py": "b8f838a80ff5673decdf47da605a74d51d376fdab6b3c3162bc70771dd0bc9a9",
    "test_architecture_rules.py": "dcb8e8c1ec47876613fc7270535bf08cd2ff3f7671a650b851e122e3d0add0a7",
    "test_attestation_records.py": "5781a92dcd068ed69ae7fcd4ea47cd7877f7b7471c66925778b7ff490ae5170a",
    "test_attestations.py": "7ec9a2b7e18bb29e272b6efbd817d7613a5fd614deb3903a6dc0fd372e662383",
    "test_automatic_updates.py": "9eac668fffce2b8b3fd6eee7f58e9eed8b559ff25c78fcc65bdd29c21fbae0ed",
    "test_before_runs.py": "8834a47859fc9d90edbcc7579bc83f06304cda84ed8b7bb6a2c89868f8076132",
    "test_benchmark_forge.py": "a4be783c160ac3e9f0ce0fde499736f647c18a2c62bdb8900b4552152555c42c",
    "test_build_measurements.py": "9cddd1b2a94fa912f3b0a45d71c5f729868ddb4c8ce7e58b6c79eef88fd56c80",
    "test_cache_publication.py": "218df403a40b42fe170ee816d0dd5de2df7f58106ac79e7d4dd55983f0698aff",
    "test_capabilities.py": "4c52e836815bcd9dc9d6ef7ccae9b7af951687f71055a76acc99ecfcf37065ce",
    "test_carried_pairs.py": "6f072a9920f784e59bf7b8946d9959e79f55d193cddfa614b56db4f1002e16df",
    "test_carried_sections.py": "4647409f69b7af9c2b2fe2861ec8ba334d52eaab406b53f15d0b51b06c0bb7c7",
    "test_certificates.py": "7c333e3646bad7db221e76aba5b2f227d13cb321ad0b7080c98493b0fcb0f5f4",
    "test_changed_requirements.py": "b913941ddfd5d74d59ca6268e48a5f060d0565ca6383d052369aab65ba458467",
    "test_ci_coverage.py": "bf465e610250c8a26f17820f9635a0a0f07bd8c86abea06cceebf75a2e7872c5",
    "test_claude_plugin.py": "95a90ff0c362bd8b1d908e63e95088ff57475b594c1dd0e60b2f89eaabe62d23",
    "test_cli_helper_timeouts.py": "410b8559e77456c2c296cadd7074b905792199c3f5547c58dab7ce90520d2153",
    "test_code_layout.py": "de77003ea166068cadba5e9c124b4ae13ad42eb13d86fcf1ca45c4d3cfa332bb",
    "test_coding_trials.py": "c5e6ec32ada3b1866891660dfcea8b2f0c6d6a186e1e90ae365db5f5ec6280f5",
    "test_compact_evaluations.py": "0b6c8c448711a03e7a6586fece8c99f18fd4ff902c6399af6977511f7346f9d1",
    "test_compact_helpers.py": "cd01296d153b48d035cc31b4a95b9ca5536f963abe8e9e8cdbdd5438e214d1a8",
    "test_compact_plan.py": "376dd495fc862bf05008c5e5091f6dcf35331edee0880ef778fd67e128dcf7ed",
    "test_compatibility_admission.py": "3cc85bdcc14f67bce7a8fe55fa6578d33ee611d3189f543cd3ebe1f43da56822",
    "test_compatibility_checks.py": "462b6d023125b643b25a16cd170e5ad955a6195e4b806a43d7ba5b53bc68c060",
    "test_compatibility_reanchor.py": "646f8b266bc9d47c0039b649e6934fc467c027055f1791eb59ea9cc37a876cf9",
    "test_compatibility_workflows.py": "66d5c6d628f4791ab1c03c8d428299970f22159b60520b7497599ed4e9bdf0f8",
    "test_complete_plan_admission.py": "880dd5d8cfbe8fbeda71217360934841e87704b4be6b2dd64e2fce66ebd31685",
    "test_completion_contracts.py": "7c3121e56995b0e1077b88dddc5fe6ce86049ca4518eb6a6de266d8ca8ef3cb1",
    "test_completion_output.py": "cd1ee930c292fd578a36efe94562265caa816956a04a8da03fcda6d7c2043929",
    "test_completion_records.py": "2d12bf3221c02f715f4094241c62b5ada653cf5b907f7c7df6669b65237a5c8c",
    "test_context_packets.py": "9dba74a38636878564a93b7778d6563ae56e875b8bcfc527fbae01b3084e969d",
    "test_context_usability.py": "8bd4b24deb558854b58de7c77f8b5dc379baa0459b9a796e8b522a63d99f9caa",
    "test_contract_amendments.py": "701f54824f0b59cf92e12a8f64d0ddd396b4427e9ee6b20b427f3513407b48a1",
    "test_controlled_trials.py": "f946f9f14352387dec77cb0c82acf57fa5a37794fbbcf7a7c699a0733ff3821b",
    "test_cross_host_resume.py": "9b5259b03de79db5ac1c9524c1b1f8849f5e4be33de70ffffe273992ad2a5ba8",
    "test_debug_record.py": "823a25146ea1135db93b8f55e32ca6550ecd8d9e1263fbde6906bc6f96270ca7",
    "test_delivery.py": "5e8b5e7da7a560bcc46db58b9bf6301bf8f4f988aba31582645a2b10f3972221",
    "test_delivery_artifacts.py": "193ccbf32609eba538f2c71015749420be187b59249402837ac79c12a4370994",
    "test_delivery_sync.py": "d2f2be24b3dddde4c8fd24d3c798b89bb44bff3ec551d078254b52aff5d4c6b6",
    "test_delivery_workflow.py": "60cfc74daca7546ee5914d5a78334a1d5c28b0b86664f1fb57ed9af553a6d77a",
    "test_design_check.py": "4f326b08e25eca77bc9d5e32538615226ef1b8e1e92e63f3bd3fb046309521d6",
    "test_design_kit.py": "bf61e60bf4890a8d40dc8b5fb87ae197a283e6a28736357ab3ed73fceb0c6262",
    "test_design_plan.py": "139ceadd876372d2135d10c85805415d790b29756783c17afa88dcdd87af9153",
    "test_detached_authorities.py": "253bb18464fc9cc1a828a81b2162af7c589c0f35e7ad01bb9d0665d733b7c9af",
    "test_detached_dependencies.py": "ee35c5dbdbf0bf79977af6a65862a30d624147f3d460117aa9bf62be76ed83fa",
    "test_detached_lock_anchor.py": "9d07eb040f40c9d8db16a7709ca9d4b1d73ecd1ff0f4f68a1b132a191b2cbdf2",
    "test_detached_locks.py": "16b57483aa9f86725c1243179a1ca39fdc0363408e77c2e69fcbc0e6f150c474",
    "test_detached_recording.py": "172195fab98a4baa0ee5ffb3d72f5523e52b15aceeef6cea5fa6dc0161156442",
    "test_detached_recovery.py": "e14f45071d3b096660e3a8c13f6a3302f698966c49201be41b8114aff88f6cdd",
    "test_detached_resources.py": "55bde4407ab2e037688099a0e3444071cd80abf5f0d149d61b0df8eb8843b78d",
    "test_detached_setup.py": "d41741ee9ad55f7ea611b7f4f7aa0693520f3a0ed08845403fe0ed8b72cfa570",
    "test_differential_check.py": "dcafca5f7df6e6909a77a3d77d0e38ac6f483f1853b8e20a69b005729ca8c1fe",
    "test_direct.py": "6dc0f5ba610e1f61193c1fb9f70a349296b2bfc1f02f41c3721c808a3de20b70",
    "test_direct_routing.py": "5f5df2f78ca1696f8a260e86133cda874528c73895376a4e5b9c5111cb8b458a",
    "test_direct_trials.py": "58eb467db4ba289ac9a94d1ea6ec92b87ba957ff1efc3eeeca9ece7153aa643a",
    "test_directory_observations.py": "8a444d00cf2273f5e32f0722de4efe23b008e22e325ac8c5f431f2f62e2692fa",
    "test_doc_check.py": "cb6df1f005d0a199df6dc03e032c2b349c3caa581680a55dafcabdf5a036dd84",
    "test_doc_limits.py": "74bdfd17acfa464bbe63829395738a424e51babc85e7e71031b9ffb4bed74407",
    "test_engineering_guidance.py": "6b4cd2be8cc5d2726a8745074981e84d03f1733674d6acd966fd8c92ecc17bd7",
    "test_evaluation_docs.py": "dd3b96ca05db408ee3baa7c0a5f956f4c46d2ad9a1360314ee7cd227f58fae29",
    "test_evaluations.py": "731d12e672044f1c94f58bf61c8ed9221d04496de2237e8b49955c275fdde09d",
    "test_evidence_discovery.py": "0db7f5e1d0368ba1b9e59a506ca2eabf1353759b232b961a8999b0b3b190eac3",
    "test_example_rounds.py": "ef42555c66c44ed978f0d46216759fb2a22dedf6e9d2659eac88f0ae45fa8be1",
    "test_example_rulings.py": "e373ffa314bd824cf05dcf86ad3828349c042e1b6e5820c9fb63850915abd306",
    "test_external_plans.py": "72a4e60d99053bf2c65d04d9340c5e383899ea43174098fae670f20eca62af79",
    "test_features.py": "39a9dc9855a3f1cfcca40a86f2e4176af7e8f3ed8c404915821e7824451a435f",
    "test_finish_check.py": "56addbd9201d4a00c2490f0113f3b8ee4af6c0eb9d82b2bcc75e6b6b5655ebbd",
    "test_gate_diagnostics.py": "cd0b902e3312c21c2c6fc7b7db353b22740216f231d2e57205959196bec3eafe",
    "test_gate_reports.py": "6d9b5a7458d7b1071a8dcbf1172a414ee8ea60e9da79603c819adfa016ac4494",
    "test_group_binding.py": "e1d08381988dac690dee00bd95cc6cbf674d71bdc9b4b22bbdd62ed934d57b57",
    "test_guard_answers.py": "628adcc1b0735206f6efc137bd71d48b8dd1350e2ad6704bac2b17f273c88436",
    "test_guard_binary_commit.py": "1cfe9bbc1738137a1ae45c5cc7d8c85cb28177d0d4127feef095570846061af0",
    "test_guard_delete.py": "cd9a090507481f5a8f63990a1e5768e01d4ca4e7e08585f4b311cf181d32e64f",
    "test_guard_install.py": "1ebd596360c4a353e1640013bbb2295c72a1aa8649d4e4d5d28ed172e59602e4",
    "test_guard_push.py": "d59b463792299ffce648d075c0e3938ce7a6cb625ef6de4664c4a44da582b549",
    "test_guard_secrets.py": "98dd4ea23fdd93338eb55512f33705e036b62cf044531f8c8a9822bd842debd0",
    "test_guard_shell.py": "2384eb976ab700e3cfb9c330237220f8d8eb8bfb3f319a4ba33b75682178252a",
    "test_guard_shell_state.py": "f1ae92780bd1b18740e1d66eeb4fa6f914a61f0381500aee441dd87c92b82e58",
    "test_guard_tamper.py": "ea3eb0afac9e5b057ab370411e3ee1175add61713ec012a037b848add8e7c5db",
    "test_guard_wipe_data.py": "bd843bbdf9f4bd1fd3405d937ec0c7adf18d2448adcbe19c5af97ff21c64125f",
    "test_handoff_authority.py": "ab0ede9e411b04cd61b697e39f28dd6234fcfdd323fdfeefd60aca63ef4c096c",
    "test_handoff_failures.py": "f8ecbdf7615df30cde264fffdd50efc6bb9e16e4337127731213df2b4282039d",
    "test_handoff_readiness.py": "3900fbfad48c9a562d99be0a959f00c1567c770cb21d315e3bf5e0b6b7206452",
    "test_handoff_transport.py": "150db166b4525e1744857c031b4244ab548c957639b7fa585d528c0bbda0ff78",
    "test_handoff_wire.py": "4c2fb34168a5dae808b37dfd9d75840da93dc9ee93bc73200db80b90c7e27b72",
    "test_handover.py": "42c98b940e8921004aa01cfd02abfab408bd1982aff71e323a7430191f86aaf8",
    "test_heldout_contracts.py": "fcca3c9af0a5cb85ce741015477c8d9a6555b47de45a2f061819a12002a850ab",
    "test_help.py": "9764f6d9d6e3f4dec33c89379246053744a992bccb0a9beb2b88be2c7eac722f",
    "test_helper_termination.py": "2038c162073fcdcab70b298aea040d18b18055ed8dc7e22a73f99c8885f96327",
    "test_hook_calls.py": "eec809780f37f6adfdd770f497e75f6df79008b045938764438d3f828967bd3a",
    "test_hooks.py": "099044d2036051f895da9d140ce1b95559b737c4746617832860f2f1bfefb08e",
    "test_host_aware_commands.py": "1652b7e3325c2012d1f3d7f212d0c59e0bb15903854bbca240245b335a0a91e8",
    "test_host_detection.py": "ddedd474438c997bd5b3307a0763f4745c61a668f2e5c923d39cc8964fc916f0",
    "test_impact.py": "72890515ab193fdaf816b07bfd30f3abc951d04047a18395fdc965c458fff444",
    "test_implementation_drift.py": "e694d45c8815ea6a1d9223e5bd0d7f910b3ddc10336c5a584406f2ff2812ec62",
    "test_implementation_phase_reuse.py": "683a54edaa051d952276a84038e013fd3f1f1855b4445dddd81644e66c0a968e",
    "test_install_config_safety.py": "36590afa78055dc5d151346bedf486acecde17537e4c77da103b1e36dc69fb65",
    "test_installation.py": "6f2ad36ac27ed1ff7b15b3da8a910a6cd03085f20ce9df0ee27745aed0ed1fec",
    "test_installation_contract.py": "28274b51a3f258af77fef603fd345b368c023392f4677621d30709da124e5404",
    "test_integrity.py": "97fe97735e33ce6f1ab95c90110aab311e1ec2bf2650b983dca350083741c074",
    "test_intent_blame.py": "29ee742bd8a52dc5f2fd4a3133a91af00de55722b88484d510a5488260647dfc",
    "test_interview.py": "1a42006678a45d36068c8e5743340c11df3526b8a540f124b274ec84978884f6",
    "test_invoice_contract.py": "a78e5abb2e7f3bc8fcc7304b1303f5dd3febed403840c9c59df69b0575ff9488",
    "test_journey_review.py": "d7f156fb9f62801aa341b18471ddbefca09f7d4706004bdc89096313988a3420",
    "test_leftovers.py": "5f08717741ea6c7e5fd0f77025f50942cf39b8e33efdb5a4dfcb6aba0d4f2abf",
    "test_lessons.py": "a2c1fa7984bdbfbbab9b27268939aaf5ab2a30887dc828f09b2087d122648458",
    "test_lessons_store.py": "554a39cd1fc70c702454b65fe7b299aac3d3626a25f391e24644d08af44c70bf",
    "test_lock_files.py": "bf9d72da5675d2804956669453389873f46ca6f619416cacff64e65dd408eca1",
    "test_lost_files.py": "92f025a0ba7656ebf315c3477eae78a3ba3e23a2f6077aea72b86cca7bbcaf07",
    "test_mutable_state.py": "554234e24dc986eecbc012ff0406de501bc3e833ea6bf2ea94d2c8bec7fdf8ce",
    "test_mutable_state_safety.py": "e44d3c14fc206037d96ced3c6e9311a9125dd50e4240b5638f397ba72bf3eadf",
    "test_mutation_gaps.py": "6757905a96b90394004f5f4768b2436f0adc8d847d86cbc6569cde3a4a8af6ff",
    "test_mutation_gate.py": "c2af974651b11666076ef04bb28d1fbfd0b441c97aa5902fa565c719c36c119e",
    "test_mutation_plan.py": "e2848f96112018f81a9caaa1d9fc4b1eb108d185f89386df5e3028a9c1226e70",
    "test_name_migration.py": "b81a20d4e2d6e60b26fa9f2a54e6d193ca4b570c1415651ce4c48808691b4e1d",
    "test_native_host_selection.py": "4150e0fd0061e0cf098807b7e779ebb9fdb9fcc6f7268f955641b66d45c82841",
    "test_native_package_identity.py": "36415f109026c56b194b15fdde4706fe221d6ce590b5f5a9a1d4b25a3a9fc4c1",
    "test_native_process.py": "5757b225cc4aac67c81fc61b0e5f498d3ab2364c9ef0c76d7a0760bbfc84c07f",
    "test_native_workflow_trials.py": "bd4d594e3c7c624eb1eb5be19b8fddf13fceeb5f327a6c803f38516e11a7de07",
    "test_npm_package.py": "d829cb55e1970be77c922e30d845f5440ffdb175cc4f4a0d4c1d1979e525b7d5",
    "test_ollama_review.py": "2b69a1385ddd924e7e8cd83730d3f96e8830b9b6f58470907603440aaa38c517",
    "test_outcomes.py": "cbaa593e1aee6aaab938ddced859171872a5793a2046ce2abb7136bcffc158c5",
    "test_own_change.py": "67781cede8ea33b8779422f613b665218a1c2f36103017fa9e91df60dd163fd7",
    "test_owned_verification.py": "e833084fade68ba8abfd99591aa6ade8171f6785a74c18818f7a805b330d355f",
    "test_package_answers.py": "d47bb0d89533976b3fc9d1045c7d587d85ff0f7d46da65e26c561a2e55417fca",
    "test_package_changes.py": "9ff680a8e20772ba97b24ba24810eef51a2a00d8eb84d40a29b0e13c2decd9f0",
    "test_package_check.py": "8e5ff6c503e7fad1f0dd31de87332e8b0fe20c3fc8f6268d3c51ec289e67ab2f",
    "test_package_guide.py": "c9cd2054de1614146b662a271e46b60bc50e827cfeae7252bd9b56c8d0c3e597",
    "test_package_locks.py": "526501d03c37b33aff2aa447974a2a45702fa7d240d66798aa57dcff28ff539f",
    "test_package_managers.py": "03cf220a9b82a21e159d51c57e77e11ceb164a6735835ef779e3a3a776e4449d",
    "test_package_projects.py": "bef2123f1e19d218ac096d7d6698b9f0fc548e5e84480e8d8bdcc7d0603b8edb",
    "test_package_sources.py": "7d642fd0fa5bdea73b951efb8946fe251e5295949b9aa19fd617c452b6e57b5c",
    "test_package_steps.py": "b7a92a27d4d6de3a3a5d1498d136745e583eeeba6f1a91700c623a8943a2d36f",
    "test_package_upgrades.py": "fa00fd0a5f8d27a567823417105bc91045f50df14e8fdc3acfbeadfc2b31b11b",
    "test_package_upkeep.py": "1091dc243cca30698f02a94eaeb0351710cbccf01c05bcd23871d00215338a5f",
    "test_package_uses.py": "e9e7117b004a0bc4e158317894450e093c048e9e3bdcf2b236a57a4a8a3a17bf",
    "test_package_yaml.py": "f9a75e2f25b101bb4b185fd901f94cf5b2c4907b14f45b39f1d244c88f3d0d2b",
    "test_packet_coverage_output.py": "01004e905e84c5210bb517716a468c003296bed32a35ba57af098d291cd8ba45",
    "test_parallel_ownership.py": "bf068ec0bca1449293e59c892e37da82549edb574fc5089c8369b1b18f9f330d",
    "test_parsed_plan_reuse.py": "75e505429caf271a7c5ea536bd5be20fe3e10d0cd84f179bc3c81cd6e7f9dd88",
    "test_patch_scope.py": "2cc1c6a2873a249cb0cc312b88897dcb6758c159651fd6c7f051f70e4240190a",
    "test_performance.py": "a960b9a83d8784428f4b2f6f7178e7ee541124f3c8b055889a1f315d296d578d",
    "test_pinner_reads.py": "0cff8d5a22643e517d26c84dde1b9d5b7efdad6e100c530f8205d76896ad9498",
    "test_plan_modes.py": "4640b7d2af1ee79398a27a41e117f23c6bf12cc0acdcc3eae3e92d7450b8c1ce",
    "test_plan_names.py": "5b02f8bc13ef9d72bb32a0a237a3b1956e440dd9917efa036120a15b8965776d",
    "test_planning_contract.py": "47918f071a0b918771f50918a4734fb23a14cb4ccdf8ad6c825bc0226dac6297",
    "test_portable_gate_batch.py": "e72a6fe7fd3632004f528fb5cb07a0f7ba5b1756f0efc243207a73c0862e1c67",
    "test_portable_providers.py": "a2c482bc8914195c777283fc632cbe8f7866fd4fd5b4a8d964aa1919882fd402",
    "test_pr_conflicts.py": "66cd2cef2476b0d1738c26537c8106c7daf9be404a1425b38bd212e2f5c1755e",
    "test_pr_split.py": "3dd3dc9ac50e597700b920093668a069750e93ab837c12833698dba8e8e5c74d",
    "test_pretty_workflows.py": "9041199eb48f89721544b51d1977c1f1e06f8199a885b1046daa7f1e921b6244",
    "test_prevention.py": "4165980132473ff46d4bbbe6b1acac2903dbf3b6b6f1abc2089773d419192eb7",
    "test_project_commands.py": "0be00a8dd394da140e405ee64d8013fa7230b8cf5a5fc5caff4e7cafc39aba6f",
    "test_project_contracts.py": "4e3e147ff5ef51c0eec3fc3661d154f29bc264570d6ec3214f47ebd407dbec9c",
    "test_project_ledger.py": "8c5e52563054415afe571ae46107a593f71a5688a813b13a24cde1831a5186fb",
    "test_project_session_validation.py": "4b0df28adbb0817d732f2b5e250c26727a15785fd9f31c2a5a2498e9de8cf3ca",
    "test_proof_inputs.py": "609935d4489743ee64503ad41bf19705ebbeb335e1eb1b18cc403a3f20c6975a",
    "test_properties.py": "bec669226ce20a00775171c0ff91953651d34b30f6b3751d5040433959b03faf",
    "test_provider_diagnostics.py": "949e80f3c3877f0110873a88bd43211bd37fd65b11eacd3c3fefab9346c5a3b8",
    "test_provider_output.py": "b710ffe317500cc46974c7ac6155cbe8f56c9425bbdcee4d8189c292eb9ef083",
    "test_provider_preflight.py": "9fd2e37704fa1675ad73c5716a85247c9b7968a1da2a82fcca521530c157771d",
    "test_provider_recovery.py": "337f949247894e4d2c32edd1fc1377a35a5f71429dcf7cdb66569f5cc693b60f",
    "test_providers.py": "dbb86df5672115d5875fbbc64658f61f489418a25eecc5abfe9fbfb69613bb81",
    "test_pull_requests.py": "8174e4ba515072f09b326f977234881005ac607fade313e02ad8c231b88b6e36",
    "test_quality_gates.py": "db02ad5d06d439438c0f68bb261330358953f7ccd31a18ccc42751de404dbc37",
    "test_qwen_kimi_hosts.py": "f45d0007ec9545ba3821822c43bab9057418dedf6e2ceb15379050bebd6635a1",
    "test_reanchor_disclosure.py": "1c1903c4d431b3c25b0de125af33af2e74a12e1e1b8f23088d1d218ea2cc09d8",
    "test_reanchor_hardening.py": "c92556debbbe2506bff3ba43e80d67147948385d7df4812a91918435d58bd873",
    "test_red_runs.py": "5af883b32effe8e76a5fe4cfbfc9a771e50cf23ff8cde0b5fbcd584360520c4b",
    "test_rehearsal.py": "96e47cd35ae1313b85f4add5ad7f35ab92eb0c752bc345ddd1e01e5a0f27fb96",
    "test_release.py": "7b97756586c3cf384eb7773dcc8ad0c00579e20a8dd858a8d1a1766332403bc2",
    "test_release_bump.py": "bf7b9818dbc65644d030ddcedb4f4845fd2733696d1d82b3af1a0ab12a252d9f",
    "test_release_example.py": "2e0b6c76b99e7e15e77ad7f967503c3a9c827c7f2bcb08f71a6d5c4455d964df",
    "test_release_handoff.py": "55e94f2fba503e0b19313f5b78b40457a17293c64d236390675c0b96b468bb4b",
    "test_release_identity.py": "d6564474b38894de5906fabc0a3f3f23e2d6ac8553a4926fd7157fdd4762bbc0",
    "test_repository_paths.py": "c7ba3f7d6c8b9df99d36509945efba85d08321a0f31038d822422380da14cdbb",
    "test_required_delivery.py": "7a38db0eb7d4031e2686ca73d8f9e40900943c3618df73fad6ebc45028e45789",
    "test_resume_context.py": "1e88a5e89333d976c83100b788a0405d9528a9be253b2b752780b32bf8d29a5c",
    "test_resume_guidance.py": "3323584216338d8e10a65b7e44e49f5495620f14d2616f5d609275972e38096a",
    "test_retry_trial.py": "7dc38231f6157837bf5c4f6c428bb974c84971415cd55d2de751077559194a74",
    "test_review_diff.py": "8aed36d2adda1412196e75e0260ead0a29fbf90b4b962be984ff28073997567b",
    "test_review_findings.py": "c335c562d3a1b55fa1117badbf200664c86300e50abd12f8c062c30d204595c6",
    "test_review_map.py": "b9427b6935d659e50a12a62110c9dcf19f9038727846f4dcb2683974dd05adcc",
    "test_review_map_scope.py": "2fbf0b5b2db67309cc349c8f5f83d9e87701a89f5891bfb365653b5b08265039",
    "test_review_packet.py": "cff883bc85e15fd098b9ffa017f1ef2ed8cddcfc342d092be1aa51b29f200c72",
    "test_risk_terms.py": "c584ee6c3d5c842ebf3089584cc4e9a425a650bbedbfffc2e69c6d6f9484542d",
    "test_routing.py": "74b949b16ab8a17bbaf716f8789e5486326861593702abc9b4a75f4aad27e12c",
    "test_rule_briefs.py": "ed405cca921974ff5677e666c4b8a17dd8973d50f26ee724d87dcff668839c6c",
    "test_rules.py": "14fc86895d2bdfcddf308caa960c87bddaae0abb656fbf979b9504d37637bdc3",
    "test_run_counts.py": "a30476620c82f8ad5b58821577de27ed536fa42b0704b3a8491c8a3f17ca6cf7",
    "test_runtime_binding.py": "372e0203125a3f1194264d20cdb19c5cc837101b5bab96efff5c8a8527ef67cd",
    "test_runtime_lifecycle.py": "ffd28bc6c15c09565afe3deb4fc89405598d925886bb7be659c52a7065dc4f08",
    "test_runtime_loading.py": "56c09394b1923e938e22286461a46c63aaa25409917045d30a03b952053dd394",
    "test_runtime_performance.py": "091cdb9d78ce592a0ca8f76bf8b2f464951200da1848baabe188900977c5aa68",
    "test_runtime_reuse.py": "91fe91c5ccbd9077fc4965fd3d2f547ef683a69d524ceddb654e801e36425856",
    "test_sealed_discovery.py": "643dec9c61da5a0fe580652df125b2d874152495c5f2937c1f51033de4d2655a",
    "test_sealed_tests.py": "f2a8f9a2bfb539a373f5b7d571ed5bb5f94a95faa29a153066eb369cdd1220a3",
    "test_section_contracts.py": "de911d33ee7d8e71ba372fe540e476aac41663cce4cfc7c3a9ec100b3943ca6d",
    "test_section_groups.py": "34aba6347b79ed330b92247415ca3c2922d8a6f0c109fafd429888a98003774b",
    "test_security_scan.py": "5e7f6702cb46b48c7ae84d0a24edb69172f0c0ae9f978f8f24aec096dc8fc645",
    "test_session_break_trials.py": "8830e36d03c479fbf5a41bde6b1727c63d43a8882d696ca79299e45944f03e00",
    "test_stable_update.py": "124a64309dcd9623061d32dd36c87f0befb0967531b1c9da5947023025226960",
    "test_state_first.py": "d9db1cea313282392d255cfe62706f0cb4108c168147513aadddeb92fc9f3b9b",
    "test_state_first_progress.py": "c404b0d1fbe8daae96a214835dbfc6a56f9bedf83382f89aabaf4a2d56ed0aa5",
    "test_team_collaboration.py": "f250096469b9efa8d43b5438433066237b218d30ae2b23669a90f5ab6f23e3c2",
    "test_team_config.py": "94c8977eddf9394fd4168298c5eb38c87e0f7997b5c7d0421c3f8dd6bf8f0bc1",
    "test_team_dependencies.py": "cf88b3387082d5244874497029f00c0ef4ef7bba5981352c74e51ea503f9c60e",
    "test_team_dependency_workflows.py": "c3ca428383d225722ae39a986318a0dc6e3059b0d8952dc786f1a3594d50ca05",
    "test_team_git.py": "8dfa54c50f0284a59a149e4f088380e0fea5020e9230a1038b4472e8ea0c0875",
    "test_team_guidance.py": "1c154e33b1bd8abb3030987d37a9b5cf5440abca3debdd8e2817c0a9cfcb7c12",
    "test_team_inbox.py": "23d518b5b0d7e5e07b422e6b99e8972ffc6b78308e6e6562cc2ed265b241c4c6",
    "test_team_plan_claims.py": "4b895c63de64d3330a4f64df8678ab645be50e879851de1c341d66df85388bcb",
    "test_team_plan_integration.py": "9c885d59cf41e53e09b667aed99927c0edac2188a225531e1b2e38da1003ddbf",
    "test_team_plan_workflows.py": "99a74d30fd989cfd1a257d1ad63849287f80ee4b8ad62ed5d925773f1411494f",
    "test_team_plans.py": "fc55d20e99d25655b662580f9556c721a42690e77f83a1cbcb7cea83ed60100e",
    "test_team_protocol_upgrade.py": "b10d583dc20d8ac1be506a79cf988f572c94d8120c68a6950fdd8d225dee5fbb",
    "test_team_state.py": "5c9327edf0994fc176f8e48d78690f62f128b46c60405bb682d319ad911ee2bc",
    "test_team_workflows.py": "c474d357d3bdad472c89277261d10fda21d3881b507fcd3c6071bbf989ebe29c",
    "test_test_binding.py": "fd885eef78c14905e18776ece59e1b0366b4c2a199cca7a5e78b74ab87b862e8",
    "test_throwaway.py": "cfc7010537fa39f3047c09acff273747d1ec68ccd3a4a9afff4bda1fadb56172",
    "test_transaction_publication.py": "2adb303c9f0538a97a2fe4811538c4710720d6382b1dfd4b2192506109eafe6a",
    "test_transaction_rollback.py": "85df63794db474f791c0401d48951277abe611bf7994602f866a1dac982ee31b",
    "test_trial_hosts.py": "2c80b14e71b42118badb384363820889de9a3479588f84482c9895e3c3c9cc31",
    "test_trial_matrix.py": "54520d8161d2ec6afd20f558782cd074d7149bd7cbd89c6cc6a5c4177210ba34",
    "test_trial_plan_names.py": "da73b6ff48ff693291a910a289baf608a7b4314c0a1edc75d5dee6f0b0a9b71d",
    "test_trial_planning_roots.py": "e8968fb283b0de99963020fbdba3778d15dc7f72550fa893e3e9821ff4d4ab16",
    "test_trial_realism.py": "6697ec7495d5cad90ed4061093c6daf696bec76896ac2eb1dbc9841103da084e",
    "test_trial_workspaces.py": "de9d430219737d225d3510ceee690e8018742dd1e47a712c8bc7d89f2a812ca5",
    "test_typescript_contract.py": "56505d33575982a78c65601b31e2791fd744e4e3de9a5652e2f1b30390ced3dc",
    "test_undo.py": "f48b80dedee201cd19a1afd0160ed843947f768cc560f54592fdba6082ab4eba",
    "test_usage_lines.py": "b69b53a22841b390555c2b6d655f6b29019a3fdcfe89b36f7a505d23d03e95b0",
    "test_usertest_exhibits.py": "7b59fee97e4314893afc1979a9c879994454194a36259ec248deb881c6ca7e43",
    "test_verification_allowance.py": "810afedd1a0695b43b219c40d2d719f994ba0a6b4d9b882b8d10250dfc5bf2f2",
    "test_verification_contracts.py": "6db47614748f20db192b516ba39a9dc444c9062473270070d82a8df603831462",
    "test_verification_diagnostics.py": "0d113bba4881cd7a4d62b91ac198d619def5f4462d9a40cc4f4e46b1421f71c3",
    "test_verification_history.py": "49a1051d0380bc9bd7a207043b38adaf87370fb81056a7348ab541e496efb95b",
    "test_verification_preparation.py": "2c3f6b3af4c123a5afc445bafadb1703c7d0dca0818460d48a4f52dd368e1fc6",
    "test_verification_receipts.py": "610c9bdf2361aa61bbb8c4696bd4e9b9e10d0db4b7685609bc4371206f245ea1",
    "test_verification_repositories.py": "5565d461f972cf509c4a1fba51258a723aa981a2e8aa4703dc27abc9450daed8",
    "test_verification_symlinks.py": "ea52bbc28c02634453a3cc5ed59adb41d0e7e8b0b0fa813ce82cbd2322454485",
    "test_version_ranges.py": "86a824e684bc85b73c513e81677dcc40075a42aecfdc3d1616226ba73f6e17a1",
    "test_workflow_admission.py": "57ced365ac021268cbe2545879c1451851aecd70f4baba0debd0eec3c217a4ab",
    "test_workflow_efficiency.py": "3d1ec9b2c3a6c98cf06777e72a97780e67bf1e385fc4642b4cf473724b4766df",
    "test_workflow_handoff.py": "cb6241f671bd008de53756ed4e1e73666c2adcad9c62f86c09faf3a9dd198a08",
    "test_workflow_providers.py": "53183fe751c3b1271e00f2a5672893e8f040f2f486bdb560381e186ea3c85d48",
    "test_workflow_sequences.py": "9a32ad1ddcd8981c2f4731c4cc8852de4a21c070c214da176b232cbe9a4605df",
    "test_zagrosi_skills.py": "bdff18b315087e7a2aca65262e0a6d6e96e8dd077cc94a4970231dcbd2c47b94"
}
# END TEST MANIFEST


def implementation_source_paths() -> dict[str, Path]:
    running_tool = _storage.absolute_path_no_follow(str(CLI_PATH))
    plugin_root = running_tool.parent.parent
    paths = {
        "tool": plugin_root / "scripts" / "zagrosi_skills.py",
        "skill": plugin_root / "skills" / _policy.SKILLS["implement"] / "SKILL.md",
        "test": plugin_root / "tests" / "test_zagrosi_skills.py",
    }
    if running_tool != paths["tool"]:
        raise _models.DetachedImplementationError(
            "unsafe-implement-source",
            "Detached mode must run from the fixed scripts/zagrosi_skills.py plugin path.",
            implement_source="tool",
            expected_implement_source_path=str(paths["tool"]),
            actual_implement_source_path=str(running_tool),
        )
    return paths


def reopen_implementation_source(source: str, path: Path) -> dict[str, Any]:
    parent_fd: int | None = None
    reopened_parent_fd: int | None = None
    try:
        parent_fd = _secure_io.open_directory_chain_no_follow(path.parent)
        parent_stat = os.fstat(parent_fd)
        raw = _secure_io.read_single_link_regular_at(parent_fd, path.name, cap=_detached_contract.IMPLEMENTATION_SOURCE_CAP)
        reopened_parent_fd = _secure_io.open_directory_chain_no_follow(path.parent)
        reopened_parent_stat = os.fstat(reopened_parent_fd)
        reopened_raw = _secure_io.read_single_link_regular_at(reopened_parent_fd, path.name, cap=_detached_contract.IMPLEMENTATION_SOURCE_CAP)
        if (
            (parent_stat.st_dev, parent_stat.st_ino) != (reopened_parent_stat.st_dev, reopened_parent_stat.st_ino)
            or raw != reopened_raw
        ):
            raise _models.DetachedImplementationError(
                "implement-source-changed",
                f"Implementation {source} source changed while its complete bytes were reopened.",
                implement_source=source,
                implement_source_path=str(path),
            )
        return {"path": str(path), "sha256": _handoff_wire.sha256_digest(raw), "size": len(raw)}
    except _models.DetachedImplementationError as exc:
        if exc.code == "implement-source-changed":
            raise
        raise _models.DetachedImplementationError(
            "unsafe-implement-source",
            f"Implementation {source} source must be a component-wise no-follow regular single-link file.",
            implement_source=source,
            implement_source_path=str(path),
            source_error_code=exc.code,
        ) from exc
    except OSError as exc:
        raise _models.DetachedImplementationError(
            "unsafe-implement-source",
            f"Implementation {source} source could not be reopened safely.",
            implement_source=source,
            implement_source_path=str(path),
        ) from exc
    finally:
        if reopened_parent_fd is not None:
            os.close(reopened_parent_fd)
        if parent_fd is not None:
            os.close(parent_fd)


def verify_detached_contract_reference(skill_path: Path) -> dict[str, Any]:
    contract_path = skill_path.parent / _detached_contract.DETACHED_CONTRACT_RELATIVE_PATH
    record = reopen_implementation_source("contract", contract_path)
    if record["sha256"] != _detached_contract.DETACHED_CONTRACT_SHA256:
        raise _models.DetachedImplementationError(
            "implement-contract-drift",
            "Detached implementation contract bytes do not match the tool-pinned complete-file sha256.",
            implement_source="contract",
            implement_source_path=record["path"],
            expected_implement_source_sha256=_detached_contract.DETACHED_CONTRACT_SHA256,
            actual_implement_source_sha256=record["sha256"],
        )
    return record


def expected_implementation_source_hashes(args: argparse.Namespace) -> dict[str, str]:
    expected: dict[str, str] = {}
    for source in _detached_contract.IMPLEMENTATION_SOURCE_NAMES:
        argument = f"--expected-implement-{source}-sha256"
        value = getattr(args, f"expected_implement_{source}_sha256", None)
        if not isinstance(value, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", value):
            raise _models.DetachedImplementationError(
                "missing-implement-source-hash",
                f"Detached frozen-planning mode requires {argument} with an exact sha256 digest.",
                implement_source=source,
                required_argument=argument,
            )
        expected[source] = value
    return expected


def verify_implementation_tests(test_path: Path, anchor_record: dict[str, Any]) -> None:
    if not isinstance(TEST_MANIFEST, dict) or test_path.name not in TEST_MANIFEST or any(
        not isinstance(name, str) or re.fullmatch(r"[A-Za-z0-9_]+\.py", name) is None
        or not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None
        for name, digest in TEST_MANIFEST.items()
    ):
        raise _models.DetachedImplementationError(
            "unsafe-implement-source", "Implementation test manifest is invalid.", implement_source="test",
        )
    parent_fd = _secure_io.open_directory_chain_no_follow(test_path.parent)
    try:
        for name, digest in TEST_MANIFEST.items():
            record = anchor_record if name == test_path.name else reopen_implementation_source("test", test_path.parent / name)
            if record["sha256"] != f"sha256:{digest}":
                raise _models.DetachedImplementationError(
                    "implement-source-drift", "Implementation test source no longer matches the tool-pinned manifest.",
                    implement_source="test", implement_source_path=record["path"],
                )
        reopened_fd = _secure_io.open_directory_chain_no_follow(test_path.parent)
        try:
            if _secure_io._fd_identity(reopened_fd) != _secure_io._fd_identity(parent_fd):
                raise _models.DetachedImplementationError(
                    "implement-source-changed", "Implementation test directory changed during source verification.",
                    implement_source="test", implement_source_path=str(test_path.parent),
                )
            if {name for name in os.listdir(reopened_fd) if name.endswith(".py")} != set(TEST_MANIFEST):
                raise _models.DetachedImplementationError(
                    "implement-source-drift", "Implementation test source inventory no longer matches the tool-pinned manifest.",
                    implement_source="test",
                )
        finally:
            os.close(reopened_fd)
    finally:
        os.close(parent_fd)


def reopen_implementation_sources(*, expected_hashes: dict[str, str] | None = None) -> dict[str, dict[str, Any]]:
    try:
        verify_sources()
    except ImportError as exc:
        raise _models.DetachedImplementationError(
            "implement-source-drift", "Implementation runtime modules no longer match the tool-pinned manifest.",
            implement_source="tool",
        ) from exc
    records: dict[str, dict[str, Any]] = {}
    paths = implementation_source_paths()
    verify_detached_contract_reference(paths["skill"])
    for source, path in paths.items():
        record = reopen_implementation_source(source, path)
        expected_sha256 = expected_hashes.get(source) if expected_hashes is not None else None
        if expected_sha256 is not None and record["sha256"] != expected_sha256:
            raise _models.DetachedImplementationError(
                "implement-source-drift",
                f"Implementation {source} source bytes do not match the required complete-file sha256.",
                implement_source=source,
                implement_source_path=record["path"],
                expected_implement_source_sha256=expected_sha256,
                actual_implement_source_sha256=record["sha256"],
            )
        records[source] = record
    verify_implementation_tests(paths["test"], records["test"])
    return records


def implementation_source_config_fields(records: dict[str, dict[str, Any]]) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    for source in _detached_contract.IMPLEMENTATION_SOURCE_NAMES:
        record = records[source]
        fields[f"implement_{source}_path"] = record["path"]
        fields[f"implement_{source}_sha256"] = record["sha256"]
        fields[f"implement_{source}_size"] = record["size"]
    return fields


def verify_implementation_sources(config: dict[str, Any]) -> dict[str, dict[str, Any]]:
    paths = implementation_source_paths()
    verify_detached_contract_reference(paths["skill"])
    expected_hashes: dict[str, str] = {}
    for source in _detached_contract.IMPLEMENTATION_SOURCE_NAMES:
        path_field = f"implement_{source}_path"
        hash_field = f"implement_{source}_sha256"
        size_field = f"implement_{source}_size"
        expected_path = str(paths[source])
        expected_sha256 = config.get(hash_field)
        expected_size = config.get(size_field)
        if config.get(path_field) != expected_path:
            raise _models.DetachedImplementationError(
                "invalid-detached-config",
                f"Detached config does not bind the exact current implementation {source} source path.",
                implement_source=source,
                expected_implement_source_path=expected_path,
                actual_implement_source_path=config.get(path_field),
            )
        if not isinstance(expected_sha256, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", expected_sha256):
            raise _models.DetachedImplementationError(
                "invalid-detached-config",
                f"Detached config implementation {source} source sha256 is invalid.",
                implement_source=source,
            )
        if not isinstance(expected_size, int) or isinstance(expected_size, bool) or expected_size < 0:
            raise _models.DetachedImplementationError(
                "invalid-detached-config",
                f"Detached config implementation {source} source size is invalid.",
                implement_source=source,
            )
        expected_hashes[source] = expected_sha256
    records = reopen_implementation_sources(expected_hashes=expected_hashes)
    for source, record in records.items():
        expected_size = config[f"implement_{source}_size"]
        if record["size"] != expected_size:
            raise _models.DetachedImplementationError(
                "implement-source-drift",
                f"Implementation {source} source size no longer matches implement-setup.",
                implement_source=source,
                implement_source_path=record["path"],
                expected_implement_source_size=expected_size,
                actual_implement_source_size=record["size"],
            )
    return records
