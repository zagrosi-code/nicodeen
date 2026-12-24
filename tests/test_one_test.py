"""Which tests cover a source file, and the command that runs only them, in the layouts of each language."""

from pathlib import PurePosixPath

import pytest

from search_support import forge
from test_undo import git, write


def project(root, files):
    write(root, files)
    git(root, "init", "-q")
    git(root, "add", "-A")
    return files


# What a file with a test in it holds at least; NAME is that of the file.
A_TEST = {".py": "def test_it(): ...\n", ".ts": "it('works', () => {});\n", ".js": "test('works', () => {});\n", ".mjs": "test('works', () => {});\n", ".go": "func TestIt(t *testing.T) {}\n",
          ".java": "class NAME {\n    @Test void works() {}\n}\n", ".kt": "class NAME {\n    @Test fun works() {}\n}\n", ".rb": "it 'works' do\nend\n", ".php": "public function testIt() {}\n",
          ".cs": "public class NAME\n{\n    [Fact] public void Works() {}\n}\n", ".rs": "#[test]\nfn works() {}\n", ".swift": "final class NAME: XCTestCase {\n    func testIt() {}\n}\n",
          ".exs": 'test "works" do\nend\n'}
MAVEN, VITEST = "<project/>\n", '{"devDependencies": {"vitest": "3"}}'
UNIT = "import unittest\n\n\nclass BillingTest(unittest.TestCase): ...\n"
# The files of a small project, the test that covers its billing, and the command that runs just that one. A test without a text holds one.
PROJECTS = {
    "a test named after it": ({"shop/billing.py": "", "tests/test_billing.py": "import pytest\n\n\ndef test_it(): ...\n"}, "tests/test_billing.py", "python -m pytest tests/test_billing.py"),
    "a longer name": ({"gradlew": "", "core/build.gradle": "", "core/src/main/java/BillingDesk.java": "", "core/src/main/java/BillingDeskQueue.java": "",
                       "core/src/test/java/BillingDeskPrinterTests.java": "", "core/src/test/java/BillingDeskQueueSizeTests.java": ""},
                      "core/src/test/java/BillingDeskPrinterTests.java", "./gradlew :core:test --tests '*BillingDeskPrinterTests'"),
    "another form of its one word": ({"Gemfile": "", "lib/billing/invoice.rb": "", "spec/billing/invoices_spec.rb": ""}, "spec/billing/invoices_spec.rb",
                                     "bundle exec rspec spec/billing/invoices_spec.rb"),
    "a test that uses its names": ({"uv.lock": "", "shop/billing.py": "def send_reminder(): ...\ndef overdue_total(): ...\n",
                                    "tests/test_flows.py": "from shop.billing import overdue_total, send_reminder\n\n\ndef test_it(): send_reminder(overdue_total())\n",
                                    "tests/test_other.py": ""}, "tests/test_flows.py", "uv run python -m pytest tests/test_flows.py"),
    "a test that imports just this file": ({"shop/billing.py": "class Bill: ...\n", "shop/tests/test_flows.py": "from ..billing import Bill\n\n\ndef test_it(): Bill()\n"},
                                           "shop/tests/test_flows.py", "python -m pytest shop/tests/test_flows.py"),
    "unittest": ({"shop/billing.py": "", "tests/test_billing.py": UNIT}, "tests/test_billing.py", "python -m unittest tests/test_billing.py"),
    "a mock from unittest": ({"shop/billing.py": "", "tests/test_billing.py": "from unittest.mock import patch\n\n\ndef test_it(): ...\n"}, "tests/test_billing.py", "python -m pytest tests/test_billing.py"),
    "pytest among the requirements": ({"requirements/dev.txt": "pytest==9\n", "shop/billing.py": "", "tests/test_billing.py": UNIT}, "tests/test_billing.py", "python -m pytest tests/test_billing.py"),
    "Django": ({"manage.py": "", "shop/billing.py": "", "shop/tests/test_billing.py": "from django.test import TestCase\n\n\nclass BillingTest(TestCase): ...\n"}, "shop/tests/test_billing.py",
               "python manage.py test shop.tests.test_billing"),
    "Django in a folder": ({"web/manage.py": "", "web/shop/billing.py": "", "web/shop/tests/test_billing.py": "from django.test import TestCase\n\n\nclass BillingTest(TestCase): ...\n"},
                           "web/shop/tests/test_billing.py", "cd web && python manage.py test shop.tests.test_billing"),
    "Vitest": ({"package.json": VITEST, "pnpm-lock.yaml": "", "src/billing.ts": "", "src/billing.test.ts": ""}, "src/billing.test.ts", "pnpm exec vitest run src/billing.test.ts"),
    "a test beside it, and one elsewhere of the same name": ({"package.json": VITEST, "src/billing.ts": "", "src/billing.test.ts": "", "runtime-tests/deno/billing.test.ts": ""},
                                                             "src/billing.test.ts", "npx vitest run src/billing.test.ts"),
    "a test that brings it in late": ({"package.json": VITEST, "src/till/billing.ts": "export function sendReminder() {}\nexport function overdueTotal() {}\n",
                                       "src/flows.test.ts": "it('works', async () => {\n  const { overdueTotal, sendReminder } = await import(\n    './till/billing'\n  );\n});\n"},
                                      "src/flows.test.ts", "npx vitest run src/flows.test.ts"),
    "one name of a file that the test imports": ({"package.json": VITEST, "src/billing.ts": "export function slugify() {}\n", "src/flows.test.ts": "import { slugify } from './billing';\nit('works', slugify);\n"},
                                                 "src/flows.test.ts", "npx vitest run src/flows.test.ts"),
    "one name that a test requires": ({"package.json": '{"devDependencies": {"jest": "30"}}', "lib/billing.js": "module.exports = { slugify };\n",
                                       "test/flows.test.js": "const { slugify } = require('../lib/billing');\ntest('works', slugify);\n"}, "test/flows.test.js", "npx jest test/flows.test.js"),
    "Jest in a package": ({"package.json": "{}", "yarn.lock": "", "packages/till/package.json": '{"devDependencies": {"jest": "30"}}', "packages/till/src/billing.js": "",
                           "packages/till/test/billing.spec.js": "", "packages/other/src/billing.js": "", "packages/other/test/billing.spec.js": ""},
                          "packages/till/test/billing.spec.js", "cd packages/till && yarn jest test/billing.spec.js"),
    "Jest, which reads a path as a pattern": ({"package.json": '{"devDependencies": {"jest": "30"}}', "app/(shop)/[id]/billing.ts": "", "app/(shop)/[id]/__tests__/billing.ts": ""},
                                              "app/(shop)/[id]/__tests__/billing.ts", "npx jest --runTestsByPath 'app/(shop)/[id]/__tests__/billing.ts'"),
    "a runner that the test names": ({"package.json": VITEST, "lib/package.json": '{"scripts": {"test": "jest"}}', "lib/billing.ts": "",
                                      "lib/billing.test.ts": 'import { it } from "vitest";\nit("works", () => {});\n'}, "lib/billing.test.ts", "npx vitest run lib/billing.test.ts"),
    "a test in the package that puts others together": ({"package.json": VITEST, "packages/billing/src/invoice.ts": "", "packages/desk/tests/billing/invoice.test.ts": ""},
                                                       "packages/desk/tests/billing/invoice.test.ts", "npx vitest run packages/desk/tests/billing/invoice.test.ts"),
    "tests that another file holds": ({"package.json": VITEST, "src/billing.ts": "", "src/billing.test.ts": "import { runMoneyTestSuite } from './money';\n\nrunMoneyTestSuite('billing');\n"},
                                      "src/billing.test.ts", "npx vitest run src/billing.test.ts"),
    "a browser": ({"web/package.json": "{}", "web/playwright.config.ts": "", "web/src/billing.ts": "", "web/e2e/billing.spec.ts": 'import { test } from "@playwright/test";\ntest("works", () => {});\n'},
                  "web/e2e/billing.spec.ts", "cd web && npx playwright test e2e/billing.spec.ts"),
    "Node's own": ({"package.json": '{"scripts": {"test": "node --test"}}', "lib/billing.mjs": "", "test/billing.test.mjs": ""}, "test/billing.test.mjs", "node --test test/billing.test.mjs"),
    "Node's own with what loads TypeScript": ({"package.json": '{"scripts": {"test": "NODE_ENV=test node --import tsx --test-reporter=spec --test \\"test/*.test.ts\\""}}', "lib/billing.ts": "",
                                               "test/billing.test.ts": "import { test } from 'node:test';\ntest('works', () => {});\n"},
                                              "test/billing.test.ts", "NODE_ENV=test node --import tsx --test test/billing.test.ts"),
    "Bun with what it imports first": ({"package.json": '{"scripts": {"test": "tsc && bun test --preload ./test/setup.ts src"}}', "src/billing.ts": "", "src/billing.test.ts": ""}, "src/billing.test.ts",
                                       "bun test --preload ./test/setup.ts src/billing.test.ts"),
    "Node's own by way of another script": ({"package.json": '{"scripts": {"test": "bun run test:unit", "test:unit": "node --test"}}', "lib/billing.js": "", "lib/billing.test.js": ""}, "lib/billing.test.js",
                                            "node --test lib/billing.test.js"),
    "Node's own where a script starts Bun's": ({"package.json": '{"scripts": {"test": "bun test"}}', "lib/billing.mjs": "", "test/billing.test.mjs": "import { test } from 'node:test';\ntest('works', () => {});\n"},
                                               "test/billing.test.mjs", "node --test test/billing.test.mjs"),
    "a program of its own that is told to test": ({"package.json": '{"scripts": {"test": "node scripts/run.js test"}}', "lib/billing.js": "", "test/billing.test.js": ""}, "test/billing.test.js", None),
    # Options that a test needs come with the script, unless that names the files itself or does more than this.
    "Jest with settings in its script": ({"package.json": '{"scripts": {"test": "jest --config test/jest.json --ci"}}', "lib/billing.js": "", "test/billing.test.js": ""}, "test/billing.test.js",
                                         "npm run test -- test/billing.test.js"),
    "Vitest with a time zone": ({"package.json": '{"scripts": {"test": "yarn test:unit", "test:unit": "TZ=UTC vitest --coverage"}}', "yarn.lock": "", "lib/billing.js": "", "lib/billing.test.js": ""},
                                "lib/billing.test.js", "yarn run test:unit --run lib/billing.test.js"),
    "a script around Jest": ({"package.json": '{"scripts": {"test": "scripts/run-jest.sh --headless --"}}', "pnpm-lock.yaml": "", "lib/[id]/billing.js": "", "lib/[id]/billing.test.js": ""},
                             "lib/[id]/billing.test.js", "pnpm run test --runTestsByPath 'lib/[id]/billing.test.js'"),
    "options that only report": ({"package.json": '{"scripts": {"test": "eslint . && jest test --coverage --maxWorkers 2 --runInBand"}}', "lib/billing.js": "", "test/billing.test.js": ""},
                                 "test/billing.test.js", "npx jest test/billing.test.js"),
    "a rule for its files": ({"package.json": '{"scripts": {"lint": "eslint --rule jest/no-focus --plugin eslint-plugin-jest", "test": "yarn unit", "unit": "jest"}}', "lib/billing.js": "", "test/billing.test.js": ""},
                             "test/billing.test.js", "npx jest test/billing.test.js"),
    "Mocha with what loads TypeScript": ({"package.json": '{"scripts": {"test": "mocha --require tsx/cjs"}}', "lib/billing.ts": "", "test/billing.test.ts": ""}, "test/billing.test.ts",
                                         "npm run test -- test/billing.test.ts"),
    "Mocha, which reads what a build writes": ({"package.json": '{"scripts": {"test": "node ../node_modules/mocha/bin/mocha"}}', "lib/billing.ts": "", "test/billing.test.ts": ""}, "test/billing.test.ts", None),
    "settings next to the files": ({"package.json": '{"scripts": {"test": "jest --config test/jest.json test"}}', "lib/billing.js": "", "test/billing.test.js": ""}, "test/billing.test.js", None),
    "settings in one command of several": ({"package.json": '{"scripts": {"test": "eslint . && jest --config test/jest.json"}}', "lib/billing.js": "", "test/billing.test.js": ""},
                                           "test/billing.test.js", None),
    "Mocha": ({"package.json": '{"devDependencies": {"mocha": "11"}}', "lib/billing.js": "", "test/billing.js": ""}, "test/billing.js", "npx mocha test/billing.js"),
    "Mocha with settings that only a script gives": ({"package.json": '{"scripts": {"test": "mocha --ui tdd test"}}', "lib/billing.js": "", "test/billing.js": ""}, "test/billing.js", None),
    "Mocha and TypeScript": ({"package.json": '{"devDependencies": {"mocha": "11"}}', "lib/billing.ts": "", "test/billing.test.ts": ""}, "test/billing.test.ts", None),
    "a script that only tells how": ({"package.json": '{"scripts": {"test": "node -e \\"console.error(1)\\""}, "devDependencies": {"jest": "30"}}', "lib/billing.js": "", "test/billing.test.js": ""},
                                     "test/billing.test.js", None),
    "Cypress": ({"package.json": VITEST, "src/billing.ts": "", "src/billing.cy.ts": ""}, "src/billing.cy.ts", None),
    "Deno": ({"package.json": VITEST, "src/billing.ts": "", "src/billing.test.ts": "Deno.test('works', () => {});\n"}, "src/billing.test.ts", None),
    "an index": ({"package.json": '{"devDependencies": {"mocha": "11"}}', "src/billing/index.js": "", "src/mail/index.js": "", "test/billing.js": "export const rows = 1;\n", "test/billing.test.js": "",
                  "test/mail.test.js": ""}, "test/billing.test.js", "npx mocha test/billing.test.js"),
    "QUnit": ({"package.json": '{"devDependencies": {"jest": "30"}}', "src/billing.js": "", "test/billing_test.js": "const {module} = QUnit;\nmodule('billing', run);\n"},
              "test/billing_test.js", "npx jest test/billing_test.js"),
    "Go": ({"go.mod": "module shop\n", "till/billing.go": "", "till/billing_test.go": "", "till/mail_test.go": ""}, "till/billing_test.go", "go test ./till"),
    "a Go package": ({"till/go.mod": "module till\n", "till/billing.go": "", "till/mail_test.go": "", "mail_test.go": ""}, "till/mail_test.go", "cd till && go test ."),
    "a Go test in another package": ({"go.mod": "module shop\n", "till/billing.go": "package till\n\nfunc SendReminder() {}\nfunc OverdueTotal() {}\n",
                                      "flows/flows_test.go": 'package flows\n\nimport (\n\t"testing"\n\n\t"example.com/shop/till" // The desk.\n)\n\nfunc TestIt(t *testing.T) { till.SendReminder(till.OverdueTotal()) }\n'},
                                     "flows/flows_test.go", "go test ./flows"),
    "Go with a tag": ({"go.mod": "module shop\n", "till/billing.go": "", "till/billing_test.go": "//go:build integration && !windows && go1.22\n\npackage till\n\nfunc TestIt(t *testing.T) {}\n"},
                      "till/billing_test.go", "go test -tags integration ./till"),
    "Maven": ({"pom.xml": MAVEN, "mvnw": "", "src/main/java/shop/Billing.java": "", "src/test/java/shop/BillingTest.java": ""}, "src/test/java/shop/BillingTest.java", "./mvnw test -Dtest=BillingTest"),
    "Maven in a folder": ({"backend/pom.xml": MAVEN, "backend/mvnw": "", "backend/till/pom.xml": MAVEN, "backend/till/src/main/java/Billing.java": "", "backend/till/src/test/java/BillingTest.java": ""},
                          "backend/till/src/test/java/BillingTest.java", "cd backend && ./mvnw -pl till test -Dtest=BillingTest"),
    "Gradle": ({"gradlew": "", "core/build.gradle.kts": "", "core/src/main/kotlin/Billing.kt": "", "core/src/test/kotlin/BillingTests.kt": ""}, "core/src/test/kotlin/BillingTests.kt",
               "./gradlew :core:test --tests '*BillingTests'"),
    "a set of tests of its own": ({"gradlew": "", "core/build.gradle": "", "core/src/main/java/Billing.java": "", "core/src/dockerTest/java/BillingTests.java": ""},
                                  "core/src/dockerTest/java/BillingTests.java", "./gradlew :core:dockerTest --tests '*BillingTests'"),
    "Android": ({"gradlew": "", "app/build.gradle": "plugins { id 'com.android.application' }\n", "app/src/main/java/Billing.java": "", "app/src/test/java/BillingTest.java": ""},
                "app/src/test/java/BillingTest.java", None),
    "RSpec": ({"Gemfile": "", "lib/billing.rb": "", "spec/billing_spec.rb": ""}, "spec/billing_spec.rb", "bundle exec rspec spec/billing_spec.rb"),
    "RSpec without Bundler": ({".rspec": "", "lib/billing.rb": "", "spec/billing_spec.rb": ""}, "spec/billing_spec.rb", "rspec spec/billing_spec.rb"),
    "RSpec by the name alone": ({"lib/billing.rb": "", "spec/billing_spec.rb": ""}, "spec/billing_spec.rb", None),
    "Minitest": ({"Gemfile": "", "lib/billing.rb": "", "test/billing_test.rb": "def test_it; end\n"}, "test/billing_test.rb", "bundle exec ruby -Itest test/billing_test.rb"),
    "Rails": ({"bin/rails": "", "app/models/billing.rb": "", "test/models/billing_test.rb": ""}, "test/models/billing_test.rb", "bin/rails test test/models/billing_test.rb"),
    "a trait, which no test names": ({"composer.json": "{}", "src/Billing/SendsReminders.php": "<?php\n\ntrait SendsReminders\n{\n    public function sendReminder() {}\n\n    public function overdueTotal() {}\n}\n",
                                      "tests/CustomerTest.php": "<?php\n\npublic function testIt() { $this->customer->sendReminder($this->customer->overdueTotal()); }\n"},
                                     "tests/CustomerTest.php", "vendor/bin/phpunit tests/CustomerTest.php"),
    "a gem in a repository of several": ({"till/bin/test": "", "till/lib/till/billing.rb": "", "till/test/cases/billing_test.rb": "def test_it; end\n"},
                                         "till/test/cases/billing_test.rb", "cd till && bin/test test/cases/billing_test.rb"),
    "PHPUnit": ({"phpunit.xml": "", "src/Billing.php": "", "tests/BillingTest.php": ""}, "tests/BillingTest.php", "vendor/bin/phpunit tests/BillingTest.php"),
    "PHP without a sign of PHPUnit": ({"src/Billing.php": "", "tests/BillingTest.php": ""}, "tests/BillingTest.php", None),
    ".NET": ({"src/Shop/Billing.cs": "", "tests/Shop.Tests/Shop.Tests.csproj": "", "tests/Shop.Tests/Till/BillingTests.cs": ""}, "tests/Shop.Tests/Till/BillingTests.cs",
             "dotnet test tests/Shop.Tests --filter FullyQualifiedName~BillingTests"),
    "a part of a class": ({"src/Shop/Billing.Totals.cs": "", "tests/Shop.Tests/Shop.Tests.csproj": "", "tests/Shop.Tests/BillingTests.cs": ""}, "tests/Shop.Tests/BillingTests.cs",
                          "dotnet test tests/Shop.Tests --filter FullyQualifiedName~BillingTests"),
    "Rust, in the file itself": ({"Cargo.toml": "", "src/till/billing.rs": "#[cfg(test)]\nmod tests {}\n"}, "src/till/billing.rs", "cargo test till::billing::"),
    "Rust, in the library's first file": ({"billing/Cargo.toml": "", "billing/src/lib.rs": "#[cfg(test)]\nmod tests {}\n"}, "billing/src/lib.rs", "cargo test --manifest-path billing/Cargo.toml --lib"),
    "Rust, next to it": ({"crates/till/Cargo.toml": "", "crates/till/src/billing.rs": "", "crates/till/tests/billing.rs": ""}, "crates/till/tests/billing.rs",
                         "cargo test --manifest-path crates/till/Cargo.toml --test billing"),
    "Rust, all tests in one target": ({"Cargo.toml": '[package]\nautotests = false\n\n[[test]]\nname = "all"\npath = "tests/main.rs"\n', "src/billing.rs": "", "tests/billing.rs": ""},
                                      "tests/billing.rs", "cargo test --test all billing::"),
    "Rust, for one feature": ({"Cargo.toml": "", "src/billing.rs": "", "tests/billing.rs": "#![cfg(feature = \"mail\")]\n\n#[test]\nfn works() {}\n"}, "tests/billing.rs",
                              "cargo test --features mail --test billing"),
    # Such a file is brought in by an attribute, under a name that it does not tell.
    "Rust, in a file that is called like no module": ({"Cargo.toml": '[package]\nautotests = false\n\n[[test]]\nname = "all"\npath = "tests/main.rs"\n', "src/billing desk.rs": "", "tests/billing desk.rs": ""},
                                                      "tests/billing desk.rs", None),
    "Rust, in itself and called like no module": ({"Cargo.toml": "", "src/billing-desk.rs": "#[cfg(test)]\nmod tests {}\n"}, "src/billing-desk.rs", None),
    "Swift": ({"Package.swift": "", "Sources/Shop/Billing.swift": "", "Tests/ShopTests/BillingTests.swift": ""}, "Tests/ShopTests/BillingTests.swift", "swift test --filter BillingTests"),
    "a class with another name than its file": ({"Package.swift": "", "Sources/Shop/Billing.swift": "", "Tests/ShopTests/BillingTests.swift": "final class BillingTestCase: XCTestCase {\n    func testIt() {}\n}\n"},
                                                "Tests/ShopTests/BillingTests.swift", "swift test --filter BillingTestCase"),
    "Mix": ({"mix.exs": "", "lib/shop/billing.ex": "", "test/shop/billing_test.exs": ""}, "test/shop/billing_test.exs", "mix test test/shop/billing_test.exs"),
}


