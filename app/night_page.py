"""'Tonight' — a narrative night report. Calm, built for the 7am question:
"how was last night?" Rendered through the shared app shell; the night-sky
styling appears in dark theme, a morning-paper rendering in light."""

from __future__ import annotations

from app.shell import render_shell

NIGHT_HEAD = """<style>
    .stars { position: fixed; inset: 0; pointer-events: none; opacity: 0; transition: opacity .4s; }
    :root[data-theme="dark"] .stars { opacity: .5; }
    .stars {
      background-image:
        radial-gradient(1px 1px at 12% 22%, #fff 50%, transparent 50%),
        radial-gradient(1px 1px at 78% 12%, #fff 50%, transparent 50%),
        radial-gradient(1.5px 1.5px at 55% 8%, #cdd6ff 50%, transparent 50%),
        radial-gradient(1px 1px at 32% 6%, #fff 50%, transparent 50%),
        radial-gradient(1px 1px at 90% 38%, #cdd6ff 50%, transparent 50%),
        radial-gradient(1.5px 1.5px at 8% 52%, #fff 50%, transparent 50%);
    }
    .night-nav { display: flex; align-items: baseline; gap: 14px; margin-bottom: 6px; }
    .night-nav button { all: unset; cursor: pointer; color: var(--dim); font-size: 22px;
      padding: 0 6px; border-radius: 8px; }
    .night-nav button:hover:not(:disabled) { color: var(--ink); }
    .night-nav button:disabled { opacity: .25; cursor: default; }
    h1 { font-size: clamp(34px, 6vw, 52px); letter-spacing: -0.025em; line-height: 1.04; margin: 0; }
    h1 small { display: block; font-size: 15px; letter-spacing: 0; color: var(--dim);
      font-weight: 400; margin-top: 10px; }
    .lede { font-size: 17px; line-height: 1.55; color: var(--dim);
      margin: 18px 0 34px; }
    .lede b { color: var(--ink); font-weight: 600; }
    .stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
      gap: 12px; margin-bottom: 34px; }
    .stat { padding: 18px 18px 15px; }
    .stat b { display: block; font-size: clamp(24px, 3.4vw, 32px); letter-spacing: -0.02em;
      font-variant-numeric: tabular-nums; }
    .stat span { font-size: 12px; color: var(--dim); }
    .stat .sub { font-size: 11.5px; color: var(--faint); margin-top: 4px; display: block; }
    .stat.alert b { color: var(--bad); }
    .stat.warnish b { color: var(--warn); }
    .stat.calm b { color: var(--good); }
    .timeline-card { padding: 20px; margin-bottom: 34px; }
    .timeline { display: flex; height: 44px; border-radius: 10px; overflow: hidden;
      background: var(--nodata); position: relative; }
    .timeline span { height: 100%; }
    .timeline .feedshade { position: absolute; top: 0; bottom: 0; background: var(--accent);
      opacity: .28; pointer-events: none; }
    .timeline .feedshade.open { background: var(--warn); opacity: .32; }
    .night-trace { margin: 0 0 18px; }
    .night-trace svg { display: block; width: 100%; height: 72px; background: var(--nodata);
      border-radius: 10px; }
    .night-trace polyline { fill: none; stroke: var(--accent); stroke-width: 1.6;
      vector-effect: non-scaling-stroke; }
    .night-trace.movement polyline { stroke: var(--awake); }
    .night-trace rect.feedshade { fill: var(--accent); opacity: .16; }
    .night-trace rect.feedshade.open { fill: var(--warn); opacity: .18; }
    .night-trace .trace-label { font-size: 12px; color: var(--dim); margin: 0 0 6px; }
    .night-feeds { margin-top: 22px; }
    .night-feeds .section-title { margin-top: 0; }
    .night-feeds .events { margin-bottom: 8px; }
    .night-feeds .event time { flex-basis: 210px; white-space: nowrap; }
    .night-feeds .week-note { margin: 0 0 28px; }
    .night-trace .chart-grid { stroke: color-mix(in srgb, var(--ink) 16%, var(--surface-line));
      stroke-width: .45; opacity: .55; }
    .night-trace .chart-grid.major { opacity: .9; stroke-width: .8; }
    .night-trace .trace-plot { position: relative; padding-left: 34px; padding-bottom: 2px; }
    .night-trace .threshold { stroke: var(--warn); stroke-width: .8; stroke-dasharray: 3 3; opacity: .8; }
    .night-trace .threshold.critical { stroke: var(--bad); }
    .night-trace .trace-threshold { position: absolute; right: 4px; transform: translateY(-110%);
      font-size: 10px; font-weight: 700; color: var(--warn); pointer-events: none; }
    .night-trace .trace-threshold.critical { color: var(--bad); transform: translateY(10%); }
    .night-trace .trace-ylabels { position: absolute; left: 0; top: 0; bottom: 0; width: 26px; pointer-events: none; }
    .night-trace .trace-ylabels span { position: absolute; left: 0; transform: translateY(-50%);
      font-size: 9px; color: var(--faint); font-variant-numeric: tabular-nums; }
    .night-trace-legend { display: flex; flex-wrap: wrap; gap: 12px; margin: 10px 0 22px;
      font-size: 11px; color: var(--dim); }
    .night-trace-legend i { display: inline-block; width: 10px; height: 10px; border-radius: 3px;
      margin-right: 6px; vertical-align: -1px; }
    .night-trace .trace-axis { display: flex; justify-content: space-between; font-size: 10px; color: var(--faint);
      font-variant-numeric: tabular-nums; margin-top: 6px; padding-left: 34px; }
    .tl-axis { display: flex; justify-content: space-between; font-size: 11px;
      color: var(--faint); margin-top: 8px; font-variant-numeric: tabular-nums; }
    .legend { display: flex; flex-wrap: wrap; gap: 18px; font-size: 12px; color: var(--dim);
      margin-top: 14px; }
    .legend i { display: inline-block; width: 10px; height: 10px; border-radius: 3px;
      margin-right: 6px; vertical-align: -1px; }
    .events { display: grid; gap: 10px; margin-bottom: 34px; }
    .event { display: flex; align-items: baseline; gap: 14px; padding: 14px 18px;
      font-size: 14px; flex-wrap: wrap; }
    .event span { min-width: 0; overflow-wrap: anywhere; white-space: pre-wrap; }
    .event .dip-note-list, .event .dip-note-actions, .event .dip-note-form,
    .event .night-note { flex: 1 0 100%; }
    .event time { color: var(--dim); font-variant-numeric: tabular-nums; flex: 0 0 148px; }
    .event .depth { margin-left: auto; color: var(--bad); font-weight: 600;
      font-variant-numeric: tabular-nums; }
    .event.fine { color: var(--dim); }
    .event.fine .tick { color: var(--good); margin-right: 4px; }
    .week { padding: 20px; }
    .week-bars { display: flex; align-items: flex-end; gap: 10px; height: 92px; margin-top: 6px; }
    .wb { flex: 1; display: flex; flex-direction: column; justify-content: flex-end;
      align-items: center; gap: 6px; height: 100%; }
    .wb i { display: flex; flex-direction: column; width: 100%; max-width: 46px;
      border-radius: 6px 6px 2px 2px; overflow: hidden; min-height: 3px; }
    .wb i u { display: block; }
    .wb i .lt { background: var(--sleep-light); flex-grow: 1; }
    .wb i .dp { background: var(--sleep-deep); }
    .wb.tonight i { box-shadow: 0 0 18px var(--accent-soft); }
    .wb span { font-size: 10.5px; color: var(--faint); }
    .wb b { font-size: 11px; color: var(--dim); font-weight: 500;
      font-variant-numeric: tabular-nums; }
    .week .legend { margin-top: 14px; }
    .week-note { font-size: 13px; color: var(--dim); line-height: 1.55; margin: 12px 0 0; }
    .coverage-note { margin-bottom: 12px; }
    .week-note b { color: var(--ink); font-weight: 600; }
    .empty { text-align: center; color: var(--dim); padding: 70px 20px; font-size: 15px; }
  </style>"""

