const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('app/shell.py', 'utf8');
const start = source.indexOf('  function shareHref(href) {');
const end = source.indexOf('  window.owletShareHref = shareHref;');
assert.ok(start > 0 && end > start, 'shareHref helpers should be present in the shell script');

function loadShareHelpers(shareBase) {
  const context = vm.createContext({
    URL,
    window: {
      location: { origin: 'https://owlet.example' },
      OWLET_SHARE_MODE: Boolean(shareBase),
      OWLET_SHARE_BASE: shareBase,
    },
    SHARE_BASE: shareBase,
  });
  vm.runInContext(
    'var SHARE_BASE = window.OWLET_SHARE_BASE || "";\n' + source.slice(start, end),
    context,
  );
  return context;
}

test('shareHref prefixes inspect and workbench links on a share page', () => {
  const helpers = loadShareHelpers('/share/test-share-token-123456');
  assert.equal(
    helpers.shareHref('/data?focus=2026-07-02T02:00:00.000Z&span=45'),
    '/share/test-share-token-123456/data?focus=2026-07-02T02:00:00.000Z&span=45',
  );
  assert.equal(helpers.shareHref('/night'), '/share/test-share-token-123456/night');
  assert.equal(helpers.shareHref('/rhythms'), '/share/test-share-token-123456/rhythms');
  assert.equal(
    helpers.shareHref('/api/reports/oxygen-dips.pdf?min_duration_seconds=45'),
    '/share/test-share-token-123456/api/reports/oxygen-dips.pdf?min_duration_seconds=45',
  );
  assert.equal(
    helpers.shareHref('https://owlet.example/data?focus=2026-07-02T02:00:00.000Z&span=120'),
    '/share/test-share-token-123456/data?focus=2026-07-02T02:00:00.000Z&span=120',
  );
});

test('shareHref leaves signed-in inspect links unchanged', () => {
  const helpers = loadShareHelpers('');
  assert.equal(
    helpers.shareHref('/data?focus=2026-07-02T02:00:00.000Z&span=45'),
    '/data?focus=2026-07-02T02:00:00.000Z&span=45',
  );
});

test('focus interceptor treats share and unprefixed data links as the same inspect path', () => {
  const helpers = loadShareHelpers('/share/test-share-token-123456');
  assert.equal(helpers.appPathname('/share/test-share-token-123456/data'), '/data');
  assert.equal(helpers.appPathname('/data'), '/data');
  const interceptor = source.slice(
    source.indexOf('    // Any focus deep-link anywhere in the app'),
    source.indexOf('  function focusScrub'),
  );
  assert.match(interceptor, /appPathname\(url\.pathname\) !== '\/data'/);
  assert.doesNotMatch(interceptor, /href\^=/);
  assert.match(source, /shareHref\('\/data\?focus='/);
});
