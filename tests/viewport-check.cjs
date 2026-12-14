// Run with node tests/viewport-check.cjs.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

const source = fs.readFileSync(path.join(__dirname, '../web/platform/telegram.js'), 'utf8');
const listeners = {};
const frames = new Map();
const styles = {};
const flags = {};
let frameId = 0;
const viewport = {
  height: 844, offsetTop: 0, scale: 1,
  addEventListener: (name, fn) => { listeners['viewport.' + name] = fn; },
};
const document = {
  hidden: false,
  documentElement: {
    style: { setProperty: (key, value) => { styles[key] = value; } },
    toggleAttribute: (key, value) => { flags[key] = value; },
  },
  activeElement: { matches: () => true },
  addEventListener: (name, fn) => { listeners['document.' + name] = fn; },
};
const window = {
  innerHeight: 844, innerWidth: 390, visualViewport: viewport,
  addEventListener: (name, fn) => { listeners['window.' + name] = fn; },
};
function tick() {
  const pending = [...frames.values()];
  frames.clear();
  for (const fn of pending) fn();
}
// Exercise the actual viewport controller, before unrelated auth/back-button setup.
vm.runInNewContext(source.slice(0, source.indexOf('  const localUser')) + '})();', {
  window, document, sessionStorage: { getItem: () => '' },
  requestAnimationFrame: fn => { frames.set(++frameId, fn); return frameId; },
});
viewport.height = 480;
listeners['viewport.resize']();
tick();
assert.equal(flags['data-keyboard-open'], true);
assert.equal(styles['--app-height'], '844px');
assert.equal(styles['--app-visible-height'], '480px');
assert.equal(frames.size, 1);

// iOS may pan during a gesture without emitting a scroll event yet.
viewport.offsetTop = 110;
tick();
assert.equal(styles['--app-visible-top'], '110px');
viewport.offsetTop = 170;
tick();
assert.equal(styles['--app-visible-top'], '170px');
assert.equal(frames.size, 1);

// Keyboard dismissal restores normal layout and stops continuous work.
viewport.offsetTop = 0;
viewport.height = 844;
tick();
assert.equal(flags['data-keyboard-open'], false);
assert.equal(frames.size, 0);

// A backgrounded page must not maintain a frame loop.
viewport.height = 480;
listeners['viewport.resize']();
tick();
document.hidden = true;
tick();
assert.equal(frames.size, 0);
document.hidden = false;
listeners['document.visibilitychange']();
tick();
assert.equal(frames.size, 1);
console.log('Viewport regression checks passed');
