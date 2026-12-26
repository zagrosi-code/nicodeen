// A stand-in for express: at the end it prints under which address each route answers. An application that nothing hangs up starts by itself; a router never does.
const all = [];
const VERBS = ['get', 'post', 'put', 'patch', 'delete', 'all', 'options', 'head'];
function make(kind) {
  const self = function () {};
  self.kind = kind; self.layers = []; self.hung = false; self.started = false; all.push(self);
  for (const verb of VERBS) Object.defineProperty(self, verb, { value: (path, ...rest) => { if (rest.length) self.layers.push({ verb: verb === 'all' ? 'ALL' : verb.toUpperCase(), path }); return self; } });
  self.use = (...given) => { const path = typeof given[0] === 'string' ? given.shift() : ''; for (const one of given.flat(9)) if (one && one.layers) { one.hung = true; self.layers.push({ path, on: one }); } return self; };
  self.route = path => { const one = {}; for (const verb of VERBS) one[verb] = () => { self.layers.push({ verb: verb.toUpperCase(), path }); return one; }; return one; };
  self.set = self.enable = self.disable = () => self;
  self.listen = () => { self.started = true; return { close() {} }; };
  return self;
}
const express = () => make('app');
express.Router = () => make('router'); express.Router.prototype = {};
express.json = express.urlencoded = express.static = () => () => {};
express.default = express; express.Router.default = express.Router; express.Router.Router = express.Router;
exports.Router = null; exports.json = null; exports.static = null;  // So that Node knows these names.
module.exports = express;
process.on('exit', () => {
  const found = [], walk = (on, front, seen) => { for (const one of on.layers) if (one.on) { if (!seen.includes(one.on)) walk(one.on, front + one.path, [...seen, one.on]); } else found.push(`${one.verb} ${(front + one.path).replace(/\/+/g, '/')}`); };
  for (const one of all) if (one.started || one.kind === 'app' && !one.hung) walk(one, '', [one]);
  const held = all.flatMap(one => one.layers.filter(row => row.verb).map(row => row.path));
  console.log(JSON.stringify({ right: [...new Set(found)], held: [...new Set(held)] }));
});
