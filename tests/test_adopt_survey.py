"""Every way into a program is found, sorted by what it is about and by what a break would cost: `adopt survey`."""

from __future__ import annotations

import pytest

from adopt_support import adopt, commit, forge, git, shown
from test_undo import write

NEXT, RUBY = '{"dependencies": {"next": "16.0.0"}}', "Rails.application.routes.draw do\nend\n"

# Each framework's own way to say it, and the name the list gives it.
DECLARED = {
    "next page": ({"package.json": NEXT, "app/(shop)/orders/[id]/page.tsx": '"use client";\nexport default function Page() { return null }'}, ["page /orders/[id]"]),
    "next pages folder": ({"package.json": NEXT, "pages/about.tsx": "export default () => null", "pages/_app.tsx": "export default () => null"}, ["page /about"]),
    "a component folder is no address": ({"package.json": '{"dependencies": {"react": "19"}}', "src/pages/Home.tsx": "export default () => null"}, []),
    "svelte page and its data": ({"src/routes/cart/+page.svelte": "<h1>Cart</h1>", "src/routes/cart/+page.server.ts": "export const load = async () => ({})\nexport const actions = { pay: async () => {} }"},
                                 ["page /cart", "POST /cart"]),
    "nuxt": ({"package.json": '{"dependencies": {"nuxt": "4"}}', "pages/cart/index.vue": "<template/>"}, ["page /cart"]),
    "astro": ({"package.json": '{"dependencies": {"astro": "6"}}', "src/pages/blog/first.md": "# Hi"}, ["page /blog/first"]),
    "react router elements": ({"src/App.tsx": '<Routes><Route path="/users" element={<Users />} /><PrivateRoute exact path="bank/:id"><Bank /></PrivateRoute></Routes>'}, ["page /users", "page /bank/:id"]),
    "react router objects": ({"package.json": '{"dependencies": {"react-router": "7"}}', "src/router.ts": 'createBrowserRouter([{ path: "/login", element: login }, { path: "/x" }])'}, ["page /login"]),
    "vue router": ({"package.json": '{"dependencies": {"vue-router": "5"}}', "src/router.ts": "const routes = [{ path: '/orders', component: Orders }]"}, ["page /orders"]),
    "tanstack": ({"src/routes/orders.tsx": 'export const Route = createFileRoute("/orders")({ component: Orders })'}, ["page /orders"]),
    "react native": ({"src/Nav.tsx": '<Stack.Navigator><Stack.Screen name="Checkout" component={Checkout} /></Stack.Navigator>'}, ["screen Checkout"]),
    "commander": ({"package.json": '{"dependencies": {"commander": "14"}}', "cli.js": 'program.command("deploy <site>").action(deploy)'}, ["command deploy"]),
    "yargs": ({"package.json": '{"dependencies": {"yargs": "18"}}', "cli.js": 'yargs.command(["serve", "s"], "Start", {}, run)'}, ["command serve"]),
    "a database's command is none": ({"db.js": 'await client.command("PING")'}, []),
    "oclif": ({"src/commands/app/create.ts": "export default class Create extends Command {}"}, ["command app/create"]),
    "npm program": ({"package.json": '{"name": "@acme/shop-cli", "bin": "cli.js"}', "cli.js": "run()"}, ["command shop-cli"]),
    "argparse": ({"tool.py": 'sub.add_parser("import", help="x")\nsub.add_parser("export")'}, ["command import", "command export"]),
    "python script": ({"tools/report.py": 'import argparse\nparser = argparse.ArgumentParser()\nif __name__ == "__main__":\n    main()'}, ["command report"]),
    "python program": ({"pyproject.toml": '[project]\nname = "shop"\n[project.scripts]\nshop = "shop.cli:main"\n'}, ["command shop"]),
    "setuptools program": ({"setup.py": 'setup(entry_points={"console_scripts": ["shopctl = shop.cli:main"]})'}, []),
    "setup.cfg program": ({"setup.cfg": "[options.entry_points]\nconsole_scripts =\n    shopctl = shop.cli:main\n"}, ["command shopctl"]),
    "click": ({"cli.py": 'import click\n@click.group()\ndef cli(): ...\n@cli.group()\ndef db(): ...\n@db.command()\ndef migrate_all(): ...\n@cli.command("send-mail")\n@click.option("--to")\ndef send(to): ...'},
              ["command db migrate-all", "command send-mail"]),
    "typer": ({"cli.py": "import typer\napp = typer.Typer()\n@app.command()\ndef clean_up(): ..."}, ["command clean-up"]),
    "django command": ({"shop/management/commands/close_orders.py": "class Command(BaseCommand):\n    pass"}, ["command close_orders"]),
    "cobra": ({"go.mod": "module x\nrequire github.com/spf13/cobra v1.9.0", "cmd/add.go": 'var add = &cobra.Command{\n\tUse:   "add [name]",\n\tShort: "Add",\n}'}, ["command add"]),
    "urfave": ({"go.mod": "module x\nrequire github.com/urfave/cli/v3 v3.0.0", "cli.go": 'cmds := []*cli.Command{{Name: "sync", Flags: []cli.Flag{&cli.StringFlag{Name: "to"}}}}'}, ["command sync"]),
    "go programs": ({"go.mod": "module example.org/me/shop/v2\n", "main.go": "package main\nfunc main() {}", "cmd/worker/main.go": "package main\n\nfunc main() {}"}, ["command shop", "command worker"]),
    "clap": ({"Cargo.toml": '[package]\nname = "nav"\n', "src/main.rs": "fn main() {}",
              "src/cmd.rs": '#[derive(Debug, Parser)]\n#[clap(\n    about,\n    version,\n)]\npub enum Cmd {\n    Add(Add),\n    /// Import\n    ImportAll(Import),\n}\n#[derive(Parser)]\npub struct Import {\n    #[clap(subcommand)]\n'
                            '    pub from: From,\n}\n#[derive(Subcommand)]\npub enum From {\n    #[command(name = "z.lua")]\n    ZLua,\n}'}, ["command add", "command import-all", "command import-all z.lua", "command nav"]),
    "thor": ({"cli.rb": 'class App < Thor\n  desc "publish NAME", "Publish it"\n  def publish(name)\n  end\nend'}, ["command publish"]),
    "laravel command": ({"app/Console/Prune.php": "<?php class Prune { protected $signature = 'orders:prune {--days=}'; }"}, ["command orders:prune"]),
    "symfony command": ({"src/Import.php": "<?php #[AsCommand(name: 'shop:import')] class Import {}"}, ["command shop:import"]),
    "crontab": ({"deploy/crontab": "# nightly\n0 3 * * * /app/bin/cleanup\n"}, ["schedule 0 3 * * * /app/bin/cleanup"]),
    "kubernetes": ({"k8s/job.yaml": "apiVersion: batch/v1\nkind: CronJob\nmetadata:\n  name: close-orders\n"}, ["schedule close-orders"]),
    "worker trigger": ({"wrangler.toml": '[triggers]\ncrons = ["*/30 * * * *"]\n'}, ["schedule */30 * * * *"]),
    "celery": ({"requirements.txt": "celery==6", "tasks.py": '@shared_task(bind=True, max_retries=3)\ndef send_invoice(self, id): ...\n@app.task\ndef sync(): ...'}, ["job send_invoice", "job sync"]),
    "celery beat": ({"conf.py": 'app.conf.beat_schedule = {\n    "close-carts": {\n        "task": "shop.close",\n        "schedule": 60.0,\n    },\n}'}, ["schedule close-carts"]),
    "another tool's task is none": ({"tasks.py": "from invoke import task\n@task\ndef build(c): ..."}, []),
    "apscheduler": ({"jobs.py": 'from apscheduler import Scheduler\nscheduler.add_job(close_orders, "interval", hours=1)'}, ["schedule close_orders"]),
    "node-cron": ({"jobs.ts": 'cron.schedule("0 4 * * *", purge)'}, ["schedule 0 4 * * *"]),
    "nest schedule": ({"package.json": '{"dependencies": {"@nestjs/schedule": "6"}}', "a.service.ts": 'class A {\n  @Cron(CronExpression.EVERY_HOUR)\n  async closeOrders() {}\n}'}, ["schedule closeOrders"]),
    "convex crons": ({"convex/crons.ts": 'crons.daily("clear carts", { hourUTC: 3 }, internal.carts.clear)'}, ["schedule clear carts"]),
    "go ticker": ({"a.go": "package a\nfunc run() { t := time.NewTicker(5 * time.Minute) }"}, ["schedule 5 * time.Minute", "export run"][:1]),
    "robfig cron": ({"go.mod": "module x\nrequire github.com/robfig/cron/v3 v3.0.1", "main.go": 'package main\nfunc main() { c.AddFunc("@daily", clean) }'}, ["command x", "schedule @daily"]),
    "whenever": ({"config/schedule.rb": "every 1.day, at: '4:30 am' do\n  rake 'x'\nend"}, ["schedule 1.day, at: '4:30 am'"]),
    "laravel schedule": ({"routes/console.php": "<?php Schedule::command('orders:prune')->daily();"}, ["schedule orders:prune"]),
    "spring schedule": ({"Jobs.java": 'class Jobs {\n  @Scheduled(cron = "0 0 * * * *")\n  public void closeOrders() {}\n}'}, ["schedule closeOrders"]),
    "inngest": ({"package.json": '{"dependencies": {"inngest": "4"}}', "fn.ts": 'inngest.createFunction({ id: "send-receipt" }, { event: "paid" }, run)'}, ["job send-receipt"]),
    "sidekiq": ({"app/jobs/mail_job.rb": "class MailJob\n  include Sidekiq::Job\nend"}, ["job MailJob"]),
    "active job": ({"app/jobs/pay_job.rb": "class PayJob < ApplicationJob\nend"}, ["job PayJob"]),
    "laravel job": ({"app/Jobs/Pay.php": "<?php class Pay implements ShouldQueue {}"}, ["job Pay"]),
    "oban": ({"lib/mail.ex": "defmodule Shop.Mail do\n  use Oban.Worker, queue: :mail\nend"}, ["job Shop.Mail"]),
    "bullmq": ({"package.json": '{"dependencies": {"bullmq": "6"}}', "w.ts": 'const NAME = "receipts";\nnew Worker(NAME, run);\nnew Worker("mail", run)'}, ["queue receipts", "queue mail"]),
    "a browser's worker is none": ({"w.ts": 'new Worker("./worker.js", { type: "module" })'}, []),
    "kafka": ({"package.json": '{"dependencies": {"kafkajs": "3"}}', "c.ts": 'await consumer.subscribe({ topic: "orders", fromBeginning: true })'}, ["queue orders"]),
    "kafka listener": ({"C.java": 'class C { @KafkaListener(topics = "orders", groupId = "a") void on(String m) {} }'}, ["queue orders"]),
    "socket.io": ({"package.json": '{"dependencies": {"socket.io": "5"}}', "s.ts": 'socket.on("disconnect", x); socket.on("move", y)'}, ["message move"]),
    "grpc": ({"api.proto": "service Orders {\n  rpc Create (Order) returns (Order);\n}"}, ["rpc Create"]),
    "graphql": ({"schema.graphql": '"""Ask."""\ntype Query {\n  orders(first: Int, after: ID): [Order!]!\n  me: User\n}\nextend type Mutation {\n  pay(id: ID!): Order\n}\ntype Order {\n  id: ID!\n}'},
                ["query orders", "query me", "mutation pay"]),
    "webhook": ({"app/api/webhooks/stripe/route.ts": "export async function POST() {}"}, ["POST /api/webhooks/stripe"]),
    "prisma": ({"prisma/schema.prisma": "model Order {\n  id Int @id\n}", "prisma/migrations/1/migration.sql": 'CREATE TABLE "Order" (id int);'}, ["table Order"]),
    "drizzle": ({"package.json": '{"dependencies": {"drizzle-orm": "1"}}', "db.ts": 'export const orders = pgTable("orders", {})'}, ["table orders"]),
    "mongoose": ({"package.json": '{"dependencies": {"mongoose": "9"}}', "m.js": 'const Order = mongoose.model("Order", schema)'}, ["table Order"]),
    "typeorm": ({"package.json": '{"dependencies": {"typeorm": "1"}}', "o.ts": '@Entity("orders")\nexport class Order {}\n@Entity()\nexport class Line {}'}, ["table orders", "table Line"]),
    "django": ({"shop/abstract.py": "class AbstractOrder(models.Model):\n    class Meta:\n        abstract = True", "shop/models.py": "class Order(AbstractOrder):\n    pass\nclass Form(ModelForm):\n    pass"}, ["table Order"]),
    "sqlalchemy": ({"m.py": 'class Order(Base):\n    __tablename__ = "orders"'}, ["table orders"]),
    "gorm": ({"go.mod": "module x\nrequire gorm.io/gorm v1.30.0", "m/o.go": 'package m\ntype Order struct {\n\tID uint `gorm:"primary_key"`\n}\ntype Plain struct {\n\tID uint\n}', "main.go": "package main\nfunc main() {}"}, ["command x", "table Order"]),
    "diesel": ({"Cargo.toml": '[dependencies]\ndiesel = "2"', "src/schema.rs": "diesel::table! {\n    orders (id) {\n        id -> Integer,\n    }\n}"}, ["table orders"]),
    "rails schema": ({"db/schema.rb": 'create_table "orders", force: :cascade do |t|\nend'}, ["table orders"]),
    "jpa": ({"pom.xml": "<x>jakarta.persistence</x>", "Order.java": 'import jakarta.persistence.*;\n@Entity\n@Table(name = "orders")\npublic class Order {}\n@Entity\npublic class Line {}'}, ["table orders", "table Line"]),
    "entity framework": ({"Db.cs": "class Db : DbContext { public DbSet<Order> Orders { get; set; } }"}, ["table Order"]),
    "sql that drops": ({"db/1.sql": "create table orders (id int); create table old (id int);", "db/2.sql": "-- create table never (id int);\ndrop table if exists old;"}, ["table orders"]),
    "npm library": ({"package.json": '{"name": "kit", "main": "./dist/index.js"}', "src/index.ts": 'export { open } from "./open";\nexport * from "./shut";', "src/open.ts": "export function open() {}\nexport function hidden() {}",
                     "src/shut.ts": "export const shut = () => {}"}, ["export open", "export shut"]),
    "a private package is no library": ({"package.json": '{"private": true, "main": "index.js"}', "index.js": "export const x = () => 1"}, []),
    "python library": ({"pyproject.toml": '[project]\nname = "kit"', "src/kit/__init__.py": 'from .core import open_all, _hidden\n', "src/kit/core.py": "def open_all(): ...\n"}, ["export open_all"]),
    "python library with a list": ({"pyproject.toml": '[project]\nname = "kit"', "kit/__init__.py": '__all__ = ["shut"]\nfrom .core import open_all, shut\n'}, ["export shut"]),
    "go library": ({"go.mod": "module x\n", "kit.go": "package kit\n\nfunc Open() {}\n\nfunc hidden() {}\n\ntype Door struct{}\n", "internal/a.go": "package internal\n\nfunc Not() {}\n"}, ["export Open", "export Door"]),
    "rust library": ({"Cargo.toml": '[package]\nname = "kit"', "src/lib.rs": "pub fn open() {}\nfn hidden() {}\npub struct Door;\n"}, ["export open", "export Door"]),
}


