"""Which tests cover a source file, and the command that runs only them, in the layouts of each language."""

import json
from pathlib import PurePosixPath
import time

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
MAVEN, TILL, VITEST, PHPUNIT = "<project/>\n", "<project><modules><module>till</module></modules></project>\n", '{"devDependencies": {"vitest": "3"}}', '{"require-dev": {"phpunit/phpunit": "^12"}}'
UNIT = "import unittest\n\n\nclass BillingTest(unittest.TestCase): ...\n"
# The files of a small project, the test that covers its billing, and the command that runs just that one. A test without a text holds one.
PROJECTS = {
    "a test named after it": ({"shop/billing.py": "", "tests/test_billing.py": "import pytest\n\n\ndef test_it(): ...\n"}, "tests/test_billing.py", "python -m pytest tests/test_billing.py"),
    "a header": ({"till/billing.h": "", "test/billing_test.cc": "TEST(Billing, Adds) {\n}\n"}, "test/billing_test.cc", None),
    "a longer name": ({"gradlew": "", "core/build.gradle": "", "core/src/main/java/BillingDesk.java": "", "core/src/main/java/BillingDeskQueue.java": "",
                       "core/src/test/java/BillingDeskPrinterTests.java": "", "core/src/test/java/BillingDeskQueueSizeTests.java": ""},
                      "core/src/test/java/BillingDeskPrinterTests.java", "./gradlew :core:test --tests '*BillingDeskPrinterTests'"),
    "another form of its one word": ({"Gemfile": "gem 'rspec-rails'\n", "lib/billing/invoice.rb": "", "spec/billing/invoices_spec.rb": ""}, "spec/billing/invoices_spec.rb",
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
                                         "npm run test -- --runTestsByPath test/billing.test.js"),
    "Vitest with a time zone": ({"package.json": '{"scripts": {"test": "yarn test:unit", "test:unit": "TZ=UTC vitest --coverage"}}', "yarn.lock": "", "lib/billing.js": "", "lib/billing.test.js": ""},
                                "lib/billing.test.js", "yarn run test:unit --run --no-coverage lib/billing.test.js"),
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
    "QUnit": ({"package.json": '{"devDependencies": {"jest": "30"}, "jest": {"testMatch": ["**/*_test.js"]}}', "src/billing.js": "", "test/billing_test.js": "const {module} = QUnit;\nmodule('billing', run);\n"},
              "test/billing_test.js", "npx jest test/billing_test.js"),
    "Go": ({"go.mod": "module shop\n", "till/billing.go": "", "till/billing_test.go": "", "till/mail_test.go": ""}, "till/billing_test.go", "go test ./till"),
    "a Go package": ({"till/go.mod": "module till\n", "till/billing.go": "", "till/mail_test.go": "", "mail_test.go": ""}, "till/mail_test.go", "cd till && go test ."),
    "a Go test in another package": ({"go.mod": "module shop\n", "till/billing.go": "package till\n\nfunc SendReminder() {}\nfunc OverdueTotal() {}\n",
                                      "flows/flows_test.go": 'package flows\n\nimport (\n\t"testing"\n\n\t"example.com/shop/till" // The desk.\n)\n\nfunc TestIt(t *testing.T) { till.SendReminder(till.OverdueTotal()) }\n'},
                                     "flows/flows_test.go", "go test ./flows"),
    "Go with a tag": ({"go.mod": "module shop\n", "till/billing.go": "", "till/billing_test.go": "//go:build integration && !windows && go1.22\n\npackage till\n\nfunc TestIt(t *testing.T) {}\n"},
                      "till/billing_test.go", "go test -tags integration ./till"),
    "Maven": ({"pom.xml": MAVEN, "mvnw": "", "src/main/java/shop/Billing.java": "", "src/test/java/shop/BillingTest.java": ""}, "src/test/java/shop/BillingTest.java", "./mvnw test -Dtest=BillingTest"),
    "Maven in a folder": ({"backend/pom.xml": TILL, "backend/mvnw": "", "backend/till/pom.xml": MAVEN, "backend/till/src/main/java/Billing.java": "", "backend/till/src/test/java/BillingTest.java": ""},
                          "backend/till/src/test/java/BillingTest.java", "cd backend && ./mvnw -pl till test -Dtest=BillingTest"),
    "Maven and a module beside it": ({"pom.xml": TILL, "core/pom.xml": MAVEN, "core/src/main/java/Money.java": "", "till/src/main/java/Billing.java": "", "till/src/test/java/BillingTest.java": "",
                                      "till/pom.xml": "<project><dependency><groupId>shop</groupId><artifactId>shop-core</artifactId></dependency></project>"},
                                     "till/src/test/java/BillingTest.java", "mvn -pl till -am test -Dtest=BillingTest -Dsurefire.failIfNoSpecifiedTests=false"),
    "Gradle": ({"gradlew": "", "core/build.gradle.kts": "", "core/src/main/kotlin/Billing.kt": "", "core/src/test/kotlin/BillingTests.kt": ""}, "core/src/test/kotlin/BillingTests.kt",
               "./gradlew :core:test --tests '*BillingTests'"),
    "a set of tests of its own": ({"gradlew": "", "core/build.gradle": "", "core/src/main/java/Billing.java": "", "core/src/dockerTest/java/BillingTests.java": ""},
                                  "core/src/dockerTest/java/BillingTests.java", "./gradlew :core:dockerTest --tests '*BillingTests'"),
    "Android": ({"gradlew": "", "app/build.gradle": "plugins { id 'com.android.application' }\n", "app/src/main/java/Billing.java": "", "app/src/test/java/BillingTest.java": ""},
                "app/src/test/java/BillingTest.java", None),
    "RSpec": ({"Gemfile": "gem 'rspec'\n", "lib/billing.rb": "", "spec/billing_spec.rb": ""}, "spec/billing_spec.rb", "bundle exec rspec spec/billing_spec.rb"),
    "RSpec without Bundler": ({".rspec": "", "lib/billing.rb": "", "spec/billing_spec.rb": ""}, "spec/billing_spec.rb", "rspec spec/billing_spec.rb"),
    "RSpec by the name alone": ({"lib/billing.rb": "", "spec/billing_spec.rb": ""}, "spec/billing_spec.rb", None),
    "Minitest": ({"Gemfile": "", "lib/billing.rb": "", "test/billing_test.rb": "def test_it; end\n"}, "test/billing_test.rb", "bundle exec ruby -Ilib -Itest test/billing_test.rb"),
    "Rails": ({"bin/rails": "", "app/models/billing.rb": "", "test/models/billing_test.rb": ""}, "test/models/billing_test.rb", "bin/rails test test/models/billing_test.rb"),
    "a trait, which no test names": ({"composer.json": PHPUNIT, "src/Billing/SendsReminders.php": "<?php\n\ntrait SendsReminders\n{\n    public function sendReminder() {}\n\n    public function overdueTotal() {}\n}\n",
                                      "tests/CustomerTest.php": "<?php\n\npublic function testIt() { $this->customer->sendReminder($this->customer->overdueTotal()); }\n"},
                                     "tests/CustomerTest.php", "vendor/bin/phpunit tests/CustomerTest.php"),
    "a gem in a repository of several": ({"till/bin/test": "", "till/lib/till/billing.rb": "", "till/test/cases/billing_test.rb": "def test_it; end\n"},
                                         "till/test/cases/billing_test.rb", "cd till && bin/test test/cases/billing_test.rb"),
    "PHPUnit": ({"composer.json": PHPUNIT, "phpunit.xml": "", "src/Billing.php": "", "tests/BillingTest.php": ""}, "tests/BillingTest.php", "vendor/bin/phpunit tests/BillingTest.php"),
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
    "Rust, in a folder that makes one target": ({"Cargo.toml": "", "src/billing.rs": "", "tests/it/main.rs": "mod billing;\n", "tests/it/billing.rs": ""}, "tests/it/billing.rs", "cargo test --test it billing::"),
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


def scripts(**lines):
    """The package.json of a project with these scripts, whose names have a colon for each underscore."""
    return {"package.json": json.dumps({"scripts": {name.replace("_", ":"): line for name, line in lines.items()}})}


DESK = "test/desk.test.js"
BY_NODE = "import { test } from 'node:test';\ntest('works', () => {});\n"
# A package whose scripts start two runners, each for files that the other one leaves out.
SHARED_OUT = {"package.json": '{"scripts": {"test": "npm-run-all test:*", "test:unit": "vitest --run --pool=forks", "test:prompt": "mocha \\"src/prompt/**/test/**/*.test.{ts,tsx}\\"", "test:extension": "vscode-test"}}',
              "vite.config.ts": "export default defineConfig(({ mode }) => ({ test: { include: ['**/*.spec.ts', '**/*.spec.tsx'], exclude } }));\n", ".mocharc.js": "module.exports = { require: ['tsx'], ui: 'tdd' };\n"}
IN_BACKEND, IMPORTS_SHOP = "backend/tests/test_desk.py", "from shop.desk import total\n\ndef test_total(): ...\n"
HELPED, BY_UNITTEST = f"from helpers import make\n{IMPORTS_SHOP}", "import unittest\n\nclass DeskTest(unittest.TestCase): ...\n"
# What a project says of its tests, one of them, and the command for it, or none where that may run others, none, or this one without what it needs.
COMMANDS = {
    # What a test of Python imports is found from the folder that holds it.
    "a project further in": ({"backend/requirements.txt": "pytest\n", "backend/shop/desk.py": "", IN_BACKEND: IMPORTS_SHOP}, IN_BACKEND, "cd backend && python -m pytest tests/test_desk.py"),
    "one with settings at the top": ({"pyproject.toml": "[project]\nname = 'shop'\n", "uv.lock": "", "backend/shop/__init__.py": "", IN_BACKEND: IMPORTS_SHOP}, IN_BACKEND,
                                     "cd backend && uv run python -m pytest tests/test_desk.py"),
    "one for the standard library": ({"backend/shop/desk.py": "", IN_BACKEND: "import unittest\nfrom shop.desk import total\n\nclass DeskTest(unittest.TestCase): ...\n"}, IN_BACKEND,
                                     "cd backend && python -m unittest tests/test_desk.py"),
    "tests inside a package further in": ({"backend/shop/desk.py": "", "backend/shop/tests/test_desk.py": IMPORTS_SHOP}, "backend/shop/tests/test_desk.py", "cd backend && python -m pytest shop/tests/test_desk.py"),
    "a package at the top": ({"shop/desk.py": "", "backend/shop/desk.py": "", IN_BACKEND: IMPORTS_SHOP}, IN_BACKEND, "python -m pytest backend/tests/test_desk.py"),
    "a package in src": ({"src/shop/desk.py": "", "backend/shop/desk.py": "", IN_BACKEND: IMPORTS_SHOP}, IN_BACKEND, "python -m pytest backend/tests/test_desk.py"),
    "fixtures at the top": ({"conftest.py": "", "backend/shop/desk.py": "", IN_BACKEND: IMPORTS_SHOP}, IN_BACKEND, "python -m pytest backend/tests/test_desk.py"),
    "help that pytest finds by itself": ({"requirements.txt": "pytest\n", "shop/__init__.py": "", "tests/conftest.py": "", "tests/helpers.py": "", "tests/unit/test_desk.py": HELPED}, "tests/unit/test_desk.py",
                                         "python -m pytest tests/unit/test_desk.py"),
    "the same in a folder": ({"backend/requirements.txt": "pytest\n", "backend/shop/desk.py": "", "backend/tests/conftest.py": "", "backend/tests/helpers.py": "", "backend/tests/unit/test_desk.py": HELPED},
                             "backend/tests/unit/test_desk.py", "cd backend && python -m pytest tests/unit/test_desk.py"),
    "help above a package of tests": ({"desk/tests/__init__.py": "", "desk/helpers.py": "", "desk/tests/test_desk.py": "import helpers\n\ndef test_it(): ...\n"}, "desk/tests/test_desk.py",
                                      "python -m pytest desk/tests/test_desk.py"),
    "a line in a text that only begins like an import": ({"tests/test_desk.py": "TEXT = \'\'\'\nimport ,\nfrom\n\'\'\'\n\n\ndef test_it(): ...\n"}, "tests/test_desk.py", "python -m pytest tests/test_desk.py"),
    "a package up to the top": ({"__init__.py": "", "tests/__init__.py": "", "tests/test_desk.py": IMPORTS_SHOP}, "tests/test_desk.py", "python -m pytest tests/test_desk.py"),
    "fixtures over help": ({"backend/conftest.py": "", "backend/helpers.py": "", "backend/tests/unit/test_desk.py": HELPED}, "backend/tests/unit/test_desk.py", "python -m pytest backend/tests/unit/test_desk.py"),
    "fixtures over help that pytest does not look for": ({"pyproject.toml": "[tool.pytest.ini_options]\naddopts = '--import-mode=importlib'\n", "backend/conftest.py": "", "backend/helpers.py": "",
                                                          "backend/tests/unit/test_desk.py": HELPED}, "backend/tests/unit/test_desk.py", "cd backend && python -m pytest tests/unit/test_desk.py"),
    "another package of its name at the top": ({"shop/till.py": "", "backend/shop/desk.py": "", IN_BACKEND: IMPORTS_SHOP}, IN_BACKEND, "cd backend && python -m pytest tests/test_desk.py"),
    "another one, and a module by its name": ({"shop/till.py": "", "backend/shop/desk.py": "", IN_BACKEND: "from shop import desk\n\ndef test_it(): ...\n"}, IN_BACKEND, "cd backend && python -m pytest tests/test_desk.py"),
    "a module that a build makes": ({"shop/till.py": "", "backend/shop/till.py": "", IN_BACKEND: IMPORTS_SHOP}, IN_BACKEND, "python -m pytest backend/tests/test_desk.py"),
    "Django beside a project with pytest": ({"backend/manage.py": "", "ml/tests/conftest.py": "", "ml/pytest.ini": "", "backend/shop/tests.py": "from django.test import TestCase\n\nclass DeskTest(TestCase): ...\n"},
                                            "backend/shop/tests.py", "cd backend && python manage.py test shop.tests"),
    "Flask, whose program is called like Django's": ({"manage.py": "from flask_script import Manager\n", "tests/test_desk.py": BY_UNITTEST}, "tests/test_desk.py", "python -m unittest tests/test_desk.py"),
    "a folder that Python has a package for": ({"test/test_desk.py": BY_UNITTEST}, "test/test_desk.py", "python -m unittest discover -s test -p test_desk.py"),
    "a folder that is one of its own": ({"test/__init__.py": "", "test/test_desk.py": BY_UNITTEST}, "test/test_desk.py", "python -m unittest test/test_desk.py"),
    # One test covers too few lines for a project that counts them.
    "lines counted by a string": ({"pyproject.toml": "[tool.pytest.ini_options]\naddopts = '-q --cov=shop --cov-fail-under=90'\n"}, "tests/test_desk.py", "python -m pytest --no-cov tests/test_desk.py"),
    "lines counted by a list": ({"pyproject.toml": "[tool.pytest.ini_options]\naddopts = [\n  '-q',\n  '--cov',\n]\n"}, "tests/test_desk.py", "python -m pytest --no-cov tests/test_desk.py"),
    "lines counted by old settings": ({"setup.cfg": "[tool:pytest]\naddopts =\n    -q\n    --cov=shop\n"}, "tests/test_desk.py", "python -m pytest --no-cov tests/test_desk.py"),
    "lines counted by settings of its own": ({"backend/pytest.ini": "[pytest]\naddopts = --cov\n"}, "backend/tests/test_desk.py", "python -m pytest --no-cov backend/tests/test_desk.py"),
    "lines counted further up": ({"pyproject.toml": "[tool.pytest.ini_options]\naddopts = '--cov'\n", "backend/pytest.ini": ""}, "backend/tests/test_desk.py", "python -m pytest backend/tests/test_desk.py"),
    "lines that another option speaks of": ({"pytest.ini": "[pytest]\naddopts = -q\nmarkers =\n    slow: not with --cov\n"}, "tests/test_desk.py", "python -m pytest tests/test_desk.py"),
    "a folder called like a library": ({"requirements.txt": "shop>=2\n", "backend/shop/desk.py": "", IN_BACKEND: IMPORTS_SHOP}, IN_BACKEND, "python -m pytest backend/tests/test_desk.py"),
    "a folder called like a standard module": ({"backend/email/desk.py": "", IN_BACKEND: "import email\n\ndef test_it(): ...\n"}, IN_BACKEND, "python -m pytest backend/tests/test_desk.py"),
    "two folders that hold a part each": ({"app/shop/desk.py": "", "app/web/till.py": "", "app/web/tests/test_desk.py": "import shop, till\nimport till\n\ndef test_it(): ...\n"}, "app/web/tests/test_desk.py",
                                          "python -m pytest app/web/tests/test_desk.py"),
    # Jest reads all that follows such an option as its values.
    "patterns to pass over": (scripts(test="jest --testPathIgnorePatterns e2e"), DESK, "npm run test -- --runTestsByPath test/desk.test.js"),
    "patterns after a sign": (scripts(test="jest --testPathIgnorePatterns=e2e --runInBand"), DESK, "npm run test -- --runTestsByPath test/desk.test.js"),
    "one project of several": (scripts(test="jest --selectProjects unit api"), DESK, "npm run test -- --runTestsByPath test/desk.test.js"),
    "lines to cover": (scripts(test="TZ=UTC jest --coverage"), DESK, "npm run test -- --no-coverage --runTestsByPath test/desk.test.js"),
    "a folder after an option without a value": (scripts(test="vitest run --globals test"), DESK, None),
    "a folder for Mocha": (scripts(test="mocha --recursive test"), DESK, "npx mocha test/desk.test.js"),
    "a value, not a folder": (scripts(test="mocha --require test/setup.js"), DESK, "npm run test -- test/desk.test.js"),
    "files that Mocha's settings name": (scripts(test="mocha") | {".mocharc.json": '{"spec": ["test/**/*.test.js"]}'}, DESK, None),
    "files that Mocha's settings in a package name": ({"package.json": '{"scripts": {"test": "mocha"}, "mocha": {"spec": "test"}}'}, DESK, None),
    "settings of Mocha without files": (scripts(test="mocha") | {".mocharc.json": '{"ui": "tdd"}'}, DESK, "npx mocha test/desk.test.js"),
    "a name that Jest passes over": (scripts(test="jest"), "test/desk.js", None),
    "a path that Mocha reads as a pattern": (scripts(test="mocha"), "test/[id]/desk.test.js", None),
    "only some tests": (scripts(test="TZ=UTC jest --onlyChanged"), DESK, None),
    "only tests of one name": (scripts(test="TZ=UTC vitest run -t till"), DESK, None),
    "a watcher that does not end": (scripts(test="TZ=UTC jest --watch"), DESK, None),
    "a watcher that can be told to end": (scripts(test="TZ=UTC vitest --watch"), DESK, "npm run test -- --run test/desk.test.js"),
    # Which of several scripts runs it.
    "tests of a whole server": (scripts(test="jest", test_e2e="jest --config ./test/jest-e2e.json"), "test/desk.e2e-spec.ts", "npm run test:e2e -- --runTestsByPath test/desk.e2e-spec.ts"),
    "tests of one unit": (scripts(test="npm run test:integration && npm run test:unit", test_integration="jest -c jest.integration.js", test_unit="jest -c jest.unit.js"), "tests/unit/desk.test.js",
                          "npm run test:unit -- --runTestsByPath tests/unit/desk.test.js"),
    "tests of a unit that don't say so": (scripts(test_integration="jest -c jest.integration.js", test_unit="jest -c jest.unit.js"), DESK, "npm run test:unit -- --runTestsByPath test/desk.test.js"),
    "the usual script and one for a kind": (scripts(test="TZ=UTC jest", test_e2e="jest -c e2e.js"), DESK, "npm run test -- --runTestsByPath test/desk.test.js"),
    "a kind that something else runs": (scripts(test="jest", test_e2e="node tools/browser.js"), "test/e2e/desk.test.js", None),
    "a script that makes parts": (scripts(test="jest", component="plop component"), "src/component/desk.test.js", "npx jest src/component/desk.test.js"),
    "a part of the project": (scripts(test="jest", test_till="jest -c till/jest.json"), "till/desk.test.js", "npm run test:till -- --runTestsByPath till/desk.test.js"),
    "a part of a part": (scripts(test_integration="jest -c a.json", test_integration_till="jest -c b.json"), "integration/desk.test.js", "npm run test:integration -- --runTestsByPath integration/desk.test.js"),
    "a word of a folder's name": (scripts(test="jest", test_app="jest -c app.json"), "web-app/desk.test.js", "npx jest web-app/desk.test.js"),
    "two scripts that don't tell": (scripts(test_till="jest -c till.json", test_mail="jest -c mail.json"), DESK, None),
    "two scripts that say the same": (scripts(test_till="jest --ci", test_mail="jest"), DESK, "npx jest test/desk.test.js"),
    "the same one in another way": (scripts(test="run-s test:*", test_code="TZ=UTC jest", test_watch="jest --watch"), DESK, "npm run test:code -- --runTestsByPath test/desk.test.js"),
    "a program around the runner": ({"package.json": '{"scripts": {"test": "vp test"}, "devDependencies": {"vitest": "5"}}', "vite.config.ts": ""}, DESK, "npx vitest run test/desk.test.js"),
    "a program around it that may give it settings": ({"package.json": '{"scripts": {"test": "node tools/test.js"}, "devDependencies": {"jest": "30"}}'}, DESK, None),
    "settings in the package": ({"package.json": '{"scripts": {"test": "node tools/test.js"}, "devDependencies": {"jest": "30"}, "jest": {}}'}, DESK, "npx jest test/desk.test.js"),
    "the script that npm writes": ({"package.json": '{"scripts": {"test": "echo \\"Error: no test specified\\" && exit 1"}, "devDependencies": {"jest": "30"}}'}, DESK, "npx jest test/desk.test.js"),
    # Which of several runners takes it.
    "a pattern of Mocha's": (SHARED_OUT, "src/prompt/till/test/desk.test.ts", "npx mocha src/prompt/till/test/desk.test.ts"),
    "a pattern of Vitest's": (SHARED_OUT, "src/desk.spec.ts", "npm run test:unit -- src/desk.spec.ts"),
    "a file that both leave out": (SHARED_OUT, "src/desk.test.ts", None),
    "a folder for Jest": (scripts(test_server="mocha server --recursive", test_client="jest client"), "client/desk.test.js", "npx jest client/desk.test.js"),
    "a folder for the other one": (scripts(test="jest", check="mocha server --recursive"), "server/till/desk.test.js", "npx mocha server/till/desk.test.js"),
    "a folder for neither": (scripts(test_server="mocha server --recursive", test_client="jest client"), "lib/desk.test.js", None),
    "a word that may be a folder or a value": (scripts(test="jest --globals client", test_server="mocha server"), "client/desk.test.js", None),
    "a runner for one part": (scripts(test="mocha", test_ui="jest"), "ui/desk.test.js", "npx jest ui/desk.test.js"),
    "a folder after an option that few know": (scripts(test="jest", check="mocha --grape server/"), "server/desk.test.js", None),
    "settings that no script speaks of": ({"package.json": "{}", "vitest.config.ts": "export default {};\n"}, DESK, "npx vitest run test/desk.test.js"),
    "the usual one of two": (scripts(test="mocha", test_ui="jest"), "lib/desk.test.js", "npx mocha lib/desk.test.js"),
    "two in one script": (scripts(test="jest && mocha"), DESK, None),
    "two that a package only asks for": ({"package.json": '{"devDependencies": {"jest": "30", "vitest": "5"}}'}, DESK, None),
    "one of the two that the test names": ({"package.json": '{"devDependencies": {"jest": "30", "vitest": "5"}}', DESK: "import { test } from 'vitest';\n"}, DESK, "npx vitest run test/desk.test.js"),
    "settings that an older one left behind": (scripts(test="vitest run") | {"jest.config.js": ""}, DESK, "npx vitest run test/desk.test.js"),
    "settings of Vite for a site alone": (scripts(test="vitest run") | {"site/package.json": "{}", "site/vite.config.ts": "export default { plugins: [] };\n"}, "site/desk.test.js", "npx vitest run site/desk.test.js"),
    "a browser by way of a fixture": (scripts(test="vitest") | {"playwright.config.ts": "", "tests/fixtures/index.ts": "export { test } from './desk.js';\n", "tests/fixtures/desk.ts": "import { test as base } from '@playwright/test';\nexport const test = base.extend({});\n",
                                                                "tests/desk.spec.ts": "import {\n  expect,\n  test,\n} from './fixtures';\n"}, "tests/desk.spec.ts", "npx playwright test tests/desk.spec.ts"),
    "fixtures that go round": (scripts(test="vitest run") | {"tests/one.js": "export { test } from './two';\n", "tests/two.js": "export { test } from './one';\n", "tests/desk.spec.js": "import { test } from './one';\n"}, "tests/desk.spec.js",
                               "npx vitest run tests/desk.spec.js"),
    "scripts that are none": ({"package.json": '{"scripts": ["jest"], "dependencies": "jest", "devDependencies": ["jest"]}'}, DESK, None),
    # What the settings take for a test, and what they leave out.
    "names that Jest's settings give": ({"package.json": '{"scripts": {"test": "jest"}, "jest": {"testMatch": ["<rootDir>/test/**/*.js"]}}'}, "test/till/desk.js", "npx jest test/till/desk.js"),
    "an expression that Jest's settings give": ({"package.json": '{"scripts": {"test": "jest"}, "jest": {"testRegex": ".*\\\\.check\\\\.js$"}}'}, DESK, None),
    "an expression that takes it": ({"package.json": '{"scripts": {"test": "jest"}, "jest": {"rootDir": "src", "testRegex": ".*\\\\.test\\\\.js$"}}'}, "src/desk.test.js", "npx jest src/desk.test.js"),
    "an expression that would never end": ({"package.json": '{"scripts": {"test": "jest"}, "jest": {"testRegex": "^(.+)+$x", "testPathIgnorePatterns": ["^(.+)+$x"]}}'}, f"test/{'desk' * 40}.test.js", f"npx jest test/{'desk' * 40}.test.js"),
    "an expression that is wrong": ({"package.json": '{"scripts": {"test": "jest"}, "jest": {"testRegex": "(", "testPathIgnorePatterns": ["("]}}'}, DESK, "npx jest test/desk.test.js"),
    "a name that only settings make a test": (scripts(test="jest"), "test/desk_test.js", None),
    "a name that settings somewhere else may": (scripts(test="jest") | {"jest.config.js": "module.exports = require('../jest.base');\n"}, "test/desk_test.js", "npx jest test/desk_test.js"),
    "a plain name in a folder of tests": (scripts(test="jest") | {"jest.config.js": "module.exports = require('../jest.base');\n"}, "src/__tests__/desk.js", "npx jest src/__tests__/desk.js"),
    "a plain name that those settings may take": (scripts(test="jest") | {"jest.config.js": "module.exports = require('../jest.base');\n"}, "test/desk.js", None),
    "settings that a script names": (scripts(test="vitest run", test_e2e="vitest run --config vitest.config.e2e.ts") | {"vitest.config.ts": "export default { test: { include: ['src/**/*.test.js'] } };\n",
                                     "vitest.config.e2e.ts": "export default { test: { include: ['e2e/**/*.test.js'] } };\n"}, "e2e/desk.test.js", "npm run test:e2e -- e2e/desk.test.js"),
    "a list that leaves it out": (scripts(test="vitest run") | {"vitest.config.ts": "export default { test: {\n  // include: ['test/**/*.test.js'],\n  include: ['src/**/*.test.js'] } };\n"}, DESK, None),
    "a list that adds to the usual ones": (scripts(test="vitest run") | {"vitest.config.ts": "export default { test: { include: [...configDefaults.include, 'tools/**/*.test-tool.js'] } };\n"}, DESK, "npx vitest run test/desk.test.js"),
    "a list for one project of several": (scripts(test="vitest run") | {"vitest.config.ts": "export default { test: { projects: ['parts/*', { test: { include: ['src/**/*.test.js'], exclude: ['test/**'] } }] } };\n"}, DESK,
                                          "npx vitest run test/desk.test.js"),
    "a folder that is passed over": (scripts(test="vitest run") | {"vitest.config.ts": "export default { test: { exclude: [...configDefaults.exclude, 'test'] } };\n"}, DESK, None),
    "a folder that Jest passes over": ({"package.json": '{"scripts": {"test": "jest"}, "jest": {"testPathIgnorePatterns": ["/node_modules/", "<rootDir>/test/"]}}'}, DESK, None),
    "lists of files whose lines are counted": (scripts(test="vitest run") | {"vitest.config.ts": "export default { test: { coverage: { include: ['src/**'], exclude: ['**/*.test.js'], thresholds: { lines: 9 } } } };\n"}, DESK,
                                               "npx vitest run test/desk.test.js"),
    "files that a plugin leaves out": (scripts(test="vitest run") | {"vitest.config.ts": "export default { plugins: [dts({ exclude: ['test/**/*.test.js'] })], test: { globals: true } };\n"}, DESK,
                                       "npx vitest run test/desk.test.js"),
    "files left out two braces deep": (scripts(test="vitest run") | {"vitest.config.ts": "export default { test: { coverage: { v8: { all: { exclude: ['test/**'] } } }, include: ['test/**'] } };\n"}, DESK,
                                       "npx vitest run test/desk.test.js"),
    "lines that Jest's settings count": ({"package.json": '{"scripts": {"test": "jest"}, "jest": {"collectCoverage": true, "coverageThreshold": {"global": {"lines": 90}}}}'}, DESK, "npx jest --no-coverage test/desk.test.js"),
    "lines that Vitest's settings count": (scripts(test="TZ=UTC vitest run") | {"vitest.config.ts": "export default { test: { coverage: { thresholds: { lines: 9 }, enabled: true } } };\n"}, DESK,
                                           "npm run test -- --no-coverage test/desk.test.js"),
    "lines that settings named by a script count": (scripts(test="jest --config test/jest.json") | {"test/jest.json": '{"collectCoverage": true}\n'}, DESK,
                                                    "npm run test -- --no-coverage --runTestsByPath test/desk.test.js"),
    "lines that settings named in one word count": (scripts(test="jest --ci --config=test/jest.json --verbose") | {"test/jest.json": '{"collectCoverage": true}\n'}, DESK,
                                                    "npm run test -- --no-coverage --runTestsByPath test/desk.test.js"),
    "something else that is switched on": (scripts(test="vitest run") | {"vitest.config.ts": "export default { test: { coverage: { v8: {}, enabled: false }, typecheck: { enabled: true } } };\n"}, DESK,
                                           "npx vitest run test/desk.test.js"),
    "files to run after those whose lines are counted": (scripts(test="vitest run") | {
        "vitest.config.ts": "export default { test: { coverage: { thresholds: { lines: 9 } }, include: ['src/**/*.test.js'] } };\n"}, DESK, None),
    "lines that they count when told to": (scripts(test="vitest run") | {"vitest.config.ts": "export default { test: { coverage: { enabled: false } } };\n"}, DESK, "npx vitest run test/desk.test.js"),
    "a program that has Jest in it": ({"package.json": '{"scripts": {"test": "react-scripts test"}, "jest": {"collectCoverageFrom": ["src/**"]}}'}, DESK, None),
    "one beside Jest itself": ({"package.json": '{"scripts": {"test": "react-scripts test"}, "jest": {}, "devDependencies": {"jest": "30"}}'}, DESK, "npx jest test/desk.test.js"),
    "files that AVA takes": ({"package.json": '{"scripts": {"test": "ava"}, "ava": {"files": ["test/**/*.test.js"]}}'}, DESK, "npx ava test/desk.test.js"),
    "files that AVA leaves out": ({"package.json": '{"scripts": {"test": "ava"}, "ava": {"files": ["src/**/*.test.js"]}}'}, DESK, None),
    "a file that sets up for Mocha": (scripts(test="mocha test/setup.js 'test/**/*.test.js'"), DESK, None),
    "tests that Mocha is given one by one": (scripts(test="mocha test/till.test.js test/desk.test.js"), DESK, "npx mocha test/desk.test.js"),
    "something to build first": (scripts(test="npm run build && jest"), DESK, None),
    "something to build before": (scripts(pretest="npm run lint && npm run build", test="jest"), DESK, None),
    "something to check first": (scripts(pretest="npm run lint", test="tsc --noEmit && jest"), DESK, "npx jest test/desk.test.js"),
    "a compiler before Vitest, which has its own": (scripts(test="tsc -p test && vitest run"), DESK, "npx vitest run test/desk.test.js"),
    "Jest in a folder named after browsers": (scripts(test="jest"), "src/e2e/desk.spec.js", "npx jest src/e2e/desk.spec.js"),
    "a browser that the package names": ({"package.json": '{"scripts": {"test": "jest", "e2e": "playwright test"}}', "playwright.config.ts": ""}, "src/e2e/desk.spec.ts", "npx playwright test src/e2e/desk.spec.ts"),
    "a lock file below the folder it runs in": (scripts(test="vitest") | {"yarn.lock": "", "embed/package.json": "{}", "embed/bun.lockb": ""}, "embed/desk.test.js", "yarn vitest run embed/desk.test.js"),
    # What Node's own needs.
    "an option of Node that few know": (scripts(test="node --env-file-if-exists=.env.test --test-reporter spec --test --test-timeout 900 test/"), DESK, "node --env-file-if-exists=.env.test --test-timeout 900 --test test/desk.test.js"),
    "words in quotes": (scripts(test="NODE_OPTIONS=\"--import ./a.mjs\" DESK='a b' node --test"), DESK, "NODE_OPTIONS=\"--import ./a.mjs\" DESK='a b' node --test test/desk.test.js"),
    "a program that sets something for Node": (scripts(test="dotenv -e .env.test -- tsx --test"), DESK, "npm run test -- test/desk.test.js"),
    "one that is given files as well": (scripts(test="dotenv -e .env.test -- tsx --test test/*.js"), DESK, None),
    "programs that Node does without": (scripts(test="c8 --reporter lcov cross-env DESK=1 node --test --experimental-test-coverage"), DESK, "DESK=1 node --test test/desk.test.js"),
    "a program that looks for the files": (scripts(test="glob -c \"tsx --test\" './test/**/*.js'"), DESK, "npx tsx --test test/desk.test.js"),
    "Node after a build": (scripts(test="npm run build && node --test"), DESK, None),
    "Node after a build before": (scripts(pretest="npm run build", test="node --test"), DESK, None),
    "Node after other tests": (scripts(test="vitest run src && node --test test/"), DESK, "node --test test/desk.test.js"),
    "Node after a check": (scripts(pretest="npm run typecheck", test="npm run lint && node --test"), DESK, "node --test test/desk.test.js"),
    "a loader after a compiler, which it does without": (scripts(test="tsc && tsx --test test/*.js"), DESK, "npx tsx --test test/desk.test.js"),
    "a script that takes the same word": (scripts(test="node tools/run.js --test"), DESK, None),
    "Bun in another folder": (scripts(test="bun --cwd till test"), DESK, None),
    "a path that Node reads as a pattern": (scripts(test="node --test"), "test/[id]/desk.test.js", None),
    "Node for one folder and Vitest for the rest": (scripts(test="vitest run src", test_tools="node --test tools"), "tools/desk.test.js", "node --test tools/desk.test.js"),
    "Node by a script further up": (scripts(test="tsx --test parts/*/test/*.test.js") | {"parts/till/package.json": "{}", "parts/till/test/desk.test.js": BY_NODE}, "parts/till/test/desk.test.js", "npx tsx --test parts/till/test/desk.test.js"),
    "a script further up for other tests": (scripts(test_tools="tsx --test tools/*.test.js") | {"parts/till/package.json": "{}", "parts/till/test/desk.test.js": BY_NODE}, "parts/till/test/desk.test.js",
                                            "cd parts/till && node --test test/desk.test.js"),
    "one further up that only tells how": (scripts(test="echo See tools/README.md") | {"parts/till/package.json": "{}", "parts/till/test/desk.test.js": BY_NODE}, "parts/till/test/desk.test.js", "cd parts/till && node --test test/desk.test.js"),
    # Node takes a path as it stands.
    "Node and what a compiler writes": ({"desk.ts": "", "src/desk.test.ts": "import { test } from 'node:test';\nimport { desk } from './desk.js';\n"} | scripts(test="node --test dist"), "src/desk.test.ts", None),
    "Node and TypeScript as it is": ({"src/desk.ts": "", "src/desk.test.ts": "import { test } from 'node:test';\nimport { desk } from './desk.ts';\nconst code = `import './till.js'`;\n"} | scripts(test="node --test"),
                                     "src/desk.test.ts", "node --test src/desk.test.ts"),
    "Node and an ending left out": ({"src/desk.js": "", "src/desk.test.js": "const desk = require('./desk');\n"} | scripts(test="node --test"), "src/desk.test.js", "node --test src/desk.test.js"),
    "Node with a loader": ({"src/desk.ts": "", "src/desk.test.ts": "import { desk } from './desk.js';\n"} | scripts(test="node --import tsx --test"), "src/desk.test.ts", "node --import tsx --test src/desk.test.ts"),
    # What a file is built with.
    "two features": ({"Cargo.toml": "", "tests/desk.rs": '#![cfg(all(\n    unix,\n    feature = "client",\n    feature = "server",\n    not(feature = "mail")\n))]\n'}, "tests/desk.rs",
                     "cargo test --features client,server --test desk"),
    "a feature that the manifest asks for": ({"Cargo.toml": '[[test]]\nname = "desk"\nrequired-features = ["cli"]\n'}, "tests/desk.rs", "cargo test --features cli --test desk"),
    "a feature for a program": ({"Cargo.toml": '[[bin]]\nname = "mail"\nrequired-features = ["smtp"]\n\n[[bin]]\nname = "desk"\nrequired-features = ["cli"]\n'}, "src/bin/desk.rs", "cargo test --features cli --bin desk"),
    "a condition of the project's own": ({"Cargo.toml": "", "tests/desk.rs": "#![cfg(all(loom, feature = \"mail\"))]\n"}, "tests/desk.rs", None),
    "a manifest that can't be read": ({"Cargo.toml": "[package\n"}, "tests/desk.rs", None),
    "a module of a folder's tests": ({"Cargo.toml": ""}, "tests/till/desk.rs", None),
    "a folder that is a test": ({"Cargo.toml": ""}, "tests/till/main.rs", "cargo test --test till"),
    "a module of a folder that is a test": ({"Cargo.toml": "", "tests/till/main.rs": ""}, "tests/till/desk/mod.rs", "cargo test --test till desk::"),
    "one that the manifest names": ({"Cargo.toml": '[package]\nautotests = false\n\n[[test]]\nname = "all"\npath = "tests/till/main.rs"\n\n[[test]]\nname = "mail"\n', "tests/till/main.rs": ""}, "tests/till/desk.rs",
                                    "cargo test --test all desk::"),
    "one that nothing names": ({"Cargo.toml": "[package]\nautotests = false\n", "tests/till/main.rs": ""}, "tests/till/desk.rs", None),
    "a program at a path of its own": ({"Cargo.toml": '[[bin]]\nname = "desk"\npath = "src/server.rs"\nrequired-features = ["cli"]\n'}, "src/server.rs", "cargo test --features cli --bin desk"),
    "a library at a path of its own": ({"Cargo.toml": '[lib]\npath = "src/desk.rs"\n'}, "src/desk.rs", "cargo test --lib"),
    "tags that Go must not have": ({"go.mod": "", "desk_test.go": "//go:build !(integration || e2e) && mail\n\npackage till\n"}, "desk_test.go", "go test -tags mail ."),
    "a file that Go passes over": ({"go.mod": "", "desk_test.go": "//go:build ignore\n\npackage till\n"}, "desk_test.go", None),
    "Go without a module": ({}, "desk_test.go", None),
    "Maven by a version of its own": ({"pom.xml": TILL, "till/pom.xml": "<project><dependency><artifactId>money</artifactId><version>${project.version}</version></dependency></project>"},
                                      "till/src/test/java/DeskTest.java", "mvn -pl till -am test -Dtest=DeskTest -Dsurefire.failIfNoSpecifiedTests=false"),
    "Maven and what comes from elsewhere": ({"pom.xml": TILL, "core/pom.xml": MAVEN, "junit/README.md": "", "till/pom.xml": "<project><parent><artifactId>core</artifactId></parent><dependency><artifactId>junit</artifactId></dependency></project>"},
                                            "till/src/test/java/DeskTest.java", "mvn -pl till test -Dtest=DeskTest"),
    "Maven by way of a folder in between": ({"pom.xml": "<modules>\n  <module> desk/pom.xml </module>\n</modules>", "desk/pom.xml": TILL, "desk/till/pom.xml": MAVEN}, "desk/till/src/test/java/DeskTest.java",
                                            "mvn -pl desk/till test -Dtest=DeskTest"),
    "a module that no other builds": ({"pom.xml": "<!-- <module>till</module> --><profile><id>all</id><module>till</module></profile>", "mvnw": "", "till/pom.xml": MAVEN}, "till/src/test/java/DeskTest.java",
                                      "cd till && ../mvnw test -Dtest=DeskTest"),
    "a module that is built unless told otherwise": ({"pom.xml": "<profile><activation><activeByDefault>true</activeByDefault></activation><module>till</module></profile>", "till/pom.xml": MAVEN},
                                                     "till/src/test/java/DeskTest.java", "mvn -pl till test -Dtest=DeskTest"),
    "the first project of Gradle's": ({"gradlew": "", "build.gradle": "", "till/build.gradle": ""}, "src/test/java/DeskTest.java", "./gradlew :test --tests '*DeskTest'"),
    "a folder that no task of Gradle is called after": ({"gradlew": "", "build.gradle": ""}, "src/integration-test/java/DeskIT.java", None),
    "Swift that only Xcode builds": ({"Shop.xcodeproj/project.pbxproj": ""}, "Tests/DeskTests.swift", None),
    # What a test in Python is written for.
    "Django, by a class of the project's own": ({"manage.py": "", "till/tests/test_desk.py": "from till.testing import TillTest\n\n\nclass DeskTest(TillTest): ...\n"}, "till/tests/test_desk.py",
                                                "python manage.py test till.tests.test_desk"),
    "Django without what runs it": ({"setup.py": "install_requires=['Django']", "tests/test_desk.py": "from .base import DeskTestCase\n\n\nclass DeskTest(DeskTestCase): ...\n"}, "tests/test_desk.py", None),
    "Django that only the test names": ({"tests/test_desk.py": "from django.test import TestCase\n\n\nclass DeskTest(TestCase): ...\n"}, "tests/test_desk.py", None),
    "unittest, by a class of the project's own": ({"tests/test_desk.py": "from tests.base import DeskTestCase\n\n\nclass DeskTest(DeskTestCase): ...\n"}, "tests/test_desk.py",
                                                  "python -m unittest tests/test_desk.py"),
    "unittest with a module beside it": ({"tests/support.py": "", "tests/test_desk.py": "import support\nimport unittest\n\n\nclass DeskTest(unittest.TestCase): ...\n"}, "tests/test_desk.py",
                                         "python -m unittest discover -s tests -p test_desk.py"),
    "unittest with a module that lies at the top as well": ({"support.py": "", "tests/support.py": "", "tests/test_desk.py": f"import support\n{BY_UNITTEST}"}, "tests/test_desk.py", "python -m unittest tests/test_desk.py"),
    "a class that tells nothing": ({"tests/test_desk.py": "from tests.base import Desk\n\n\nclass DeskTest(Desk): ...\n"}, "tests/test_desk.py", None),
    "a class for pytest": ({"tests/test_desk.py": "class TestDesk:\n    def test_it(self): ...\n"}, "tests/test_desk.py", "python -m pytest tests/test_desk.py"),
    "pytest that the test imports": ({"manage.py": "", "tests/test_desk.py": "import pytest\nfrom django.test import TestCase\n"}, "tests/test_desk.py", "python -m pytest tests/test_desk.py"),
    "Minitest, written like RSpec": ({"Gemfile": "gemspec\n", "desk.gemspec": "add_development_dependency 'minitest'\n"}, "spec/desk_spec.rb", "bundle exec ruby -Ilib -Ispec spec/desk_spec.rb"),
    "gems that tell nothing": ({"Gemfile": "gem 'rake'\n"}, "spec/desk_spec.rb", None),
    "settings of PHPUnit in a folder": ({"composer.json": PHPUNIT, "tests/phpunit.xml": ""}, "tests/DeskTest.php", "vendor/bin/phpunit -c tests/phpunit.xml tests/DeskTest.php"),
    "a package of PHP whose tests the root runs": ({"composer.json": PHPUNIT, "phpunit.xml": "", "packages/till/composer.json": "{}"}, "packages/till/tests/DeskTest.php",
                                                   "vendor/bin/phpunit packages/till/tests/DeskTest.php"),
    "Pest": ({"composer.json": '{"require-dev": {"pestphp/pest": "^4"}}'}, "tests/DeskTest.php", "vendor/bin/pest tests/DeskTest.php"),
    "a project of PHP without either": ({"composer.json": "{}", "phpunit.xml": ""}, "tests/DeskTest.php", None),
}


@pytest.mark.parametrize("name", COMMANDS)
def test_a_command_runs_that_test_and_only_that(forge, tmp_path, name):
    files, test, command = COMMANDS[name]
    write(tmp_path, files := {test: A_TEST.get(PurePosixPath(test).suffix, "").replace("NAME", PurePosixPath(test).stem)} | files)
    assert forge.run_one_test.Runner(tmp_path, files)(test) == command


@pytest.mark.parametrize("name", PROJECTS)
def test_the_tests_of_a_file_and_how_to_run_only_them(forge, tmp_path, name):
    files, test, command = PROJECTS[name]
    path = PurePosixPath(test)
    files = project(tmp_path, files | {each: A_TEST.get(PurePosixPath(each).suffix, "").replace("NAME", PurePosixPath(each).stem) for each, text in files.items()
                                       if not text and ("test" in each.lower() or "spec" in each or ".cy." in each)})
    source = next(path for path in files if "illing" in path and not path.endswith(".toml"))
    found = forge.test_finder.Tests(tmp_path, files).of({source: files[source]})[source]
    assert (found, forge.run_one_test.Runner(tmp_path, files)(test)) == ([str(path)], command)


def brings(line, use=""):
    return f"{line}\n\n\ndef test_it(): {use or '...'}\n"


PAGE = "import importlib\n\n\n@pytest.fixture(params=['page1', 'page2'])\ndef page(request): return importlib.import_module(f\"docs.FOLDER.{request.param}\")\n\n\ndef test_it(page): page.price()\n"
# Files, one of them that several tests could be about, and those that are, the likeliest first.
ABOUT = {
    "one that only has the same name": ({"tests/letters/test_filters.py": A_TEST[".py"], "tests/test_back_office.py": brings("from shop.admin.filters import PriceFilter", "PriceFilter()")},
                                        "shop/admin/filters.py", ["tests/test_back_office.py"]),
    "one in folders called alike": ({"tests/admin_docs/test_filters.py": A_TEST[".py"], "tests/old/test_filters_mixin.py": brings("from shop.admindocs.filters import PriceFilter", "PriceFilter()")},
                                    "shop/admindocs/filters.py", ["tests/admin_docs/test_filters.py"]),
    "one in a folder whose name only begins alike": ({"tests/db_functions/test_filters.py": A_TEST[".py"], "tests/tests.py": brings("from shop.db.till.filters import PriceFilter", "PriceFilter()")},
                                                     "shop/db/till/filters.py", ["tests/tests.py"]),
    "the nearest of those that bring it in": ({f"tests/{folder}/test_filters.py": brings("from shop.utils.filters import PriceFilter", "PriceFilter()") for folder in ("letters", "utils_tests")},
                                              "shop/utils/filters.py", ["tests/utils_tests/test_filters.py"]),
    "the nearest of those that do not": ({f"tests/till/{folder}/test_filters.py": A_TEST[".py"] for folder in ("euro", "pound")}, "shop/till/pound/filters.py", ["tests/till/pound/test_filters.py"]),
    "one that brings it in and one that lies nearer": ({"tests/till/test_filters.py": A_TEST[".py"], "tests/letters/test_filters.py": brings("import importlib\n\npage = importlib.import_module('shop.till.filters')")},
                                                       "shop/till/filters.py", ["tests/letters/test_filters.py", "tests/till/test_filters.py"]),
    "one in all folders but one": ({"tests/old/till/pound/test_filters.py": A_TEST[".py"], "tests/tests.py": brings("from shop.till.pound.filters import PriceFilter", "PriceFilter()")},
                                   "shop/till/pound/filters.py", ["tests/old/till/pound/test_filters.py"]),
    "one in no folder of its": ({"tests/test_filters.py": A_TEST[".py"], "tests/tests.py": brings("from shop.till.filters import PriceFilter", "PriceFilter()")}, "shop/till/filters.py", ["tests/tests.py"]),
    "one in a folder with a number": ({"tests/v1/test_filters.py": A_TEST[".py"], "tests/tests.py": brings("from shop.till.v1.filters import PriceFilter", "PriceFilter()")},
                                      "shop/till/v1/filters.py", ["tests/v1/test_filters.py"]),
    "one among the unit tests": ({"tests/unit/till/test_filters.py": A_TEST[".py"], "tests/tests.py": brings("from shop.desk.till.filters import PriceFilter", "PriceFilter()")},
                                 "shop/desk/till/filters.py", ["tests/unit/till/test_filters.py"]),
    "a word of its name in another form": ({"tests/till/test_price_filter.py": A_TEST[".py"], "tests/tests.py": brings("from shop.till.price_filters import PriceFilter", "PriceFilter()")},
                                           "shop/till/price_filters.py", ["tests/till/test_price_filter.py"]),
    "its only word in another form": ({"tests/test_filter.py": A_TEST[".py"]}, "shop/filters.py", ["tests/test_filter.py"]),
    "that of a file further up": ({"shop/forms/filters.py": "", "tests/forms/test_filters.py": A_TEST[".py"], "tests/mail/tests.py": brings("from shop.mail.forms.filters import PriceFilter", "PriceFilter()")},
                                  "shop/mail/forms/filters.py", ["tests/mail/tests.py"]),
    "that of a file further up, for want of another": ({"shop/forms/filters.py": "", "tests/forms/test_filters.py": A_TEST[".py"]}, "shop/mail/forms/filters.py", ["tests/forms/test_filters.py"]),
    "a folder of tests with its name": ({"shop/till/filters.py": "", "tests/filters_tests/tests.py": brings("from shop.middleware.filters import PriceFilter", "PriceFilter()"),
                                         "tests/till/test_filters.py": brings("import shop.till.filters")}, "shop/middleware/filters.py", ["tests/filters_tests/tests.py"]),
    "a name by way of the package": ({"tests/filters/tests.py": brings("from shop.models import (\n    PriceFilter,\n)", "PriceFilter()"), "tests/money/tests.py": brings("from shop.models import PriceFilter", "PriceFilter()"),
                                      "tests/letters/test_filters.py": brings("from shop.letters import PriceFilter", "PriceFilter()")}, "shop/models/filters.py", ["tests/filters/tests.py"]),
    "a name that something else has": ({"tests/letters_tests/test_filters.py": brings("import logging\n\nlog = logging.getLogger('shop.till.filters')"), "tests/tests.py": brings("from shop.checks.till.filters import PriceFilter", "PriceFilter()")},
                                       "shop/checks/till/filters.py", ["tests/tests.py"]),
    "a module that a fixture brings in": ({"tests/test_cookies/test_page1.py": PAGE.replace("FOLDER", "cookies"), "tests/test_body/test_page1.py": PAGE.replace("FOLDER", "body")}, "docs/cookies/page1.py", ["tests/test_cookies/test_page1.py"]),
    "a package by its scope": ({"packages/api/flows.test.ts": "import { PriceFilter } from '@shop/lib/filters';\nit('works', () => PriceFilter());\n", "packages/lib/package.json": "{}"},
                               "packages/lib/filters.ts", ["packages/api/flows.test.ts"]),
    "a name brought in from the root": ({"src/index.ts": "", "test/till/filters.test.ts": "import {\n  PriceFilter,\n} from '../../src';\nit('works', () => PriceFilter());\n",
                                         "test/money.test.ts": "import { PriceFilter } from '../src/ui/filters';\nit('works', () => PriceFilter());\n"}, "src/ui/filters.ts", ["test/till/filters.test.ts"]),
    "the one for the whole after that for the part": ({"tests/Integration/Mail/PriceFilterTest.php": A_TEST[".php"], "tests/Mail/PriceFilterTest.php": "public function testIt() { new PriceFilter(); }\n"},
                                                      "src/Mail/PriceFilter.php", ["tests/Mail/PriceFilterTest.php", "tests/Integration/Mail/PriceFilterTest.php"]),
    "a name that goes on": ({"tests/Mail/PriceFilterRuleTest.php": A_TEST[".php"], "tests/Mail/MoneyTest.php": "public function testIt() { new PriceFilter(); }\n"}, "src/Mail/PriceFilter.php", ["tests/Mail/MoneyTest.php"]),
    "a namesake of another package": ({"src/Letters/Mail/PriceFilter.php": "", "tests/MoneyTest.php": "use Shop\\Letters\\Mail\\PriceFilter;\npublic function testIt() {}\n"}, "src/Till/Mail/PriceFilter.php", []),
    "a file whose name has a sign in it": ({"test/checkout.test.ts": "import * as till from '@/ui/price-filter';\nit('works', () => till.start());\n", "test/mail.test.ts": A_TEST[".ts"],
                                            "test/receipt.test.ts": "import * as till from '../src/ui/price-filter.js';\nit('works', () => till.start());\n"},
                                           "src/ui/price-filter.ts", ["test/checkout.test.ts", "test/receipt.test.ts"]),
    "that of the folder which a path from the root names": ({"src/index.ts": "", "docs/till/index.ts": "", "test/desk.test.ts": "import page from '@/ui/till';\nit('works', page);\n"}, "src/ui/till/index.ts", ["test/desk.test.ts"]),
    "a package that the line begins with": ({"docs/till/__init__.py": "", "web/tests/test_desk.py": brings("from till import PriceFilter", "PriceFilter()")}, "web/till/__init__.py", ["web/tests/test_desk.py"]),
    "that of the nearest folder of its name": ({"docs/till/index.ts": "", "src/desk/desk.test.ts": "import page from '@/till';\nit('works', page);\n"}, "src/till/index.ts", ["src/desk/desk.test.ts"]),
    "a package by the name that it gives itself": ({"lib/till/index.ts": "", "packages/till/package.json": '{\n  "name": "@shop/till"\n}\n', "lib/desk.test.ts": "import page from '@shop/till';\nit('works', page);\n"},
                                                   "packages/till/index.ts", ["lib/desk.test.ts"]),
    "one beside an index that says nothing of its folder": ({"src/till/price.test.ts": "import { PriceFilter } from './index';\nit('works', () => PriceFilter());\n", "src/till/mail.test.ts": A_TEST[".ts"]},
                                                            "src/till/index.ts", ["src/till/price.test.ts"]),
    "an annotation": ({"src/test/java/shop/MoneyTest.java": "class MoneyTest {\n    @PriceFilter @Test void works() {}\n}\n"}, "src/main/java/shop/PriceFilter.java", ["src/test/java/shop/MoneyTest.java"]),
}
DEFINES = {".py": "class PriceFilter: ...\n\n\ndef price(): ...\n", ".ts": "export function PriceFilter() {}\n", ".php": "class PriceFilter {}\n", ".java": "public @interface PriceFilter {}\n"}


@pytest.mark.parametrize("name", ABOUT)
def test_of_several_tests_the_one_that_is_about_a_file(forge, tmp_path, name):
    files, source, tests = ABOUT[name]
    files = project(tmp_path, files | {source: DEFINES[PurePosixPath(source).suffix]})
    assert forge.test_finder.Tests(tmp_path, files).of({source: files[source]})[source] == tests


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
    {"src/billing.ts": "export const sendReminder = () => 1;\nexport const overdueTotal = 2;\n", "test/mail.test.ts": A_TEST[".ts"],  # Though it holds what a test does.
     "test/lib/shop-test-utils.ts": "import { overdueTotal, sendReminder } from '../../src/billing';\nexport const each = (run) => describe(`${overdueTotal}`, () => run(sendReminder()));\n"},
    {"shop/billing.py": "", "shop/billing_test.py": '"""`shop billing-test`: whether the till answers."""\nassert True\n'},  # A command that tests something else.
    {"src/billing.rs": "pub fn send_reminder() {}\npub struct OverdueTotal;\n", "tests/flows.test.ts": "it('works', () => send_reminder(new OverdueTotal()));\n"},  # The same names in two languages.
    {"Sources/Queue.swift": "final class Queue {}\n", "Tests/QueueTests.swift": "/// Waits for `Queue` on the calling test's task.\nextension Queue {}\n"},  # Prose about tests.
    {"src/main/java/shop/Utils.java": "", "src/test/java/shop/TestUtils.java": "class TestUtils {}\n"}, {"src/Case.php": "", "tests/TestCase.php": "public function testCase() {}\n"},  # Help for tests.
    {"shop/core/checks.py": "class PriceChecks: ...\n", "shop/mail/checks.py": "class MailChecks: ...\n", "tests/mail_tests/test_checks.py": A_TEST[".py"]},  # The test of a namesake.
    {"shop/till/desks/base.py": "class TillDesk: ...\n", "shop/mail/desks/letters/base.py": "class LetterDesk: ...\n",  # And one that imports it from a folder called alike.
     "tests/mail/tests.py": "from shop.mail.desks.letters.base import LetterDesk\n\n\ndef test_it(): LetterDesk()\n"},
    {"shop/billing.py": "", "shop/test_mail.py": "from shop import mail\n\n\ndef test_it(): ...\n"},
    {"shop/till/mail/base.py": "", "shop/till/desk/base.py": "", "shop/till/pound/base.py": "", "tests/till/pound/test_base.py": A_TEST[".py"]},  # It belongs to the third.
    {"shop/till/desk/base.py": "", "shop/till/mail/base.py": "", "tests/till/mail/test_base.py": A_TEST[".py"], "tests/desk_money/test_base.py": A_TEST[".py"]},  # One less near than that.
    {"shop/admin/base.py": "class AdminBase: ...\n", "tests/files/test_base.py": A_TEST[".py"], "tests/fields/test_base.py": A_TEST[".py"]},  # Tests of who knows what.
    {"shop/billing.py": "", "tests/test_billing_printer.py": A_TEST[".py"]}, {"shop/till/desk/billing.py": "", "tests/test_billings.py": A_TEST[".py"]},  # Of something that is called alike.
    {"web/src/billing.ts": "", "tests/test_billing.py": "from shop.till import billing\n" + A_TEST[".py"]},  # Of something in another language.
    {"a/src/billing.ts": "", "b/src/billing.ts": "", "b/src/billing.test.ts": A_TEST[".ts"]},  # The test of another package.
    {"packages/ui/src/format.ts": "", "packages/api/test/format.test.ts": A_TEST[".ts"]},
    {"till/billing.go": "package till\n\nfunc SendReminder() {}\nfunc OverdueTotal() {}\n",  # The same names in a package that knows nothing of this one.
     "mail/flows_test.go": "package mail\n\nfunc TestIt(t *testing.T) { SendReminder(OverdueTotal()) }\n"},
    {"shop/billing.py": "def price(): ...\ndef tariff(): ...\n", "tests/test_desk.py": "from shop import desk\n\n\ndef test_it(): desk.price(desk.tariff())\n"},  # Two words that any file might define.
    {"shop/till/billing.py": "class TillDesk: ...\n", "tests/test_desk.py": "import billing\n\n\ndef test_it(): billing.TillDesk()\n"},  # A module at the root that is called like this one.
    {"src/till/index.ts": "", "docs/till/index.ts": "", "test/desk.test.ts": "import page from '@/till';\nit('works', page);\n"},  # One of two folders that are as far away.
    {"src/till/index.ts": "", "test/desk.test.ts": "import page from '@shop/desk/till';\nit('works', page);\n"},  # A folder of its name in another one.
    {"web/till/__init__.py": "", "shop/till/__init__.py": "", "web/tests/test_desk.py": "from shop.till import price\n\n\ndef test_it(): price()\n"},
    {"lib/desk/desk.ts": "", "lib/desk/index.ts": "", "lib/desk/package.json": '{\n  "name": "@shop/desk"\n}\n', "lib/mail/mail.test.ts": "import page from '@shop/desk';\nit('works', page);\n"},  # Its neighbour stands for the package.
    {"src/react/index.ts": "", "src/desk/desk.test.ts": "import { render } from '@testing-library/react';\nit('works', render);\n"},  # A library.
    {"lib/desk/billing.rb": "class Billing\n  def send_reminder; end\n  def overdue_total; end\nend\n",  # Help for tests among the code of a library.
     "lib/desk/test_case.rb": "class TestCase\n  def test_it; Billing.new.send_reminder(overdue_total); end\nend\n"},
    {"till/billing.go": "package till\n\nfunc SendReminder() {}\nfunc OverdueTotal() {}\n", "till/test_helpers.go": "package till\n\nfunc testDesk() { SendReminder(OverdueTotal()) }\n"},
    {"src/billing.rs": "pub fn send_reminder() {}\npub struct OverdueTotal;\n", "tests/common/mod.rs": "#[test]\nfn works() { send_reminder(OverdueTotal); }\n"}])  # A module that tests share.
