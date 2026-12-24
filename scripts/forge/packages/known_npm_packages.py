"""The most downloaded npm packages, to tell a well-known name from one that only looks like it.

NAMES holds the first 5,000 names without a scope, the most downloaded first, SCOPES the scopes with at least three packages among the
first 10,000, and SCOPED the 1,947 names with a scope among the first 5,000, each scope followed by its packages. The order is that of
npm-high-impact in December 2026 (https://github.com/wooorm/npm-high-impact, MIT, see NOTICE.md).
"""

NAMES = """
semver minimatch ansi-styles debug brace-expansion lru-cache commander ms string-width picomatch strip-ansi ansi-regex supports-color tslib chalk wrap-ansi emoji-regex
balanced-match type-fest ajv glob eslint-visitor-keys undici-types escape-string-regexp readable-stream react-is source-map which json-schema-traverse entities p-limit color-name
zod ignore color-convert safe-buffer typescript iconv-lite esbuild yallist glob-parent find-up isexe mime-db postcss path-key locate-path p-locate has-flag ws mime-types
signal-exit js-yaml nanoid magic-string yargs-parser agent-base yargs https-proxy-agent uuid string_decoder argparse isarray content-type cliui js-tokens cross-spawn
is-fullwidth-code-point whatwg-url shebang-regex picocolors undici webidl-conversions acorn shebang-command pnpm cookie hasown tr46 detect-libc path-to-regexp globals yaml json5
minipass resolve-from function-bind pretty-format source-map-js resolve fast-deep-equal convert-source-map tinyglobby es-module-lexer negotiator path-exists inherits fs-extra
estree-walker graceful-fs get-intrinsic es-errors fdir caniuse-lite has-symbols gopd estraverse chokidar node-fetch statuses escalade punycode is-stream strip-json-comments
get-stream readdirp es-define-property scheduler vite math-intrinsics electron-to-chromium get-proto dotenv call-bind-apply-helpers dunder-proto browserslist path-scurry
yocto-queue node-releases eslint-scope y18n onetime qs react jiti update-browserslist-db side-channel baseline-browser-mapping is-glob lightningcss camelcase buffer csstype
parse5 safer-buffer react-dom object-inspect jsesc http-errors side-channel-list once tinyexec execa jose base64-js call-bound encodeurl form-data object-assign aria-query
minimist has-tostringtag side-channel-weakmap accepts fast-uri require-from-string open is-number type-is side-channel-map depd keyv is-core-module content-disposition
finalhandler fill-range espree util-deprecate lightningcss-linux-x64-gnu get-caller-file ini universalify braces on-finished npm-run-path fresh send to-regex-range serve-static
es-set-tostringtag media-typer raw-body chai mime fast-json-stable-stringify human-signals rimraf ipaddr.js strip-bom micromatch whatwg-mimetype flatted gensync cookie-signature
is-wsl esutils fast-glob uri-js eslint imurmurhash http-proxy-agent pathe file-entry-cache body-parser ajv-formats eventemitter3 lodash flat-cache is-docker std-env ci-info bytes
express setprototypeof range-parser diff dom-accessibility-api callsites enhanced-resolve pako tough-cookie playwright-core esquery supports-preserve-symlinks-flag
require-directory concat-map path-parse tapable levn type-check esrecurse parse-json optionator natural-compare toidentifier fast-levenshtein strip-final-newline
merge-descriptors jsonfile prelude-ls import-fresh source-map-support vitest prettier is-plain-obj fastq es-object-atoms deep-is postcss-selector-parser acorn-jsx escape-html
mdn-data word-wrap tailwindcss tinyrainbow json-stable-stringify-without-jsonify reusify assertion-error make-dir normalize-path is-unicode-supported is-extglob etag ee-first
css-tree restore-cursor parent-module playwright cosmiconfig unpipe ansi-escapes obug asynckit combined-stream slash cli-cursor ieee754 delayed-stream clsx run-parallel domutils
parseurl is-arrayish kleur vary wrappy jest-worker lines-and-columns rolldown dequal queue-microtask domhandler proxy-addr expect-type merge2 sharp retry mkdirp tinybench saxes
fflate call-bind proxy-from-env dom-serializer get-tsconfig buffer-from define-lazy-prop rollup has-property-descriptors forwarded jsdom loose-envify doctrine tsconfig-paths
cjs-module-lexer gaxios define-data-property tldts-core json-parse-even-better-errors html-encoding-sniffer jest-util extend ts-api-utils tar-stream json-buffer data-urls
which-typed-array object-keys lodash.merge log-symbols esprima use-sync-external-store end-of-stream indent-string tldts d3-array define-properties chownr slice-ansi
domelementtype set-function-length core-util-is split2 anymatch is-regex p-try rxjs xmlchars xml-name-validator for-each schema-utils gcp-metadata w3c-xmlserializer
available-typed-arrays is-typed-array resolve-pkg-maps async htmlparser2 tsx env-paths decimal.js why-is-node-running possible-typed-array-names is-callable write-file-atomic
mimic-fn axios is-promise google-auth-library follow-redirects sprintf-js xtend merge-stream data-uri-to-buffer kind-of lucide-react hosted-git-info mute-stream ip-address
strip-indent deepmerge jackspeak get-east-asian-width safe-regex-test node-addon-api es-abstract foreground-child object.assign long is-generator-function ora sax d3-shape marked
google-logging-utils arg path-is-absolute prop-types error-ex is-symbol d3-path protobufjs is-date-object is-potential-custom-element-name fs.realpath process-nextick-args
xmlbuilder regexp.prototype.flags internal-slot jws lightningcss-linux-x64-musl cors string.prototype.trimend is-number-object is-bigint path-type is-shared-array-buffer
is-string internmap is-boolean-object which-boxed-primitive string.prototype.trimstart es-to-primitive typed-array-buffer string.prototype.trim set-function-name
typed-array-length functions-have-names is-array-buffer get-symbol-description function.prototype.name eventsource-parser typed-array-byte-offset array-buffer-byte-length pify bl
has-proto web-streams-polyfill unbox-primitive html-escaper is-weakref is-weakset pure-rand is-weakmap date-fns postgres-array arraybuffer.prototype.slice typed-array-byte-length
safe-array-concat package-json-from-dist clone hermes-estree css-select jest-regex-util postcss-value-parser is-map is-set which-collection pg-protocol is-negative-zero router
cli-spinners axe-core sisteransi hermes-parser ecdsa-sig-formatter data-view-byte-offset tar data-view-byte-length pump is-data-view stop-iteration-iterator which-builtin-type
figures data-view-buffer eslint-plugin-react-hooks micromark-util-symbol own-keys dayjs tmp typescript-eslint reflect.getprototypeof is-finalizationregistry is-async-function
terser jsonc-parser import-in-the-middle lz-string colorette d3-interpolate events safe-push-apply oxc-parser micromark-util-character confbox wsl-utils binary-extensions
async-function postgres-interval unist-util-visit postgres-date generator-function tiny-invariant fast-xml-parser pg-types d3-color hono pngjs unist-util-visit-parents globby
postgres-bytea buffer-crc32 istanbul-lib-instrument set-proto cli-width event-target-shim d3-format tailwind-merge minizlib unist-util-is cssesc abort-controller css-what
eastasianwidth symbol-tree siginfo node-domexception jest-message-util unist-util-stringify-position react-refresh eventsource lilconfig is-binary-path pirates d3-time
lodash.isplainobject is-interactive nopt set-cookie-parser micromark-util-types d3-timer acorn-walk pg-int8 dompurify vfile-message d3-time-format istanbul-lib-coverage pg
nth-check mimic-response d3-scale pg-connection-string micromark-util-sanitize-uri micromark-util-encode property-information strnum micromark-factory-space redent p-map bowser
abbrev is-plain-object vfile default-browser shell-quote istanbul-reports whatwg-encoding unicorn-magic express-rate-limit is-inside-container jest-diff object.values micromark
hookified character-entities d3-ease array-includes istanbul-lib-report mdast-util-from-markdown boolbase aria-hidden es-shim-unscopables array.prototype.flat destroy
react-remove-scroll array.prototype.flatmap pg-pool mdast-util-to-string pg-cloudflare zod-to-json-schema default-browser-id ast-types prompts character-entities-legacy
jest-matcher-utils run-applescript immer safe-stable-stringify fetch-blob bundle-name pkg-types archiver-utils json-schema-typed decamelize object.fromentries bignumber.js devlop
micromark-core-commonmark dedent micromark-util-chunked core-js zustand zwitch unified micromark-util-subtokenize micromark-factory-whitespace micromark-factory-destination
pgpass use-callback-ref use-sidecar formdata-polyfill ccount micromark-util-decode-numeric-character-reference micromark-util-html-tag-name reselect is-decimal lodash.isboolean
micromark-factory-title micromark-util-resolve-all micromark-util-normalize-identifier micromark-util-combine-extensions micromark-factory-label detect-node-es cssstyle
pkce-challenge is-alphanumerical react-remove-scroll-bar next jest-mock utils-merge leven process-warning is-alphabetical regenerator-runtime mdast-util-to-markdown
object.entries react-style-singleton chardet comma-separated-tokens decode-named-character-reference micromark-util-classify-character get-nonce object-hash setimmediate
axobject-query micromark-util-decode-string jwa string.prototype.matchall pino-abstract-transport es-toolkit bail is-obj mdast-util-to-hast is-path-inside unplugin json-schema
ansi-colors lodash.camelcase unist-util-position web-vitals test-exclude longest-streak real-require proc-log methods neo-async class-variance-authority css.escape
space-separated-tokens has-bigints jest-haste-map remark-parse magicast jsx-ast-utils unrs-resolver lie is-hexadecimal hast-util-whitespace globalthis json-bigint tar-fs bidi-js
require-in-the-middle expect styled-jsx mdast-util-phrasing parse-entities bluebird node-int64 trough babel-plugin-polyfill-corejs3 character-reference-invalid
character-entities-html4 socks jest-validate eslint-plugin-react sonic-boom eslint-import-resolver-node eslint-module-utils webpack-sources micromark-extension-gfm-table
immediate type-detect napi-postinstall jsonwebtoken style-to-object ajv-keywords markdown-table stringify-entities file-type micromark-extension-gfm-autolink-literal trim-lines
progress eslint-plugin-import pkg-dir zod-validation-error lodash.isstring pino autoprefixer lodash.once dot-prop normalize-package-data react-router mdast-util-gfm-table
inline-style-parser es-iterator-helpers crc-32 extend-shallow mdast-util-find-and-replace mdast-util-gfm-task-list-item node-gyp-build regjsparser color-string
mdast-util-gfm-strikethrough bn.js istanbul-lib-source-maps watchpack babel-plugin-istanbul micromark-extension-gfm-strikethrough micromark-extension-gfm-footnote p-retry
mdast-util-gfm-autolink-literal lodash.isnumber path-expression-matcher mdast-util-gfm micromark-extension-gfm-task-list-item module-details-from-path fs-constants any-promise
deep-eql micromark-extension-gfm array.prototype.tosorted micromark-extension-gfm-tagfilter rfdc loupe check-error pathval remark-gfm b4a lodash.isinteger
array.prototype.findlast defaults fast-xml-builder object.groupby stylis smart-buffer bare-events fast-check exsolve lodash.includes mimic-function lodash.debounce
decompress-response array-union core-js-compat graphql mdast-util-gfm-footnote jszip string.prototype.repeat array.prototype.findlastindex array-flatten remark-rehype yoctocolors
compress-commons zip-stream webpack validate-npm-package-name set-blocking babel-plugin-jest-hoist babel-preset-jest framer-motion streamx stack-utils char-regex archiver tinyspy
fraction.js fast-safe-stringify mz wcwidth spdx-expression-parse crc32-stream p-timeout babel-jest tree-kill pino-std-serializers yauzl path-browserify package-manager-detector
fast-fifo lodash-es fast-wrap-ansi thenify-all cli-truncate smol-toml jest-environment-node color string-length defu get-package-type cac estree-util-is-identifier-name
http-cache-semantics thenify webpack-virtual-modules is-buffer mdast-util-mdx-jsx nwsapi rrweb-cssom fast-string-truncated-width jest-get-type bser remark-stringify ufo
text-decoder pretty-ms on-headers require-main-filename mrmime xml-naming jest-snapshot redux tinypool isobject regexpu-core which-module mdast-util-mdxjs-esm tagged-tag
fast-string-width jest-watcher json-schema-to-ts jest-resolve is-extendable eslint-config-prettier reflect-metadata wordwrap dir-glob mdast-util-mdx-expression fast-equals
regenerate-unicode-properties socks-proxy-agent effect arrify escodegen victory-vendor parse-ms jest-config language-subtag-registry motion-dom loader-utils postcss-load-config
recharts cookie-es decimal.js-light ast-types-flow react-hook-form eslint-plugin-jsx-a11y damerau-levenshtein make-error hast-util-to-jsx-runtime consola
babel-plugin-polyfill-regenerator language-tags requires-port oxc-resolver motion-utils node-exports-info spdx-license-ids eslint-import-resolver-typescript regenerate
unicode-match-property-value-ecmascript jest-leak-detector process xml2js atomic-sleep minimalistic-assert asap resolve-cwd readdir-glob jest-each compression chrome-trace-event
jest-runner import-local html-entities min-indent unicode-property-aliases-ecmascript ansis es-abstract-get recast normalize-url is-document.all dotenv-expand empathic
detect-newline standardwebhooks ret babel-plugin-polyfill-corejs2 powershell-utils jest-changed-files jest-resolve-dependencies pend lazystream unicode-match-property-ecmascript
jest-docblock secure-json-parse string.prototype.includes react-redux deep-extend emittery jest-runtime compressible events-universal v8-to-istanbul
unicode-canonical-property-names-ecmascript client-only sucrase ejs big-integer pdfjs-dist synckit uglify-js environment style-to-js jest-circus jest-cli iceberg-js
node-gyp-build-optional-packages regjsgen retry-request react-markdown fast-sha256 preact d3-dispatch read-pkg quick-lru sirv ast-v8-to-istanbul is-bun-module jest ts-node
through2 immutable luxon ts-algebra co exponential-backoff clean-stack import-meta-resolve pluralize duplexify babel-preset-current-node-syntax log-update tmpl react-router-dom
walker handlebars inquirer bare-path glob-to-regexp openai rc msgpackr d3-selection supports-hyperlinks d3-geo serialize-javascript yn sonner serialize-error he through p-queue
bare-fs highlight.js msgpackr-extract listr2 ts-interface-checker commondir makeerror html-url-attributes collect-v8-coverage miniflare memoize-one dom-helpers bare-stream
diff-sequences d3-drag ts-dedent d3-zoom terser-webpack-plugin workerd node-forge is-arguments find-cache-dir hoist-non-react-statics d3-transition ohash is-generator-fn
widest-line html-void-elements w3c-keyname util stream-shift totalist node-gyp cssom string-argv define-property robust-predicates resolve.exports uint8array-extras
react-transition-group devtools-protocol lodash.uniq teeny-request lower-case memfs token-types bare-url svgo oxlint inflight react-day-picker redux-thunk strtok3 anynum
layout-base hastscript v8-compile-cache-lib tunnel-agent husky lowercase-keys cross-fetch lodash.isequal acorn-import-attributes hast-util-parse-selector tweetnacl
proper-lockfile spdx-correct vite-node nan stdin-discarder async-retry got cose-base no-case moment mitt postcss-import hashery stable-hash validate-npm-package-license run-async
teex url-parse lodash.defaults linkify-it gtoken tw-animate-css read-cache denque promise drizzle-orm postcss-nested change-case p-cancelable is-in-ssh cacheable lodash.memoize
universal-user-agent is-unsafe cli-table3 ssri psl p-finally enquirer fb-watchman duplexer2 citty classnames querystringify wrangler uc.micro d3-delaunay prismjs perfect-debounce
cacheable-request astral-regex qified loader-runner aggregate-error unenv meow text-table npm-package-arg dlv turbo responselike node-abi invariant eslint-config-next
ua-parser-js before-after-hook cli-boxes ai thread-stream graphemer katex performance-now dot-case delaunator dateformat cacache mkdirp-classic bplist-parser ioredis
libphonenumber-js proto3-json-serializer at-least-node ts-morph babel-plugin-macros cmdk csso sass camelcase-css component-emitter js-cookie fast-diff concat-stream google-gax
hast-util-to-html streamsearch underscore interpret busboy is-node-process rou3 jest-pnp-resolver postcss-js parse5-htmlparser2-tree-adapter unzipper mlly didyoumean fd-slicer
is-regexp qrcode giget tabbable jake big.js pretty-bytes punycode.js drizzle-kit prosemirror-view is-typedarray vfile-location d3-hierarchy is-windows h3 form-data-encoder
hast-util-from-parse5 filelist websocket-driver create-require cacheable-lookup http2-wrapper lodash.escaperegexp youch walk-up-path lint-staged web-namespaces seroval
is-reference shiki code-block-writer yoctocolors-cjs simple-swizzle markdown-it base64-arraybuffer joycon rc9 destr orderedmap error-stack-parser d3-quadtree read-pkg-up
faye-websocket error-stack-parser-es dijkstrajs d3-force http-parser-js redis-errors prosemirror-keymap vscode-languageserver-types lodash.clonedeep agentkeepalive traverse
prosemirror-state mdurl typedarray rope-sequence nodemailer rechoir d3-scale-chromatic stringify-object stackframe c12 map-obj crypto-random-string websocket-extensions postgres
spdx-exceptions whatwg-fetch rw image-size socket.io-parser simple-get three prosemirror-gapcursor stack-trace toml youch-core seroval-plugins prosemirror-tables
prosemirror-transform prosemirror-history lodash.groupby unique-string boxen file-uri-to-path fsevents iterator.prototype idb fast-copy camel-case on-exit-leak-free exit motion
vscode-jsonrpc react-fast-compare happy-dom deep-equal bindings outvariant quick-format-unescaped make-fetch-happen multipasta simple-concat humanize-ms object-is minipass-fetch
eslint-plugin-prettier d3-dsv pvutils storybook srvx validator is-descriptor cheerio stubs stream-events i18next err-code lodash.flatten winston fecha cross-env
is-installed-globally pvtsutils resolve-alpn css-loader asn1js pino-pretty plist get-port mri param-case linkifyjs detect-node vscode-uri winston-transport asn1.js
json-stringify-safe fastest-levenshtein logform flat next-themes d3-brush deepmerge-ts engine.io-parser d3-axis oniguruma-to-es strip-literal d3-random hookable help-me crossws
regex prosemirror-schema-list global-prefix hast-util-raw proto-list msw regex-recursion valibot d3-polygon server-only d3 formidable d3-contour promise-retry stacktrace-parser
tunnel node-fetch-native safe-regex2 redis-parser hast-util-to-parse5 parse5-parser-stream detect-indent snake-case stripe bun-types lodash.isfunction regex-utilities triple-beam
get-uri cluster-key-slot puppeteer-core fs-monkey asn1 verkit atomically pdf-lib aws4 d3-chord degenerator quansync lodash.difference common-tags d3-fetch ts-jest lodash.union
minipass-collect cron-parser prettier-linter-helpers react-docgen loglevel basic-ftp postcss-modules-extract-imports kuler pac-proxy-agent strict-event-emitter global-modules
headers-polyfill one-time npm-normalize-package-bin superagent duplexer enabled fs-minipass postcss-modules-local-by-default fast-decode-uri-component text-hex
node-abort-controller knip copy-anything postcss-modules-scope pac-resolver blake3-wasm acorn-import-phases fn.name icss-utils netmask debounce http-proxy decode-uri-component
pascal-case joi defer-to-connect minipass-flush selderee isbot oniguruma-parser html-to-text vaul react-resizable-panels global-directory leac proxy-agent metro-source-map
metro-runtime ansi-align oxfmt terminal-link clone-deep parseley shallow-clone react-docgen-typescript metro-symbolicate github-from-package rehype-raw peberminta find-my-way
minipass-pipeline kysely unbash chromium-bidi intl-messageformat fast-querystring globrex adm-zip eslint-plugin-react-refresh jest-environment-jsdom registry-auth-token fast-csv
metro-config buffers connect fd-package-json expand-template ob1 lodash.isnil metro chainsaw prebuild-install vscode-languageserver-protocol jsonpointer napi-build-utils
metro-cache stream-buffers http-proxy-middleware fstream multer bs-logger metro-transform-plugins metro-resolver metro-core jsbn emojis-list binary minipass-sized
lodash.isundefined js-base64 metro-minify-terser brotli metro-cache-key lodash.throttle metro-file-map metro-transform-worker encoding isomorphic-ws d3-sankey
postcss-modules-values typedarray-to-buffer vitefu metro-babel-transformer flow-parser launch-editor forwarded-parse buffer-indexof-polyfill astring urlpattern-polyfill devalue
embla-carousel cookiejar colors randombytes url builtin-modules stream-browserify csv-parse unique-slug unique-filename formdata-node systeminformation nypm
embla-carousel-reactive-utils exceljs xdg-basedir throttleit isbinaryfile cytoscape concurrently query-string raf slugify ajv-draft-04 url-join hash.js points-on-curve
buffer-image-size fastify-plugin babel-loader cheerio-select radix-ui webpack-dev-middleware toad-cache github-slugger rettime append-field fast-json-stringify throat
vscode-languageserver-textdocument node-emoji ofetch bcrypt-pbkdf domexception tsconfck uncrypto table input-otp css-line-break roughjs compare-versions basic-auth
embla-carousel-react upath mermaid index-to-position style-loader swr functional-red-black-tree debounce-fn os-tmpdir oauth4webapi sha.js until-async typed-query-selector
conventional-commits-parser unstorage jsonparse text-segmentation micromark-util-edit-map babel-plugin-syntax-hermes-parser react-i18next needle extract-zip hast-util-to-text
posthog-js fontkit exit-x formatly crypto-js nullthrows supertest cytoscape-cose-bilkent dagre-d3-es load-json-file utrie is-what hast-util-is-element crelt extsprintf to-buffer
points-on-path acorn-globals colord is-network-error unist-util-remove-position khroma lodash.sortby create-jest abab pidtree is-url conf react-smooth clone-response temp-dir
object-treeify registry-url query-selector-shadow-dom hachure-fill vite-tsconfig-paths mustache meshoptimizer xml gzip-size recharts-scale webpack-merge is-property papaparse
fork-ts-checker-webpack-plugin config-chain vue prisma html2canvas modern-tar babel-dead-code-elimination moment-timezone engine.io configstore chrome-launcher
webdriver-bidi-protocol socket.io generate-function openid-client mysql2 jwt-decode html-parse-stringify clean-css url-template is-module safe-regex lighthouse-logger tsyringe
hast-util-sanitize mnemonist void-elements cn filter-obj json-parse-better-errors openapi-types color-support path-data-parser normalize-range classcat cytoscape-fcose
comment-json yaml-ast-parser anser prosemirror-inputrules es6-error external-editor prosemirror-model googleapis-common warning local-pkg md5 light-my-request quickselect
minimizer-webpack-plugin bplist-creator socket.io-adapter regexp-tree html-minifier-terser engine.io-client xcode camelcase-keys buffer-equal-constant-time jpeg-js
conventional-changelog-angular bare-os es6-promise iterare named-placeholders array-timsort obliterator rehype-sanitize xdg-app-paths iron-webcrypto limiter encoding-sniffer
xpath crypt charenc npm dset des.js cssnano untildify helmet find-root oxlint-tsgolint uid semver-compare svg-parser is-ci lightningcss-linux-arm64-gnu core-js-pure
postcss-safe-parser aws-ssl-profiles selfsigned opener use-isomorphic-layout-effect json-schema-ref-resolver fastify postcss-calc obuf hast-util-from-html queue verror
remove-trailing-separator jwks-rsa react-reconciler envinfo repeat-string proxy-agent-negotiate import-lazy thingies assert-plus wildcard dezalgo camelize avvio graphql-tag
yocto-spinner react-devtools-core lru.min http-signature dependency-graph simple-update-notifier tree-dump json-with-bigint postcss-discard-empty date-fns-jalali abstract-logging
aproba postcss-loader vlq map-cache react-native split-on-first flow-estree hyperdyperid posthog-node earcut unicode-trie isstream strict-uri-encode async-lock
postcss-discard-comments fault xmlhttprequest-ssl lowlight unist-util-find-after redis bson postcss-merge-rules sshpk marky ssh2 style-mod browserify-zlib fuzzysort dashdash
simple-plist prosemirror-commands jspdf postcss-merge-longhand assert postcss-minify-params postcss-normalize-whitespace postcss-minify-font-values postcss-colormin
postcss-normalize-url getpass postcss-unique-selectors postcss-minify-gradients postcss-reduce-transforms postcss-minify-selectors lodash.get postcss-discard-overridden mongodb
socket.io-client svg-pathdata postcss-discard-duplicates cpu-features npmlog elkjs css-to-react-native relateurl is-retry-allowed find-up-simple stylehacks estree-util-visit
fast-png hash-base expand-tilde auto-bind cssnano-preset-default iobuffer postcss-normalize-display-values postcss-normalize-timing-functions postcss-normalize-unicode
is-accessor-descriptor postcss-normalize-positions postcss-normalize-charset shallowequal postcss-reduce-initial postcss-normalize-repeat-style fbjs lru-memoizer
postcss-ordered-values micromark-extension-mdx-jsx postcss-convert-values aws-sign2 gauge lodash.isarguments are-we-there-yet micromark-util-events-to-acorn
micromark-factory-mdx-expression postcss-svgo nanostores load-esm prosemirror-changeset common-ancestor-path to-fast-properties glob-to-regex.js css-color-keywords caniuse-api
stackblur-canvas stubborn-fs npm-pick-manifest buildcheck js-levenshtein canvg tailwindcss-animate tempy unicode-properties better-call getenv dataloader compute-scroll-into-view
matcher homedir-polyfill kdbush conventional-changelog-conventionalcommits ansi-html-community symbol-observable unist-util-position-from-estree rgbcolor webpack-dev-server
postcss-normalize-string has-values is-data-descriptor get-own-enumerable-property-symbols call-me-maybe global-agent react-error-boundary file-selector when-exit mdast-util-mdx
better-auth dns-packet react-dropzone lodash.truncate pbf superjson fuse.js bcryptjs ignore-walk jsep has-value parse-passwd tsscmp tsutils potpack micromark-extension-mdxjs-esm
resize-observer-polyfill postal-mime klona lodash.snakecase cssnano-utils css-declaration-sorter npm-packlist trim-newlines xxhash-wasm jsprim eventemitter2
micromark-extension-mdx-expression micromark-extension-mdx-md micromark-extension-mdxjs sass-loader upper-case mini-css-extract-plugin npm-install-checks format muggle-string
vscode-languageserver flow-enums-runtime jsc-safe-url connect-history-api-fallback sort-keys batch remark-mdx npm-bundled thunky micromark-extension-math fast-content-type-parse
eslint-utils for-in pkijs json-stable-stringify serve-index tinycolor2 p-event comment-parser set-value editorconfig pdfkit emoji-regex-xs escape-goat
mongodb-connection-string-url deprecation multicast-dns caseless collapse-white-space attr-accept get-own-enumerable-keys es-get-iterator tinyqueue p-defer re2js jsonify
swagger-ui-dist remend hyphenate-style-name forever-agent chevrotain goober console-control-strings jju lib0 convert-hrtime shimmer sanitize-html expo-constants global-dirs
wide-align xmlbuilder2 base64id portfinder os-paths type morgan html-tags adler-32 time-span node-mock-http babel-preset-expo resend openapi-typescript async-mutex shadcn randexp
turndown xdg-portable partial-json openapi-typescript-helpers class-transformer select-hose babel-plugin-react-compiler spdy fbjs-css-vars js-beautify has-unicode spdy-transport
yoga-layout pprof-format bytestreamjs has filesize class-validator jsonpath-plus flatbuffers parse-srcset expo-modules-autolinking ulid address tsconfig-paths-webpack-plugin
html-webpack-plugin upper-case-first bcp-47-match get-port-please remeda get-value openapi3-ts roarr get-stdin chart.js birpc querystring json-stringify-pretty-compact
unbzip2-stream errno hpack.js jquery typebox delegates esbuild-register wbuf array-back tiny-warning expo-asset better-sqlite3 nice-try elliptic expo-file-system expo
uri-js-replace yjs is-absolute ip-regex expo-modules-core load-tsconfig react-native-safe-area-context graphql-ws openapi-fetch react-stately expo-font hermes-compiler arr-union
boolean acorn-loose bonjour-service source-map-loader piscina ecc-jsbn babel-plugin-transform-flow-enums constant-case aws4fetch mammoth ts-loader codepage renderkid pretty-error
ssf react-aria lop linebreak babel-plugin-react-native-web cfb duck is-relative frac yup emojilib sql-escaper gl-matrix is-unc-path resolve-workspace-root onnxruntime-common
tinyclip resolve-dir option eslint-plugin-jest pacote markdown-extensions has-ansi croner is-nan heap-js dingbat-to-unicode eslint-import-context cookie-parser
protocol-buffers-schema sentence-case next-tick ramda codemirror inline-style-prefixer nodemon isomorphic.js idb-keyval eciesjs strip-bom-string expo-keep-awake pixelmatch d
esm-env unicode-emoji-modifier-base css-in-js-utils dom-converter expo-server header-case estree-util-attach-comments stream-chain mdast-util-math minimalistic-crypto-utils
generic-pool path-case memory-pager import-from npm-registry-fetch sparse-bitfield swap-case toposort change-case-all hast-util-to-estree unc-path-regex jsdoc-type-pratt-parser
brorand js-md4 handle-thing filenamify sockjs touch ignore-by-default http-deceiver node-html-parser estree-util-build-jsx parse-png lodash.mergewith pkg-up stable-hash-x
neotraverse is-npm hmac-drbg es6-symbol es5-ext dfa minimist-options utila assign-symbols ox skin-tone bottleneck base-x title-case word array-ify pumpify webpack-bundle-analyzer
estree-util-to-js split react-native-screens cli-progress puppeteer sanitize-filename filename-reserved-regex lan-network pstree.remy colorjs.io path-root path-root-regex
is-electron path-is-inside es6-iterator atob cipher-base compare-func arr-diff arch wmf stream-json warn-once utility-types react-native-is-edge-to-edge capital-case
scroll-into-view-if-needed nx utf8-byte-length copy-webpack-plugin qrcode.react bcp-47 xml-js ultrahtml httpxy confusing-browser-globals sade firebase libmime truncate-utf8-bytes
preact-render-to-string decamelize-keys resolve-protobuf-schema copy-to-clipboard typical toggle-selection hls.js isomorphic-fetch quickjs-wasi restructure section-matter
remove-accents gray-matter temp ripemd160 date-fns-tz find-versions xlsx react-native-reanimated semver-regex hard-rejection sourcemap-codec package-json mocha async-sema
oauth-sign cross-inspect lightningcss-linux-arm64-musl sentry prr use-latest-callback chalk-template property-expr react-freeze undefsafe seek-bzip pupa simple-git firebase-admin
tdigest ts-toolbelt common-path-prefix estree-util-scope parse-filepath workerpool styled-components JSONStream semver-diff recma-stringify alien-signals webpack-node-externals
ext hpagent stackback split-string esast-util-from-js agent-cli-detector monaco-editor react-native-gesture-handler recma-build-jsx launder rehype-recma esast-util-from-estree
recma-parse less del web-push recma-jsx flru hast-util-from-dom esniff stylelint seedrandom create-hash sigstore bullmq pbkdf2 polished react-native-worklets bintrees
prettier-plugin-tailwindcss tuf-js known-css-properties dd-trace exit-hook varint q fetchdts refractor history har-validator postcss-media-query-parser scule web-worker stat-mode
event-emitter expo-linking murmurhash-js promise-inflight fast-redact opentracing smob bundle-require regexpp react-native-svg pinkie remark-math hasha findup-sync
throttle-debounce pinkie-promise har-schema libqp railroad-diagrams fake-indexeddb discontinuous-range request dockerode encoding-japanese sync-fetch yarn workbox-core vue-demi
dc-polyfill bare-buffer multitars crypto-browserify fast-json-patch html-to-image csv-stringify sinon micromark-extension-directive fetch-nodeshim nearley pdf-parse byline
vue-router bs58 wait-on cli-highlight docker-modem toqr expo-status-bar array-unique eslint-plugin-unused-imports source-map-resolve svg-tags is-path-cwd stream-http
dnssd-advertise react-textarea-autosize rehype-stringify webpack-cli googleapis expo-modules-jsi cosmiconfig-typescript-loader workbox-strategies git-raw-commits request-light
browserify-sign workbox-routing chromium-edge-launcher split-ca builtins tsup p-filter typedarray.prototype.slice strip-comments nlcst-to-string function-timeout probe-image-size
electron mdast-util-definitions styleq strip-eof js-tiktoken latest-version detect-port harmony-reflect constants-browserify abitype use-latest parse-svg-path platform
unplugin-utils parse-asn1 diff-match-patch isows workbox-build async-exit-hook workbox-cacheable-response retext-smartypants tmp-promise lodash.startcase union-value
expand-brackets md5.js sponge-case workbox-precaching libbase64 unfetch mathml-tag-names solid-js use-composed-ref super-regex workbox-google-analytics astro docker-compose
eslint-plugin-storybook buffer-xor miller-rabin domain-browser workbox-background-sync workbox-broadcast-update db0 browserify-aes jmespath micromark-extension-frontmatter
object.pick workbox-window hast-util-from-html-isomorphic console-browserify pseudomap jest-junit workbox-expiration create-hmac async-limiter builtin-status-codes
vue-component-type-helpers png-js jest-watch-typeahead webcrypto-core fontkitten read-package-up topojson-client standard-navigation parse-node-version file-loader
prosemirror-markdown is-builtin-module workbox-range-requests standard-as-callback workbox-streams unpdf expo-router os-browserify zen-observable workbox-sw expo-secure-store
react-test-renderer extglob testcontainers docx mdast-util-frontmatter ast-kit is-in-ci archy graphql-request lodash.flattendeep regenerator-transform flattie react-use-measure
globjoin workbox-navigation-preload axios-retry meriyah stack-generator strip-dirs read-cmd-shim marked-terminal its-fine diffie-hellman leaflet zeptomatch properties-reader
sumchecker bufferutil unixify temporal-spec is-upper-case https-browserify expo-application vm-browserify get-func-name hast-util-to-string meros shelljs react-draggable
normalize-svg-path querystring-es3 streamdown os-homedir rehype-harden builder-util-runtime rollup-plugin-visualizer rehype-katex grammex workbox-recipes public-encrypt
browserify-des lower-case-first tty-browserify react-select browserify-cipher canvas tarn create-ecdh css-functions-list vue-eslint-parser better-result svg-arc-to-cubic-bezier
lightningcss-darwin-arm64 expo-splash-screen eta react-lifecycles-compat rehype-parse graphmatch text-extensions is-yarn-global browser-stdout react-icons cmd-shim maplibre-gl
mixin-deep apache-arrow sort-keys-length resolve-url-loader merge-options echarts kolorist ext-list chromatic semifies postcss-nesting acorn-import-assertions uqr is-lower-case
sass-embedded piccolore source-map-url has-yarn tiny-async-pool unctx abs-svg-path react-native-web detect-file stubborn-utils tiny-emitter moo localforage is-lambda fontace
postcss-scss update-notifier supercluster adjust-sourcemap-loader dargs lodash.kebabcase browserify-rsa bin-links ext-name stylelint-config-recommended zrender expo-glass-effect
urix use-intl number-is-nan expo-manifests jotai eslint-compat-utils regex-parser is-stream-ended es-array-method-boxes-properly stacktrace-gps stacktrace-js
expo-updates-interface async-listen expo-web-browser make-asynchronous cookies expo-json-utils columnify stable conventional-commits-filter case-sensitive-paths-webpack-plugin
sqlstring eslint-plugin-testing-library lottie-web aws-sdk passport ts-log tlds sync-child-process react-pdf state-local resolve-url sync-message-port to-object-path
typed-rest-client infer-owner lit-html fontfaceobserver lit remark make-event-props make-cancellable-promise pe-library resedit is-absolute-url cachedir svelte hyphen
mdast-util-newline-to-break zimmerframe file-saver randomfill satteri jsonc-eslint-parser prepend-http for-own memory-fs source-list-map code-point-at lodash.uniqby remark-breaks
unset-value tiny-case base64url eslint-plugin-import-x eslint-plugin-n ssh-remote-port-forward linkedom object.getownpropertydescriptors expo-notifications is-text-path keygrip
conventional-changelog-writer browser-process-hrtime arr-flatten corepack esrap focus-trap ts-pattern base-64 passport-strategy web-tree-sitter posix-character-classes rbush
postcss-resolve-nested-selector from2 viem yargs-unparser ink read-package-json-fast webrtc-adapter css-minimizer-webpack-plugin pause direction convert-to-spaces langsmith
react-native-drawer-layout string.prototype.codepointat human-id next-intl natural-compare-lite koa merge-refs pascalcase ky eslint-plugin-unicorn vue-tsc v8-compile-cache ocache
map-visit http-status-codes regex-not onnxruntime-node esm requireindex hsl-to-hex read-yaml-file media-engine semver-truncate lefthook to-regex sass-embedded-linux-x64
hast-util-has-property structured-headers dependency-cruiser fastdom y-protocols spark-md5 use-debounce code-excerpt fromentries lit-element cron postcss-custom-media raf-schd
superstruct nise find-yarn-workspace-root expo-crypto lightningcss-win32-x64-msvc bmp-js strictdom cache-base app-builder-lib nostics patch-console opencollective-postinstall
repeat-element third-party-web hsl-to-rgb-for-reals timers-browserify builder-util remove-trailing-spaces object-visit outdent pino-http twilio collection-visit lunr
istanbul-lib-hook append-transform mdast-util-directive nyc class-utils utf-8-validate google-protobuf env-runner react-syntax-highlighter qrcode-generator canvas-confetti
natural-orderby promise-limit babel-runtime safe-json-stringify is-utf8 swc-loader expo-image-loader serve-handler usehooks-ts universal-github-app-jwt yuku-parser fragment-cache
just-diff icu-minify use array-differ mini-svg-data-uri better-opn locate-character koa-compose array-uniq postcss-custom-properties algoliasearch json-to-pretty-yaml nanomatch
just-extend lexical lazy-val po-parser snapdragon errx badgin klaw-sync stream-combiner copy-descriptor object-copy static-extend dmg-builder nitro stream-parser memorystream
next-intl-swc-plugin-extractor js-md5 next-auth remark-frontmatter http-server snapdragon-node suspend-react eslint-plugin-vue http-assert parse-conflict-json typed-emitter
oidc-token-hash p-throttle electron-publish react-colorful mongoose release-zalgo ts-essentials spawn-wrap i18next-browser-languagedetector unimport am-i-vibing just-diff-apply
sift process-on-spawn mailparser supabase lodash.isobject date-format byte-counter electron-builder postcss-color-functional-notation postcss-selector-not postcss-preset-env
fuzzy expo-dev-launcher uhyphen streamroller postcss-pseudo-class-any-link postcss-attribute-case-insensitive w3c-hr-time nf3 identity-obj-proxy package-hash oxc-transform refa
postcss-logical command-line-args caching-transform peek-readable postcss-focus-visible es6-weak-map ip find-replace postcss-overflow-shorthand p-reduce scslre
postcss-dir-pseudo-class postcss-lab-function regexp-ast-analysis default-gateway postcss-double-position-gradients replace-ext postcss-focus-within vite-plugin-svgr tippy.js
xml-crypto secure-compare postcss-custom-selectors node-stream-zip p-is-promise istanbul-lib-processinfo json-stringify-nice expo-image-picker util.promisify farmhash-modern
kareem unifont wasm-feature-detect snapdragon-util postcss-color-hex-alpha javascript-natural-sort multimatch sitemap constructs oauth nock react-native-webview ncp xstate jsbi
mpath wordwrapjs clipboardy union ansicolors stylelint-config-standard postcss-gap-properties corser node-preload ajv-errors expo-dev-menu-interface promise-call-limit
ts-invariant acorn-jsx-walk satori array-find-index inspect-with-kind eslint-plugin-playwright postcss-color-rebeccapurple log4js react-window postcss-replace-overflow-wrap gsap
lefthook-linux-x64 base parse-cache-control expo-dev-menu mquery process-ancestry livekit-client robots-parser optimism svix react-number-format cssdb pause-stream
react-easy-router postcss-page-break nuqs sql-formatter bcrypt mem postcss-image-set-function urijs prom-client default-require-extensions zone.js patch-package css-has-pseudo
parse-css-color postcss-place css-blank-pseudo isomorphic-dompurify css-prefers-color-scheme grapheme-splitter temporal-polyfill expo-dev-client eslint-plugin-simple-import-sort
hex-rgb jsonschema postcss-font-variant expo-system-ui es6-promisify map-stream lru_map qrcode-terminal onnxruntime-web rc-util table-layout expo-haptics eslint-plugin-jsdoc
redeyed css-background-parser jest-serializer compare-version lmdb prosemirror-collab eslint-plugin-es-x quill esbuild-wasm less-loader css-box-shadow unconfig-core mediabunny
electron-builder-squirrel-windows promise-all-reject-late prosemirror-dropcursor random-bytes vinyl expo-eas-client uid-safe zen-observable-ts cardinal
vscode-json-languageservice postcss-values-parser lodash.upperfirst react-email sdp-transform tedious scmp ordered-binary highlightjs-vue jscodeshift radix3 hast-util-embedded
lighthouse command-line-usage url-parse-lax expo-updates min-document draco3d term-size global tcp-port-used eslint-plugin-promise bootstrap foreach de-indent vscode-nls
generic-names fetch-retry xss event-stream tunnel-rat map-or-similar resolve-pathname lazy-cache reserved-identifiers pony-cause js-sha256 csp_evaluator prosemirror-menu
webpack-hot-middleware proggy notifications-node-client hast-util-is-body-ok-link libsodium vite-plugin-pwa pinia array.prototype.reduce which-command weak-lru-cache protocols
unhead lighthouse-stack-packs hast-util-minify-whitespace postcss-opacity-percentage prosemirror-trailing-node delay libsodium-wrappers expo-structured-headers
prism-react-renderer expo-build-properties read path graphql-config memoizerific react-leaflet expo-image electron-winstaller argue-cli from lightningcss-darwin-x64 aws-cdk
parse5-sax-parser babel-plugin-transform-typescript-metadata fnv1a-64 readable-web-to-node-stream three-mesh-bvh evp_bytestokey app-root-path ansi-html aws-cdk-lib
babel-plugin-const-enum executable hast-util-phrasing tsdown btoa expo-symbols http-link-header tsrs tinyps command-exists cypress valid-url estree-util-value-to-estree
parse5-html-rewriting-stream system-architecture typeorm expo-device react-resizable tldts-icann tailwind-variants jest-jasmine2 jsqr expo-clipboard speakingurl cssfilter
value-equal css-box-model inflection parse-statements wonka js-library-detector module-alias vscode-css-languageservice quickjs-emscripten-core postcss-clamp are-docs-informative
value-or-promise mutation-testing-metrics image-ssim colorspace yuku-core country-flag-icons vscode-html-languageservice seq-queue remark-directive angular-html-parser
fast-text-encoding node-cron pptxgenjs parse-path parse-imports-exports native-duplexpair tiny-typed-emitter css-selector-parser weapon-regex memoizee dnd-core duplexer3 https
propagate quill-delta chat eslint-config-airbnb-base rfc4648 uvu typed-inject is-directory react-aria-components parse-url bippy caller-path timers-ext is-finite babel-core
parchment string-env-interpolation yuku-ast klaw which-pm-runs electron-updater url-loader promise-worker-transferable expo-modules-macros native-run knex tildify p-each-series
gonzales-pe react-intersection-observer stylelint-scss ent terminal-size babel-plugin-dynamic-import-node react-dnd sdp proxy-compare omggif yazl react-datepicker
rollup-pluginutils request-progress node-rsa speedline-core lru-queue typanion untyped clipanion git-url-parse better-path-resolve should jsonlines zlibjs should-format
whatwg-url-without-unicode beasties recursive-readdir flmngr react-native-url-polyfill is-subdir sql.js ast-walker-scope json2mq lazy-ass solid-presence ast-module-types ospath
should-equal prosemirror-schema-basic xmldoc stream-to-array v8flags dom-walk string-hash solid-prevent-scroll os-locale troika-three-utils emmet should-type screenfull
is-url-superb mutation-testing-report-schema three-stdlib camera-controls is-ssh knitwork hash-sum canonicalize path-dirname tesseract.js-core tesseract.js minisearch
typescript-auto-import-cache jasmine-core treeverse microdiff detective-postcss string-convert node-source-walk getopts volar-service-html webgl-sdf-generator
volar-service-typescript yaml-language-server dotenv-cli troika-three-text react-dnd-html5-backend mutation-testing-elements unist-util-visit-children browser-resolve
eslint-plugin-sonarjs should-type-adaptors magic-string-ast should-util spawn-command re2 junk jsonrepair map-age-cleaner json-schema-to-typescript formik postgres-range
detective-stylus git-up stoppable volar-service-css graphlib array-iterate bun dir-compare react-grid-layout troika-worker-utils node-machine-id sql-highlight json-rpc-2.0
typedoc promise-polyfill precinct async-generator-function volar-service-emmet stats.js typesafe-path markdown-to-jsx volar-service-typescript-twoslash-queries detective-scss
node-pty rehype-highlight async-each react-compiler-runtime node-cache string.prototype.padend parse-latin buffer-fill blob-util fast-json-parse cache-manager get-amd-module-type
buffer-alloc license-webpack-plugin caller-callsite unist-util-modify-children swagger2openapi uniq detective-cjs rrweb glsl-noise node-readfiles hast-util-heading-rank stats-gl
oas-resolver detect-gpu expo-sharing is-safe-filename oas-kit-common oas-linter buffer-alloc-unsafe readline-sync volar-service-yaml react-popper json-pointer koffi rsvp
detective-es6 unquote cronstrue array-slice retext retext-latin oas-schema-walker rrweb-snapshot detective-typescript quote-unquote detective-sass module-definition
volar-service-prettier fractional-indexing uid2 express-session pg-numeric rolldown-plugin-dts reftools meshline browser-assert jspdf-autotable
babel-plugin-syntax-trailing-function-commas mapbox-gl retext-stringify remark-cjk-friendly micromark-extension-cjk-friendly-util media-chrome lightningcss-win32-arm64-msvc
micromark-extension-cjk-friendly google-p12-pem check-types iterall noxcturnal remark-smartypants types-registry install-artifact-from-github zxing-wasm is-path-in-cwd
shallow-equal mv unist-util-generated webpack-subresource-integrity oas-validator detective-amd swagger-ui-express sortablejs http2-client react-chartjs-2 read-package-json
node-fetch-h2 lcid html-whitespace-sensitive-tag-names libsql invert-kv is-primitive binaryextensions expo-modules-cli rehype-slug read-excel-file rtl-detect rrdom
ethereum-cryptography static-eval promise-breaker libheif-js textextensions trim-trailing-lines please-upgrade-node bunyan regexp-to-ast geojson-vt wait-port expo-linear-gradient
hast-util-format expo-localization html-react-parser ts-deepmerge normalize-wheel passport-jwt downshift node-notifier tsc-alias lightningcss-linux-arm-gnueabihf
sass-embedded-linux-musl-x64 typed-assert lightningcss-freebsd-x64 pretty-hrtime vite-plus expo-document-picker react-easy-crop pug-parser pug-error fp-ts assert-never
cbor-extract character-parser pug-lexer vercel stream-combiner2 constantinople vite-plugin-checker edge-runtime relay-runtime contenthook coa react-error-overlay micro
pug-runtime modern-screenshot lookup-closest-locale strip-outer pug-attrs clean-regexp mathjs is-expression pug-filters pug-strip-comments pug-linker requirejs find-file-up
find-pkg ag-charts-types rrule token-stream es-aggregate-error jstransformer into-stream cbor-x react-property pug hyperlinker editions listenercount react-helmet-async with
picospinner pug-walk otplib lodash.capitalize jest-expo jscpd mylas plimit-lit queue-lit node-dir pidusage npm-run-all jpeg-exif pug-code-gen find-babel-config
babel-plugin-module-resolver doctypes extract-files node-ensure vite-plugin-dts fix-dts-default-cjs-exports binary-version-check react-toastify growly expo-blur swiper
vite-plugin-inspect rehype antd pug-load to-readable-stream c8 skills yuku-codegen maath hot-shots console-table-printer html-dom-parser js-sha3 issue-parser istextorbinary
pg-boss trim-repeated string-natural-compare ag-grid-community any-base graphql-scalars osenv env-ci tiny-lru peek-stream fs-readdir-recursive is-root walkdir defined
react-hot-toast browser-tabs-lock lodash.isempty simple-wcswidth deep-object-diff babel-plugin-styled-components vite-plugin-storybook-nextjs nprogress react-virtuoso
node-sarif-builder postcss-flexbugs-fixes complex.js javascript-stringify firebase-tools rtl-css-js eslint-plugin-security backo2 mssql nested-error-stacks partysocket
barcode-detector expo-image-manipulator easy-table focus-lock http-response-object typed-function eslint-plugin-es babel-walk shellwords markdownlint nano-spawn filing-cabinet
signedsource check-disk-space aws-sdk-client-mock juice is-function expo-audio imapflow json-parse-helpfulerror webgl-constants aes-js object.hasown vue-i18n parse-headers
deep-freeze printable-characters object.defaults pdfmake chromium-pickle-js callsite react-focus-lock escape-latex app-module-path serve is-port-reachable resolve-dependency-path
langium css-mediaquery a-sync-waterfall svelte-check web-resource-inliner as-table cli-table dtrace-provider ethers drizzle-zod flush-write-stream ylru detective-vue2 sass-lookup
unix-dgram requirejs-config-file module-lookup-amd stylus-lookup dependency-tree react-clientside-effect saxen babel-plugin-transform-react-remove-prop-types parse-numeric-range
react-intl kafkajs match-sorter rate-limiter-flexible sqids array-each flagged-respawn nunjucks rehackt merge sorted-array-functions stacktracey java-properties unist-util-remove
fined conventional-changelog-preset-loader get-source currently-unhandled is-hotkey browser-or-node repeating mark.js opentype.js regexparam raw-loader lightningcss-android-arm64
hast-util-select object-deep-merge diacritics popper.js postcss-initial deep-diff check-more-types expo-camera get-it nexus-rpc exif-parser scuid is2 intersection-observer
tiny-inflate slate msw-storybook-addon is-object mississippi turbo-stream valid-data-url nestjs-pino fast-memoize mux-embed lodash.mapvalues superstatic perfect-freehand untun
to-arraybuffer babylon fetch-cookie fastest-stable-stringify ts-declaration-location lodash.topath react-native-keyboard-controller legacy-javascript long-timeout find-my-way-ts
babel-preset-fbjs json-ptr json-schema-resolver is to-valid-identifier emitter-listener eyes react-use buffer-equal lodash.omit utif2 dts-resolver teen_process
react-phone-number-input d3-geo-projection loud-rejection nimma lottie-react longest zod-from-json-schema embla-carousel-autoplay is-gzip signale basic-auth-connect
bin-version-check mobx stack-chain postject mqtt detect-port-alt neverthrow exenv native-promise-only fast-base64-decode cjson quickjs-emscripten harfbuzzjs cli-color
turbo-linux-64 pusher-js css-select-base-adapter treeify css remark-cjk-friendly-gfm-strikethrough micromark-extension-cjk-friendly-gfm-strikethrough endent nocache syncpack
has-own-prop lodash.ismatch nanospinner react-dev-utils rehype-minify-whitespace eslint-plugin-flowtype cyclist postcss-modules unzipper-esm uncontrollable opn runed
http-shutdown amqplib capnweb postcss-media-minmax multistream node-schedule rc-resize-observer nanoclone xmlcreate as-array slick bfj exegesis rc-slider firebase-functions
image-q livekit-server-sdk pg-cursor mqtt-packet lockfile pkg-conf hast-util-to-mdast react-image-crop markdown-it-task-lists hoopy toxic mensch tree-sitter-bash otpauth
clone-stats ffmpeg-static rc-motion listhen update-check crc parallel-transform binary-version tryer wkx import-from-esm ts-graphviz cache-content-type cls-hooked
humanize-duration identifier-regex js2xmlparser gunzip-maybe chroma-js postcss-env-function nano-css react-virtualized-auto-sizer fast-shallow-equal is-deflate comlink worker-f
input-format js-sdsl docx-preview jimp slate-react dottie commist semantic-release detect-europe-js ts-easing pagefind ua-is-frozen fs-exists-sync set-harmonic-interval amdefine
orval chevrotain-allstar expr-eval-fork multiformats schema-dts oxlint-plugin-react-doctor async-hook-jl i18n-iso-countries string-template sequelize lodash.castarray
custom-event nerf-dart unist-builder lodash.template d3-voronoi drange unload webpack-manifest-plugin json-schema-to-zod rehype-format gitconfiglocal geist ts-custom-error borsh
retry-as-promised stealthy-require loglevel-plugin-prefix node-libs-browser test-renderer cloudevents parse-bmfont-ascii queue-tick toposort-class ps-tree eslint-config-react-app
elementtree signature_pad player.style parse-bmfont-xml lodash._root marked-cjk-friendly expo-location eslint-plugin-eslint-comments ts-mixer git-log-parser eslint-plugin-expo
emoji-mart json-logic-js errorhandler rollup-plugin-terser eslint-plugin-turbo workbox-webpack-plugin timed-out request-promise-core oblivious-set eslint-plugin-regexp csv-parser
langchain is-standalone-pwa babel-preset-react-app modify-values num2fraction sandbox use-memo-one capture-exit react-universal-interface import-cwd remotion reduce-css-calc
grammy tiptap-markdown broadcast-channel karma-source-map-support lodash.map react-qr-code version-range eslint-plugin-perfectionist ag-grid-react liftoff validate.io-array
os-name mobx-react-lite yaml-eslint-parser eslint-config-expo react-zoom-pan-pinch point-in-polygon-hao is-mobile abort-controller-x bs58check ce-la-react ssh2-sftp-client
eslint-webpack-plugin pm2 custom-media-element lodash.keys dagre csscolorparser debuglog find-process detect-browser front-matter splaytree tree-sitter madge validate.io-function
getos windows-release encode-utf8 argv-formatter watskeburt typedoc-plugin-markdown jsonpath path2d search-insights worker-timers fast-unique-numbers lodash._basetostring
assistant-stream stylelint-config-recommended-scss tsconfig rehype-external-links expo-video spawn-error-forwarder driver.js hook-std component-type json-bignum
worker-timers-worker request-ip event-target-polyfill ts-error liquidjs react-side-effect keytar react-helmet expo-network js-string-escape markdown-it-anchor
conventional-recommended-bump eslint-plugin-node framesync require-like eval rc-menu text-encoding nitropack lodash.templatesettings objectorarray octokit
react-native-nitro-modules lucide-react-native is-observable react-quill react-hotkeys-hook babel-code-frame just-bash bin-version re-resizable sort-package-json emojibase
xregexp node-polyfill-webpack-plugin nice-grpc-common concat-with-sourcemaps write hono-openapi style-search optimist git-semver-tags rrule-temporal react-base16-styling
readdir-scoped-modules isomorphic-unfetch timeout-signal iterate-value rc-tooltip server-destroy indexes-of nice-grpc lodash._reinterpolate iterate-iterator exec-sh
conventional-changelog-core rc-overflow regexp-match-indices media-tracks merge-anything conventional-changelog snowflake-sdk posthtml-parser color2k z-schema sane
expo-apple-authentication glob-stream amm-strategy-backtester fluent-ffmpeg serve-placeholder babel-plugin-syntax-jsx i18next-http-backend stylus http-call karma argon2
canvaskit-wasm mimetext join-component fs-write-stream-atomic iron-session clone-regexp dom-serialize rc-dialog babel-types rc-collapse window-size fancy-log only chance
run-queue discord-api-types parse-link-header stream-each y-prosemirror culori image-meta macos-release is-ip iferr hyparquet konva opencode-ai assistant-cloud on-change slide
use-effect-event io-ts react-server-dom-webpack nanotar reactflow git-hooks-list castable-video di json-stream-stringify karma-chrome-launcher json-schema-compare dexie
babel-eslint rc-virtual-list fast-npm-meta unist-util-filter compatx simple-lru-cache decompress-unzip is-natural-number jay-peg rc-input-number move-concurrently
point-in-polygon utf8 oidc-client-ts compute-gcd react-app-polyfill opencode-linux-x64-baseline add-stream highcharts number-flow telejson secp256k1 react-map-gl
metaviewport-parser temporal-utils qjobs launchdarkly-js-sdk-common nuxt node-sql-parser mixpanel-browser uuidv7 bytewise grid-index eslint-plugin-cypress typewise-core es-cookie
bytewise-core array.prototype.map exegesis-express thirty-two rc-progress require-package-name figgy-pudding private fumadocs-core use-context-selector compute-lcm
decompress-tarbz2 jsdoc remedial validate.io-number validate.io-integer jsondiffpatch vinyl-fs unionfs fzf color-parse avsc typewise worker-farm dns-equal inversify
rpc-websockets copy-concurrently e2b react-modal rc-select rc-tree html2canvas-pro load-script launchdarkly-js-client-sdk third-party-capital merge-source-map magic-regexp
react-shallow-renderer ioredis-mock multipipe eslint-config-airbnb npm-run-all2 rc-image stream asn1.js-rfc5280 vega-expression mockdate await-to-js vue-sonner find-node-modules
webdriver launchdarkly-eventsource bind-event-listener libpg-query decompress agents decompress-tar catharsis is-invalid-path numeral appdirsjs react-native-get-random-values
samlify decompress-targz plugin-error webdriverio cva validate.io-integer-array lodash._baseuniq react-device-detect internal-ip gradle-to-js expo-auth-session requizzle
chrono-node isomorphic-git lodash._createset tv4 reka-ui babel-plugin-named-asset-import axios-mock-adapter algoliasearch-helper underscore.string string-ts jssha make-iterator
rc-tabs cwd react-player promise.allsettled jks-js allure-js-commons obj-case abortcontroller-polyfill openclaw ansi-fragments eslint-plugin-no-only-tests sanitize.css
node-stdlib-browser jest-axe fast-url-parser mdast-util-to-markdown-cjk-friendly umzug postcss-sorting fastestsmallesttextencoderdecoder inflation error opencode-linux-x64 vinext
rc-input elegant-spinner args listr-verbose-renderer rc-pagination titleize text-encoding-utf-8 vite-plugin-full-reload logkitty bech32 universal-cookie css-color-names
combine-errors string-similarity isomorphic-timers-promises indexed-btree object-path lodash._stringtopath eslint-config-standard lodash._objecttypes graphql-yoga fengari
lodash._baseiteratee ansi-to-html rehype-remark valtio custom-error-instance rc-field-form vue-bundle-renderer arktype posthtml diff3 machina jsonata rc-notification acorn-node
esbuild-linux-64 minimisted expo-sqlite clawpdf rc-dropdown stylelint-order rc-steps parse-github-url react-doctor hash-wasm vite-plugin-static-copy postcss-browser-comments
reduce-function-call new-date object.omit write-excel-file walk-sync expo-local-authentication fumadocs-mdx mongodb-memory-server-core rc-rate rc-switch specificity rc-upload
rc-table rc-picker react-promise-suspense resolve-global oxc-transform-react rc-tree-select postcss-normalize angular-eslint eslint-plugin-react-x cron-schedule asn1.js-rfc2560
worker-factory tus-js-client is-valid-glob wildcard-match style-dictionary packageurl-js chrome-remote-interface git-remote-origin-url mjml-core posthtml-render
eslint-plugin-boundaries snappyjs rollup-plugin-dts mjml-parser-xml rtlcss emoticon indexof vt-pbf vue-devtools-stub d3-octree load-yaml-file rc-textarea exifr cuint
fast-stable-stringify karma-jasmine preferred-pm jimp-compact get-pkg-repo openapi-sampler markdownlint-cli2 remark-emoji find-package-json koa-convert fastparse dpop
html-minifier to-through vinyl-sourcemap sort-object-keys mjml-head-attributes mjml-column mjml-head-style vite-plugin-vue-tracer mjml-carousel cssfontparser rc-checkbox
babel-messages mjml-validator xhr which-pm printj rc-cascader event-source-polyfill resolve-options buffer-more-ints rc-mentions hoek auth0 lodash.escape mjml
find-yarn-workspace-root2 listr laravel-vite-plugin rc-drawer aws-jwt-verify mjml-text mjml-head-title mjml-social mjml-wrapper cssomnom rehype-autolink-headings antlr4 mjml-cli
mjml-head-breakpoint retry-axios geckodriver now-and-later ansi-wrap hexoid mocked-exports uint8arrays json-schema-merge-allof safe-identifier heap mjml-divider rc-segmented
growl plur mongodb-memory-server arkregex stream-transform mjml-button mjml-spacer mjml-section mjml-image mjml-navbar mjml-hero mjml-accordion mjml-group mjml-head mjml-raw
webpackbar material-colors tween-functions cloneable-readable glur any-observable convex d3-collection request-promise-native pretty-time import-without-cache passport-oauth2
fs-mkdirp-stream spawnd lead detective jest-canvas-mock trim-right jest-extended quote-js-string cloudflare vega-util mjml-head-preview is64bit publint music-metadata
mjml-head-font co-body is-identifier watchpack-chokidar2 parse-gitignore gpt-tokenizer listr-update-renderer xml-encryption mjml-head-html-attributes eslint-plugin-react-dom
eslint-plugin-react-web-api eslint-plugin-react-naming-convention react-konva vite-plugin-singlefile passport-local react-scripts mjml-body figlet jss store2 autolinker zx
lodash.zip value-or-function is-lite wouter eventid is-negated-glob notepack.io workflow cockatiel listr-silent-renderer apexcharts world-atlas is-in-browser sugarss
react-copy-to-clipboard exit-on-epipe simple-icons node-plop copyfiles srcset email-validator prettier-plugin-organize-imports asyncbox individual htm sockjs-client ajv-i18n
stylelint-config-standard-scss redis-info notistack azure-devops-node-api node-readable-to-web-readable-stream vitest-browser-react bezier-easing mjml-preset-core promzard
cropperjs is-resolvable xml-parse-from-string rastermill dynamic-dedupe sqlite3 lodash.deburr oxc-minify serve-favicon pizzip expressive-code popmotion use-resize-observer
node-linux-x64 vite-compatible-readable-stream irregular-plurals rehype-expressive-code synchronous-promise fzstd kill-port stream-to-promise groq-js vite-plugin-node-polyfills
lodash.foreach react-confetti agent-browser json11 fallow posthog-react-native lossless-json edgedriver swrv rc-config-loader xxhashjs case select join-path dockerfile-ast
d3-binarytree password-prompt object.map style-value-types yauzl-promise is-json mobx-react body-scroll-lock css-vendor blakejs domino ts-node-dev safe-content-frame
react-tooltip groq babel-traverse web-encoding astro-expressive-code universal-analytics reactcss lodash.pickby clone-buffer slate-dom glob-base fumadocs-ui shell-exec
libnpmpublish eslint-plugin-jest-dom jss-plugin-default-unit user-home sqs-consumer d3-force-3d string-byte-length null-loader noms applicationinsights glob-slash heic-to
libnpmaccess rgb2hex react-color init-package-json react-beautiful-dnd eslint-plugin-react-native jss-plugin-nested env-editor nativewind left-pad mixin-object aws-amplify lucide
lenis unimodules-app-loader postcss-html jest-mock-extended memoize chrome-devtools-mcp array-equal eol vega-scenegraph timsort types-ramda ag-charts-community seed-random
datadog-metrics win-guid ow react-json-view-lite modern-ahocorasick async-validator lodash.reduce braintrust vue-template-compiler jss-plugin-rule-value-function webpack-log
vue-loader csv jss-plugin-props-sort math-expression-evaluator hammerjs keccak css-selector-tokenizer btoa-lite moo-color pad-right bmp-ts tailwind-csstree redis-commands
find-proc unplugin-vue-components perfect-scrollbar jss-plugin-global lazy-universal-dotenv node-modules-regexp unrouting string-byte-slice ts-proto csv-generate
jss-plugin-camel-case ramda-adjunct node lolex mjml-table eslint-plugin-i18next kysely-codegen vega-time requireg google-libphonenumber vega-functions prettier-plugin-svelte
time-stamp pnp-webpack-plugin karma-jasmine-html-reporter jsbarcode css-shorthand-properties safaridriver diffable-html clean-webpack-plugin scrollparent stream-replace-string
sparkles pmtiles ag-charts-locale jsrsasign escape-carriage eslint-rule-composer react-merge-refs guess-json-indent flatten cspell-glob is-posix-bracket start-server-and-test
vega-typings react-onclickoutside postcss-discard-unused p-all postcss-zindex postcss-merge-idents hsl-regex truncate-json jss-plugin-vendor-prefixer util-arity delegate
zod-to-ts first-chunk-stream console.table dsh-mobile-plugin accessor-fn vega-geo cspell-io vega-hierarchy vega-voronoi vega-wordcloud magic-bytes.js events-intercept edge-paths
vega-label es6-set reduce-flatten babel-template minipass-json-stream phin good-listener vega-lite p-pipe openpgp svgpath sliced vega binary-search-bounds vega-dataflow
svelte-eslint-parser gel knuth-shuffle-seeded vega-transforms cwise-compiler react-native-mmkv vega-projection graphql-http vega-crossfilter vega-selections icss-replace-symbols
sqlite-vec-linux-arm64 karma-coverage glogg slate-history babel-plugin-emotion faker flatstr vega-runtime to-no-case packet-reader sudo-prompt userhome vega-canvas kiwi-schema
email-addresses sort-object p-wait-for write-json-file vega-event-selector node-cleanup postcss-reduce-idents portless htmlnano qr.js alphanum-sort conventional-changelog-eslint
buffer-builder resq postman-collection boundary webextension-polyfill vega-loader conventional-changelog-atom cspell-trie-lib spacetrim sqlite-vec-darwin-arm64 locate-app
web3-mev-error-decoder debounce-promise kapsule globalyzer inngest rambda cspell-grammar cspell-lib flatpickr cspell-dictionary unconfig cz-conventional-changelog ts-pnp
lodash.assign vega-parser lodash.isarray vega-encode tiny-glob vega-force vega-view-transforms clipboard ndjson vitest-axe http-status phoenix conventional-changelog-ember
conventional-changelog-codemirror conventional-changelog-express react-virtualized topojson-server gulplog pgsql-ast-parser parse-glob n-gram merge-deep lerc
assertion-error-formatter int64-buffer embedded-postgres react-overlays ts-tqdm expand-range tokenx faye buffer-writer sandbox-cli-detector cheap-ruler deeks postman-url-encoder
charset doc-path inquirer-autocomplete-prompt eas-cli robot3 eslint-plugin-react-rsc float-tooltip typescript-language-server i18next-resources-to-backend
eslint-plugin-tailwindcss termi-link json-2-csv keycode prettyjson git-repo-info feed commitizen consolidate proj4 trigram-utils cspell-config-lib vfile-matter sigmund
archive-type to-space-case eslint-plugin-better-tailwindcss node-bin-setup conventional-changelog-jquery ink-spinner contentful-sdk-core nanoevents graphology-types
use-deep-compare-effect conventional-commit-types decache conventional-changelog-jshint inflected lodash.pick case-anything ts-checker-rspack-plugin babel-generator oxc-walker
portscanner blueimp-md5 react-inspector redux-persist size-sensor file-stream-rotator winston-daily-rotate-file langfuse-core vendors randomatic babel-preset-solid cspell
ansi-gray make-plural fastify-type-provider-zod concaveman ethereumjs-util h3-js periscopic jsx-ast-utils-x vega-scale gensequence method-override glob-promise ag-grid-enterprise
pg-query-stream graphology run-series imask vuex react-tabs centrifuge langfuse package-directory react-table vite-dev-rpc memjs syncpack-linux-x64 unwasm expo-store-review
kinesis-local echarts-for-react globule hsla-regex xhr2 squawk-cli neverpanic size-limit convex-helpers lodash.isfinite byte-size strip-bom-stream vega-view remove-trailing-slash
vega-statistics storybook-addon-pseudo-states tiktoken eslint-plugin-react-jsx cspell-gitignore dogapi lodash.curry run uniqs is-subset hex-color-regex deterministic-object-hash
multicast-dns-service-types fast-printf elysia jscpd-linux-x64-gnu tinygradient is-number-like jest-fetch-mock matcher-collection subarg sort-css-media-queries env-string
browser-image-compression better-ajv-errors uzip csprng snakecase-keys heic2any js-binary-schema-parser boom bonjour generate-object-property ismobilejs unorm use-stick-to-bottom
untruncate-json react-to-print is-dotfile react-input-autosize number-allocator thrift eve vega-regression allure-playwright p-memoize es6-object-assign 7zip-bin
sqlite-vec-windows-x64 true-case-path selenium-webdriver postcss-reporter namespace-emitter lowdb serialize-error-cjs partyserver is-whitespace rx-lite reinterval
tree-sitter-javascript subscriptions-transport-ws ink-text-input parseuri url-to-options ace-builds dns-txt rollup-plugin-typescript2 htmlfy
mdast-util-to-markdown-cjk-friendly-gfm-strikethrough graceful-readlink sqlite-vec-darwin-x64 gradient-string appium-ios-device replace-in-file chai-as-promised file-system-cache
brotli-wasm rgb-regex react-native-view-shot vitest-mock-extended app-builder-bin update-notifier-cjs scroll sequin eslint-json-compat-utils yuku-analyzer steno credit-card-type
vega-format bull babel-plugin-jsx-dom-expressions blurhash nano-time gifuct-js html5-qrcode react-joyride gaze mime-match ndarray base16 mime-format node-mocks-http radash
math-random rollup-plugin-node-polyfills polyclip-ts fbemitter lottie-react-native vuedraggable react-query json-schema-ref-parser ag-charts-core rollup-plugin-inject ml-matrix
resolve-path zod-openapi exact-mirror string.fromcodepoint to-absolute-glob convex-test unidiff afinn-165 rx create-react-class lodash.chunk unplugin-auto-import svg.select.js
unzip-response lodash.set vite-plugin-dynamic-import discord.js swagger-jsdoc amp timm launchdarkly-react-client-sdk json2csv pm2-deploy rehype-prism-plus pkginfo
expo-task-manager lodash._getnative expo-media-library condense-newlines frimousse jsts buffer-indexof yauzl-clone config xml-parser-xo microseconds sylvester browser-fs-access
wavesurfer.js express-validator mixpanel yuku connect-redis lucide-static markdown-escape web-features has-symbol-support-x has-to-string-tag-x jayson yoga-wasm-web
worker-timers-broker pretty browserslist-to-esbuild yamljs ultracite react-grab sequelize-pool rc-trigger lazy liquid-json filename-regex vitepress graphql-subscriptions
shallow-copy is-equal-shallow ml-array-min ordered-read-streams async-done tx2 home-or-tmp align-text csv-writer unrun mcp-handler rollup-plugin-esbuild path2d-polyfill dicer
babel-polyfill extrareqp2 copy-text-to-clipboard cssnano-preset-advanced flags env-cmd right-align pica tosource wordnet-db execall mutative vega-interpreter multimath
glob-slasher jest-serializer-html lovable-tagger
"""