def names(root):
    return [way.name for way in forge.adopt_ways.find(root)[1]]


@pytest.mark.parametrize("case", DECLARED)
def test_every_kind_of_way_in_is_found(tmp_path, case):
    files, expected = DECLARED[case]
    write(tmp_path, files)
    assert sorted(names(tmp_path)) == sorted(expected)


def test_routes_say_the_address_that_other_files_hang_them_under(tmp_path):
    write(tmp_path, {
        "server/app.ts": 'import express from "express";\nimport users, { admin } from "./users";\nimport shop from "./shop";\nconst app = express();\napp.use("/users", users);\napp.use("/api", shop);\n',
        "server/users.ts": 'const router = Router();\nrouter.get("/", list);\nrouter.get("/:id", one);\nexport default router;\n',
        "server/shop.ts": 'import orders from "./orders";\nconst router = Router();\nrouter.use("/orders", orders);\nexport default router;\n',
        "server/orders.ts": 'const router = Router();\nrouter.post("/:id/pay", pay);\nexport default router;\n',
        "py/main.py": 'from .routers import items\napp = FastAPI()\napp.include_router(items.router, prefix="/items")\n',
        "py/routers/items.py": 'router = APIRouter()\n@router.get("/{id}")\ndef one(id): ...\n',
        "dj/urls.py": 'urlpatterns = [path("shop/", include("dj.shop.urls")), path("faq/", faq)]\n',
        "dj/shop/urls.py": 'urlpatterns = [path("cart/", cart)]\n',
        "os/apps.py": 'class Shop(AppConfig):\n    def ready(self):\n        self.basket_app = apps.get_app_config("basket")\n    def get_urls(self):\n        return [path("basket/", include(self.basket_app.urls[0]))]\n',
        "os/basket/apps.py": 'class Basket(AppConfig):\n    label = "basket"\n    def get_urls(self):\n        return [path("", self.view.as_view()), path("add/<int:pk>/", self.add.as_view())]\n'})
    assert set(names(tmp_path)) == {"GET /users", "GET /users/:id", "POST /api/orders/:id/pay", "GET /items/{id}", "ALL /shop/cart/", "ALL /faq/", "ALL /basket/", "ALL /basket/add/<int:pk>/"}