@pytest.mark.parametrize("name", PROJECTS)
def test_the_tests_of_a_file_and_how_to_run_only_them(forge, tmp_path, name):
    files, test, command = PROJECTS[name]
    path = PurePosixPath(test)
    files = project(tmp_path, files | {each: A_TEST.get(PurePosixPath(each).suffix, "").replace("NAME", PurePosixPath(each).stem) for each, text in files.items()
                                       if not text and ("test" in each.lower() or "spec" in each or ".cy." in each)})
    source = next(path for path in files if "illing" in path and not path.endswith(".toml"))
    found = forge.test_finder.Tests(tmp_path, files).of({source: files[source]})[source]
    assert (found, forge.run_one_test.Runner(tmp_path, files)(test)) == ([str(path)], command)


@pytest.mark.parametrize("files", [
    {"shop/billing.py": "def run_it(): ...\n", "tests/test_mail.py": "def test_it(): run_it()\n"},  # One name that any file might have.
    {"shop/billing.py": "def send_reminder(): ...\ndef overdue_total(): ...\n", "tests/helpers.py": "from shop.billing import *\nsend_reminder(overdue_total())\n"},  # Not a test.
    {"src/billing.ts": "export function hashApiKey() {}\nexport function sendReminder() {}\n",  # What another file defines as well.
     "src/keys.test.ts": "import { hashApiKey, sendReminder } from './keys';\nit('works', () => hashApiKey(sendReminder()));\n"},
    {"src/till/billing.ts": "export function hashApiKey() {}\nexport function sendReminder() {}\n",  # What a file next to it defines as well.
     "src/mail/flows.test.ts": "import { hashApiKey, sendReminder } from '../till/keys';\nit('works', () => hashApiKey(sendReminder()));\n"},
    {"src/main/java/Customer.java": "class Customer {\n    String getName() {\n    }\n    void setAddress() {\n    }\n}\n",  # Methods that many classes have.
     "src/test/java/OrderTest.java": "class OrderTest {\n    @Test void works() { order.setAddress(order.getName()); }\n}\n"},
    {"src/index.ts": "export const start = 1;\n", "src/mail.test.ts": "import { send } from './mail';\nit('works', send);\n"},  # A test beside it that is about its neighbour.
    {"src/billing.ts": "export const sendReminder = () => 1;\nexport const overdueTotal = 2;\n", "tests/mail.test.ts": A_TEST[".ts"],  # Help for them, though it says "test(".
     "tests/helpers/api.ts": "import { overdueTotal, sendReminder } from '../../src/billing';\nexport const late = /days/.test(`${overdueTotal}`) && test(sendReminder());\n"},
    {"shop/billing.py": "", "shop/billing_test.py": '"""`shop billing-test`: whether the till answers."""\nassert True\n'},  # A command that tests something else.
    {"src/billing.rs": "pub fn send_reminder() {}\npub struct OverdueTotal;\n", "tests/flows.test.ts": "it('works', () => send_reminder(new OverdueTotal()));\n"},  # The same names in two languages.
    {"Sources/Queue.swift": "final class Queue {}\n", "Tests/QueueTests.swift": "/// Waits for `Queue` on the calling test's task.\nextension Queue {}\n"},  # Prose about tests.
    {"src/main/java/shop/Utils.java": "", "src/test/java/shop/TestUtils.java": "class TestUtils {}\n"}, {"src/Case.php": "", "tests/TestCase.php": "public function testCase() {}\n"},  # Help for tests.
    {"shop/core/checks.py": "class PriceChecks: ...\n", "shop/mail/checks.py": "class MailChecks: ...\n", "tests/mail_tests/test_checks.py": A_TEST[".py"]},  # The test of a namesake.
    {"shop/till/desks/base.py": "class TillDesk: ...\n", "shop/mail/desks/letters/base.py": "class LetterDesk: ...\n",  # And one that imports it from a folder called alike.
     "tests/mail/tests.py": "from shop.mail.desks.letters.base import LetterDesk\n\n\ndef test_it(): LetterDesk()\n"},
    {"shop/admin/base.py": "class AdminBase: ...\n", "tests/files/test_base.py": A_TEST[".py"], "tests/fields/test_base.py": A_TEST[".py"]},  # Tests of who knows what.
    {"shop/billing.py": "", "tests/test_billing_printer.py": A_TEST[".py"]}, {"shop/till/desk/billing.py": "", "tests/test_billings.py": A_TEST[".py"]},  # Of something that is called alike.
    {"web/src/billing.ts": "", "tests/test_billing.py": "from shop.till import billing\n" + A_TEST[".py"]},  # Of something in another language.
    {"a/src/billing.ts": "", "b/src/billing.ts": "", "b/src/billing.test.ts": A_TEST[".ts"]},  # The test of another package.
    {"packages/ui/src/format.ts": "", "packages/api/test/format.test.ts": A_TEST[".ts"]},
    {"till/billing.go": "package till\n\nfunc SendReminder() {}\nfunc OverdueTotal() {}\n",  # The same names in a package that knows nothing of this one.
     "mail/flows_test.go": "package mail\n\nfunc TestIt(t *testing.T) { SendReminder(OverdueTotal()) }\n"},
    {"shop/billing.py": "def price(): ...\ndef tariff(): ...\n", "tests/test_desk.py": "from shop import desk\n\n\ndef test_it(): desk.price(desk.tariff())\n"},  # Two words that any file might define.
    {"shop/till/billing.py": "class TillDesk: ...\n", "tests/test_desk.py": "import billing\n\n\ndef test_it(): billing.TillDesk()\n"}])  # A module at the root that is called like this one.