SCOPES = """
actions ag-ui ai-sdk algolia amplitude angular angular-devkit angular-eslint ant-design antfu anthropic-ai apidevtools apm-js-collab apollo appium asamuzakjp assistant-ui
ast-grep astrojs atlaskit auth0 aws-amplify aws-cdk aws-crypto aws-sdk azure babel better-auth biomejs braintree bufbuild bugsnag bull-board bundled-es-modules capacitor
changesets chat-adapter chevrotain clerk cloudflare codemirror commitlint composio connectrpc contenthook cspell csstools cucumber cypress datadog discordjs dnd-kit docsearch
docusaurus dotenvx duckdb earendil-works edge-runtime effect electric-sql electron eloqnt emmetio emnapi emotion envelop esbuild eslint eslint-community eslint-react ethereumjs
ethersproject expo expressive-code fastify firebase floating-ui foliojs-fork fontsource fontsource-variable formatjs fortawesome fullcalendar gitbeaker github google-cloud
googleapis graphql-codegen graphql-tools graphql-yoga hapi headlessui hey-api hocuspocus hono huggingface humanfs humanwhocodes iconify img inquirer internationalized intlify
inversifyjs ionic isaacs jest jimp jitl jridgewell jsep-plugin jsonjoy.com keyv langchain langfuse launchdarkly lexical lezer libsql lingui lit livekit loaders.gl lukeed luma.gl
lydell mantine manypkg mapbox maplibre mariozechner mastra mdx-js mediabunny metamask microsoft modelcontextprotocol module-federation motionone msgpackr-extract mui mux napi-rs
nestjs next nivo noble node-minify node-rs nodelib npmcli nuxt nx oclif octokit oozcitak open-draft openai openclaw openfeature opentelemetry orpc orval oslojs otplib oven
oxc-parser oxc-resolver oxfmt oxlint parcel peculiar pierre playwright pnpm poppinss portabletext posthog prisma protobuf-ts protobufjs pulumi radix-ui rc-component react-aria
react-dnd react-email react-google-maps react-hook react-native react-native-community react-navigation react-pdf react-router react-spring react-stately react-types reactflow
redis redocly redux-saga remix-run remotion reown rjsf rolldown rollup rrweb rspack rushstack sanity sapphire scalar scure secretlint segment semantic-release sendgrid sentry
sentry-internal shadcn shikijs sideway sigstore sindresorhus sinonjs slack smithy solana solid-primitives statsig stoplight storybook streamdown stryker-mutator supabase sveltejs
svgr swc swc-node tailwindcss tanstack tauri-apps temporalio testing-library textlint tiptap trpc ts-graphviz tsconfig turbo turf types typescript typescript-eslint ucast uiw
unrs uppy upstash vanilla-extract vercel vis.gl visx vitejs vitest volar vscode vue vueuse wallet-standard walletconnect wdio webassemblyjs webpack-cli whatwg-node workflow wry
xhmikosr xterm yarnpkg zag-js
"""