def test_go_chains_and_methods_are_read_and_lead_to_their_code(tmp_path):
    write(tmp_path, {
        "router/router.go": 'package router\nfunc Create() {\n\tg := gin.New()\n\torders := api.OrderAPI{DB: db}\n\tg.Group("/user").Use(auth.RequireAdmin).POST("", users.Create)\n\tg.Group("/").Use(auth.Require).POST("/order", orders.Create)\n'
                            '\tg.Match([]string{http.MethodGet, "HEAD"}, "/health", health)\n\tg.GET("version", version)\n}\n',
        "api/order.go": "package api\n\nfunc (a *OrderAPI) Create(c *gin.Context) {\n\ta.DB.Create(o)\n}\n", "database/order.go": "package database\n\nfunc (d *DB) Create(o Order) {}\n"})
    ways = {way.name: way for way in forge.adopt_ways.find(tmp_path)[1] if way.kind == "route"}
    assert set(ways) == {"POST /user", "POST /order", "GET /health", "HEAD /health", "GET /version"}
    assert ways["POST /order"].behind == "api/order.go:3"


def test_a_name_that_several_files_use_says_its_file(tmp_path):
    write(tmp_path, {"a/tasks.sql": "create table line (id int);", "go.mod": "module x\nrequire gorm.io/gorm v1", "b/m.go": 'package b\ntype Line struct {\n\tID uint `gorm:"x"`\n}', "c/m.go": 'package c\ntype Line struct {\n\tID uint `gorm:"x"`\n}', "main.go": "package main\nfunc main() {}"})
    assert {"table Line in b/m.go", "table Line in c/m.go"} <= set(names(tmp_path))