def test_a_file_is_not_given_the_tests_of_another(forge, tmp_path, files):
    source = next(iter(project(tmp_path, files)))
    assert forge.test_finder.Tests(tmp_path, files).of({source: files[source]}) == {source: []}


def test_a_user_may_have_set_git_to_print_otherwise(forge, tmp_path):
    files = project(tmp_path, {"shop/billing.py": "def send_reminder(): ...\n", "tests/test_flows.py": "from shop.billing import send_reminder\n\n\ndef test_it(): send_reminder()\n"})
    for name, value in (("color.ui", "always"), ("color.grep", "always"), ("grep.lineNumber", "true"), ("grep.column", "true")):
        git(tmp_path, "config", name, value)
    assert forge.test_finder.Tests(tmp_path, files).of({"shop/billing.py": files["shop/billing.py"]}) == {"shop/billing.py": ["tests/test_flows.py"]}


def test_a_test_counts_before_git_knows_it(forge, tmp_path):
    files = project(tmp_path, {"shop/billing.py": "def send_reminder(): ...\n"}) | {"tests/test_flows.py": "from shop.billing import send_reminder\n\n\ndef test_it(): send_reminder()\n"}
    write(tmp_path, files)
    assert forge.test_finder.Tests(tmp_path, files).of({"shop/billing.py": files["shop/billing.py"]}) == {"shop/billing.py": ["tests/test_flows.py"]}


