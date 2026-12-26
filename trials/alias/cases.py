PKG = '{"name": "shop", "dependencies": {"express": "4"}%s}'
SUB = "const express = require('express');\nconst app = express();\napp.get('/orders/:id', show);\nmodule.exports = app;\n"
SUBTS = "import express from 'express';\nconst app = express();\napp.get('/orders/:id', show);\nexport default app;\n"
ROUTER = "const router = require('express').Router();\nrouter.get('/orders/:id', show);\nmodule.exports = router;\n"
MAIN = "%sconst express = require('express');\nconst site = express();\nsite.use('/api', require('%s'));\nsite.listen(3000);\n"
MAINTS = "import express from 'express';\nimport shop from '%s';\nconst site = express();\nsite.use('/api', shop);\nsite.listen(3000);\n"
CASES = {
    "sub-app, relative": {"package.json": PKG % "", "lib/shop.js": SUB, "server.js": MAIN % ("", "./lib/shop")},
    "sub-app, tsconfig paths": {"package.json": PKG % "", "tsconfig.json": '{"compilerOptions": {"baseUrl": ".", "paths": {"@lib/*": ["lib/*"]}}}', "lib/shop.ts": SUBTS, "server.ts": MAINTS % "@lib/shop"},
    "sub-app, tsconfig baseUrl": {"package.json": PKG % "", "tsconfig.json": '{"compilerOptions": {"baseUrl": "src"}}', "src/lib/shop.ts": SUBTS, "src/server.ts": MAINTS % "lib/shop"},
    "sub-app, package imports": {"package.json": PKG % ', "imports": {"#lib/*": "./lib/*.js"}', "lib/shop.js": SUB, "server.js": MAIN % ("", "#lib/shop")},
    "sub-app, module-alias": {"package.json": PKG % ', "_moduleAliases": {"@lib": "lib"}', "lib/shop.js": SUB, "server.js": MAIN % ("require('module-alias/register');\n", "@lib/shop")},
    "router, module-alias": {"package.json": PKG % ', "_moduleAliases": {"@lib": "lib"}', "lib/shop.js": ROUTER, "server.js": MAIN % ("require('module-alias/register');\n", "@lib/shop")},
    "sub-app, babel resolver": {"package.json": PKG % "", ".babelrc": '{"plugins": [["module-resolver", {"alias": {"@lib": "./lib"}}]]}', "lib/shop.js": SUBTS, "server.js": MAINTS % "@lib/shop"},
    "sub-app, workspace package": {"package.json": '{"private": true, "workspaces": ["packages/*"]}', "packages/shop/package.json": '{"name": "@acme/shop", "main": "index.js", "dependencies": {"express": "4"}}', "packages/shop/index.js": SUB,
                                   "packages/site/package.json": '{"name": "@acme/site", "dependencies": {"express": "4", "@acme/shop": "*"}}', "packages/site/server.js": MAIN % ("", "@acme/shop")},
    "sub-app, workspace with exports": {"package.json": '{"private": true, "workspaces": ["packages/*"]}', "packages/shop/package.json": '{"name": "@acme/shop", "exports": {".": "./src/index.ts"}, "dependencies": {"express": "4"}}', "packages/shop/src/index.ts": SUBTS,
                                   "packages/site/package.json": '{"name": "@acme/site", "dependencies": {"express": "4", "@acme/shop": "workspace:*"}}', "packages/site/server.ts": MAINTS % "@acme/shop"},
    "python, flask sub-app by the package's name": {"pyproject.toml": '[project]\nname = "shop"\ndependencies = ["fastapi"]\n', "src/shop/orders.py": "from fastapi import FastAPI\napp = FastAPI()\n@app.get('/orders/{id}')\ndef show(id): ...\n",
                                   "src/shop/main.py": "from fastapi import FastAPI\nfrom shop.orders import app as orders\nsite = FastAPI()\nsite.mount('/api', orders)\n"},
}