SCOPED = """
@0no-co graphql.web @aashutoshrathi word-wrap @acemir cssom @actions http-client core io exec github @adobe css-tools @adraffy ens-normalize @agentclientprotocol sdk @ai-sdk
provider provider-utils gateway openai anthropic react google openai-compatible mcp @alcalzone ansi-tokenize @algolia requester-browser-xhr requester-node-http client-common
client-search client-analytics recommend client-personalization requester-fetch monitoring client-query-suggestions client-abtesting ingestion abtesting client-insights @alloc
quick-lru @ampproject remapping @angular core compiler common platform-browser compiler-cli forms cli router @angular-devkit core schematics schematics-cli architect @antfu
install-pkg @anthropic-ai sdk claude-agent-sdk claude-code claude-agent-sdk-linux-x64 claude-code-linux-x64 @apideck better-ajv-errors @apidevtools json-schema-ref-parser
swagger-parser openapi-schemas swagger-methods @apm-js-collab code-transformer tracing-hooks code-transformer-bundler-plugins @apollo client @ardatan relay-compiler @asamuzakjp
css-color dom-selector nwsapi generational-cache @asteasolutions zod-to-openapi @astrojs internal-helpers prism telemetry markdown-satteri compiler-rs compiler-binding compiler
compiler-binding-linux-x64-gnu @aws lambda-invoke-store @aws-cdk cloud-assembly-schema @aws-crypto util sha256-js supports-web-crypto sha256-browser crc32 sha1-browser crc32c
@aws-sdk types token-providers core credential-provider-web-identity credential-provider-node credential-provider-env credential-provider-ini nested-clients
credential-provider-sso credential-provider-http xml-builder signature-v4-multi-region credential-provider-login credential-provider-process middleware-sdk-s3 client-s3
util-endpoints util-user-agent-node middleware-user-agent middleware-host-header region-config-resolver middleware-logger middleware-recursion-detection util-user-agent-browser
util-locate-window s3-request-presigner checksums middleware-flexible-checksums middleware-expect-continue middleware-ssec client-sts middleware-bucket-endpoint client-sso
middleware-location-constraint credential-providers credential-provider-cognito-identity util-arn-parser middleware-websocket client-bedrock-runtime eventstream-handler-node
client-secrets-manager client-sqs middleware-sdk-sqs client-lambda client-dynamodb middleware-endpoint-discovery util-format-url middleware-eventstream lib-storage dynamodb-codec
client-cognito-identity crc64-nvme client-ssm client-kms util-utf8-browser util-dynamodb endpoint-cache lib-dynamodb client-sesv2 client-cloudwatch-logs client-cloudwatch
client-cloudfront client-sns client-ecs @axe-core playwright @azure msal-common core-rest-pipeline abort-controller msal-node core-auth core-util msal-browser logger core-client
core-tracing identity core-lro core-paging core-http-compat storage-blob storage-common core-xml keyvault-common keyvault-keys @azure-rest core-client @babel parser types
helper-validator-identifier code-frame helper-string-parser generator traverse runtime template core helper-compilation-targets helpers helper-module-imports compat-data
helper-module-transforms helper-globals helper-validator-option helper-plugin-utils helper-annotate-as-pure plugin-syntax-jsx helper-create-class-features-plugin
helper-member-expression-to-functions helper-replace-supers helper-skip-transparent-expression-wrappers plugin-syntax-typescript helper-optimise-call-expression
plugin-transform-modules-commonjs plugin-transform-typescript plugin-syntax-import-attributes plugin-transform-react-jsx-source plugin-transform-react-jsx-self preset-typescript
plugin-transform-destructuring plugin-transform-classes helper-create-regexp-features-plugin plugin-syntax-nullish-coalescing-operator plugin-transform-block-scoping
plugin-transform-for-of plugin-transform-arrow-functions plugin-transform-parameters helper-define-polyfill-provider plugin-transform-async-to-generator
plugin-syntax-optional-chaining plugin-transform-class-properties plugin-transform-optional-chaining plugin-transform-shorthand-properties plugin-transform-unicode-regex
helper-wrap-function helper-remap-async-to-generator plugin-transform-nullish-coalescing-operator plugin-transform-template-literals plugin-transform-regenerator
plugin-transform-named-capturing-groups-regex plugin-syntax-object-rest-spread plugin-transform-private-methods plugin-syntax-class-properties
plugin-transform-async-generator-functions plugin-transform-private-property-in-object plugin-transform-object-rest-spread plugin-syntax-optional-catch-binding
plugin-syntax-async-generators plugin-syntax-numeric-separator plugin-syntax-json-strings plugin-transform-class-static-block plugin-syntax-logical-assignment-operators
plugin-transform-optional-catch-binding plugin-transform-export-namespace-from plugin-syntax-top-level-await plugin-transform-logical-assignment-operators
plugin-syntax-import-meta plugin-transform-spread plugin-transform-literals plugin-syntax-private-property-in-object plugin-transform-computed-properties plugin-syntax-bigint
plugin-syntax-class-static-block plugin-transform-function-name preset-env plugin-transform-sticky-regex plugin-transform-property-literals
plugin-transform-member-expression-literals plugin-transform-react-jsx plugin-transform-modules-systemjs plugin-transform-modules-umd plugin-transform-exponentiation-operator
plugin-transform-object-super plugin-transform-typeof-symbol plugin-transform-modules-amd plugin-transform-dotall-regex plugin-transform-duplicate-keys
plugin-proposal-private-property-in-object plugin-syntax-import-assertions plugin-transform-block-scoped-functions plugin-transform-reserved-words
plugin-transform-react-display-name plugin-bugfix-safari-id-destructuring-collision-in-function-expression plugin-transform-new-target
plugin-bugfix-v8-spread-parameters-in-optional-chaining plugin-transform-unicode-escapes plugin-transform-numeric-separator preset-modules plugin-transform-unicode-property-regex
plugin-transform-dynamic-import plugin-bugfix-v8-static-class-fields-redefine-readonly plugin-transform-json-strings plugin-transform-unicode-sets-regex
plugin-transform-react-jsx-development plugin-transform-react-pure-annotations plugin-transform-explicit-resource-management plugin-transform-runtime
plugin-transform-regexp-modifiers plugin-bugfix-firefox-class-in-computed-class-key plugin-syntax-unicode-sets-regex plugin-syntax-decorators
plugin-transform-duplicate-named-capturing-groups-regex plugin-bugfix-safari-class-field-initializer-scope plugin-proposal-decorators preset-react plugin-syntax-dynamic-import
plugin-syntax-flow plugin-transform-flow-strip-types highlight plugin-bugfix-safari-rest-destructuring-rhs-array helper-split-export-declaration
plugin-proposal-export-default-from plugin-syntax-export-default-from plugin-proposal-class-properties helper-function-name helper-simple-access runtime-corejs3
helper-environment-visitor plugin-proposal-object-rest-spread register plugin-transform-react-constant-elements helper-hoist-variables eslint-parser
plugin-proposal-optional-chaining plugin-proposal-nullish-coalescing-operator plugin-proposal-private-methods plugin-syntax-export-namespace-from
plugin-proposal-numeric-separator preset-flow helper-builder-binary-assignment-operator-visitor @balena dockerignore @base-ui utils react @bcoe v8-coverage @better-auth utils
core telemetry prisma-adapter drizzle-adapter memory-adapter mongo-adapter kysely-adapter @better-fetch fetch @biomejs biome cli-linux-x64 cli-linux-x64-musl @blazediff core
@borewit text-codec @braintree sanitize-url @bramus specificity @bruits satteri-linux-x64-gnu @bufbuild protobuf @cacheable utils memory @capacitor core cli @capcut jianying-mcp
@capsizecss unpack @cfworker json-schema @changesets types git parse config cli assemble-release-plan pre changelog-git get-dependents-graph apply-release-plan write read errors
should-skip-package @chevrotain types utils gast cst-dts-gen regexp-to-ast @clack core prompts @clerk shared backend @cloudflare workerd-linux-64 unenv-preset kv-asset-handler
workers-types vite-plugin workers-utils @codemirror search lang-javascript view lang-css lang-json commands theme-one-dark lang-yaml lint lang-markdown lang-sql lang-xml @colordx
core @colors colors @commander-js extra-typings @commitlint types load resolve-extends execute-rule config-validator is-ignored parse cli config-conventional read rules ensure
lint top-level message to-lines format @connectrpc connect @conventional-changelog git-client template @cspotcode source-map-support @csstools css-tokenizer css-parser-algorithms
css-calc color-helpers css-color-parser css-syntax-patches-for-csstree selector-specificity media-query-list-parser selector-resolve-nested postcss-progressive-custom-properties
postcss-cascade-layers postcss-is-pseudo-class postcss-oklab-function postcss-hwb-function postcss-normalize-display-values postcss-stepped-value-functions postcss-unset-value
postcss-font-format-keywords @ctrl tinycolor @cucumber messages gherkin @cypress request @dabh diagnostics @dagrejs graphlib dagre @datadog pprof native-appsec native-metrics
native-iast-taint-tracking libdatadog wasm-js-rewriter browser-core browser-rum-core libdatadog-extras libdatadog-wasm browser-rum @date-fns tz @dimforge rapier3d-compat
@discoveryjs json-ext @dnd-kit utilities accessibility core sortable modifiers @dotenvx dotenvx primitives @drizzle-team brocli @dual-bundle import-meta-resolve @earendil-works
pi-ai pi-telemetry pi-tui pi-agent-core @ecies ciphers @edge-runtime primitives vm @edsdk n1ed-react flmngr-ckeditor5 @egjs hammerjs @electric-sql pglite pglite-tools
pglite-socket @electron get asar notarize universal @electron-internal extract-zip @emnapi runtime core wasi-threads @emotion memoize unitless hash is-prop-valid weak-memoize
utils cache sheet serialize babel-plugin react use-insertion-effect-with-fallbacks styled @envelop instrumentation core types @epic-web invariant @es-joy jsdoccomment @esbuild
linux-x64 linux-arm64 darwin-arm64 win32-x64 darwin-x64 win32-arm64 linux-loong64 android-arm64 linux-arm linux-ia32 win32-ia32 freebsd-x64 freebsd-arm64 openbsd-x64 linux-s390x
linux-riscv64 linux-mips64el android-arm linux-ppc64 android-x64 netbsd-x64 sunos-x64 aix-ppc64 openbsd-arm64 netbsd-arm64 openharmony-arm64 @esbuild-kit core-utils esm-loader
@eslint js core plugin-kit config-array config-helpers object-schema eslintrc compat @eslint-community eslint-utils regexpp @exodus bytes @expo json-file config-plugins plist
config config-types env image-utils require-utils prebuild-config spawn-async package-manager code-signing-certificates osascript metro-config devcert fingerprint cli sudo-prompt
xcpretty schema-utils metro devtools log-box router-server local-build-cache-provider dom-webview metro-runtime inline-modules metro-file-map sdk-runtime-versions vector-icons
@expo-google-fonts material-symbols @faker-js faker @fast-csv format parse @fastify busboy error merge-json-schemas fast-json-stringify-compiler ajv-compiler forwarded proxy-addr
deepmerge cors accept-negotiator static send @firebase util component logger database-types auth-interop-types app-types database app-check-interop-types database-compat auth app
app-compat analytics storage auth-compat firestore app-check remote-config messaging installations messaging-compat storage-compat app-check-compat functions-compat functions
firestore-compat performance firestore-types auth-types remote-config-types messaging-interop-types app-check-types analytics-compat performance-compat functions-types
installations-compat storage-types webchannel-wrapper analytics-types remote-config-compat performance-types ai data-connect installations-types @flmngr flmngr-react @floating-ui
dom core utils react-dom react vue @fontsource inter @fontsource-variable inter @formatjs icu-skeleton-parser icu-messageformat-parser fast-memoize intl-localematcher
ecma402-abstract @gar promise-retry promisify @google genai @google-cloud promisify paginator storage projectify firestore common precise-date pubsub @googlemaps js-api-loader
@graphql-codegen plugin-helpers visitor-plugin-common typescript schema-ast typescript-operations add core cli typed-document-node client-preset gql-tag-operations @graphql-hive
signal @graphql-tools utils merge schema executor-common delegate wrap batch-execute relay-operation-optimizer url-loader executor executor-http optimize graphql-tag-pluck
executor-graphql-ws import graphql-file-loader load code-file-loader executor-legacy-ws json-file-loader github-loader git-loader apollo-engine-loader documents
@graphql-typed-document-node core @grpc proto-loader grpc-js @hapi hoek topo address pinpoint formula tlds @headlessui react @hexagon base64 @hey-api openapi-ts @hono node-server
zod-validator @hookform resolvers @humanfs node core types @humanwhocodes module-importer retry config-array object-schema @iarna toml @iconify types utils @img
sharp-libvips-linux-x64 sharp-linux-x64 colour sharp-libvips-linuxmusl-x64 sharp-linuxmusl-x64 sharp-wasm32 sharp-libvips-linux-arm64 sharp-linux-arm64
sharp-libvips-linuxmusl-arm64 sharp-linuxmusl-arm64 sharp-darwin-arm64 @inquirer type core figures confirm ansi external-editor prompts select input checkbox rawlist password
search expand number editor @internationalized number date string @ionic utils-terminal utils-process utils-subprocess utils-stream @ioredis commands @isaacs cliui ttlcache
fs-minipass brace-expansion balanced-match string-locale-compare @istanbuljs schema load-nyc-config @jest types schemas transform fake-timers environment expect-utils console
test-result source-map reporters test-sequencer globals expect core pattern diff-sequences get-type snapshot-utils create-cache-key-function environment-jsdom-abstract
@joshwooding vite-plugin-react-docgen-typescript @jridgewell trace-mapping sourcemap-codec resolve-uri gen-mapping remapping source-map set-array @js-joda core @js-sdsl
ordered-map @jsdevtools ono @jsep-plugin regex assignment @jsonjoy.com buffers util base64 codegen json-pointer json-pack fs-node-builtins fs-snapshot fs-node-to-fsa fs-node
fs-node-utils fs-print fs-fsa fs-core @juggle resize-observer @keyv serialize bigmap @kurkle color @kwsites file-exists promise-deferred @langchain core @leichtgewicht ip-codec
@levischuck tiny-cbor @lexical list utils selection clipboard html history dragon text rich-text link markdown table plain-text hashtag mark react overflow yjs devtools-core
@lezer common lr json html css highlight javascript yaml markdown xml python @lit reactive-element @lit-labs ssr-dom-shim @livekit protocol @lmdb lmdb-linux-x64 @lovable.dev
vite-plugin-dev-server-bridge @lukeed csprng ms uuid @manypkg find-root get-packages @mapbox node-pre-gyp unitbezier point-geometry vector-tile tiny-sdf jsonlint-lines-primitives
@maplibre maplibre-gl-style-spec geojson-vt vt-pbf mlt @marijn find-cluster-break @mdx-js react mdx @mediapipe tasks-vision @mermaid-js parser @microsoft tsdoc @mixmark-io domino
@modelcontextprotocol sdk core server client ext-apps node @module-federation sdk runtime error-codes runtime-core webpack-bundler-runtime runtime-tools @monaco-editor loader
react @mongodb-js saslprep @msgpack msgpack @msgpackr-extract msgpackr-extract-linux-x64 @mswjs interceptors @mui utils types private-theming system styled-engine material
core-downloads-tracker icons-material x-internals x-date-pickers @napi-rs wasm-runtime canvas canvas-linux-x64-gnu lzma-linux-x64-gnu canvas-linux-x64-musl nice
nice-linux-x64-gnu keyring @neondatabase serverless @nestjs common core platform-express testing schematics mapped-types cli swagger config @next env swc-linux-x64-gnu
eslint-plugin-next swc-linux-x64-musl swc-linux-arm64-gnu @noble hashes ciphers curves @nodable entities @nodelib fs.walk fs.scandir fs.stat @nolyfill is-core-module @npmcli fs
agent promise-spawn git package-json redact run-script node-gyp installed-package-contents name-from-folder map-workspaces move-file arborist metavuln-calculator query @nuxt kit
@nx devkit nx-linux-x64-gnu js workspace @oclif core plugin-help @octokit types openapi-types request-error request endpoint plugin-paginate-rest core graphql auth-token
plugin-rest-endpoint-methods plugin-request-log rest plugin-retry auth-oauth-device oauth-authorization-url oauth-methods auth-oauth-user auth-oauth-app webhooks-types auth-app
plugin-throttling @one-ini wasm @oozcitak util infra url dom @open-draft deferred-promise logger @openai codex @opencode-ai plugin sdk @opentelemetry core resources api-logs
semantic-conventions api instrumentation sdk-trace-base sdk-metrics sdk-logs otlp-transformer otlp-exporter-base sdk-trace context-async-hooks exporter-trace-otlp-http
sdk-trace-node exporter-logs-otlp-http exporter-metrics-otlp-http exporter-trace-otlp-proto otlp-grpc-exporter-base exporter-trace-otlp-grpc exporter-zipkin instrumentation-http
propagator-b3 exporter-logs-otlp-proto exporter-metrics-otlp-proto instrumentation-pg propagator-jaeger exporter-logs-otlp-grpc exporter-metrics-otlp-grpc instrumentation-undici
sdk-node exporter-prometheus sql-common redis-common instrumentation-mongodb instrumentation-mysql instrumentation-ioredis instrumentation-hapi instrumentation-kafkajs
instrumentation-dataloader instrumentation-express instrumentation-amqplib instrumentation-knex instrumentation-mongoose instrumentation-mysql2 instrumentation-graphql
instrumentation-koa instrumentation-tedious instrumentation-generic-pool instrumentation-lru-memoizer instrumentation-fs instrumentation-connect configuration
instrumentation-redis instrumentation-grpc instrumentation-nestjs-core instrumentation-winston instrumentation-bunyan resource-detector-azure resource-detector-gcp
instrumentation-aws-sdk instrumentation-net instrumentation-runtime-node instrumentation-pino resource-detector-aws instrumentation-restify instrumentation-aws-lambda
instrumentation-router instrumentation-cassandra-driver instrumentation-dns instrumentation-memcached auto-instrumentations-node sdk-trace-web resource-detector-container
instrumentation-socket.io resource-detector-alibaba-cloud instrumentation-cucumber instrumentation-oracledb instrumentation-openai propagator-aws-xray
instrumentation-host-metrics @oslojs encoding @oven bun-linux-x64 @oxc-parser binding-linux-x64-gnu binding-linux-x64-musl binding-linux-arm64-gnu @oxc-project types runtime
@oxc-resolver binding-linux-x64-gnu binding-linux-x64-musl binding-linux-arm64-gnu @oxc-transform binding-linux-x64-gnu @oxfmt binding-linux-x64-gnu binding-linux-x64-musl
@oxlint binding-linux-x64-gnu binding-linux-x64-musl plugins binding-linux-arm64-gnu @oxlint-tsgolint linux-x64 @panva hkdf @paralleldrive cuid2 @parcel watcher
watcher-linux-x64-glibc watcher-linux-x64-musl watcher-linux-arm64-glibc @pdf-lib upng standard-fonts @peculiar asn1-schema utils asn1-ecc asn1-x509 asn1-pkcs8 asn1-pfx
asn1-pkcs9 x509 asn1-x509-attr asn1-rsa asn1-csr asn1-cms json-schema asn1-android webcrypto @phenomnomnominal tsquery @phosphor-icons react @pinojs redact @pkgjs parseargs @pkgr
core @playwright test mcp @pmmmwh react-refresh-webpack-plugin @pnpm exe.linux-x64 npm-conf network.ca-file config.env-replace exe.linux-x64-musl exe.linux-arm64 types exe
linux-x64 @polka url @popperjs core @poppinss dumper exception colors @posthog core types browser-common @preact signals-core @prisma get-platform debug fetch-engine engines
engines-version client config instrumentation driver-adapter-utils dev client-runtime-utils query-plan-executor studio-core adapter-pg streams-local @protobufjs utf8 codegen
base64 pool eventemitter fetch float aspromise path inquire @puppeteer browsers @radix-ui react-slot react-primitive react-compose-refs react-context primitive
react-use-layout-effect react-use-controllable-state react-presence react-use-callback-ref react-id react-use-effect-event react-portal react-dismissable-layer react-focus-scope
react-focus-guards react-collection react-direction react-roving-focus react-dialog react-use-size react-arrow react-popper react-use-rect rect react-visually-hidden react-tabs
react-popover react-dropdown-menu number react-menu react-use-previous react-use-is-hydrated react-tooltip react-select react-label react-use-escape-keydown react-toggle
react-separator react-collapsible react-checkbox react-switch react-avatar react-accordion react-radio-group react-scroll-area react-progress react-alert-dialog
react-toggle-group react-slider react-hover-card react-context-menu react-navigation-menu react-aspect-ratio react-toast react-menubar react-toolbar react-accessible-icon
react-form react-password-toggle-field react-one-time-password-field react-icons @react-aria focus interactions utils ssr @react-email render body container head link text button
row hr section column html components preview code-block img tailwind heading markdown font code-inline @react-native normalize-colors codegen js-polyfills babel-plugin-codegen
dev-middleware debugger-frontend gradle-plugin virtualized-lists community-cli-plugin babel-preset debugger-shell assets-registry metro-babel-transformer metro-config asset-utils
@react-native-async-storage async-storage @react-navigation routers core @react-pdf stylesheet font primitives textkit fns types render image layout renderer reconciler
@react-spring core types shared animated rafz @react-stately utils @react-three fiber @react-types shared @redis client json search time-series bloom @redocly ajv openapi-core
config @reduxjs toolkit @remirror core-constants @remix-run router route-pattern @repeaterjs repeater @rolldown pluginutils binding-linux-x64-gnu binding-linux-x64-musl
binding-linux-arm64-gnu plugin-babel binding-linux-arm64-musl binding-darwin-arm64 binding-win32-x64-msvc @rollup rollup-linux-x64-gnu pluginutils rollup-linux-x64-musl
plugin-commonjs plugin-node-resolve plugin-replace plugin-babel rollup-linux-arm64-gnu plugin-terser plugin-json rollup-linux-arm64-musl rollup-darwin-arm64 rollup-win32-x64-msvc
@rspack binding core binding-linux-x64-gnu lite-tapable @rtsao scc @rushstack eslint-patch node-core-library ts-command-line terminal @scalar helpers openapi-types json-magic
types openapi-upgrader @scarf scarf @schematics angular @schummar icu-type-parser @scure base bip39 bip32 @sec-ant readable-stream @selderee plugin-htmlparser2 @semantic-release
error @sentry core node browser conventions opentelemetry react cli server-utils replay browser-utils cli-linux-x64 feedback node-core replay-canvas bundler-plugins types
vercel-edge nextjs babel-plugin-component-annotate utils bundler-plugin-core webpack-plugin server-runtime-injection vite-plugin cloudflare @sentry-internal feedback
replay-canvas replay browser-utils tracing @shadcn registry @shikijs types langs themes engine-oniguruma core engine-javascript vscode-textmate primitive transformers @shuding
opentype.js @sideway formula pinpoint address @sigstore bundle protobuf-specs sign core tuf verify @silvia-odwyer photon-node @simple-git argv-parser args-pathspec @simple-libs
child-process-utils stream-utils @simplewebauthn server browser @sinclair typebox @sindresorhus is merge-streams @sinonjs fake-timers commons samsam @slack types web-api logger
socket-mode @smithy types node-http-handler core signature-v4 fetch-http-handler util-utf8 credential-provider-imds util-buffer-from is-array-buffer protocol-http util-middleware
node-config-provider smithy-client middleware-stack util-hex-encoding util-base64 middleware-endpoint property-provider url-parser middleware-serde util-stream middleware-retry
shared-ini-file-loader config-resolver hash-node util-retry util-defaults-mode-node invalid-dependency middleware-content-length util-defaults-mode-browser util-uri-escape
util-endpoints util-body-length-browser querystring-builder util-body-length-node querystring-parser service-error-classification util-config-provider util-waiter
abort-controller eventstream-codec eventstream-serde-node eventstream-serde-browser md5-js eventstream-serde-config-resolver hash-blob-browser hash-stream-node
eventstream-serde-universal uuid chunked-blob-reader-native chunked-blob-reader middleware-compression @so-ric colorspace @socket.io component-emitter @solana errors codecs-core
codecs-numbers @solid-primitives static-store resize-observer rootless event-listener utils @speed-highlight core @stablelib base64 @standard-schema spec utils @stoplight types
yaml yaml-ast-parser @storybook react-dom-shim icons react global builder-vite addon-docs react-vite addon-a11y csf-plugin addon-vitest addon-links theming components @stripe
stripe-js react-stripe-js @stryker-mutator util @stylistic eslint-plugin @supabase postgrest-js auth-js realtime-js functions-js supabase-js storage-js phoenix ssr node-fetch
@sveltejs acorn-typescript @svgr core babel-plugin-transform-react-native-svg babel-plugin-svg-em-dimensions babel-plugin-replace-jsx-attribute-value plugin-jsx babel-preset
babel-plugin-transform-svg-component babel-plugin-add-jsx-attribute hast-util-to-babel-ast babel-plugin-remove-jsx-attribute babel-plugin-remove-jsx-empty-expression
babel-plugin-svg-dynamic-title plugin-svgo webpack @swc helpers core types counter core-linux-x64-gnu core-linux-x64-musl jest cli core-linux-arm64-gnu @szmarczak http-timer
@tailwindcss oxide node oxide-linux-x64-gnu oxide-linux-x64-musl vite postcss oxide-wasm32-wasi typography oxide-linux-arm64-gnu @tanstack query-core react-query virtual-core
react-virtual store react-store table-core react-table router-core history react-router router-plugin router-utils router-generator virtual-file-routes react-query-devtools
query-devtools devtools-event-client start-plugin-core start-client-core start-storage-context react-start react-start-client react-start-server start-server-core react-start-rsc
start-fn-stubs match-sorter-utils pacer-lite form-core @temporalio common proto @testing-library dom jest-dom react user-event @tiptap core extension-text extension-document
extension-paragraph extension-bold pm extension-hard-break extension-code extension-strike extension-italic extension-heading extension-floating-menu extension-bubble-menu
extension-link extension-underline extension-blockquote extension-code-block extension-list-item extension-bullet-list extension-dropcursor extension-ordered-list
extension-gapcursor starter-kit extensions extension-list react extension-list-keymap extension-horizontal-rule extension-image extension-placeholder extension-table suggestion
extension-text-style extension-text-align extension-mention markdown @tokenizer token inflate @tootallnate once quickjs-emscripten @trpc server @trysound sax @ts-morph common
@tsconfig node14 node10 node16 node12 @tufjs models canonical-json @turbo linux-64 @turf helpers invariant meta @tweenjs tween.js @tybys wasm-util @types node estree react
react-dom json-schema unist chai babel__traverse ms babel__template yargs ws babel__generator babel__core hast aria-query debug send d3-interpolate pg d3-shape d3-time mdast
d3-path trusted-types deep-eql d3-scale d3-color express express-serve-static-core connect serve-static d3-timer yargs-parser istanbul-reports d3-ease istanbul-lib-coverage
body-parser d3-array http-errors range-parser istanbul-lib-report estree-jsx retry lodash use-sync-external-store geojson qs json5 stack-utils prop-types tough-cookie jest mime
d3-selection resolve d3-transition d3-geo semver d3-zoom jsonwebtoken eslint d3-time-format uuid d3-format d3-drag jsdom cors graceful-fs node-fetch eslint-scope
http-cache-semantics normalize-package-data d3-force d3-hierarchy d3-scale-chromatic d3-delaunay d3-quadtree d3-polygon triple-beam d3-fetch d3-brush d3 d3-axis d3-random d3-dsv
d3-contour parse-json d3-dispatch doctrine yauzl whatwg-mimetype mdx aws-lambda pg-pool statuses pako fs-extra ssh2 validator request qrcode react-transition-group caseless
linkify-it js-yaml three markdown-it webxr keyv cookiejar minimatch superagent supertest mdurl set-cookie-parser long methods stats.js cacheable-request raf responselike cookie
luxon mysql http-proxy d3-chord jsesc whatwg-url glob validate-npm-package-name minimist nodemailer bonjour serve-index prismjs html-minifier-terser react-reconciler
sinonjs__fake-timers tedious connect-history-api-fallback bun sockjs katex multer phoenix node-forge web-bluetooth papaparse google.maps react-test-renderer esrecurse bunyan
memcached nlcst sanitize-html shimmer dockerode docker-modem hoist-non-react-statics js-cookie offscreencanvas emscripten lodash-es pdfkit ssh2-streams readable-stream prettier
webidl-conversions leaflet cookie-parser scheduler har-format sax css-font-loading-module hammerjs dom-webcodecs compression dompurify argparse bcryptjs sizzle web-push tmp
canvas-confetti mime-types history better-sqlite3 pngjs mocha oracledb turndown wrap-ansi passport q @typescript typescript-linux-x64 typescript6 typescript-linux-arm64 vfs
@typescript-eslint types typescript-estree visitor-keys scope-manager utils parser tsconfig-utils type-utils eslint-plugin project-service experimental-utils @typespec
ts-http-runtime @ungap structured-clone @unrs resolver-binding-linux-x64-gnu resolver-binding-linux-x64-musl resolver-binding-linux-arm64-gnu @upsetjs venn.js @upstash redis
@urql core @use-gesture core react @valibot to-json-schema @vercel oidc cli-config cli-exec functions nft blob analytics detect-agent sandbox @visx group shape curve scale vendor
point responsive event grid @vitejs plugin-react plugin-vue plugin-react-swc plugin-basic-ssl @vitest spy mocker pretty-format utils expect snapshot runner coverage-v8 ui browser
istanbul-lib-report browser-playwright istanbul-lib-coverage @volar source-map typescript language-core language-service @vscode l10n @vue shared compiler-dom compiler-core
compiler-sfc compiler-ssr reactivity runtime-dom server-renderer runtime-core devtools-api language-core devtools-kit devtools-shared test-utils @vueuse shared core metadata
@webassemblyjs wast-printer wasm-parser wasm-gen wasm-edit utf8 ast helper-wasm-bytecode leb128 wasm-opt helper-buffer helper-api-error helper-wasm-section
floating-point-hex-parser ieee754 helper-numbers @webcontainer env @webgpu types @webpack-cli serve info configtest @whatwg-node promise-helpers fetch node-fetch disposablestack
@workflow serde @wry trie equality context @xhmikosr decompress-tar decompress-tarbz2 decompress-targz decompress decompress-unzip @xmldom xmldom is-dom-node @xstate fsm @xterm
xterm addon-fit @xtuc ieee754 long @xyflow system react @yarnpkg lockfile @yuku-toolchain types @zip.js zip.js @zkochan js-yaml @zone-eu mailsplit
"""