def test_a_file_is_not_given_the_tests_of_another(forge, tmp_path, files):
    source = next(iter(project(tmp_path, files)))
    assert forge.test_finder.Tests(tmp_path, files).of({source: files[source]}) == {source: []}


def test_a_user_may_have_set_git_to_print_otherwise(forge, tmp_path):
    files = project(tmp_path, {"shop/billing.py": "def send_reminder(): ...\n", "tests/test_flows.py": "from shop.billing import send_reminder\n\n\ndef test_it(): send_reminder()\n"})
    for name, value in (("color.ui", "always"), ("color.grep", "always"), ("grep.lineNumber", "true"), ("grep.column", "true"), ("submodule.recurse", "true")):
        git(tmp_path, "config", name, value)
    assert forge.test_finder.Tests(tmp_path, files).of({"shop/billing.py": files["shop/billing.py"]}) == {"shop/billing.py": ["tests/test_flows.py"]}


@pytest.mark.parametrize("text", ["KEY = 0x" + "a1" * 50_000, "KEY = '" + "a-" * 50_000 + "'", "KEY = '" + "shop." * 20_000 + "'", "import " + "shop." * 20_000, "\n" * 100_000])
def test_a_long_line_in_a_test_takes_no_time(forge, tmp_path, text):
    files = project(tmp_path, {"shop/billing.py": "def send_reminder(): ...\n", "tests/till/test_billing.py": f"# A shop and its billing.\n{text}\n\n\ndef test_it(): ...\n"})
    tests, runner, begun = forge.test_finder.Tests(tmp_path, files), forge.run_one_test.Runner(tmp_path, files), time.process_time()
    assert tests.of({"shop/billing.py": files["shop/billing.py"]}) == {"shop/billing.py": ["tests/till/test_billing.py"]}
    assert runner("tests/till/test_billing.py") == "python -m pytest tests/till/test_billing.py"
    assert time.process_time() - begun < 5


