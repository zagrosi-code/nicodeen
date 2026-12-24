"""Which tests are about a source file: by its name, by what they bring in and by the names they use."""

from pathlib import PurePosixPath
import time

import pytest

from search_support import A_TEST, forge, project
from test_undo import git, write


def brings(line, use=""):
    return f"{line}\n\n\ndef test_it(): {use or '...'}\n"


PAGE = "import importlib\n\n\n@pytest.fixture(params=['page1', 'page2'])\ndef page(request): return importlib.import_module(f\"docs.FOLDER.{request.param}\")\n\n\ndef test_it(page): page.price()\n"
RESPONSES = {
    "lib/shop/http/response.rb": "module Shop\n  class Response\n    def send_file(path); end\n  end\nend\n",
    "lib/shop/testing/assertions/response.rb": "module Shop\n  module Assertions\n    module ResponseAssertions\n      def assert_sent_to(url); end\n      def assert_answer(kind); end\n    end\n  end\nend\n",
    "lib/shop/testing/test_response.rb": "module Shop\n  class TestResponse < Response\n    def parsed_body; end\n  end\nend\n",
    "test/dispatch/response_test.rb": "class ResponseTest < Minitest::Test\n  test 'it' do\n    Shop::Response.new.send_file('a')\n    assert_answer :ok\n  end\nend\n",
    "test/dispatch/test_response_test.rb": "class TestResponseTest < Minitest::Test\n  test 'it' do\n    Shop::TestResponse.new.parsed_body\n  end\nend\n",
    "test/controller/page_assertions_test.rb": "class PageAssertionsTest < Minitest::Test\n  test 'it' do\n    assert_sent_to '/'\n    assert_answer :ok\n  end\nend\n"}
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
    "one that brings it in and one called nearly like it": ({"tests/till/test_price_filter.py": A_TEST[".py"], "tests/tests.py": brings("from shop.till.price_filters import PriceFilter", "PriceFilter()")},
                                                             "shop/till/price_filters.py", ["tests/tests.py"]),
    "that of a file further up": ({"shop/forms/filters.py": "", "tests/forms/test_filters.py": A_TEST[".py"], "tests/mail/tests.py": brings("from shop.mail.forms.filters import PriceFilter", "PriceFilter()")},
                                  "shop/mail/forms/filters.py", ["tests/mail/tests.py"]),
    "a folder of tests with its name": ({"shop/till/filters.py": "", "tests/filters_tests/tests.py": brings("from shop.middleware.filters import PriceFilter", "PriceFilter()"),
                                         "tests/till/test_filters.py": brings("import shop.till.filters")}, "shop/middleware/filters.py", ["tests/filters_tests/tests.py"]),
    "a name by way of the package": ({"shop/models/__init__.py": "from .filters import PriceFilter\n", "tests/filters/tests.py": brings("from shop.models import (\n    PriceFilter,\n)", "PriceFilter()"), "tests/money/tests.py": brings("from shop.models import PriceFilter", "PriceFilter()"),
                                      "tests/letters/test_filters.py": brings("from shop.letters import PriceFilter", "PriceFilter()")}, "shop/models/filters.py", ["tests/filters/tests.py"]),
    "a name that something else has": ({"tests/letters_tests/test_filters.py": brings("import logging\n\nlog = logging.getLogger('shop.till.filters')"), "tests/tests.py": brings("from shop.checks.till.filters import PriceFilter", "PriceFilter()")},
                                       "shop/checks/till/filters.py", ["tests/tests.py"]),
    "a module that a fixture brings in": ({"tests/test_cookies/test_page1.py": PAGE.replace("FOLDER", "cookies"), "tests/test_body/test_page1.py": PAGE.replace("FOLDER", "body")}, "docs/cookies/page1.py", ["tests/test_cookies/test_page1.py"]),
    "a file of a package by its name": ({"packages/api/flows.test.ts": "import { PriceFilter } from '@shop/lib/filters';\nit('works', () => PriceFilter());\n", "packages/lib/package.json": '{"name": "@shop/lib"}'},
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
    "a package by the name that it gives itself": ({"lib/till/index.ts": "", "packages/till/package.json": '{\n  "name": "@shop/till"\n}\n', "test/desk.test.ts": "import page from '@shop/till';\nit('works', page);\n"},
                                                   "packages/till/index.ts", ["test/desk.test.ts"]),
    "one beside an index that says nothing of its folder": ({"src/till/price.test.ts": "import { PriceFilter } from './index';\nit('works', () => PriceFilter());\n", "src/till/mail.test.ts": A_TEST[".ts"]},
                                                            "src/till/index.ts", ["src/till/price.test.ts"]),
    "that of a folder in src": ({"docs/till/index.ts": "", "test/desk.test.ts": "import page from '@/till';\nit('works', page);\n"}, "src/till/index.ts", ["test/desk.test.ts"]),
    "a package that a fixture holds another of": ({"packages/shop/package.json": '{"name": "shop"}', "test/app/node_modules/shop/package.json": '{"name": "shop"}', "test/app/node_modules/shop/ui/filters.js": "",
                                                   "test/till.test.ts": "import { PriceFilter } from 'shop/dist/ui/filters';\nit('works', () => PriceFilter());\n"}, "packages/shop/src/ui/filters.ts", ["test/till.test.ts"]),
    "one beside an index, not one of those that bring it in": ({"src/ui/till/desk.ts": "export function PriceFilter() {}\n", "src/ui/till/index.ts": "export { PriceFilter } from './desk';\n", "src/ui/till/desk.test.ts": "import { PriceFilter } from './desk';\nit('works', PriceFilter);\n",
                                                                "src/lib/mount.test.ts": "import { PriceFilter } from '../ui/till';\nit('works', PriceFilter);\n"}, "src/ui/till/index.ts", ["src/ui/till/desk.test.ts"]),
    "one of another package that has its name and brings it in": (
        {"mail/lib/rails/generators/filters/filters_generator.rb": "", "rails/test/generators/filters_generator_test.rb": f'require "rails/generators/filters/filters_generator"\n{A_TEST[".rb"]}',
         "rails/test/generators/names_test.rb": f'require "rails/generators/filters/filters_generator"\n{A_TEST[".rb"]}'},
        "mail/lib/rails/generators/filters/filters_generator.rb", ["rails/test/generators/filters_generator_test.rb"]),
    "one of its own package, not of another that uses more of it": (
        {"packages/api/package.json": "{}", "packages/ui/package.json": '{"name": "@shop/ui"}', "packages/ui/src/filters.ts": "export function PriceFilter() {}\nexport function priceRange() {}\n",
         "packages/api/test/money.test.ts": "import { PriceFilter, priceRange } from '@shop/ui/filters';\nit('works', () => PriceFilter(priceRange()));\n",
         "packages/ui/test/desk.test.ts": "import { PriceFilter } from '../src/filters';\nit('works', () => PriceFilter());\n"},
        "packages/ui/src/filters.ts", ["packages/ui/test/desk.test.ts"]),
    "one that is called after it and its folder before one that uses more of it": (
        {"src/Mail/PriceFilter.php": "class PriceFilter {\n    public function priceRange() {}\n}\n", "tests/Mail/MailPriceFilterTest.php": "public function testIt() { new PriceFilter(); }\n",
         "tests/Mail/MoneyTest.php": "public function testIt() { (new PriceFilter())->priceRange(); }\n"},
        "src/Mail/PriceFilter.php", ["tests/Mail/MailPriceFilterTest.php", "tests/Mail/MoneyTest.php"]),
    "one that is called like another of its kind after its own": (
        {"tills/euro/filters.py": "", "tests/tills/euro/test_filters.py": brings("from tills.euro.filters import till"), "tests/tills/pound/tests.py": brings("from tills.pound.filters import PriceFilter", "PriceFilter()"),
         "tests/tills/euro/test_pound.py": brings("from tills.pound.filters import PriceFilter, price", "PriceFilter(price())")},
        "tills/pound/filters.py", ["tests/tills/pound/tests.py", "tests/tills/euro/test_pound.py"]),
    "the one called after a file that many use": (
        {f"tests/Till/Flow{number}Test.php": "public function testIt() { new PriceFilter(); }\n" for number in range(13)} | {"tests/Mail/MailPriceFilterTest.php": "public function testIt() { new PriceFilter(); }\n"},
        "src/Mail/PriceFilter.php", ["tests/Mail/MailPriceFilterTest.php"]),
    "one called after it and its folder, wherever that lies": (
        {"src/lib/till/filters.ts": "export function PriceFilter() {}\nexport function priceRange() {}\n", "test/unit/till-filters.test.ts": "import { PriceFilter } from '../../src/lib/till/filters';\nit('works', PriceFilter);\n",
         "test/till/money.test.ts": "import { PriceFilter, priceRange } from '../../src/lib/till/filters';\nit('works', () => PriceFilter(priceRange()));\n"},
        "src/lib/till/filters.ts", ["test/unit/till-filters.test.ts", "test/till/money.test.ts"]),
    "one called after a part of its name": (
        {"src/Till/PriceFilter.cs": "namespace Shop.Till;\n\npublic class PriceFilter { public void OpenDesk() {} }\n",
         "tests/Till/FilterTests.cs": "namespace Shop.Till;\n\npublic class FilterTests\n{\n    [Fact] public void Works() { new PriceFilter().OpenDesk(); }\n}\n",
         "tests/Till/DeskTests.cs": "namespace Shop.Till;\n\npublic class DeskTests\n{\n    [Fact] public void Works() { new PriceFilter(new PriceFilter()).OpenDesk(); }\n}\n"},
        "src/Till/PriceFilter.cs", ["tests/Till/FilterTests.cs", "tests/Till/DeskTests.cs"]),
    "one called after a namesake of it last": (
        {"tills/euro/filters.py": "", "tests/tills/pound/tests.py": brings("from tills.pound.filters import PriceFilter", "PriceFilter()"),
         "tests/tills/euro/test_filters.py": brings("from tills.euro.filters import till\nfrom tills.pound.filters import PriceFilter, price", "PriceFilter(price(till))")},
        "tills/pound/filters.py", ["tests/tills/pound/tests.py", "tests/tills/euro/test_filters.py"]),
    "one that has one of many names from elsewhere": (
        {"shop/__init__.py": "from .errors import *\n", "shop/compat.py": "class LetterError(Exception): ...\n", "shop/errors.py": "from .compat import LetterError\n\n\nclass LetterErrors(LetterError): ...\nclass PriceError(Exception): ...\nclass MoneyError(Exception): ...\n",
         "tests/test_desk.py": brings("import shop\nfrom shop.compat import LetterErrors", "shop.errors.PriceError(shop.errors.MoneyError(LetterErrors))")}, "shop/errors.py", ["tests/test_desk.py"]),
    # In Ruby, a file of a library may well be called like a test, and only one that is named after it is told to be about it.
    "that of code called like a test": (RESPONSES, "lib/shop/testing/test_response.rb", ["test/dispatch/test_response_test.rb"]),
    "that of its namesake": (RESPONSES, "lib/shop/http/response.rb", ["test/dispatch/response_test.rb"]),
    "none, though one shares its name and one its words": (RESPONSES, "lib/shop/testing/assertions/response.rb", []),
    # Each way to bring something in.
    "one that brings it in late": ({"src/flows.test.ts": "it('works', async () => {\n  const { PriceFilter } = await import(\n    './till/filters'\n  );\n});\n"}, "src/till/filters.ts", ["src/flows.test.ts"]),
    "one that requires it": ({"test/flows.test.js": "const { PriceFilter } = require('../lib/filters');\ntest('works', PriceFilter);\n", "lib/filters.js": "module.exports = { PriceFilter };\n"}, "lib/filters.js", ["test/flows.test.js"]),
    "one that has its names from the package": (
        {"shop/__init__.py": "from .till import *\n", "shop/till/__init__.py": "from .filters import PriceFilter, print_price\n", "shop/till/filters.py": "class PriceFilter: ...\ndef print_price(): ...\n",
         "shop/till/old/filters.py": "class PriceFilter: ...\ndef print_price(): ...\n", "tests/test_flows.py": brings("from shop import PriceFilter, print_price", "print_price(PriceFilter())")},
        "shop/till/filters.py", ["tests/test_flows.py"]),
    "one in another package of Go": (
        {"go.mod": "module example.com/shop\n\ngo 1.25\n", "till/filters.go": "package till\n\nfunc PriceFilter() {}\nfunc OverdueTotal() {}\n",
         "test/flows/flows_test.go": 'package flows\n\nimport (\n\t"testing"\n\n\t"example.com/shop/till" // The desk.\n)\n\nfunc TestIt(t *testing.T) { till.PriceFilter(till.OverdueTotal()) }\n',
         "test/bell/bell_test.go": 'package bell\n\nimport (\n\t"example.com/desk/till"\n\t"testing"\n)\n\nfunc TestIt(t *testing.T) { till.PriceFilter(till.OverdueTotal()) }\n'}, "till/filters.go", ["test/flows/flows_test.go"]),
    "one that uses a component": ({"src/PriceFilter.vue": "<script setup>\n</script>\n", "test/flows.test.ts": "import Filter from '../src/PriceFilter.vue';\nit('works', () => mount(Filter));\n"}, "src/PriceFilter.vue", ["test/flows.test.ts"]),
    "the file itself": ({"src/till/filters.rs": "pub struct PriceFilter;\n\n#[cfg(test)]\nmod tests {}\n", "tests/filters.rs": A_TEST[".rs"]}, "src/till/filters.rs", ["src/till/filters.rs"]),
    # What a test may look like.
    "one in C++": ({"till/filters.h": "class PriceFilter {};\n", "test/filters_test.cc": "TEST(Filters, Adds) {\n}\n"}, "till/filters.h", ["test/filters_test.cc"]),
    "one that another file holds": ({"src/filters.test.ts": "import { runMoneyTestSuite } from './money';\n\nrunMoneyTestSuite('filters');\n"}, "src/filters.ts", ["src/filters.test.ts"]),
    "one that asks over the network": ({"tests/Integration/PriceFilterTests.cs": "namespace Shop.Integration;\n\npublic class PriceFilterTests\n{\n    [Fact] public void Works() { client.Get(\"/till\"); }\n}\n",
                                        "src/Till/PriceFilter.cs": "namespace Shop.Till;\n\npublic class PriceFilter { }\n"}, "src/Till/PriceFilter.cs", ["tests/Integration/PriceFilterTests.cs"]),
    "one of its own package": ({f"packages/{name}/{file}": text for name in ("till", "mail") for file, text in (("src/filters.js", ""), ("test/filters.spec.js", A_TEST[".js"]))},
                               "packages/till/src/filters.js", ["packages/till/test/filters.spec.js"]),
    "one with a class for them": ({"tests/test_filters.py": "import unittest\n\n\nclass FilterTest(unittest.TestCase): ...\n"}, "shop/filters.py", ["tests/test_filters.py"]),
    "one for a browser": ({"web/e2e/filters.spec.ts": "import { test } from '@playwright/test';\ntest('works', () => {});\n"}, "web/src/filters.ts", ["web/e2e/filters.spec.ts"]),
    "one of QUnit": ({"src/filters.js": "", "test/filters_test.js": "const {module} = QUnit;\nmodule('filters', run);\n"}, "src/filters.js", ["test/filters_test.js"]),
    "one of Deno": ({"src/filters.test.ts": "Deno.test('works', () => {});\n"}, "src/filters.ts", ["src/filters.test.ts"]),
    # What has to say where a name comes from.
    "one that brings in all of a package": (
        {"src/main/java/shop/till/PriceFilter.java": "package shop.till;\n\nclass PriceFilter { void openDesk() {} }\n",
         "src/test/java/shop/mail/MoneyTest.java": "package shop.mail;\n\nimport shop.till.*;\n\nclass MoneyTest {\n    @Test void works() { new PriceFilter().openDesk(); }\n}\n",
         "src/test/java/shop/bell/BellTest.java": "package shop.bell;\n\nimport shop.desk.*;\n\nclass BellTest {\n    @Test void works() { new PriceFilter().openDesk(); }\n}\n"},
        "src/main/java/shop/till/PriceFilter.java", ["src/test/java/shop/mail/MoneyTest.java"]),
    "one in a namespace inside its own": (
        {"src/Till/PriceFilter.cs": "namespace Shop.Till;\n\npublic class PriceFilter { public void OpenDesk() {} }\n",
         "tests/Shop.Tests/MoneyTests.cs": "namespace Shop.Till.Tests;\n\npublic class MoneyTests\n{\n    [Fact] public void Works() { new PriceFilter().OpenDesk(); }\n}\n",
         "tests/Shop.Tests/MailTests.cs": "using Shop.Till;\n\nnamespace Shop.Mail.Tests;\n\npublic class MailTests\n{\n    [Fact] public void Works() { new PriceFilter().OpenDesk(); }\n}\n",
         "tests/Shop.Tests/BellTests.cs": "using Shop.Bell;\n\nnamespace Shop.Mail.Tests;\n\npublic class BellTests\n{\n    [Fact] public void Works() { new PriceFilter().OpenDesk(); }\n}\n"},
        "src/Till/PriceFilter.cs", ["tests/Shop.Tests/MailTests.cs", "tests/Shop.Tests/MoneyTests.cs"]),
    "one that sees all that the project has every file see": (
        {"src/Till/PriceFilter.cs": "namespace Shop.Till;\n\npublic class PriceFilter { public void OpenDesk() {} }\n", "tests/Usings.cs": "global using Shop.Till;\n",
         "tests/BellTests.cs": "namespace Shop.Mail.Tests;\n\npublic class BellTests\n{\n    [Fact] public void Works() { new PriceFilter().OpenDesk(); }\n}\n"},
        "src/Till/PriceFilter.cs", ["tests/BellTests.cs"]),
    "one that brings in this one of two": (
        {"src/Mail/PriceFilter.php": "namespace Shop\\Mail;\n\nclass PriceFilter {\n    public function openDesk() {}\n}\n", "src/Till/PriceFilter.php": "namespace Shop\\Till;\n\nclass PriceFilter {}\n",
         "tests/MoneyTest.php": "use Shop\\Mail\\{Letter, PriceFilter};\n\npublic function testIt() { (new PriceFilter())->openDesk(); }\n",
         "tests/BellTest.php": "use Shop\\Till\\PriceFilter;\n\npublic function testIt() { (new PriceFilter())->openDesk(); }\n"}, "src/Mail/PriceFilter.php", ["tests/MoneyTest.php"]),
    "those in Ruby that require it": (
        {"till/lib/shop/filters.rb": "module Shop\nend\n", "till/test/flows_test.rb": f'require "shop/filters"\n{A_TEST[".rb"]}', "till/test/desk/bell_test.rb": f"require_relative('../../lib/shop/filters')\n{A_TEST['.rb']}",
         "till/test/mail_test.rb": f'require "shop/filters/price"\n{A_TEST[".rb"]}', "till/test/desk/mail_test.rb": f'require_relative "../lib/shop/filters"\n{A_TEST[".rb"]}'},
        "till/lib/shop/filters.rb", ["till/test/flows_test.rb", "till/test/desk/bell_test.rb"]),
}
# Where a language or a runner puts the test of a file.
LAYOUTS = [("shop/billing.py", "tests/test_billing.py"), ("web/shop/billing.py", "web/shop/tests/test_billing.py"), ("src/billing.ts", "src/billing.test.ts"), ("src/billing.ts", "src/billing.cy.ts"),
           ("lib/billing.mjs", "test/billing.test.mjs"), ("app/(shop)/[id]/billing.ts", "app/(shop)/[id]/__tests__/billing.ts"), ("packages/billing/src/invoice.ts", "packages/desk/tests/billing/invoice.test.ts"),
           ("src/billing/index.js", "test/billing.test.js"), ("till/billing.go", "till/billing_test.go"), ("src/main/java/shop/Billing.java", "src/test/java/shop/BillingTest.java"),
           ("till/src/main/java/Billing.java", "till/src/test/java/BillingTest.java"), ("core/src/main/kotlin/Billing.kt", "core/src/test/kotlin/BillingTests.kt"),
           ("core/src/main/java/Billing.java", "core/src/dockerTest/java/BillingTests.java"), ("lib/billing.rb", "spec/billing_spec.rb"), ("app/models/billing.rb", "test/models/billing_test.rb"),
           ("till/lib/till/billing.rb", "till/test/cases/billing_test.rb"), ("src/Billing.php", "tests/BillingTest.php"), ("src/Shop/Billing.cs", "tests/Shop.Tests/Till/BillingTests.cs"),
           ("src/Shop/Billing.Totals.cs", "tests/Shop.Tests/BillingTests.cs"), ("crates/till/src/billing.rs", "crates/till/tests/billing.rs"), ("src/billing.rs", "tests/it/billing.rs"),
           ("Sources/Shop/Billing.swift", "Tests/ShopTests/BillingTests.swift"), ("lib/shop/billing.ex", "test/shop/billing_test.exs")]