def test_what_only_shows_the_product_is_left_out_and_said(tmp_path):
    write(tmp_path, {"server.js": 'const app = express();\napp.get("/orders", list);', "examples/demo/server.js": 'const app = express();\napp.get("/demo", list);', "tests/server.test.js": 'app.get("/fake", x)'})
    _, ways, gaps = forge.adopt_ways.find(tmp_path)
    assert [way.name for way in ways] == ["GET /orders"]
    assert gaps == ["1 way in under examples left out: they show the product, they are not it."]


def test_what_cannot_be_read_is_said(tmp_path):
    write(tmp_path, {"config/routes.rb": RUBY, "ios/App.swift": "import SwiftUI\nstruct Home: View {}", "run.sh": 'case "$1" in\n  start) ;;\nesac'})
    _, ways, gaps = forge.adopt_ways.find(tmp_path)
    assert ways == []
    assert [gap.partition(" are ")[0] for gap in gaps] == ["Rails routes", "Screens of a native app", "Commands and jobs of a shell script", "No way in was found: start from what the README tells people to run or call."]


SHOP = {
    "app/api/checkout/route.ts": "export async function POST(req) { await stripe.paymentIntents.create(req) }",
    "app/api/orders/[id]/route.ts": "export async function GET() {}\nexport async function DELETE() { await db.order.delete() }",
    "app/api/login/route.ts": "export async function POST() {}", "app/api/register/route.ts": "export async function POST() {}",
    "app/api/help/route.ts": "export async function GET() {}", "app/api/help/[topic]/route.ts": "export async function GET() {}",
    "prisma/schema.prisma": "model Order {\n id Int @id\n}\nmodel OrderLine {\n id Int @id\n}\n",
    "tests/orders.test.ts": 'await fetch(`/api/orders/${id}`, { method: "DELETE" })\nfetch("/api/help/12")\nfetch("/api/help")'}