def test_more_names_than_one_command_takes_are_searched_in_turns(forge, tmp_path, monkeypatch):
    names = [f"send_reminder_{number}" for number in range(4)]
    files = project(tmp_path, {f"shop/{name}/desk.py": f"def {name}(): ...\ndef print_{name}(): ...\n" for name in names}
                    | {f"tests/test_flow_{at}.py": f"from shop.{name}.desk import {name}, print_{name}\n\n\ndef test_it(): {name}(print_{name}())\n" for at, name in enumerate(names)})
    monkeypatch.setattr(forge.test_finder, "ARGUMENTS", 40)
    sources = {path: text for path, text in files.items() if path.startswith("shop/")}
    assert forge.test_finder.Tests(tmp_path, files).of(sources) == {f"shop/{name}/desk.py": [f"tests/test_flow_{at}.py"] for at, name in enumerate(names)}


def test_a_file_that_many_tests_import_is_covered_by_those_that_use_most_of_it(forge, tmp_path):
    files = project(tmp_path, {"shop/billing.py": "def send_reminder(): ...\ndef overdue_total(): ...\ndef print_invoice(): ...\n",
                               **{f"tests/test_flow_{number}.py": "from shop.billing import print_invoice\n\n\ndef test_it(): print_invoice()\n" for number in range(20)},
                               "tests/test_money.py": "from shop.billing import overdue_total, send_reminder\n\n\ndef test_it(): send_reminder(overdue_total())\n"})
    assert forge.test_finder.Tests(tmp_path, files).of({"shop/billing.py": files["shop/billing.py"]}) == {"shop/billing.py": ["tests/test_money.py"]}