DEFINES = {".py": "class PriceFilter: ...\n\n\ndef price(): ...\n", ".ts": "export function PriceFilter() {}\n", ".php": "class PriceFilter {}\n", ".java": "public class PriceFilter {}\n"}


@pytest.mark.parametrize("name", ABOUT)
def test_of_several_tests_the_one_that_is_about_a_file(forge, tmp_path, name):
    files, source, tests = ABOUT[name]
    files = project(tmp_path, {source: DEFINES.get(PurePosixPath(source).suffix)} | files)
    assert forge.test_finder.Tests(tmp_path, files).of({source: files[source]})[source] == tests


def a_test(path):
    return A_TEST[PurePosixPath(path).suffix].replace("NAME", PurePosixPath(path).stem)


@pytest.mark.parametrize(("source", "test"), LAYOUTS)
def test_a_test_called_after_a_file_where_its_language_puts_it(forge, tmp_path, source, test):
    files = project(tmp_path, {source: "", test: a_test(test), "tests/it/main.rs": "mod billing;\n", "runtime-tests/deno/billing.test.ts": A_TEST[".ts"]})
    assert forge.test_finder.Tests(tmp_path, files).of({source: ""}) == {source: [test]}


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
    {"src/till/index.ts": "", "till/index.ts": "", "test/desk.test.ts": "import page from '@/till';\nit('works', page);\n"},  # One of two folders that are as far away.
    {"src/till/index.ts": "", "test/desk.test.ts": "import page from '@shop/desk/till';\nit('works', page);\n"},  # A folder of its name in another one.
    {"web/till/__init__.py": "", "shop/till/__init__.py": "", "web/tests/test_desk.py": "from shop.till import price\n\n\ndef test_it(): price()\n"},
    {"lib/desk/desk.ts": "", "lib/desk/index.ts": "", "lib/desk/package.json": '{\n  "name": "@shop/desk"\n}\n', "lib/mail/mail.test.ts": "import page from '@shop/desk';\nit('works', page);\n"},  # Its neighbour stands for the package.
    {"src/react/index.ts": "", "src/desk/desk.test.ts": "import { render } from '@testing-library/react';\nit('works', render);\n"},  # A library.
    {"lib/desk/billing.rb": "class Billing\n  def send_reminder; end\n  def overdue_total; end\nend\n",  # Help for tests among the code of a library.
     "lib/desk/test_case.rb": "class TestCase\n  def test_it; Billing.new.send_reminder(overdue_total); end\nend\n"},
    {"till/billing.go": "package till\n\nfunc SendReminder() {}\nfunc OverdueTotal() {}\n", "till/test_helpers.go": "package till\n\nfunc testDesk() { SendReminder(OverdueTotal()) }\n"},
    # A file at the root of the project, whose folder has no name.
    {"main.py": "def create_app(): ...\n", "shop/app.py": "def create_app(): ...\n", "tests/test_app.py": brings("from shop.app import create_app", "create_app()")},
    {"index.ts": "export const start = 1;\n", "tests/desk.test.ts": "import page from '../dist/index';\nit('works', page);\n"}, {"lib.rs": "pub fn open_desk() {}\n", "tests/opens.rs": "use desk::open_till;\n\n#[test]\nfn it() {}\n"},
    # What only a library has, or a file that lies nearer.
    {"shop/logging.py": "def configure_logs(): ...\n", "shop/__init__.py": "", "shop/desk.py": "", "shop/tests/__init__.py": "", "shop/tests/test_desk.py": brings("import logging\nfrom shop.desk import open_desk")},
    {"shop/celery.py": "def shop_app(): ...\n", "shop/__init__.py": "", "tests/test_desk.py": brings("from celery import shared_task")},
    {"services/common.py": "def open_desk(): ...\n", "services/api/common.py": "", "services/api/tests/test_desk.py": brings("from common import open_till")},
    {"src/http_client/mod.rs": "pub struct Config;\n", "src/database/mod.rs": "", "tests/storage.rs": "use shop::database::{open_database, Config};\n\n#[test]\nfn it() {}\n"},
    {"src/till_tasks/mod.rs": "pub struct TillTasks;\n", "tests/storage.rs": "use till_tasks::open_till;\n\n#[test]\nfn it() {}\n"},
    {"server/index.ts": "", "src/desk.test.ts": "import { render } from 'react-dom/server';\nit('works', render);\n"}, {"utils/index.ts": "", "src/desk.test.ts": "import page from '@acme/ui/utils';\nit('works', page);\n"},
    {"packages/button/index.ts": "", "packages/button/package.json": '{"name": "button"}', "src/page.test.ts": "it('works', () => screen.getByRole('button'));\n"},  # A word, not a package.
    {"packages/till/index.ts": "", "packages/till/package.json": '{"author": {"name": "desk"}, "name": "@shop/till"}', "src/mail.test.ts": "import page from 'desk';\nit('works', page);\n"},
    {"packages/lib/filters.ts": "", "packages/lib/package.json": '{"name": "@shop/money"}', "packages/api/flows.test.ts": "import page from '@shop/lib/filters';\nit('works', page);\n"},  # A folder called like a package.
    {"shop/management/commands/__init__.py": "", "tests/desk/management/commands/__init__.py": "", "tests/desk/management/commands/dance.py": "", "tests/desk/tests.py": brings("from .management.commands import dance")},
    {"src/billing.ts": "export function sendReminder() {}\n", "src/mail.test.ts": "import { sendLetter } from './mail';\nvi.mock('./billing', () => ({ sendReminder: vi.fn() }));\nit('works', sendLetter);\n"},  # What a test does without.
    *({"src/billing.ts": "export function sendReminder() {}\n", "src/mail.test.ts": f"import {{ sendReminder }} from './billing';\nimport {{ sendLetter }} from './mail';\n{fake}\nit('works', () => expect(sendReminder(sendLetter)).toBeCalled());\n"}
      for fake in ("vi.mock('./billing');", "vi.mock(import('./billing.js'), () => ({ sendReminder: vi.fn() }));", "jest.mock(\n  \"../src/billing\",\n  () => ({ sendReminder: jest.fn() }),\n);", "mock.module(`./billing`, () => ({}));")),
    {"src/billing/invoice.ts": "export function sendReminder() {}\n", "src/billing/index.ts": "export * from './invoice';\n", "src/mail.test.ts": "import { sendReminder } from './billing';\nvi.mock('./billing');\nit('works', () => sendReminder());\n"},
    # A test of another package, which only uses it.
    {"packages/till/src/billing.ts": "export function sendReminder() {}\n", "packages/till/package.json": '{"name": "@shop/till"}', "packages/mail/test/mail.test.ts": "import { sendReminder } from '@shop/till/src/billing';\nit('works', () => sendReminder());\n"},
    {"till/lib/shop/billing.rb": "class Billing\nend\n", "mail/test/mail_test.rb": f'require "shop/billing"\n{A_TEST[".rb"]}'},
    # What a line of Ruby or Rust brings in, or says of something else.
    *({"lib/shop/billing_desk.rb": "class BillingDesk\nend\n", "test/mail_test.rb": f"{line}\n{A_TEST['.rb']}"}
      for line in ('require "shop/billing_desk/letters"', 'require "billing_desk"', "require 'set' # billing_desk", "required: ['shop/billing_desk'],", 'require_relative "shop/billing_desk"')),
    {"src/till/billing.rs": "pub struct Billing;\n", "tests/flows.rs": "use till::billing::open_till;\n\n#[test]\nfn works() {}\n"},
    {"shop/tills/euro/client.py": "class TillClient:\n    def settings_to_words(self): ...\n", "shop/tills/pound/client.py": "class TillClient:\n    def settings_to_words(self): ...\n",  # The same names from a namesake.
     "shop/tills/__init__.py": "", "tests/shell/test_pound.py": brings("from shop.tills import desk\nfrom shop.tills.pound.client import TillClient", "TillClient(desk).settings_to_words()")},
    # One name that a test of something else uses as well, or that it defines itself.
    {"lib/shop/rules/filter.rb": "module Shop\n  class FilterRule\n    def filters_price; end\n  end\nend\n", "test/rules/letters_test.rb": "class LettersTest < Shop::TestCase\n  test 'it' do\n    FilterRule.new\n  end\nend\n"},
    {"lib/shop/type/number.rb": "module Shop\n  class Number\n    def cast_price(value); end\n  end\nend\n", "lib/shop/type/cast_price.rb": "module Shop\n  module CastPrice\n  end\nend\n",
     "test/type/cast_price_test.rb": "class CastPriceTest < Shop::TestCase\n  test 'it' do\n    Till.new.cast_price(1)\n  end\nend\n"},
    {"mail/lib/shop/tags/desk.rb": "module Shop\n  class Document\n    def to_letters; end\n  end\nend\n",
     "till/test/order_test.rb": "class OrderTest < Shop::TestCase\n  test 'it' do\n    Document.new.to_letters\n  end\nend\n"},
    {"mail/lib/shop/tags/desk.rb": "module Shop\n  class Builder\n  end\nend\n", "till/test/builder_test.rb": "class BuilderTest < Shop::TestCase\n  test 'it' do\n    Builder.new\n  end\nend\n"},
    {"tools/leak_checker.rb": "module LeakChecker\n  def before_setup\n    super\n  end\n  def after_teardown\n    super\n  end\nend\n",
     "test/order_test.rb": "class OrderTest < Minitest::Test\n  def before_setup\n    super\n  end\n  def after_teardown\n    super\n  end\n  test 'it' do\n  end\nend\n"},
    # What no word of a test tells for sure: another form of the name, one that goes on, or what other files have as well.
    {"shop/filters.py": "", "tests/test_filter.py": A_TEST[".py"]}, {"lib/billing/invoice.rb": "", "spec/billing/invoices_spec.rb": A_TEST[".rb"]},
    {"src/main/java/BillingDesk.java": "class BillingDesk {}\n", "src/test/java/BillingDeskPrinterTests.java": "class BillingDeskPrinterTests {\n    @Test void works() {}\n}\n"},
    {"shop/mail/forms/filters.py": "", "shop/forms/filters.py": "", "tests/forms/test_filters.py": A_TEST[".py"]}, {"till/billing.go": "package till\n", "till/mail_test.go": A_TEST[".go"]},
    {"shop/billing.py": "", "tests/letters/test_billing.py": A_TEST[".py"]}, {"shop/billing.py": "", "shop/till/billing.py": "", "tests/test_billing.py": A_TEST[".py"]},
    {"src/Billing/SendsReminders.php": "<?php\n\ntrait SendsReminders\n{\n    public function sendReminder() {}\n    public function overdueTotal() {}\n}\n",
     "tests/CustomerTest.php": "<?php\n\npublic function testIt() { $this->customer->sendReminder($this->customer->overdueTotal()); }\n"},
    {"src/main/java/shop/Desk.java": "package shop;\n\ninterface Desk {\n    void openTill();\n    void closeTill();\n}\n",
     "src/test/java/shop/BellTest.java": "package shop;\n\nclass BellTest {\n    @Test void works() { bell.openTill(); bell.closeTill(); }\n}\n"},
    {"till/price.go": "package till\n\ntype PriceList struct{}\n\nfunc (p PriceList) WriteHeader() {}\nfunc (p PriceList) WriteTotals() {}\n",
     "till/mail_test.go": "package till\n\nfunc TestIt(t *testing.T) { MailList{}.WriteHeader(MailList{}.WriteTotals()) }\n"},
    {"json/api.go": "package json\n\nfunc MarshalAll() {}\nfunc NewReader() {}\n", "go.mod": "module example.com/shop\n",
     "mail/mail_test.go": 'package mail\n\nimport "encoding/json"\n\nfunc TestIt(t *testing.T) { json.MarshalAll(json.NewReader()) }\n'},
    {"shop/till/old/desk.py": "def open_desk(): ...\ndef close_desk(): ...\n", "shop/till/desk.py": "def open_desk(): ...\ndef close_desk(): ...\n", "shop/till/__init__.py": "from .desk import close_desk, open_desk\n",
     "tests/test_flows.py": brings("from shop.till import close_desk, open_desk", "open_desk(close_desk())")},
    {"src/Till/Invoice.php": "<?php\n\nnamespace Shop\\Till;\n\nclass Invoice\n{\n    public function sendReminder() {}\n}\n",
     "tests/MailTest.php": "<?php\n\nnamespace Shop\\Tests;\n\nclass MailTest\n{\n    public function testIt() { (new Invoice())->sendReminder(); }\n}\n"},
    {"src/Till/PriceDesk.php": "<?php\n\nnamespace Shop\\Till;\n\nclass PriceDesk {}\n", "tests/MailTest.php": "<?php\n\nuse Other\\Till\\PriceDesk;\n\npublic function testIt() { new PriceDesk(); }\n"},
    {"Sources/ShopKit/ShopKit.swift": "public enum ShopKit {}\n", "Tests/ShopKitTests/MailTests.swift": "@testable import ShopKit\n\nfinal class MailTests: XCTestCase {\n    func testIt() {}\n}\n"},
    # What a test cannot see, or what it brings in from elsewhere under the same name.
    {"src/main/java/shop/till/Desk.java": "package shop.till;\n\nclass Desk { void openTill() {} }\n",
     "src/test/java/shop/mail/MailTest.java": "package shop.mail;\n\nclass MailTest {\n    @Test void works() { new Desk().openTill(); }\n}\n"},
    {"docs/main/java/shop/weblogic/MyApplication.java": "package shop.weblogic;\n\nclass MyApplication {}\n", "docs/main/java/shop/builder/MyApplication.java": "package shop.builder;\n\nclass MyApplication {}\n",
     "docs/test/java/shop/fluent/MyApplicationTests.java": "package shop.fluent;\n\nclass MyApplicationTests {\n    @Test void works() { MyApplication.main(); }\n}\n"},
    {"src/main/java/shop/till/Filters.java": "package shop.till;\n\nclass Filters {\n    class TypeFilter {}\n    class NameFilter {}\n}\n",
     "src/test/java/shop/till/MailTest.java": "package shop.till;\n\nimport org.other.NameFilter;\nimport org.other.TypeFilter;\n\nclass MailTest {\n    @Test void works() { new TypeFilter(new NameFilter()); }\n}\n"},
    {"src/Entities/Track.cs": "namespace Shop.Entities;\n\npublic class Track { public void OpenTill() {} }\n",
     "tests/Audio/RegressionTests.cs": "using Shop.Audio.Entities;\n\nnamespace Shop.Audio.Tests;\n\npublic class RegressionTests\n{\n    [Fact] public void Works() { new Track().OpenTill(); }\n}\n"},
    {"src/Database/Attributes/Connection.php": "namespace Shop\\Database\\Attributes;\n\nclass Connection {\n    public function openTill() {}\n}\n",
     "tests/Bus/BusTest.php": "use Shop\\Database\\Connection;\n\npublic function testIt() { (new Connection())->openTill(); }\n"},
    {"src/Queue/Attributes/Queue.php": "namespace Shop\\Queue\\Attributes;\n\nclass Queue {\n    public function openTill() {}\n}\n",  # Its name in that of a package.
     "tests/Bus/BusTest.php": "use Shop\\Queue\\Events\\Sent;\n\npublic function testIt() { (new Sent())->openTill(); }\n"},
    {"src/billing.rs": "pub fn send_reminder() {}\npub struct OverdueTotal;\n", "tests/common/mod.rs": "#[test]\nfn works() { send_reminder(OverdueTotal); }\n"}])  # A module that tests share.