def survey(root, *args):
    return adopt(root, "survey", *args)


def test_areas_come_by_subject_and_the_riskiest_first(tmp_path):
    write(tmp_path, SHOP)
    code, found = survey(tmp_path)
    assert code == 0 and found["ways"] == 9 and found["kinds"] == {"route": 7, "table": 2}
    areas = {row["area"]: row for row in found["areas"]}
    assert set(areas) == {"orders", "sign-in", "help", "other"}
    assert areas["orders"]["ways"] == 4 and {"money", "data loss"} <= set(areas["orders"]["why"])
    assert [row["area"] for row in found["areas"]][0] == "orders" and areas["help"]["why"] == []
    assert "list" not in found


def test_a_way_in_says_why_a_break_would_hurt(tmp_path):
    write(tmp_path, SHOP)
    listed = {one["name"]: one for one in survey(tmp_path, "--all")[1]["list"]}
    assert listed["POST /api/checkout"]["why"] == ["money", "no test names it"]
    assert listed["DELETE /api/orders/[id]"]["why"] == ["money", "data loss"]
    assert listed["POST /api/login"]["why"] == ["sign-in", "no test names it"]
    assert listed["GET /api/help/[topic]"]["why"] == [] and listed["GET /api/help/[topic]"]["line"] == 1


