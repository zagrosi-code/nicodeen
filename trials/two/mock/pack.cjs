// A stand-in for packages that make something of a router: `same` gives it back, `box` keeps what it is given as members, `wrap` a handler that has it.
const { inherits } = require('node:util');
exports.same = one => one;
exports.box = one => ({ ...one });
exports.Box = class { constructor(one, two) { if (one && one.layers) { this.app = this.router = one; } else Object.assign(this, one); if (two) this.other = two; } };
exports.wrap = one => { const self = () => {}; self.kind = 'router'; self.layers = [{ path: '', on: one }]; one.hung = true; self.app = self.router = one; return self; };