def test_a_file_is_not_given_the_tests_of_another(forge, tmp_path, files):
    source = next(iter(project(tmp_path, files)))
    assert forge.test_finder.Tests(tmp_path, files).of({source: files[source]}) == {source: []}


@pytest.mark.parametrize(("source", "text", "test", "says"), [
    ("lib/shop/desk.rb", "class PriceDesk\nend\n", "test/mail_test.rb", "PriceDesk.new"), ("src/desk.rs", "pub struct PriceDesk;\n", "tests/mail.rs", ""), ("Sources/Desk.swift", "class PriceDesk {}\n", "Tests/MailTests.swift", ""),
    ("src/SendsLetters.php", "trait SendsLetters { function sendLetter() {} }\n", "tests/MailTest.php", ""), ("shop/desk.py", "class PriceDesk: ...\n", "tests/test_mail.py", "# Unlike PriceDesk."),
    ("src/desk.go", "package src\n\nfunc priceDesk() {}\n", "mail/mail_test.go", "// Unlike priceDesk."), ("shop/desk.py", "class PriceDesk: ...\n", "tests/test_price_and_desk.py", ""),
    # What only says how others look, and what only a test of another package uses.
    ("src/main/java/shop/Desk.java", "package shop;\n\npublic interface Desk {\n    void openTill();\n}\n", "src/test/java/shop/MailTest.java", "package shop;\n\nclass Mail { Desk desk = mock(Desk.class); }"),
    ("src/Desk.php", "<?php\n\ninterface PriceDesk\n{\n    public function openTill();\n}\n", "tests/MailTest.php", "Mockery::mock(PriceDesk::class)->openTill();"),
    ("src/IPriceDesk.cs", "public interface IPriceDesk { void OpenTill(); }\n", "tests/MailTests.cs", "Mock.Of<IPriceDesk>().OpenTill();"),
    ("src/types.ts", "export type PriceDesk = { open: boolean };\n\nexport interface PriceTill {\n  close(): void;\n}\n", "src/mail.test.ts", "import type { PriceDesk } from './types';"),
    ("till/src/desk.ts", "export default 1;\n", "mail/test/mail.test.ts", "import page from '../../till/src/desk';")])