NIGHT_BODY = """<div class="stars" aria-hidden="true"></div>
    <div class="night-nav">
      <button id="prevNight" aria-label="Previous night">‹</button>
      <h1 id="nightTitle">Tonight<small id="nightSub">loading…</small></h1>
      <button id="nextNight" aria-label="Next night">›</button>
    </div>
    <p class="lede" id="lede"></p>
    <div class="report-downloads">
      <a class="report-download" href="/api/reports/oxygen-dips.pdf">Download yesterday's O₂ dip PDF →</a>
      <a class="report-download" href="/api/reports/oxygen-dips.pdf?date=today">Download today's O₂ dip PDF →</a>
      <a class="report-download" href="/api/reports/oxygen-dips.pdf?min_duration_seconds=45">Summary PDF (≥45s) · yesterday →</a>
      <a class="report-download" href="/api/reports/oxygen-dips.pdf?date=today&amp;min_duration_seconds=45">Summary PDF (≥45s) · today →</a>
      <a class="report-download" href="/api/report/weekly">Weekly PDF · this week →</a>
    </div>
    <div id="content"></div>"""

NIGHT_SCRIPTS = """<script>
    const BUCKET_MIN = 5;
    const BUCKET_SEC = BUCKET_MIN * 60;
    // Oxygen severity tiers from the account's settings (defaults until loaded).
    let O2 = window.owletO2(null);
    let rollups = [];
    let careEvents = [];
    let deviceName = 'your little one';
    let nightOffset = 0; // 0 = most recent night
    const SHARE_MODE = !!window.OWLET_SHARE_MODE;

    const el = id => document.getElementById(id);
    const pad = n => String(n).padStart(2, '0');
    const fmtClock = date => {
      let h = date.getHours(); const m = pad(date.getMinutes());
      const ap = h >= 12 ? 'PM' : 'AM'; h = h % 12 || 12;
      return `${h}:${m} ${ap}`;
    };
    const fmtDur = seconds => {
      const totalMinutes = Math.round(seconds / 60);
      const h = Math.floor(totalMinutes / 60), m = totalMinutes % 60;
      return h ? `${h}h ${pad(m)}m` : `${m}m`;
    };

    // The user's night window (default 7 PM -> 7 AM); loaded from preferences in boot().
    let NIGHT = { start: 19 * 60, end: 7 * 60 };
    function nightWindowFrom(prefs) {
      const toMin = (value, fallback) => {
        const m = /^([01]?\\d|2[0-3]):([0-5]\\d)$/.exec(value || '');
        return m ? Number(m[1]) * 60 + Number(m[2]) : fallback;
      };
      const win = { start: toMin(prefs.night_start, 19 * 60), end: toMin(prefs.night_end, 7 * 60) };
      return win.start > win.end ? win : { start: 19 * 60, end: 7 * 60 }; // night must cross midnight
    }

    function nightWindow(offset) {
      // A "night" spans the configured window, local time. The most recent
      // night stays current until the next one begins.
      const now = new Date();
      const anchor = new Date(now);
      if (now.getHours() * 60 + now.getMinutes() < NIGHT.start) anchor.setDate(anchor.getDate() - 1);
      anchor.setDate(anchor.getDate() - offset);
      const start = new Date(anchor);
      start.setHours(Math.floor(NIGHT.start / 60), NIGHT.start % 60, 0, 0);
      const end = new Date(start);
      end.setDate(end.getDate() + 1);
      end.setHours(Math.floor(NIGHT.end / 60), NIGHT.end % 60, 0, 0);
      return { start, end, inProgress: offset === 0 && now < end };
    }

    function bucketsIn({ start, end }) {
      return rollups.filter(row => {
        const t = new Date(row.bucket_start);
        return t >= start && t < end;
      });
    }

    function classify(row) {
      const active = (row.sleep_seconds || 0) + (row.awake_seconds || 0);
      if (!active && (row.avg_heart_rate === null || row.avg_heart_rate === undefined)) return 'nodata';
      if ((row.offline_seconds || 0) > BUCKET_SEC * 0.7) return 'nodata';
      if ((row.sleep_seconds || 0) >= (row.awake_seconds || 0) && (row.sleep_seconds || 0) > 60) {
        return (row.deep_sleep_seconds || 0) >= (row.light_sleep_seconds || 0) ? 'deep' : 'light';
      }
      if ((row.awake_seconds || 0) > 60) return 'awake';
      return 'nodata';
    }

    function nightStats(buckets) {
      let sleep = 0, deep = 0, awake = 0;
      let o2sum = 0, o2n = 0, hrSum = 0, hrN = 0, minO2 = null, minO2At = null;
      buckets.forEach(row => {
        sleep += row.sleep_seconds || 0;
        deep += row.deep_sleep_seconds || 0;
        awake += row.awake_seconds || 0;
        if (row.avg_oxygen_saturation != null) { o2sum += row.avg_oxygen_saturation; o2n++; }
        if (row.avg_heart_rate != null) { hrSum += row.avg_heart_rate; hrN++; }
        if (row.min_oxygen_saturation != null && (minO2 === null || row.min_oxygen_saturation < minO2)) {
          minO2 = row.min_oxygen_saturation; minO2At = new Date(row.bucket_start);
        }
      });
      const suspects = buckets.filter(row => row.suspect_oxygen_saturation != null).map(row => row.suspect_oxygen_saturation);
      const suspectO2 = suspects.length ? Math.min(...suspects) : null;
      return { sleep, deep, awake,
        avgO2: o2n ? o2sum / o2n : null, avgHr: hrN ? hrSum / hrN : null,
        minO2, minO2At, suspectO2, coveredSec: (o2n + 0) * BUCKET_SEC };
    }

    function measurementQuality(buckets) {
      const step = BUCKET_SEC * 1000;
      const slots = new Map();
      for (const row of buckets) {
        const source = row.live_oxygen_samples > 0 ? 'live' : row.backfill_oxygen_samples > 0 ? 'imported' : '';
        if (!source) continue;
        const time = new Date(row.bucket_start).getTime();
        if (!Number.isFinite(time)) continue;
        if (slots.get(time) !== 'live') slots.set(time, source);
      }
      if (!slots.size) return null;
      const times = [...slots.keys()].sort((a, b) => a - b);
      let live = 0, imported = 0, gaps = 0, longestGapSec = 0, gap = 0;
      for (let time = times[0]; time <= times[times.length - 1]; time += step) {
        const source = slots.get(time);
        if (source === 'live') {
          live++;
          gap = 0;
        } else {
          if (source === 'imported') imported++;
          if (gap === 0) gaps++;
          gap += BUCKET_SEC;
          longestGapSec = Math.max(longestGapSec, gap);
        }
      }
      const total = Math.round((times[times.length - 1] - times[0]) / step) + 1;
      return { live, imported, total, gaps: live ? gaps : 0, longestGapSec: live ? longestGapSec : 0 };
    }

    function dipEvents(buckets) {
      // A "dip" groups adjacent 5m buckets whose floor fell under the warning
      // tier — but the
      // bucket span wildly overstates a blip, so we carry the actual seconds
      // bucket over-reports, so we take the seconds actually spent under it
      // (low_oxygen_seconds) and report THAT.
      const dips = [];
      let current = null;
      buckets.forEach(row => {
        const recorded = row.suspect_oxygen_saturation != null ? row.suspect_oxygen_saturation : row.min_oxygen_saturation;
        const low = recorded != null && recorded < O2.warn;
        if (low) {
          const lowSec = row.low_oxygen_seconds != null ? row.low_oxygen_seconds : BUCKET_SEC;
          if (!current) {
            current = { start: new Date(row.bucket_start), end: new Date(row.bucket_start), min: recorded, minAt: new Date(row.bucket_start), lowSec: 0,
                        clean: row.min_oxygen_saturation, changed: row.suspect_oxygen_saturation != null };
          } else {
            if (recorded < current.min) { current.min = recorded; current.minAt = new Date(row.bucket_start); }
            if (row.min_oxygen_saturation != null && (current.clean == null || row.min_oxygen_saturation < current.clean)) current.clean = row.min_oxygen_saturation;
            if (row.suspect_oxygen_saturation != null) current.changed = true;
          }
          current.lowSec += lowSec;
          current.end = new Date(new Date(row.bucket_start).getTime() + BUCKET_SEC * 1000);
        } else if (current) { dips.push(current); current = null; }
      });
      if (current) dips.push(current);
      dips.forEach(d => {
        if (d.changed && (d.clean == null || d.clean > d.min)) {
          d.suspect = d.min;
          d.min = d.clean == null ? null : d.clean;
        }
      });
      return dips;
    }
    function dipDepthText(dip) {
      if (dip.lowSec < 50) {
        const secs = Math.max(5, Math.round(dip.lowSec / 5) * 5);
        return `Momentary dip — about ${secs}s under ${O2.warn}%`;
      }
      return `About ${fmtDur(dip.lowSec)} under ${O2.warn}%`;
    }

    function narrative(stats, dips, inProgress) {
      if (!stats.coveredSec || stats.coveredSec < 1800) {
        return `Not enough readings for this night — the sock may not have been on.`;
      }
      const name = `<b>${deviceName}</b>`;
      const sleepText = `<b>${fmtDur(stats.sleep)}</b> of sleep` +
        (stats.deep ? ` (${fmtDur(stats.deep)} deep)` : '');
      let mood;
      if (!dips.length) mood = 'a smooth night — oxygen held steady the whole way';
      else if (dips.length === 1) mood = dips[0].suspect != null ? `one brief dip around ${fmtClock(dips[0].start)} (${dips[0].min == null ? '' : Math.round(dips[0].min) + '%; '}${Math.round(dips[0].suspect)}% suspect), otherwise steady` : `one brief dip to <b>${Math.round(dips[0].min)}%</b> around ${fmtClock(dips[0].start)}, otherwise steady`;
      else {
        const credibleDips = dips.filter(d => d.min != null);
        mood = credibleDips.length
          ? `<b>${dips.length}</b> dips below ${O2.warn}%, the lowest at <b>${Math.round(Math.min(...credibleDips.map(d => d.min)))}%</b>`
          : `<b>${dips.length}</b> dips below ${O2.warn}%, all with suspect readings`;
      }
      const capName = name.charAt(0) === '<' ? name.replace(/<b>(.)/, (m, c) => '<b>' + c.toUpperCase()) : name;
      const opener = inProgress ? `So far tonight, ${name} has logged` : `${capName} logged`;
      return `${opener} ${sleepText}, with ${mood}.`;
    }

    function feedWindowBounds(feed) {
      const info = window.owletFeedWindow ? window.owletFeedWindow(feed) : null;
      if (!info) {
        const start = Date.parse(feed.at);
        return Number.isFinite(start) ? { start, end: start, open: false, label: 'Feed' } : null;
      }
      const end = info.end != null ? info.end : (info.inProgress ? Date.now() : info.start);
      return {
        start: info.start,
        end: Math.max(end, info.start),
        open: !!info.inProgress,
        label: window.owletFormatFeedWindow ? window.owletFormatFeedWindow(feed) : 'Feed'
      };
    }
    function nightFeedSpans(win) {
      return careEvents
        .filter(event => event.kind === 'Feeding')
        .map(feedWindowBounds)
        .filter(span => span && span.end >= win.start.getTime() && span.start <= win.end.getTime());
    }
    function timelineFeedShades(win) {
      const spanMs = win.end.getTime() - win.start.getTime();
      return nightFeedSpans(win).map(span => {
        const left = Math.max(0, (span.start - win.start.getTime()) / spanMs * 100);
        const right = Math.min(100, (span.end - win.start.getTime()) / spanMs * 100);
        const width = Math.max(0.6, right - left);
        return `<i class="feedshade${span.open ? ' open' : ''}" title="${(window.owletEscapeHtml || String)(span.label)}" style="left:${left.toFixed(2)}%;width:${width.toFixed(2)}%"></i>`;
      }).join('');
    }
    function renderNightTrace(win, buckets, key, label, className) {
      const W = 320, H = 72;
      const spanMs = win.end.getTime() - win.start.getTime();
      const xOf = t => ((t - win.start.getTime()) / spanMs) * W;
      const values = buckets
        .map(row => ({ t: new Date(row.bucket_start).getTime(), y: row[key] }))
        .filter(point => Number.isFinite(point.t) && point.y != null);
      let shades = nightFeedSpans(win).map(span => {
        const x0 = Math.max(0, xOf(span.start));
        const x1 = Math.min(W, xOf(span.end));
        return `<rect class="feedshade${span.open ? ' open' : ''}" x="${x0.toFixed(2)}" y="0" width="${Math.max(1.2, x1 - x0).toFixed(2)}" height="${H}"><title>${(window.owletEscapeHtml || String)(span.label)}</title></rect>`;
      }).join('');
      if (!values.length) {
        return `<div class="night-trace ${className}"><p class="trace-label">${label}</p>
          <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">${shades}</svg></div>`;
      }
      let min = Math.min(...values.map(point => point.y));
      let max = Math.max(...values.map(point => point.y));
      if (key === 'avg_oxygen_saturation') { min = Math.min(min, 90); max = Math.max(max, 100); }
      else { min = Math.min(min, 0); }
      if (max - min < 1) max = min + 1;
      const yOf = value => (H - 4) - ((value - min) / (max - min)) * (H - 10);
      const coords = values.map(point => `${xOf(point.t).toFixed(1)},${yOf(point.y).toFixed(1)}`).join(' ');
      const yMajor = key === 'avg_oxygen_saturation' ? 5 : 10;
      const yMinor = key === 'avg_oxygen_saturation' ? 1 : yMajor;
      let grid = '';
      const yLabels = [];
      for (let value = Math.ceil(min / yMinor) * yMinor; value <= max; value += yMinor) {
        const y = yOf(value);
        const major = Math.abs(value / yMajor - Math.round(value / yMajor)) < 0.001;
        grid += `<line class="chart-grid${major ? ' major' : ''}" x1="0" x2="${W}" y1="${y.toFixed(1)}" y2="${y.toFixed(1)}"/>`;
        if (major) yLabels.push(`<span style="top:${(y / H * 100).toFixed(1)}%">${Math.round(value)}${key === 'avg_oxygen_saturation' ? '%' : ''}</span>`);
      }
      if (!yLabels.length) {
        yLabels.push(`<span style="top:8%">${Math.round(max)}${key === 'avg_oxygen_saturation' ? '%' : ''}</span>`);
        yLabels.push(`<span style="top:92%">${Math.round(min)}${key === 'avg_oxygen_saturation' ? '%' : ''}</span>`);
      }
      const xMinor = spanMs >= 60 * 60 * 1000 ? 15 * 60 * 1000 : 5 * 60 * 1000;
      const xMajor = spanMs >= 6 * 60 * 60 * 1000 ? 3 * 60 * 60 * 1000 : 60 * 60 * 1000;
      for (let t = Math.ceil(win.start.getTime() / xMinor) * xMinor; t <= win.end.getTime(); t += xMinor) {
        const x = xOf(t).toFixed(1);
        const major = Math.abs(t % xMajor) < 1 || Math.abs((t % xMajor) - xMajor) < 1;
        grid += `<line class="chart-grid${major ? ' major' : ''}" x1="${x}" x2="${x}" y1="0" y2="${H}"/>`;
      }
      let thresholds = '';
      const thresholdLabels = [];
      if (key === 'avg_oxygen_saturation') {
        [O2.warn, O2.critical].forEach(value => {
          if (value < min || value > max) return;
          const y = yOf(value);
          const critical = value === O2.critical;
          thresholds += `<line class="threshold${critical ? ' critical' : ''}" x1="0" x2="${W}" y1="${y.toFixed(1)}" y2="${y.toFixed(1)}"/>`;
          thresholdLabels.push(`<span class="trace-threshold${critical ? ' critical' : ''}" style="top:${(y / H * 100).toFixed(1)}%">${value}%</span>`);
        });
      }
      const xLabels = [`<span>${fmtClock(win.start)}</span>`];
      for (let t = win.start.getTime() + xMajor; t < win.end.getTime(); t += xMajor) {
        if (win.end.getTime() - t < 45 * 60 * 1000) continue;
        xLabels.push(`<span>${fmtClock(new Date(t))}</span>`);
      }
      xLabels.push(`<span>${fmtClock(win.end)}</span>`);
      return `<div class="night-trace ${className}"><p class="trace-label">${label}</p>
        <div class="trace-plot"><svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">${shades}${grid}${thresholds}<polyline points="${coords}"/></svg>
        <div class="trace-ylabels">${yLabels.join('')}</div>${thresholdLabels.join('')}</div>
        <div class="trace-axis">${xLabels.join('')}</div></div>`;
    }

    function renderTimeline(window, buckets) {
      const byTime = new Map(buckets.map(row => [new Date(row.bucket_start).getTime(), row]));
      const colors = { deep: 'var(--sleep-deep)', light: 'var(--sleep-light)', awake: 'var(--awake)', nodata: 'transparent' };
      let spans = '';
      for (let t = window.start.getTime(); t < window.end.getTime(); t += BUCKET_SEC * 1000) {
        const row = byTime.get(t);
        const cls = row ? classify(row) : 'nodata';
        spans += `<span style="flex:1;background:${colors[cls]}"></span>`;
      }
      spans += timelineFeedShades(window);
      const axis = [];
      for (let k = 0; k <= 4; k++) {
        const d = new Date(window.start.getTime() + (window.end - window.start) * k / 4);
        axis.push(`<span>${fmtClock(d)}</span>`);
      }
      const nightFocus = encodeURIComponent(window.start.toISOString());
      const nightSpan = Math.round((window.end - window.start) / 60000);
      return `<div class="timeline-card card"><h2 class="section-title">The night, minute by minute
        <a href="${(window.owletShareHref || (href => href))('/data?focus=' + nightFocus + '&span=' + nightSpan)}" data-workbench style="float:right;color:var(--accent);text-decoration:none;text-transform:none;letter-spacing:0">raw trace →</a></h2>
        <div class="timeline">${spans}</div>
        <div class="tl-axis">${axis.join('')}</div>
        <div class="legend">
          <span><i style="background:var(--sleep-deep)"></i>Deep sleep</span>
          <span><i style="background:var(--sleep-light)"></i>Light sleep</span>
          <span><i style="background:var(--awake)"></i>Awake</span>
          <span><i style="background:var(--nodata);border:1px solid var(--surface-line)"></i>No signal</span>
        </div></div>`;
    }

    function renderQuality(quality) {
      if (!quality) return '';
      const imported = quality.imported ? ` · ${quality.imported} from Owlet history only` : '';
      const gap = quality.longestGapSec ? ` · longest gap in live data ${fmtDur(quality.longestGapSec)}` : '';
      return `<p class="week-note coverage-note"><b>Live oxygen:</b> ${quality.live} of ${quality.total} five-minute blocks between the first and last oxygen readings${imported}${gap}.</p>`;
    }

    function renderStats(stats, dips) {
      const minO2Text = (stats.minO2 != null
        ? `<b>${Math.round(stats.minO2)}%</b><span>lowest O₂</span><span class="sub">${stats.minO2At ? 'at ' + fmtClock(stats.minO2At) : ''}</span>` : `<b>—</b><span>lowest O₂</span>`) + (stats.suspectO2 != null && (stats.minO2 == null || stats.suspectO2 < stats.minO2) ? '<span class="sub">' + Math.round(stats.suspectO2) + '% suspect (excluded)</span>' : '');
      return `<div class="stats">
        <div class="stat card"><b>${fmtDur(stats.sleep)}</b><span>total sleep</span>
          <span class="sub">${fmtDur(stats.deep)} deep · ${fmtDur(stats.awake)} awake</span></div>
        <div class="stat card"><b>${stats.avgO2 != null ? stats.avgO2.toFixed(1) + '%' : '—'}</b><span>average O₂</span></div>
        <div class="stat card ${stats.minO2 != null && stats.minO2 < O2.critical ? 'alert' : stats.minO2 != null && stats.minO2 < O2.warn ? 'warnish' : ''}">${minO2Text}</div>
        <div class="stat card"><b>${stats.avgHr != null ? Math.round(stats.avgHr) : '—'}</b><span>avg heart rate (bpm)</span></div>
        <div class="stat card ${dips.length ? 'alert' : 'calm'}"><b>${dips.length}</b><span>O₂ dips below ${O2.warn}%</span></div>
      </div>`;
    }

    function renderEvents(dips) {
      const notesApi = window.owletDipNotes;
      const escape = window.owletEscapeHtml || (text => String(text));
      const windows = dips.map(dip => ({
        start: dip.start.getTime(),
        end: dip.end.getTime() + BUCKET_SEC * 1000
      }));
      const noteEvents = (notesApi && notesApi.cache && notesApi.cache().length)
        ? notesApi.cache()
        : careEvents;
      const assigned = notesApi && notesApi.assign
        ? notesApi.assign(noteEvents, windows)
        : { attached: dips.map(() => []), unmatched: [] };
      const items = dips.map((dip, index) => {
        // center on the run's lowest bucket — the focus modal marks this moment
        const focus = new Date(dip.minAt.getTime() + BUCKET_SEC * 500).toISOString();
        const label = encodeURIComponent((dip.suspect != null ? 'Dip to ' + Math.round(dip.suspect) + '% (suspect)' : 'Dip to ' + Math.round(dip.min) + '%'));
        const inspectHref = (window.owletShareHref || (href => href))(`/data?focus=${encodeURIComponent(focus)}&span=45&label=${label}`);
        const notes = assigned.attached[index] || [];
        const prefix = 'night-dip-' + index;
        const noteHtml = notesApi ? notesApi.listHtml(notes, prefix)
          : notes.map(note => `<span class="night-note">${escape(note.note || '')}</span>`).join('');
        return `<div class="event card">
        <a href="${inspectHref}" title="Open the raw trace around this dip" style="text-decoration:none;color:inherit">
        <time>${fmtClock(dip.start)}</time>
        <span>${dipDepthText(dip)}</span>
        <span class="depth">↓ ${dip.min == null ? '—' : Math.round(dip.min) + '%'}${dip.suspect != null ? ' (' + Math.round(dip.suspect) + '% suspect)' : ''} →</span></a>
        ${noteHtml}</div>`;
      }).join('');
      const win = nightWindow(nightOffset);
      const unmatched = (assigned.unmatched || []).filter(note => {
        const at = Date.parse(note.at);
        return at >= win.start.getTime() && at < win.end.getTime();
      });
      const unmatchedHtml = unmatched.length
        ? `<section><h2 class="section-title">Care notes</h2>${unmatched.map(note => {
            const actions = SHARE_MODE || !notesApi ? ''
              : `<span class="dip-note-actions"><button type="button" data-note-edit="${note.id}">Edit</button>`
                + `<button type="button" data-note-delete="${note.id}">Delete</button></span>`;
            return `<div class="event card"><time>${fmtClock(new Date(note.at))}</time><span>${escape(note.note || '')}</span>${actions}</div>`;
          }).join('')}</section>`
        : '';
      const empty = dips.length ? ''
        : `<div class="event card fine"><span class="tick">✓</span>No dips below ${O2.warn}% — nothing to review.</div>`;
      const general = SHARE_MODE || !notesApi ? ''
        : `<div class="dip-note-actions"><button type="button" data-note-open="night-now">Add note at this time</button></div>`;
      return `<section><h2 class="section-title">Oxygen events</h2><div class="events">${empty}${items}</div>
        ${general}
        <p class="week-note">These rows still group neighbouring 5-minute buckets. Open a dip to see each individual raw recovery to the second.</p></section>`
        + unmatchedHtml;
    }

    function renderFeeds(win) {
      const feeds = careEvents
        .filter(event => event.kind === 'Feeding')
        .filter(event => {
          const at = Date.parse(event.at);
          return Number.isFinite(at) && at >= win.start.getTime() && at < win.end.getTime();
        })
        .sort((a, b) => Date.parse(a.at) - Date.parse(b.at));
      if (!feeds.length) return '';
      const rows = feeds.map(feed => {
        const windowLabel = window.owletFormatFeedWindow
          ? window.owletFormatFeedWindow(feed)
          : fmtClock(new Date(feed.at));
        const summary = window.owletFormatFeedEvent
          ? window.owletFormatFeedEvent(feed)
          : (feed.note || feed.method || 'feed');
        return `<div class="event card"><time>${(window.owletEscapeHtml || String)(windowLabel)}</time><span>${(window.owletEscapeHtml || String)(summary)}</span></div>`;
      }).join('');
      const totalMl = feeds.reduce((sum, feed) => sum + ((window.owletFeedAmountMl && window.owletFeedAmountMl(feed)) || 0), 0);
      const totalMin = feeds.reduce((sum, feed) => sum + (feed.method === 'nursing' ? ((window.owletFeedDurationMin && window.owletFeedDurationMin(feed)) || feed.duration_min || 0) : 0), 0);
      const bits = [];
      if (totalMl) bits.push((window.owletFormatFeedMl && window.owletFormatFeedMl(totalMl)) || (Math.round(totalMl) + ' ml'));
      if (totalMin) bits.push(Math.round(totalMin) + ' min nursed');
      return `<section class="night-feeds"><h2 class="section-title">Feeds</h2><div class="events">${rows}</div>
        ${bits.length ? `<p class="week-note">${bits.join(' · ')}</p>` : ''}</section>`;
    }

    function renderWeek() {
      const bars = [];
      let maxSleep = 1;
      const nights = [];
      for (let offset = 13; offset >= 0; offset--) {
        const win = nightWindow(offset);
        const stats = nightStats(bucketsIn(win));
        nights.push({ offset, win, stats });
        if (offset <= 6) maxSleep = Math.max(maxSleep, stats.sleep);
      }
      nights.filter(n => n.offset <= 6).forEach(({ offset, win, stats }) => {
        const height = Math.round((stats.sleep / maxSleep) * 100);
        const deepFrac = stats.sleep ? stats.deep / stats.sleep : 0;
        const label = offset === 0 ? 'tonight'
          : win.start.toLocaleDateString([], { weekday: 'short' });
        const detail = stats.sleep
          ? `${fmtDur(stats.deep)} deep · ${fmtDur(Math.max(0, stats.sleep - stats.deep))} light · ${fmtDur(stats.awake)} awake`
          : 'no readings';
        bars.push(`<div class="wb ${offset === 0 ? 'tonight' : ''}" title="${detail}">
          <b>${stats.sleep ? fmtDur(stats.sleep) : ''}</b>
          <i style="height:${Math.max(3, height)}%">
            <u class="lt"></u><u class="dp" style="height:${Math.round(deepFrac * 100)}%"></u>
          </i><span>${label}</span></div>`);
      });

      // week-over-week trend lines; only speak when both weeks have real nights
      const covered = n => n.stats.coveredSec >= 1800;
      const thisWeek = nights.filter(n => n.offset <= 6 && covered(n));
      const lastWeek = nights.filter(n => n.offset > 6 && covered(n));
      const mean = (list, pick) => list.length ? list.reduce((a, n) => a + pick(n.stats), 0) / list.length : null;
      const fragment = (label, pick) => {
        const now = mean(thisWeek, pick);
        if (now == null) return '';
        const before = lastWeek.length >= 3 ? mean(lastWeek, pick) : null;
        let delta = '';
        if (before != null && Math.abs(now - before) >= 300) {
          delta = ` (${now > before ? 'up' : 'down'} ${fmtDur(Math.abs(now - before))} on last week)`;
        }
        return `<b>${fmtDur(now)}</b> ${label}${delta}`;
      };
      const provisional = thisWeek.length < 4
        ? `Only ${thisWeek.length} night${thisWeek.length === 1 ? '' : 's'} recorded so far, so these will move around. `
        : '';
      const parts = [
        fragment('of sleep', s => s.sleep),
        fragment('of it deep', s => s.deep),
        fragment('awake overnight', s => s.awake),
      ].filter(Boolean);
      const note = parts.length ? `Averaging ${parts.join(', ')} per night.` : '';
      return `<section><div class="week card"><h2 class="section-title">The last seven nights</h2>
        <div class="week-bars">${bars.join('')}</div>
        <div class="legend">
          <span><i style="background:var(--sleep-deep)"></i>Deep</span>
          <span><i style="background:var(--sleep-light)"></i>Light</span>
        </div>
        ${note ? `<p class="week-note">${provisional}${note}</p>` : ''}
        </div></section>`;
    }

    function render() {
      const win = nightWindow(nightOffset);
      const buckets = bucketsIn(win);
      const stats = nightStats(buckets);
      const dips = dipEvents(buckets);
      const label = win.start.toLocaleDateString([], { weekday: 'long', month: 'long', day: 'numeric' });
      el('nightTitle').childNodes[0].textContent = nightOffset === 0 ? (win.inProgress ? 'Tonight' : 'Last night') : 'The night of';
      el('nightSub').textContent = `${label}${win.inProgress ? ' · still collecting' : ''}`;
      el('lede').innerHTML = narrative(stats, dips, win.inProgress);
      el('nextNight').disabled = nightOffset === 0;
      el('prevNight').disabled = nightOffset >= 6;
      if (!stats.coveredSec || stats.coveredSec < 1800) {
        el('content').innerHTML = `<div class="empty">No night to report here yet.<br/>
          Readings appear once the sock has been worn overnight.</div>` + renderWeek();
        return;
      }
      el('content').innerHTML = renderStats(stats, dips) + renderQuality(measurementQuality(buckets))
        + renderTimeline(win, buckets)
        + renderNightTrace(win, buckets, 'avg_oxygen_saturation', 'Oxygen overnight', 'oxygen')
        + renderNightTrace(win, buckets, 'avg_movement', 'Movement overnight', 'movement')
        + '<div class="night-trace-legend"><span><i style="background:var(--accent)"></i>Oxygen overnight</span><span><i style="background:var(--warn)"></i>Movement overnight</span><span>Clock times are local</span></div>'
        + renderEvents(dips) + renderFeeds(win) + renderWeek();
    }

    async function boot() {
      try {
        const [rollupData, accounts, eventData] = await Promise.all([
          window.owletFetch('/api/rollups?bucket=5m&hours=336&limit=100000').then(r => r.json()),
          window.owletFetch('/api/accounts').then(r => r.json()),
          window.owletFetch('/api/events?hours=336&limit=2000').then(r => r.json()).catch(() => ({ events: [] }))
        ]);
        rollups = rollupData.rollups || [];
        careEvents = eventData.events || [];
        if (window.owletDipNotes) await window.owletDipNotes.load();
        const account = window.owletSelectedFrom(accounts.accounts || []);
        const prefs = (account && account.dashboard_preferences) || {};
        if (prefs.baby_name) deviceName = window.owletEscapeHtml(prefs.baby_name);
        O2 = window.owletO2(prefs);
        NIGHT = nightWindowFrom(prefs);
      } catch (error) {
        el('lede').textContent = 'Could not load readings — is the collector running?';
        return;
      }
      render();
      el('content').addEventListener('click', async event => {
        if (SHARE_MODE) return;
        const notesApi = window.owletDipNotes;
        if (!notesApi) return;
        const openBtn = event.target.closest && event.target.closest('[data-note-open]');
        if (openBtn) {
          event.preventDefault();
          const prefix = openBtn.getAttribute('data-note-open');
          const win = nightWindow(nightOffset);
          const dips = dipEvents(bucketsIn(win));
          let at = new Date();
          let start = '';
          let end = '';
          const match = /^night-dip-(\d+)$/.exec(prefix || '');
          if (match && dips[Number(match[1])]) {
            const dip = dips[Number(match[1])];
            const bucketStart = dip.start.getTime();
            const bucketEnd = dip.end.getTime() + BUCKET_SEC * 1000;
            const resolved = notesApi.resolveAnchor
              ? await notesApi.resolveAnchor(bucketStart, bucketEnd)
              : null;
            if (resolved) {
              at = new Date(resolved.at);
              start = resolved.dip_start_at;
              end = resolved.dip_end_at;
            } else {
              at = dip.minAt || dip.start;
              start = '';
              end = '';
            }
          }
          if (notesApi.openForm) notesApi.openForm(openBtn, notesApi.formHtml(prefix, at.toISOString(), start, end, null));
          else {
            openBtn.insertAdjacentHTML('afterend', notesApi.formHtml(prefix, at.toISOString(), start, end, null));
            const field = el('content').querySelector('textarea');
            if (field) field.focus();
          }
          return;
        }
        const chip = event.target.closest && event.target.closest('[data-note-chip]');
        if (chip) {
          const area = chip.closest('form') && chip.closest('form').querySelector('textarea');
          if (area) area.value = chip.getAttribute('data-note-chip') || '';
          return;
        }
        const editBtn = event.target.closest && event.target.closest('[data-note-edit]');
        if (editBtn) {
          const note = (notesApi.cache() || careEvents).find(item => String(item.id) === String(editBtn.getAttribute('data-note-edit')));
          if (note) {
            const host = editBtn.closest('.dip-note') || editBtn.closest('.event') || editBtn.parentElement;
            host.insertAdjacentHTML('afterend', notesApi.formHtml('edit', note.at, note.dip_start_at || '', note.dip_end_at || '', note));
            const field = el('content').querySelector('form[data-note-id] textarea');
            if (field) field.focus();
          }
          return;
        }
        const deleteBtn = event.target.closest && event.target.closest('[data-note-delete]');
        if (deleteBtn) {
          await window.owletFetch('/api/events/' + deleteBtn.getAttribute('data-note-delete'), { method: 'DELETE' });
          const eventData = await window.owletFetch('/api/events?hours=336&limit=2000').then(r => r.json());
          careEvents = eventData.events || [];
          await notesApi.load();
          render();
        }
      });
      el('content').addEventListener('submit', async event => {
        const form = event.target.closest && event.target.closest('form[data-note-form]');
        if (!form || SHARE_MODE) return;
        event.preventDefault();
        const text = (form.querySelector('textarea').value || '').trim();
        if (!text) return;
        const id = form.getAttribute('data-note-id');
        const notesApi = window.owletDipNotes;
        const payload = {
          kind: 'Dip note',
          note: text,
          at: (notesApi && notesApi.timeFromForm ? notesApi.timeFromForm(form) : null)
            || form.getAttribute('data-note-at') || new Date().toISOString(),
          dip_start_at: form.getAttribute('data-dip-start') || null,
          dip_end_at: form.getAttribute('data-dip-end') || null
        };
        if (payload.dip_start_at && payload.dip_end_at) {
          const noteMs = Date.parse(payload.at);
          const startMs = Date.parse(payload.dip_start_at);
          const endMs = Date.parse(payload.dip_end_at);
          const distance = noteMs < startMs ? startMs - noteMs : (noteMs > endMs ? noteMs - endMs : 0);
          if (distance > 120000) {
            payload.dip_start_at = null;
            payload.dip_end_at = null;
          }
        }
        const response = id
          ? await window.owletFetch('/api/events/' + id, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ note: text, at: payload.at, dip_start_at: payload.dip_start_at, dip_end_at: payload.dip_end_at }) })
          : await window.owletFetch('/api/events', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
        if (!response.ok) { alert('Could not save the note — try again.'); return; }
        const eventData = await window.owletFetch('/api/events?hours=336&limit=2000').then(r => r.json());
        careEvents = eventData.events || [];
        if (window.owletDipNotes) await window.owletDipNotes.load();
        render();
      });
      el('prevNight').addEventListener('click', () => { nightOffset = Math.min(6, nightOffset + 1); render(); });
      el('nextNight').addEventListener('click', () => { nightOffset = Math.max(0, nightOffset - 1); render(); });
      setInterval(async () => {   // keep "still collecting" nights fresh
        if (nightOffset !== 0 || document.hidden) return;
        const data = await window.owletFetch('/api/rollups?bucket=5m&hours=336&limit=100000').then(r => r.json()).catch(() => null);
        if (data) { rollups = data.rollups || rollups; render(); }
      }, 300000);
    }
    boot();
  </script>"""


def render_night_page(*, share_mode: bool = False, share_base: str = "") -> str:
    return render_shell(
        view="night",
        title="Tonight",
        head=NIGHT_HEAD,
        body=NIGHT_BODY,
        scripts=NIGHT_SCRIPTS,
        share_mode=share_mode,
        share_base=share_base,
    )