@pytest.mark.parametrize("text", ["import" + " " * 100_000 + "x", "abstract " * 11_000, "@Slow\n" * 16_000 + ";", "TEST_" * 20_000])
def test_nor_does_one_in_another_language(forge, tmp_path, text):
    source, test = "src/main/java/shop/Billing.java", "src/test/java/shop/BillingTest.java"
    files = project(tmp_path, {source: f"{text}\nclass Billing {{ void sendReminder() {{}} }}\n", test: f"import org.junit.Test;\n{text}\npublic class BillingTest {{ @Test void works() {{}} }}\n", "pom.xml": ""})
    tests, runner, begun = forge.test_finder.Tests(tmp_path, files), forge.run_one_test.Runner(tmp_path, files), time.process_time()
    assert tests.of({source: files[source]}) == {source: [test]}
    assert runner(test) == "mvn test -Dtest=BillingTest"
    assert time.process_time() - begun < 5


@pytest.mark.parametrize("text", ["import" + " " * 100_000 + "x", "  import a\n" * 11_000])
def test_nor_does_one_in_a_script(forge, tmp_path, text):
    files = project(tmp_path, {"src/billing.ts": "export function sendReminder() {}\n", "tests/till.test.ts": f"{text}\nimport {{ sendReminder }} from '../src/billing';\n\ntest('it', sendReminder);\n",
                               "package.json": '{"scripts": {"test": "vitest"}}'})
    tests, runner, begun = forge.test_finder.Tests(tmp_path, files), forge.run_one_test.Runner(tmp_path, files), time.process_time()
    assert tests.of({"src/billing.ts": files["src/billing.ts"]}) == {"src/billing.ts": ["tests/till.test.ts"]}
    assert runner("tests/till.test.ts") == "npx vitest run tests/till.test.ts"
    assert time.process_time() - begun < 5


def test_a_file_that_an_index_passes_on_may_have_a_test(forge, tmp_path):
    files = project(tmp_path, {"src/money-format.ts": "const x = 1;\n", "src/index.ts": "export * from './money-format';\n", "src/desk-lamp.ts": "const y = 1;\n", "src/mail.test.ts": A_TEST[".ts"]})
    tests = forge.test_finder.Tests(tmp_path, files)
    assert [tests.unsure(path, files[path]) for path in ("src/money-format.ts", "src/desk-lamp.ts")] == [True, False]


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