def test_what_no_name_or_import_tells_is_not_known(forge, tmp_path, source, text, test, says):
    files = project(tmp_path, {source: text, test: f"{a_test(test)}{says}\n"})
    tests = forge.test_finder.Tests(tmp_path, files)
    assert (tests.of({source: text}), tests.unsure(source, text)) == ({source: []}, True)


@pytest.mark.parametrize(("source", "text"), [("shop/desk.py", "class PriceDesk: ...\n"), ("src/desk.go", "package src\n\nfunc priceDesk() {}\n"), ("src/main/java/Desk.java", "class PriceDesk {}\n"),
                                              ("src/desk.ts", "export class PriceDesk {}\n"), ("src/PriceDesk.php", "class PriceDesk {}\n"), ("src/PriceDesk.cs", "class PriceDesk {}\n")])
def test_a_file_of_which_no_test_says_a_word_has_none(forge, tmp_path, source, text):
    files = project(tmp_path, {source: text, "tests/test_mail.py": A_TEST[".py"], "mail/mail_test.go": A_TEST[".go"], "src/mail.test.ts": A_TEST[".ts"], "src/test/java/MailTest.java": A_TEST[".java"]})
    tests = forge.test_finder.Tests(tmp_path, files)
    assert (tests.of({source: text}), tests.unsure(source, text)) == ({source: []}, False)