def test_an_area_or_a_glob_lists_its_ways_in(tmp_path):
    write(tmp_path, SHOP)
    assert {one["name"] for one in survey(tmp_path, "--area", "sign-in")[1]["list"]} == {"POST /api/login", "POST /api/register"}
    assert {one["name"] for one in survey(tmp_path, "--covers", "/api/orders", "--covers", "table *")[1]["list"]} == {"GET /api/orders/[id]", "DELETE /api/orders/[id]", "table Order", "table OrderLine"}
    assert {one["name"] for one in survey(tmp_path, "--covers", "app/api/help/**")[1]["list"]} == {"GET /api/help", "GET /api/help/[topic]"}
    code, found = survey(tmp_path, "--area", "carts")
    assert code == 1 and "orders" in found["areas"] and not found["success"]


def test_files_that_change_often_say_so(tmp_path):
    write(tmp_path, SHOP)
    for command in (["init", "-q"], ["config", "user.email", "a@example.com"], ["config", "user.name", "A"]):
        git(tmp_path, *command)
    for number in range(6):
        write(tmp_path, {"app/api/help/route.ts": f"export async function GET() {{ return {number} }}"})
        commit(tmp_path)
    listed = {one["name"]: one for one in survey(tmp_path, "--all")[1]["list"]}
    assert listed["GET /api/help"]["why"] == ["app/api/help/route.ts changed 6 times in a year"]
    said = shown(tmp_path, "survey")
    assert "9 ways in: 7 routes, 2 tables" in said and "orders: 4 ways in  [" in said and "changed 6 times in a year" in said
