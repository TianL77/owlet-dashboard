const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('app/shell.py', 'utf8');
const start = source.indexOf('  var FOCUS_DIP_WINDOW_SECONDS');
const end = source.indexOf('  function renderFocusDips');
assert.ok(start > 0 && end > start, 'overlay helpers should be present in the shell script');

const context = vm.createContext({
  Date,
  Number,
  Math,
  String,
  window: { owletO2: () => ({ warn: 90, critical: 86 }) },
  shellPrefs: () => ({ movement_source: 'raw' }),
  focusOffline: (row) => !!(row.sock_disconnected || row.oxygen_saturation <= 0),
  focusMovementValue: (row) => (row.movement != null ? Number(row.movement) : 0),
  focusClockSeconds: (iso) => {
    const d = new Date(iso);
    return String(d.getUTCHours()).padStart(2, '0') + ':'
      + String(d.getUTCMinutes()).padStart(2, '0') + ':'
      + String(d.getUTCSeconds()).padStart(2, '0');
  },
});
vm.runInContext(source.slice(start, end), context);

test('short dip overlay uses the same 2-minute window aligned to :00 or :30', () => {
  const bounds = context.focusDipTraceBounds({
    start_at: '2026-07-02T02:00:05Z',
    recovery_at: '2026-07-02T02:00:15Z',
    last_low_at: '2026-07-02T02:00:10Z',
  });
  assert.equal(bounds.windowSeconds, 120);
  assert.equal(bounds.end - bounds.start, 120000);
  assert.equal(new Date(bounds.start).getSeconds() % 30, 0);
  assert.ok(bounds.start <= Date.parse('2026-07-02T01:59:50Z'));
  assert.ok(bounds.end >= Date.parse('2026-07-02T02:00:30Z'));
});

test('unresolved dip overlay still uses a fixed window around the last low sample', () => {
  const bounds = context.focusDipTraceBounds({
    start_at: '2026-07-02T02:00:05Z',
    recovery_at: null,
    last_low_at: '2026-07-02T02:00:10Z',
  });
  assert.equal(bounds.windowSeconds, 120);
  assert.ok(bounds.end >= Date.parse('2026-07-02T02:00:25Z'));
});

test('overlay chart plots zero movement and includes warn line plus clock ticks', () => {
  const dip = {
    start_at: '2026-07-02T02:00:05Z',
    recovery_at: '2026-07-02T02:00:15Z',
    last_low_at: '2026-07-02T02:00:10Z',
  };
  const rows = [
    { recorded_at: '2026-07-02T02:00:00Z', oxygen_saturation: 97, heart_rate: 128, movement: 0, sleep_state: '8' },
    { recorded_at: '2026-07-02T02:00:05Z', oxygen_saturation: 88, heart_rate: 140, movement: 0, sleep_state: '8' },
    { recorded_at: '2026-07-02T02:00:10Z', oxygen_saturation: 87, heart_rate: 146, movement: 0, sleep_state: '1' },
    { recorded_at: '2026-07-02T02:00:15Z', oxygen_saturation: 94, heart_rate: 130, movement: 0, sleep_state: '15' },
    { recorded_at: '2026-07-02T02:00:20Z', oxygen_saturation: 96, heart_rate: 128, movement: 0, sleep_state: '8' },
  ];
  const html = context.focusDipOverlayChart(dip, rows, 90, 86);
  assert.match(html, /<svg /);
  assert.match(html, /class="threshold"/);
  assert.match(html, /2-min window/);
  assert.match(html, /5 s gridlines/);
  assert.match(html, /labels every 15 s/);
  assert.match(html, /:15/);
  assert.match(html, /class="major/);
  assert.match(html, /style="left:/);
  assert.match(html, /Movement raw 0–0/);
  assert.match(html, /O₂ %/);
  assert.match(html, /HR bpm/);
  assert.match(html, /warning 90%/);
  assert.match(html, /critical 86%/);
  assert.match(html, /sleep-band light/);
  assert.match(html, /sleep-band awake/);
  assert.match(html, /Deep sleep/);
  assert.match(html, /Light sleep/);
  assert.match(html, /Awake/);
});

test('motion-trimmed overlay covers the motion sample inside the fixed window', () => {
  const bounds = context.focusDipTraceBounds({
    start_at: '2026-07-02T02:00:05Z',
    recovery_at: null,
    motion_at: '2026-07-02T02:00:15Z',
    last_low_at: '2026-07-02T02:00:10Z',
  });
  assert.equal(bounds.windowSeconds, 120);
  assert.ok(bounds.end >= Date.parse('2026-07-02T02:00:30Z'));
});

test('overlay draws the movement artifact threshold when movement reaches it', () => {
  const dip = {
    start_at: '2026-07-02T02:00:05Z',
    recovery_at: '2026-07-02T02:00:15Z',
    last_low_at: '2026-07-02T02:00:10Z',
  };
  const rows = [
    { recorded_at: '2026-07-02T02:00:00Z', oxygen_saturation: 97, heart_rate: 128, movement: 2, sleep_state: '8' },
    { recorded_at: '2026-07-02T02:00:05Z', oxygen_saturation: 88, heart_rate: 140, movement: 18, sleep_state: '1' },
    { recorded_at: '2026-07-02T02:00:10Z', oxygen_saturation: 87, heart_rate: 146, movement: 4, sleep_state: '8' },
    { recorded_at: '2026-07-02T02:00:15Z', oxygen_saturation: 94, heart_rate: 130, movement: 1, sleep_state: '8' },
    { recorded_at: '2026-07-02T02:00:20Z', oxygen_saturation: 96, heart_rate: 128, movement: 0, sleep_state: '8' },
  ];
  const html = context.focusDipOverlayChart(dip, rows, 90, 86);
  assert.match(html, /motion-threshold/);
  assert.match(html, /movement 15/);
});