def test_a_user_may_have_set_git_to_print_otherwise(forge, tmp_path):
    files = project(tmp_path, {"shop/billing.py": "def send_reminder(): ...\n", "tests/test_flows.py": "from shop.billing import send_reminder\n\n\ndef test_it(): send_reminder()\n"})
    for name, value in (("color.ui", "always"), ("color.grep", "always"), ("grep.lineNumber", "true"), ("grep.column", "true"), ("submodule.recurse", "true")):
        git(tmp_path, "config", name, value)
    assert forge.test_finder.Tests(tmp_path, files).of({"shop/billing.py": files["shop/billing.py"]}) == {"shop/billing.py": ["tests/test_flows.py"]}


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


@pytest.mark.parametrize(("source", "test", "text"), [
    *(("shop/billing.py", "tests/test_billing.py", text) for text in ("KEY = 0x" + "a1" * 50_000, "KEY = '" + "a-" * 50_000 + "'", "KEY = '" + "shop." * 20_000 + "'", "import " + "shop." * 20_000, "\n" * 100_000,
                                                                          "from" + " " * 100_000 + "x", "from shop import (" + "a," * 50_000)),
    *(("src/main/java/shop/Billing.java", "src/test/java/shop/BillingTest.java", text) for text in ("import" + " " * 100_000 + "x", "abstract " * 11_000, "@Slow\n" * 16_000 + ";", "TEST_" * 20_000)),
    *(("src/billing.ts", "tests/flows.test.ts", text) for text in ("import" + " " * 100_000 + "x", "  import a\n" * 11_000)), ("till/billing.go", "till/billing_test.go", "func" + " " * 100_000 + "x"),
    ("src/Billing.php", "tests/BillingTest.php", "use" + " " * 100_000 + "x")])
def test_a_long_line_takes_no_time(forge, tmp_path, source, test, text):
    files = project(tmp_path, {source: f"{text}\n{DEFINES.get(PurePosixPath(source).suffix, '')}", test: f"{text}\n{a_test(test)}import {{ PriceFilter }} from '../src/billing';\n"})
    tests, begun = forge.test_finder.Tests(tmp_path, files), time.process_time()
    assert tests.of({source: files[source]}) == {source: [test]}
    assert time.process_time() - begun < 5
