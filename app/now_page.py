"""'Today' — the app's home. The ten-second check: live vitals with personal
context, today so far, and doors into the deeper views. The hero charts are
touchable: tap or hold to read a value, pull right to scroll back in time.
Chips open detail sheets, and care events (O₂ on/off, sock off…) can be
logged and show up as markers on the charts."""

from __future__ import annotations

from app.shell import render_shell

NOW_HEAD = """  <style>
    .today-head { display: flex; justify-content: space-between; align-items: flex-start;
      flex-wrap: wrap; gap: 8px 16px; margin-bottom: 22px; }
    .status-line { font-size: 17px; color: var(--dim); line-height: 1.5; margin: 0;
      max-width: 70ch; flex: 1 1 320px; }
    .status-line .st-short { display: none; }
    /* Phones: one line — short status text beside a compact picker. */
    @media (max-width: 640px) {
      .today-head { flex-wrap: nowrap; align-items: center; }
      .status-line { flex: 1 1 auto; min-width: 0; font-size: 15px; white-space: nowrap;
        overflow: hidden; text-overflow: ellipsis; }
      .status-line .st-full { display: none; }
      .status-line .st-short { display: inline; }
      .range-seg button, .range-seg .rs-custom { font-size: 11px; padding: 4px 7px; }
    }
    .status-line b { color: var(--ink); font-weight: 600; }
    .range-seg { display: flex; background: var(--accent-soft); border-radius: 999px;
      padding: 3px; margin-left: auto; flex: 0 0 auto; }
    .range-seg button { all: unset; cursor: pointer; font-size: 12px; font-weight: 600;
      color: var(--dim); padding: 5px 11px; border-radius: 999px;
      font-variant-numeric: tabular-nums; }
    .range-seg button.active { background: var(--surface); color: var(--accent);
      box-shadow: 0 2px 8px rgba(0, 0, 0, .12); }
    .range-seg .rs-custom { font-size: 12px; font-weight: 600; color: var(--accent);
      background: var(--surface); padding: 5px 11px; border-radius: 999px;
      box-shadow: 0 2px 8px rgba(0, 0, 0, .12); }
    .range-seg .rs-custom[hidden] { display: none; }
    .hero { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-bottom: 14px; }
    @media (max-width: 640px) { .hero { grid-template-columns: 1fr; } }
    .hero-minor { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-bottom: 8px; }
    .vital { padding: 22px 22px 76px; position: relative; overflow: hidden;
      touch-action: pan-y; user-select: none; -webkit-user-select: none; cursor: grab; }
    .vital.dragging { cursor: grabbing; }
    .vital.placing { cursor: crosshair; }
    .vital .label { font-size: 12px; letter-spacing: .12em; text-transform: uppercase;
      color: var(--faint); font-weight: 700; }
    .vital .value { font-size: clamp(56px, 9vw, 84px); line-height: 1.02;
      letter-spacing: -0.03em; font-variant-numeric: tabular-nums; }
    .vital .value small { font-size: 22px; color: var(--dim); font-weight: 500;
      letter-spacing: 0; }
    .vital.minor { padding: 16px 18px 58px; }
    .vital.minor .value { font-size: clamp(28px, 5vw, 40px); }
    .vital.minor .value small { font-size: 15px; }
    .vital.minor .chartzone { height: 44px; }
    /* Two severity tiers, both user-tunable: amber warning, red critical.
       "out" (outside this baby's own baseline band) shares the warning tier —
       the band text under the number already says which kind of low it is.
       --awake is the sleep-state amber and fails contrast as text; --warn is
       the semantic caution token, so severity uses that everywhere. */
    .vital.out .value, .vital.low .value { color: var(--warn); }
    .vital.critical .value { color: var(--bad); }
    .vital .band { font-size: 12.5px; color: var(--dim); margin-top: 2px; }
    .vital.inspecting .band { color: var(--accent); font-weight: 600; }
    .chartzone { position: absolute; left: 0; right: 0; bottom: 0; height: 60px; }
    .chartzone svg { position: absolute; inset: 0; width: 100%; height: 100%; opacity: .6; }
    .chartzone polyline, .ms-chartwrap polyline { fill: none; stroke: var(--accent);
      stroke-width: 1.6; stroke-linejoin: round; stroke-linecap: round;
      vector-effect: non-scaling-stroke; }
    .chartzone .chart-grid, .ms-chartwrap .chart-grid { stroke: var(--surface-line);
      stroke-width: .4; opacity: .4; vector-effect: non-scaling-stroke; }
    .ms-chartwrap .threshold-label { fill: var(--warn); font-size: 11px; font-weight: 700; }
    .ms-chartwrap .threshold-label.critical { fill: var(--bad); }
    .ms-chartwrap .threshold { stroke: var(--warn); }
    .ms-chartwrap .threshold.critical { stroke: var(--bad); }
    .ms-legend { display: flex; flex-wrap: wrap; gap: 12px; margin-top: 8px;
      font-size: 11px; color: var(--dim); }
    .ms-legend i { display: inline-block; width: 10px; height: 10px; border-radius: 3px;
      margin-right: 6px; vertical-align: -1px; background: var(--accent); }
    .ms-legend .warn { color: var(--warn); }
    .ms-legend .bad { color: var(--bad); }
    .chartzone .chart-grid.major, .ms-chartwrap .chart-grid.major { opacity: .75; }
    .chartzone line.evline, .ms-chartwrap line.evline { stroke: var(--warn);
      stroke-width: 1; stroke-dasharray: 2 3; vector-effect: non-scaling-stroke; opacity: .85; }
    .chartzone rect.feedshade, .ms-chartwrap rect.feedshade { fill: var(--accent); opacity: .16; }
    .chartzone rect.feedshade.open, .ms-chartwrap rect.feedshade.open { fill: var(--warn); opacity: .18; }
    .chartzone .evflag, .ms-chartwrap .evflag { fill: var(--warn); }
    /* offline ghost: holds the last reading's level through a gap, dashed grey
       so it can't be mistaken for live data */
    .chartzone .ghostline, .ms-chartwrap .ghostline { stroke: var(--faint);
      stroke-width: 1.4; stroke-dasharray: 4 4; vector-effect: non-scaling-stroke;
      opacity: .75; }
    /* amber = the sock isn't on the baby properly (same language as the title dot);
       grey stays for charging and collector-off */
    .chartzone .ghostline.warn, .ms-chartwrap .ghostline.warn { stroke: var(--warn); }
    .gaplabels span.warn { color: var(--warn); }
    /* hypnogram: rounded state bars in three lanes, tracker-style, with thin
       gradient connectors between stages the way Apple draws transitions */
    /* Butt caps: rounded ones extend half the bar width past each end and
       read as stages overlapping in time. */
    .chartzone .sleepbar, .ms-chartwrap .sleepbar { fill: none; stroke-linecap: butt;
      vector-effect: non-scaling-stroke; }
    .sleepbar.sleep-awake { stroke: var(--awake); }
    .sleepbar.sleep-light { stroke: var(--sleep-light); }
    .sleepbar.sleep-deep { stroke: var(--sleep-deep); }
    .chartzone .sleepconn, .ms-chartwrap .sleepconn { fill: none; stroke-width: 2px;
      opacity: .45; stroke-linecap: round; vector-effect: non-scaling-stroke; }
    #card-sleep .value { text-transform: lowercase; }
    /* gap captions: tiny inline label naming why the line is dotted there */
    .gaplabels { position: absolute; inset: 0; pointer-events: none; overflow: hidden; }
    .gaplabels span { position: absolute; transform: translateX(-50%);
      font-size: 9px; letter-spacing: .09em; text-transform: uppercase;
      color: var(--faint); white-space: nowrap; }
    .vital-expand { all: unset; position: absolute; top: 10px; right: 10px; z-index: 2;
      cursor: pointer; color: var(--faint); padding: 7px 9px; border-radius: 9px;
      font-size: 14px; line-height: 1; }
    .vital-expand:hover { color: var(--accent); background: var(--accent-soft); }
    .vital-o2toggle { all: unset; position: absolute; top: 10px; right: 44px; z-index: 2;
      cursor: pointer; font-size: 11px; font-weight: 700; padding: 6px 10px;
      border-radius: 999px; color: var(--faint); border: 1px solid var(--surface-line);
      line-height: 1; transition: color .35s ease, background-color .35s ease,
      border-color .35s ease; }
    .vital-o2toggle:hover { color: var(--accent); border-color: var(--accent); }
    .vital-o2toggle.on { color: var(--o2-on); background: color-mix(in srgb, var(--o2-on) 12%, transparent);
      border-color: color-mix(in srgb, var(--o2-on) 40%, transparent); }
    .vital-o2toggle.arming { color: #fff; background: var(--accent);
      border-color: var(--accent); }
    .vital.placing { outline: 2px solid var(--accent); outline-offset: -1px; }
    .place-hint { position: absolute; left: 50%; top: 44px; transform: translateX(-50%);
      z-index: 3; background: var(--accent); color: #fff; font-size: 11px;
      font-weight: 600; padding: 5px 12px; border-radius: 999px; white-space: nowrap;
      pointer-events: none; }
    .place-hint[hidden] { display: none; }

    /* ---- metric detail sheet ---------------------------------------------- */
    .ms-top { display: flex; justify-content: space-between; align-items: baseline;
      gap: 10px; margin-bottom: 10px; min-height: 34px; }
    .ms-value { font-size: 28px; font-weight: 700; letter-spacing: -.02em;
      font-variant-numeric: tabular-nums; }
    .ms-value small { font-size: 14px; color: var(--dim); font-weight: 500; }
    .ms-when { color: var(--dim); font-size: 12px; text-align: right; }
    .ms-seg { display: flex; background: var(--accent-soft); border-radius: 999px;
      padding: 3px; margin-bottom: 12px; }
    .ms-seg button { all: unset; flex: 1; text-align: center; cursor: pointer;
      font-size: 12px; font-weight: 600; color: var(--dim); padding: 5px 0;
      border-radius: 999px; }
    .ms-seg button.active { background: var(--surface); color: var(--accent);
      box-shadow: 0 2px 8px rgba(0, 0, 0, .12); }
    .ms-chartwrap { position: relative; touch-action: pan-y; user-select: none; padding-left: 28px;
      -webkit-user-select: none; cursor: crosshair; }
    .ms-chartwrap svg { display: block; width: 100%; height: 150px; }
    .ms-chartwrap .threshold { stroke: var(--warn); opacity: .7; stroke-width: 1;
      stroke-dasharray: 3 4; vector-effect: non-scaling-stroke; }
    .ms-chartwrap .threshold.critical { stroke: var(--bad); }
    .chart-grid { stroke: var(--surface-line); stroke-width: .4; opacity: .45;
      vector-effect: non-scaling-stroke; }
    .chart-grid.major { opacity: .8; stroke-width: .6; }
    .chart-legend { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 6px;
      font-size: 11px; color: var(--dim); }
    .ms-xline { position: absolute; top: 0; bottom: 0; width: 1px; background: var(--dim);
      opacity: .8; pointer-events: none; }
    .ms-axis { display: flex; justify-content: space-between; color: var(--faint);
      font-size: 10.5px; margin-top: 5px; font-variant-numeric: tabular-nums; }
    .ms-ylab { position: absolute; left: 2px; font-size: 10px; color: var(--faint);
      font-variant-numeric: tabular-nums; pointer-events: none; }
    .ms-stats { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px;
      margin: 14px 0 4px; }
    .ms-stats div { text-align: center; }
    .ms-stats b { display: block; font-size: 15px; font-variant-numeric: tabular-nums; }
    .ms-stats span { font-size: 10.5px; color: var(--faint); text-transform: uppercase;
      letter-spacing: .08em; }
    .ms-dips { margin-top: 12px; display: grid; gap: 6px; }
    .ms-dips button { all: unset; box-sizing: border-box; cursor: pointer; display: flex;
      justify-content: space-between; gap: 10px; padding: 8px 11px;
      border: 1px solid var(--surface-line); border-radius: var(--radius-control);
      font-size: 12.5px; font-variant-numeric: tabular-nums; }
    .ms-dips button:hover { border-color: var(--accent); }
    .ms-dips b { color: var(--warn); }
    .ms-dips b.deep { color: var(--bad); }
    .ms-link { display: block; margin-top: 14px; text-align: center; color: var(--accent);
      text-decoration: none; font-size: 13px; font-weight: 600; }
    .xline { position: absolute; top: 12px; bottom: 0; width: 1px;
      background: var(--dim); opacity: .8; pointer-events: none; }
    .xline::after { content: ''; position: absolute; top: -5px; left: -2.5px;
      width: 6px; height: 6px; border-radius: 50%; background: var(--accent); }
    .timescale { display: flex; justify-content: space-between; align-items: center;
      gap: 10px; font-size: 11px; color: var(--faint); margin: 0 4px 24px;
      font-variant-numeric: tabular-nums; }
    .timescale .live-chip { all: unset; font-size: 11px; color: var(--faint);
      letter-spacing: .04em; }
    .timescale .live-chip.paused { cursor: pointer; color: var(--accent);
      background: var(--accent-soft); padding: 3px 11px; border-radius: 999px;
      font-weight: 700; }
    .strip { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
      gap: 12px; margin-bottom: 26px; }
    .chip { padding: 15px 16px 13px; }
    .chip b { display: block; font-size: 21px; letter-spacing: -0.01em;
      font-variant-numeric: tabular-nums; }
    .chip span { font-size: 11.5px; color: var(--dim); }
    .chip .sub { display: block; font-size: 11px; color: var(--faint); margin-top: 3px; }
    .chip.warn b { color: var(--warn); }
    .chip.good b { color: var(--good); }
    .chip.o2-on { border-color: color-mix(in srgb, var(--o2-on) 45%, transparent); }
    .chip.o2-on b { color: var(--o2-on); }
    /* on-O2 atmosphere: a wispy tint rising from the chart floor — oxygen
       blue while on, grey while (logged) off, cross-fading at transitions */
    /* Reset only the button chrome — `all: unset` would also wipe the .card
       background/border/radius that these chips rely on. */
    button.chip { display: block; width: 100%; margin: 0; font: inherit;
      color: inherit; text-align: left; cursor: pointer; appearance: none; }
    button.chip:hover { border-color: var(--accent); }
    .doors { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
    @media (max-width: 640px) { .doors { grid-template-columns: 1fr; } }
    .door { display: block; padding: 18px 20px; text-decoration: none; color: var(--ink); }
    .door b { display: block; font-size: 15px; margin-bottom: 3px; }
    .door span { font-size: 13px; color: var(--dim); line-height: 1.45; }
    .door:hover { border-color: var(--accent); }
    .prep { padding: 16px 18px 14px; margin-bottom: 12px; }
    .prep-top { display: flex; justify-content: space-between; align-items: baseline;
      gap: 12px; margin-bottom: 10px; }
    .prep-top b { font-size: 15px; }
    .prep-top span { font-size: 12px; color: var(--faint); white-space: nowrap;
      font-variant-numeric: tabular-nums; }
    .prep-facts { display: grid; gap: 6px; font-size: 13px; color: var(--dim); }
    .prep-facts b { color: var(--ink); font-variant-numeric: tabular-nums; }
    .prep-note { font-size: 13px; color: var(--dim); line-height: 1.5; margin: 10px 0 0; }
    .prep-feed-btn { font: inherit; font-size: 12px; font-weight: 600; color: var(--accent);
      background: var(--accent-soft); border: 0; border-radius: 999px; padding: 2px 10px;
      margin-left: 6px; cursor: pointer; }
    .prep-feed-btn:hover { filter: brightness(.96); }
    .empty { text-align: center; color: var(--dim); padding: 80px 20px; font-size: 15px; }

    /* ---- detail sheet ---------------------------------------------------- */
    .sheet-backdrop { position: fixed; inset: 0; z-index: 80;
      background: rgba(10, 12, 30, .45); display: flex; align-items: center;
      justify-content: center; padding: 20px; }
    .sheet-backdrop[hidden] { display: none; }
    .sheet { width: min(460px, 100%); max-height: min(72vh, 620px); overflow-y: auto;
      padding: 20px 22px 22px; }
    @media (max-width: 640px) {
      .sheet-backdrop { align-items: flex-end; padding: 0; }
      .sheet { width: 100%; max-height: 80vh; border-radius: 18px 18px 0 0;
        padding-bottom: calc(22px + env(safe-area-inset-bottom)); }
    }
    .sheet header { display: flex; align-items: center; justify-content: space-between;
      margin-bottom: 14px; }
    .sheet header b { font-size: 16px; }
    .sheet header button { all: unset; cursor: pointer; color: var(--dim);
      font-size: 15px; padding: 4px 8px; }
    .sheet header button:hover { color: var(--ink); }
    .sheet .row { display: flex; justify-content: space-between; gap: 12px;
      padding: 9px 0; border-bottom: 1px solid var(--surface-line); font-size: 13.5px; }
    .sheet .row.feed-history-row { align-items: flex-start; }
    .sheet .row.feed-history-row > span:first-child { flex: none; white-space: nowrap; }
    .sheet .row.feed-history-row .mut { flex: 1; }
    .sheet .row:last-child { border-bottom: 0; }
    .sheet .row b { font-variant-numeric: tabular-nums; }
    .sheet .row .mut { color: var(--dim); min-width: 0; overflow-wrap: anywhere;
      white-space: pre-wrap; }
    .sheet .row a { color: var(--accent); text-decoration: none; font-weight: 600; }
    .sheet .note { font-size: 12.5px; color: var(--dim); line-height: 1.5; margin: 10px 0 0; }
    .sheet .ev-del { all: unset; cursor: pointer; color: var(--faint); padding: 0 4px; }
    .sheet .ev-del:hover { color: var(--bad); }
    .sheet .row-del { all: unset; cursor: pointer; color: var(--faint); padding: 0 6px;
      font-size: 12px; flex: none; }
    .sheet .row-del:hover { color: var(--bad); }
    .sheet .row b:empty { display: none; }
    .feed-logrow { display: flex; align-items: center; gap: 12px; margin-top: 14px; }
    .feed-logrow label { display: flex; align-items: center; gap: 7px; font-size: 13px;
      color: var(--dim); flex: none; }
    .feed-logrow input[type="time"],
    .feed-logrow input[type="datetime-local"] { padding: 9px 10px; border: 1px solid var(--surface-line);
      border-radius: var(--radius-control); background: var(--surface); color: var(--ink);
      font-size: 13.5px; }
    .feed-logrow { flex-wrap: wrap; }
    .feed-logrow .o2-action { flex: 1; }
    .feed-time-block { display: grid; gap: 8px; margin-top: 14px; }
    .feed-time-row { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
    .feed-time-row label { display: flex; align-items: center; gap: 7px; font-size: 13px;
      color: var(--dim); flex: 1 1 220px; }
    .feed-time-row input[type="datetime-local"] { flex: 1; min-width: 0; padding: 9px 10px;
      border: 1px solid var(--surface-line); border-radius: var(--radius-control);
      background: var(--surface); color: var(--ink); font-size: 13.5px; }
    .feed-now-btn { all: unset; cursor: pointer; font-size: 12px; font-weight: 600;
      padding: 8px 12px; border-radius: 999px; background: var(--accent-soft); color: var(--accent); }
    .feed-in-progress { margin: 10px 0 0; padding: 10px 12px; border-radius: var(--radius-control);
      background: var(--accent-soft); color: var(--ink); font-size: 13.5px; }
    .feed-in-progress b { display: block; margin-bottom: 4px; }
    .feed-duration-note { font-size: 12.5px; color: var(--dim); margin: 6px 0 0; }
    .feed-history-row { cursor: pointer; }
    .feed-history-row.in-progress .mut { color: var(--warn); }
    .feed-note { width: 100%; box-sizing: border-box; padding: 10px 12px;
      border: 1px solid var(--surface-line); border-radius: var(--radius-control);
      background: var(--surface); color: var(--ink); font-size: 13.5px; margin-bottom: 2px; }
    textarea.feed-note { resize: none; overflow-y: auto; line-height: 1.4;
      min-height: 72px; font: inherit; white-space: pre-wrap; }
    .feed-note-chips { display: flex; flex-wrap: wrap; gap: 6px; margin: 8px 0 4px; }
    .feed-note-chips button { all: unset; cursor: pointer; font-size: 12px; font-weight: 600;
      padding: 6px 10px; border-radius: 999px; background: var(--accent-soft); color: var(--accent); }
    .feed-ml-row { display: flex; align-items: center; gap: 8px; margin: 8px 0 4px; }
    .feed-ml-row input[type="number"] { width: 6.2em; padding: 9px 10px;
      border: 1px solid var(--surface-line); border-radius: var(--radius-control);
      background: var(--surface); color: var(--ink); font: inherit; font-variant-numeric: tabular-nums; }
    .feed-quick { display: flex; flex-wrap: wrap; gap: 6px; margin: 8px 0; }
    .feed-quick button { all: unset; cursor: pointer; font-size: 12px; font-weight: 600;
      padding: 6px 10px; border-radius: 999px; background: var(--accent-soft); color: var(--accent); }
    .feed-topup { margin-top: 12px; padding-top: 8px; border-top: 1px solid var(--surface-line); }
    .feed-check { display: flex; align-items: center; gap: 8px; font-size: 13.5px; margin: 8px 0; }
    .feed-amt-head { display: flex; justify-content: space-between; align-items: baseline;
      margin: 14px 0 6px; }
    .feed-amt-head .section-title { margin: 0; }
    .feed-amt-head b { font-size: 19px; letter-spacing: -.01em; color: var(--accent);
      font-variant-numeric: tabular-nums; }
    .feed-slider { -webkit-appearance: none; appearance: none; width: 100%; height: 26px;
      background: transparent; margin: 0; cursor: pointer; }
    .feed-slider::-webkit-slider-runnable-track { height: 6px; border-radius: 3px;
      background: linear-gradient(to right, var(--accent-soft), var(--accent)); }
    .feed-slider::-webkit-slider-thumb { -webkit-appearance: none; width: 22px; height: 22px;
      border-radius: 50%; background: var(--surface); border: 2.5px solid var(--accent);
      margin-top: -8px; box-shadow: 0 1px 4px rgba(0,0,0,.18); }
    .feed-slider::-moz-range-track { height: 6px; border-radius: 3px;
      background: linear-gradient(to right, var(--accent-soft), var(--accent)); }
    .feed-slider::-moz-range-thumb { width: 20px; height: 20px; border-radius: 50%;
      background: var(--surface); border: 2.5px solid var(--accent); }
    .feed-slider-scale { display: flex; justify-content: space-between; font-size: 10px;
      color: var(--faint); margin-top: 2px; font-variant-numeric: tabular-nums; }
    .feed-strip { display: block; width: 100%; height: 30px; margin-top: 4px; }
    .fs-track { stroke: var(--surface-line); stroke-width: 1.5; }
    .fs-now { stroke: var(--faint); stroke-width: 1; stroke-dasharray: 2 3; }
    .fm-bottle { fill: var(--accent); opacity: .85; }
    .fm-nurse { fill: none; stroke: var(--accent); stroke-width: 2; }
    .fm-solid { fill: var(--awake); opacity: .9; }
    .feed-strip-axis { display: flex; justify-content: space-between; font-size: 9.5px;
      color: var(--faint); font-variant-numeric: tabular-nums; margin-bottom: 4px; }
    .o2-state { text-align: center; margin-bottom: 14px; }
    .o2-state b { display: block; font-size: 24px; letter-spacing: -.01em; }
    .o2-state.on b { color: var(--accent); }
    .o2-state span { font-size: 12.5px; color: var(--dim); }
    .flow-presets { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px;
      margin-bottom: 12px; }
    .flow-presets button { all: unset; box-sizing: border-box; text-align: center; cursor: pointer;
      padding: 10px 4px; border: 1px solid var(--surface-line); border-radius: var(--radius-control);
      font-size: 13px; font-weight: 600; color: var(--ink); font-variant-numeric: tabular-nums; }
    .flow-presets button:hover, .flow-presets button.sel { border-color: var(--accent);
      color: var(--accent); background: var(--accent-soft); }
    .o2-action { all: unset; box-sizing: border-box; display: block; width: 100%;
      text-align: center; cursor: pointer; padding: 12px 0;
      border-radius: var(--radius-control); background: var(--accent); color: #fff;
      font-size: 14px; font-weight: 700; }
    .o2-action.stop { background: transparent; color: var(--bad);
      border: 1px solid color-mix(in srgb, var(--bad) 40%, transparent); }
    .o2-action[disabled] { opacity: .5; cursor: default; }
    .sheet .section-title { margin-top: 18px; }
    @media (prefers-reduced-motion: reduce) { .chartzone svg g { transition: none !important; } }
  </style>"""

_VITAL_CARD = """<div class="vital card{minor}" id="card-{key}" data-metric="{key}">
        {extra}<button class="vital-expand" data-expand="{key}" type="button"
          aria-label="Expand {label} chart" title="Bigger chart &amp; stats">⤢</button>
        <span class="label">{label}</span>
        <div class="value"><span id="{key}Value">—</span><small id="{key}Unit"> {unit}</small></div>
        <div class="band" id="{key}Band"></div>
        <div class="chartzone">
          <svg viewBox="0 0 100 42" preserveAspectRatio="none" aria-hidden="true"><g id="{key}G"></g></svg>
          <div class="gaplabels" id="{key}Gaps"></div>
          <div class="xline" id="{key}X" hidden></div>
        </div>
      </div>"""

NOW_BODY = (
    """<div class="today-head">
      <p class="status-line" id="statusLine">Checking in…</p>
      <div class="range-seg" id="rangeSeg" role="group" aria-label="Chart window">
        <button type="button" data-mins="60">1h</button>
        <button type="button" data-mins="180">3h</button>
        <button type="button" data-mins="360">6h</button>
        <button type="button" data-mins="720">12h</button>
        <button type="button" data-mins="1440">24h</button>
        <span class="rs-custom" id="rangeCustom" hidden>Custom</span>
      </div>
    </div>
    <div class="hero">"""
    + _VITAL_CARD.format(minor="", key="o2", label="Oxygen", unit="%", extra=(
        '<button class="vital-o2toggle" id="o2ToggleBtn" type="button" '
        'title="Log supplemental O\u2082 on/off at a point on the chart">O\u2082</button>'
        '<div class="place-hint" id="placeHint" hidden></div>'))
    + _VITAL_CARD.format(minor="", key="hr", label="Heart rate", unit="bpm", extra="")
    + """</div>
    <div class="hero-minor">"""
    + _VITAL_CARD.format(minor=" minor", key="sleep", label="Sleep", unit="", extra="")
    + _VITAL_CARD.format(minor=" minor", key="move", label="Movement", unit="", extra="")
    + """</div>
    <div class="timescale">
      <span id="tsStart"></span>
      <button class="live-chip" id="tsLive" type="button">○ no new readings</button>
      <span id="tsEnd"></span>
    </div>
    <div id="belowHero"></div>
    <div class="sheet-backdrop" id="sheetBackdrop" hidden>
      <div class="sheet card" role="dialog" aria-modal="true" aria-labelledby="sheetTitle">
        <header><b id="sheetTitle"></b><button id="sheetClose" type="button" aria-label="Close">✕</button></header>
        <div id="sheetBody"></div>
      </div>
    </div>"""
)

NOW_SCRIPTS = """<script src="/insights.js"></script>
  <script>
    const SHARE_MODE = !!window.OWLET_SHARE_MODE;
    const I = window.OwletInsights;
    const el = id => document.getElementById(id);
    const pad = n => String(n).padStart(2, '0');
    const fmtDur = seconds => {
      const totalMinutes = Math.round(seconds / 60);
      const h = Math.floor(totalMinutes / 60), m = totalMinutes % 60;
      return h ? `${h}h ${pad(m)}m` : `${m}m`;
    };
    const fmtClock = date => {
      let h = date.getHours(); const m = pad(date.getMinutes());
      const ap = h >= 12 ? 'PM' : 'AM'; h = h % 12 || 12;
      return `${h}:${m} ${ap}`;
    };
    const esc = text => String(text).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
    const eventMarkLabel = event => {
      if (event.kind === 'Dip note' && event.note) return event.note;
      if (event.kind === 'Feeding') {
        const windowLabel = window.owletFormatFeedWindow ? window.owletFormatFeedWindow(event) : '';
        const summary = window.owletFormatFeedEvent ? window.owletFormatFeedEvent(event) : '';
        return [windowLabel, summary].filter(Boolean).join(' · ') || event.kind;
      }
      return event.kind;
    };
    let pollSeconds = 5;
    let deviceName = 'your little one';
    const capitalized = s => s.charAt(0).toUpperCase() + s.slice(1);
    let rollups = [];

    const stateLabel = value => ({ '0': 'resting', '1': 'awake', '8': 'in light sleep', '15': 'in deep sleep' }[String(value)] || null);
    const isOffline = row => !!(row?.sock_disconnected || row?.sock_off
      || (row?.heart_rate != null && row.heart_rate <= 0)
      || (row?.oxygen_saturation != null && row.oxygen_saturation <= 0));

    // The API answers "the last hour" relative to the newest stored reading, so
    // when collection stops the last row keeps coming back. Judge it by the
    // clock, with the same two minutes the chart uses for "collector off".
    const COLLECTOR_GAP_MS = 2 * 60 * 1000;
    const isStale = row => !!row
      && !(Date.now() - Date.parse(row.recorded_at) <= Math.max(COLLECTOR_GAP_MS, pollSeconds * 3000));

    // Resolved from the account's settings once prefs load; defaults until then.
    let O2 = window.owletO2(null);
    let PRON = window.owletPronouns(null);   // she / he / they, from Settings → Baby
    // A zeroed reading means the sock is off the foot, not a desaturation —
    // grey it out rather than screaming red (the Data page already did this).
    const o2Zone = value => (value == null || value <= 0) ? 'var(--faint)'
      : value < O2.critical ? 'var(--bad)'
      : value < O2.warn ? 'var(--warn)'
      : 'var(--accent)';
    const moveWord = avg => avg < 4 ? 'calm' : avg < 20 ? 'stirring' : 'active';

    const METRICS = [
      { key: 'o2',   label: 'Oxygen',     unit: '%',   fmt: v => Math.round(v), zone: o2Zone },
      { key: 'hr',   label: 'Heart rate', unit: 'bpm', fmt: v => Math.round(v), zone: null },
      { key: 'temp', label: 'Skin temp',  unit: '°C',  fmt: v => v.toFixed(1),  zone: null },
      { key: 'move', label: 'Movement',   unit: '',    fmt: v => Math.round(v), zone: null },
    ];
    // Cards on the page: temp lives in the chip strip now; sleep is a hypnogram.
    const HERO_KEYS = ['o2', 'hr', 'sleep', 'move'];
    const SLEEP_WORD = { awake: 'awake', light: 'light', deep: 'deep' };

    // ---- data buffers ------------------------------------------------------
    // liveReadings is the always-fresh last hour; histReadings grows on demand
    // as the user pulls back in time. Points arrays hold only valid vitals, so
    // collector-off stretches show up as time gaps in the line.
    const WINDOW_CHOICES = [60, 180, 360, 720, 1440];
    let windowMs = (() => {
      const saved = Number(localStorage.getItem('owletTodayWindow'));
      return WINDOW_CHOICES.includes(saved) ? saved * 60 * 1000 : 60 * 60 * 1000;
    })();
    const GAP_MS = 90 * 1000;
    const HISTORY_STEPS = [3, 6, 12, 24];
    let liveReadings = [], histReadings = [], loadedHours = 1, loadingHistory = false;
    let points = { o2: [], hr: [], temp: [], move: [] };
    let gaps = [];   // {start, end, kind: 'collector' | 'sock'} — why the line breaks
    let bands = { o2: null, hr: null };
    let latest = { o2: null, hr: null, temp: null, move: null, offline: true };
    let tempRangeText = '';
    let baselineState = 'awake';
    let careEvents = [];

    function allReadings() {
      if (!histReadings.length) return liveReadings;
      const cut = liveReadings.length ? Date.parse(liveReadings[0].recorded_at) : Infinity;
      return histReadings.filter(r => Date.parse(r.recorded_at) < cut).concat(liveReadings);
    }
    // Display prefs (settings modal): the chart can ride Owlet's smoothed O₂
    // line or its normalized 0–100 activity level instead of the raw feeds.
    let DISPLAY = { o2: 'raw', move: 'raw' };
    let FEEDS_ON = true;   // feed-tracking preference gates the chip + insights
    function rebuildPoints() {
      const rows = allReadings();
      const valid = rows.filter(r => !isOffline(r));
      const o2Of = r => DISPLAY.o2 === 'smoothed' && r.oxygen_10_av > 0
        ? r.oxygen_10_av : r.oxygen_saturation;
      const moveOf = r => DISPLAY.move === 'bucket' && r.movement_bucket != null
        ? r.movement_bucket : (r.movement || 0);
      points.hr = valid.filter(r => r.heart_rate > 0)
        .map(r => ({ x: Date.parse(r.recorded_at), y: r.heart_rate }));
      points.o2 = valid.filter(r => o2Of(r) > 0)
        .map(r => ({ x: Date.parse(r.recorded_at), y: o2Of(r), suspect: !!r.oxygen_suspect }));
      points.temp = valid.filter(r => r.skin_temperature > 0)
        .map(r => ({ x: Date.parse(r.recorded_at), y: r.skin_temperature }));
      points.move = valid.map(r => ({ x: Date.parse(r.recorded_at), y: moveOf(r) }));
      gaps = computeGaps(rows);
      sleepRuns = computeSleepRuns(rows);
    }
    let sleepRuns = [];   // {start, end, level: 'awake' | 'light' | 'deep'}
    function computeSleepRuns(rows) {
      const level = s => { const v = String(s); return v === '8' ? 'light' : v === '15' ? 'deep' : 'awake'; };
      const out = [];
      let run = null;
      for (const r of rows) {
        if (isOffline(r)) { run = null; continue; }
        const t = Date.parse(r.recorded_at);
        const lv = level(r.sleep_state);
        if (run && run.level === lv && t - run.end <= GAP_MS) run.end = t;
        else { run = { start: t, end: t, level: lv }; out.push(run); }
      }
      // drop sub-45s flickers — Owlet's state flaps sample to sample
      return out.filter(r => r.end - r.start >= 45 * 1000);
    }
    // How long the current asleep/awake stretch has run, straight from the
    // readings (rollup sessions lag and often read 'settling in'). Adjacent
    // runs of the same family merge across brief gaps; if the stretch reaches
    // the edge of the loaded buffer, the rollup session extends it further
    // back when it agrees on the state.
    function currentStateSince(rollupRun) {
      if (!sleepRuns.length) return null;
      const last = sleepRuns[sleepRuns.length - 1];
      if (Date.now() - last.end > GAP_MS * 2) return null;   // no live state
      const asleep = last.level !== 'awake';
      let start = last.start;
      for (let i = sleepRuns.length - 2; i >= 0; i--) {
        const run = sleepRuns[i];
        if ((run.level !== 'awake') !== asleep) break;
        if (start - run.end > GAP_MS * 4) break;
        start = run.start;
      }
      if (rollupRun && rollupRun.state !== 'nodata'
        && (rollupRun.state === 'asleep') === asleep
        && rollupRun.start < start && start - loadedStart() < 10 * 60 * 1000) {
        start = rollupRun.start;
      }
      return { asleep, start };
    }
    function sleepLevelAt(t) {
      const run = sleepRuns.find(r => t >= r.start - GAP_MS && t <= r.end + GAP_MS);
      return run ? run.level : null;
    }
    function computeGaps(rows) {
      const out = [];
      let sockRun = null;
      // Rows keep flowing while the sock itself is silent, so we can usually
      // say WHY: the sock's own charging flag (exact), battery climbing as a
      // fallback for old rows without it, explicit disconnect flag, or plain
      // sock-off. No rows at all = the collector wasn't running.
      const finishSockRun = run => {
        run.label = run.charging
          ? 'charging'
          : run.battery0 != null && run.battery1 != null && run.battery1 - run.battery0 > 1
            ? 'charging'
            : (run.disconnected ? 'disconnected' : 'sock off');
        return run;
      };
      for (let i = 0; i < rows.length; i++) {
        const t = Date.parse(rows[i].recorded_at);
        if (i > 0) {
          const prev = Date.parse(rows[i - 1].recorded_at);
          if (t - prev > 2 * 60 * 1000) out.push({ start: prev, end: t, kind: 'collector', label: 'collector off' });
        }
        if (isOffline(rows[i])) {
          const battery = rows[i].battery;
          if (!sockRun) sockRun = { start: t, end: t, kind: 'sock', battery0: battery, battery1: battery, disconnected: false, charging: false };
          else {
            sockRun.end = t;
            if (battery != null) { sockRun.battery1 = battery; if (sockRun.battery0 == null) sockRun.battery0 = battery; }
          }
          if (rows[i].sock_disconnected) sockRun.disconnected = true;
          if (rows[i].charging) sockRun.charging = true;
        } else if (sockRun) { out.push(finishSockRun(sockRun)); sockRun = null; }
      }
      if (sockRun) { sockRun.end = Date.now(); out.push(finishSockRun(sockRun)); }
      if (rows.length) {
        const lastT = Date.parse(rows[rows.length - 1].recorded_at);
        if (Date.now() - lastT > 2 * 60 * 1000) out.push({ start: lastT, end: Date.now(), kind: 'collector', label: 'collector off' });
        const firstT = Date.parse(rows[0].recorded_at);
        if (firstT - loadedStart() > 2 * 60 * 1000) out.unshift({ start: loadedStart(), end: firstT, kind: 'collector', label: 'collector off' });
      }
      return out;
    }
    // Small inline captions naming each gap wide enough to carry one.
    function gapLabelSpans(t0, t1, minFrac, ghostYs) {
      return gaps
        .filter(g => g.end > t0 && g.start < t1
          && (Math.min(g.end, t1) - Math.max(g.start, t0)) / (t1 - t0) >= minFrac)
        .map(g => {
          const mid = (Math.max(g.start, t0) + Math.min(g.end, t1)) / 2;
          const yFrac = ghostYs && ghostYs[g.start] != null ? ghostYs[g.start] : null;
          const top = yFrac == null ? 'top:5px' : `top:max(2px, calc(${(yFrac * 100).toFixed(1)}% - 16px))`;
          return `<span class="${gapWarn(g) ? 'warn' : ''}" style="left:${(((mid - t0) / (t1 - t0)) * 100).toFixed(2)}%;${top}">${esc(g.label)}</span>`;
        }).join('');
    }
    function gapAt(t) { return gaps.find(g => t >= g.start && t <= g.end) || null; }
    const gapWarn = g => g.label === 'disconnected' || g.label === 'sock off';
    function lastPointBefore(pts, t) {
      if (!pts.length || pts[0].x > t) return null;
      let lo = 0, hi = pts.length - 1;
      while (lo < hi) { const mid = (lo + hi + 1) >> 1; (pts[mid].x <= t ? lo = mid : hi = mid - 1); }
      return pts[lo];
    }
    function firstPointAfter(pts, t) {
      if (!pts.length || pts[pts.length - 1].x < t) return null;
      let lo = 0, hi = pts.length - 1;
      while (lo < hi) { const mid = (lo + hi) >> 1; (pts[mid].x >= t ? hi = mid : lo = mid + 1); }
      return pts[lo];
    }
    function loadedStart() { return Date.now() - loadedHours * 3600 * 1000; }
    async function extendHistory() {
      const next = HISTORY_STEPS.find(h => h > loadedHours);
      if (!next || loadingHistory) return;
      loadingHistory = true;
      try {
        const rows = await window.owletFetch(`/api/readings?hours=${next}&limit=40000`).then(r => r.json());
        histReadings = rows; loadedHours = next;
        rebuildPoints();
        // Re-render immediately, even mid-drag — pan position derives from
        // viewEnd, so re-anchoring under the finger is seamless, and the
        // freshly loaded points appear while the graph is still moving.
        renderCharts();
      } catch (error) { /* keep what we have */ }
      loadingHistory = false;
    }
    async function ensureHistoryHours(hours) {
      for (let i = 0; i < HISTORY_STEPS.length && loadedHours < hours; i++) {
        const before = loadedHours;
        await extendHistory();
        if (loadedHours === before) break;   // concurrent fetch or nothing left to load
      }
    }
    async function loadEvents() {
      try {
        const data = await window.owletFetch('/api/events?hours=336&limit=2000').then(r => r.json());
        careEvents = (data.events || []).map(e => ({ ...e, x: Date.parse(e.at) }));
        if (window.owletDipNotes) await window.owletDipNotes.load();
        computeO2();
        if (!gesture) renderCharts();
      } catch (error) { /* non-fatal */ }
    }

    // ---- supplemental O2: state + intervals from on/off events -------------
    let o2State = { on: false, since: null, flow: '' };
    let o2Spans = [];
    let o2HasLog = false;
    function computeO2() {
      const marks = careEvents
        .filter(e => e.kind === 'O₂ on' || e.kind === 'O₂ off')
        .sort((a, b) => a.x - b.x);
      o2HasLog = marks.length > 0;
      const spans = [];
      let open = null, flow = '';
      for (const mark of marks) {
        if (mark.kind === 'O₂ on') {
          if (open && (mark.note || '') !== flow) {     // flow change while on
            spans.push({ start: open.x, end: mark.x, flow, startId: open.id, endId: null });
            open = mark;
          } else if (!open) open = mark;
          flow = mark.note || flow;
        } else if (open) {
          spans.push({ start: open.x, end: mark.x, flow, startId: open.id, endId: mark.id });
          open = null; flow = '';
        }
      }
      if (open) spans.push({ start: open.x, end: Infinity, flow, startId: open.id, endId: null });
      o2Spans = spans;
      o2State = open
        ? { on: true, since: open.x, flow }
        : { on: false, since: marks.length ? marks[marks.length - 1].x : null, flow: '' };
      paintO2Toggle();
    }
    const onO2At = t => o2Spans.some(s => t >= s.start && t <= s.end);
    // A single rect carries the whole on/off timeline: a horizontal gradient
    // encodes the states (oxygen blue / grey) with soft stops at each
    // transition, and a vertical mask fades it out rising from the floor.
    function o2OverlayMarkup(t0, t1, dataStart, dataEnd, w, h, clip, pid, clipPoly) {
      if (!o2HasLog) return '';
      const xOf = t => ((t - t0) / (t1 - t0)) * w;
      const span = dataEnd - dataStart;
      const fade = Math.max(90 * 1000, span * 0.02);
      const colorFor = state => state === 'on' ? 'var(--o2-on)' : 'var(--faint)';
      const offsetOf = time => Math.max(0, Math.min(1, (time - dataStart) / span)).toFixed(4);
      const marks = [];
      o2Spans.forEach(s => {
        marks.push({ t: s.start, to: 'on' });
        if (s.end !== Infinity) marks.push({ t: s.end, to: 'off' });
      });
      marks.sort((a, b) => a.t - b.t);
      let state = onO2At(dataStart) ? 'on' : 'off';
      let stops = `<stop offset="0" style="stop-color:${colorFor(state)}"/>`;
      marks.filter(m => m.t > dataStart && m.t < dataEnd).forEach(m => {
        stops += `<stop offset="${offsetOf(m.t - fade)}" style="stop-color:${colorFor(state)}"/>`;
        state = m.to;
        stops += `<stop offset="${offsetOf(m.t + fade)}" style="stop-color:${colorFor(state)}"/>`;
      });
      stops += `<stop offset="1" style="stop-color:${colorFor(onO2At(dataEnd) ? 'on' : 'off')}"/>`;
      const x0 = xOf(dataStart), x1 = xOf(Math.min(dataEnd, Date.now()));
      if (x1 - x0 < 0.5) return '';
      const rect = `x="${x0.toFixed(1)}" y="0" width="${(x1 - x0).toFixed(1)}" height="${h}"`;
      // Clipped to the area under the data line when there is one (the wisp
      // "bumps up to each point"); otherwise a short floor-hugging fade.
      const vStops = clipPoly
        ? '<stop offset="0" stop-color="#fff" stop-opacity=".34"/>'
          + '<stop offset=".55" stop-color="#fff" stop-opacity=".14"/>'
          + '<stop offset="1" stop-color="#fff" stop-opacity=".05"/>'
        : '<stop offset="0" stop-color="#fff" stop-opacity=".26"/>'
          + '<stop offset=".28" stop-color="#fff" stop-opacity=".10"/>'
          + '<stop offset=".5" stop-color="#fff" stop-opacity="0"/>';
      const clipDef = clipPoly ? `<clipPath id="${pid}-o2c"><polygon points="${clipPoly}"/></clipPath>` : '';
      const clipAttr = clipPoly ? ` clip-path="url(#${pid}-o2c)"` : '';
      return `<defs>
        <linearGradient id="${pid}-o2h" x1="0" y1="0" x2="1" y2="0">${stops}</linearGradient>
        <linearGradient id="${pid}-o2v" x1="0" y1="1" x2="0" y2="0">${vStops}</linearGradient>
        <mask id="${pid}-o2m"><rect ${rect} fill="url(#${pid}-o2v)"/></mask>
        ${clipDef}
      </defs>
      <rect ${rect} fill="url(#${pid}-o2h)" mask="url(#${pid}-o2m)"${clipAttr}/>`;
    }

    // ---- hero charts: virtualized pan window -------------------------------
    // viewEnd === null means "live" (window pinned to now). While panned, the
    // window is anchored to an absolute time so it stays frozen as new data
    // streams into the buffer behind it.
    let viewEnd = null;
    let anchorEnd = 0;   // window end the SVGs were last drawn against
    const chartEnd = () => viewEnd ?? Date.now();

    function downsample(pts) {
      if (pts.length <= 1500) return pts;
      const buckets = 700, out = [];
      const t0 = pts[0].x, span = pts[pts.length - 1].x - t0 || 1;
      let b = -1, lo = null, hi = null;
      for (const p of pts) {
        const idx = Math.floor(((p.x - t0) / span) * (buckets - 1));
        if (idx !== b) {
          if (lo) out.push(...(lo.x <= hi.x ? [lo, hi] : [hi, lo]).filter((v, i, a) => a.indexOf(v) === i));
          b = idx; lo = hi = p;
        } else {
          if (p.y < lo.y) lo = p;
          if (p.y > hi.y) hi = p;
        }
      }
      if (lo) out.push(...(lo.x <= hi.x ? [lo, hi] : [hi, lo]).filter((v, i, a) => a.indexOf(v) === i));
      return out;
    }

    function feedWindowBounds(feed) {
      const info = window.owletFeedWindow ? window.owletFeedWindow(feed) : null;
      if (!info) return null;
      const end = info.end != null ? info.end : (info.inProgress ? Date.now() : info.start);
      return { start: info.start, end: Math.max(end, info.start), open: !!info.inProgress, label: window.owletFormatFeedWindow ? window.owletFormatFeedWindow(feed) : 'Feed' };
    }
    function feedWindowMarkup(t0, t1, dataStart, dataEnd, w, h, clip) {
      const xOf = t => ((t - t0) / (t1 - t0)) * w;
      const clampX = x => Math.max(0, Math.min(w, x));
      return careEvents
        .filter(event => event.kind === 'Feeding')
        .map(feedWindowBounds)
        .filter(span => span && span.end >= dataStart && span.start <= dataEnd)
        .map(span => {
          const x0 = clip ? clampX(xOf(span.start)) : xOf(span.start);
          const x1 = clip ? clampX(xOf(span.end)) : xOf(span.end);
          const width = Math.max(1.2, x1 - x0);
          return `<rect class="feedshade${span.open ? ' open' : ''}" x="${x0.toFixed(2)}" y="0" width="${width.toFixed(2)}" height="${h}"><title>${esc(span.label)}</title></rect>`;
        }).join('');
    }

    // Shared SVG builder for hero strips and the detail sheet. Maps the time
    // domain [t0, t1] to x [0, w]; points outside may overflow (the hero pans
    // over its margins, the svg clips). Draws no-data bands, event markers
    // with a flag dot, then zone-colored line segments.
    function buildSeriesMarkup(key, t0, t1, dataStart, dataEnd, w, h, opts = {}) {
      const metric = METRICS.find(m => m.key === key);
      const xOf = t => ((t - t0) / (t1 - t0)) * w;
      const clampX = x => Math.max(0, Math.min(w, x));
      const eventMarks = careEvents
        .filter(e => e.x >= dataStart && e.x <= dataEnd && e.kind !== 'O₂ on' && e.kind !== 'O₂ off')
        .map(e => `<line class="evline" x1="${xOf(e.x).toFixed(2)}" x2="${xOf(e.x).toFixed(2)}" y1="0" y2="${h}"><title>${esc(eventMarkLabel(e))}</title></line>`
          + `<circle class="evflag" cx="${xOf(e.x).toFixed(2)}" cy="3" r="2"/>`)
        .join('');
      const feedShades = feedWindowMarkup(t0, t1, dataStart, dataEnd, w, h, !!opts.clip);
      const pts = downsample(points[key].filter(p => p.x >= dataStart && p.x <= dataEnd));
      const overlayId = (opts.idPrefix || 'h') + '-' + key;
      const wantsO2 = key === 'o2' || key === 'hr';   // the vitals oxygen influences
      if (pts.length < 2) {
        const bare = wantsO2 ? o2OverlayMarkup(t0, t1, dataStart, dataEnd, w, h, !!opts.clip, overlayId, null) : '';
        return { markup: feedShades + bare + eventMarks, min: null, max: null, ghostYs: {} };
      }
      let min = Infinity, max = -Infinity;
      for (const p of pts) { if (p.y < min) min = p.y; if (p.y > max) max = p.y; }
      // Anchor the O₂ domain near the 90% line so a dip to 85 reads as a real
      // plunge instead of vanishing into an auto-fit scale.
      if (key === 'o2') { min = Math.min(min, 91); max = Math.max(max, 99); }
      if (key === 'o2' && opts.thresholds) min = Math.min(min, O2.critical - 1);
      const domainMin = min, domainMax = max;
      const padY = Math.max(0.5, (max - min) * 0.1); min -= padY; max += padY;
      const yOf = v => (h - 2) - ((v - min) / (max - min)) * (h - 6);
      let thresholds = '';
      if (key === 'o2' && opts.thresholds) {
        thresholds = [O2.warn, O2.critical].filter(v => v >= min && v <= max)
          .map(v => {
            const y = yOf(v);
            const critical = v === O2.critical;
            const labelY = critical ? y + 10 : y - 3;
            return `<line class="threshold${critical ? ' critical' : ''}" x1="0" x2="${w}" y1="${y.toFixed(2)}" y2="${y.toFixed(2)}"/>`
              + `<text class="threshold-label${critical ? ' critical' : ''}" x="8" y="${labelY.toFixed(2)}">${v}%</text>`;
          })
          .join('');
      }
      // Hold the last reading's level through each offline stretch as a dashed
      // grey line, so the gap reads as "signal lost here" rather than nothing.
      const ghostYs = {};
      const ghosts = gaps
        .filter(g => g.end >= dataStart && g.start <= dataEnd && g.end - g.start > GAP_MS)
        .map(g => {
          // Anchor on the reading before the gap, or the one after it when the
          // earlier history simply isn't loaded yet — the line always draws.
          const anchor = lastPointBefore(points[key], g.start + 1000)
            || firstPointAfter(points[key], g.end - 1000);
          if (!anchor) return '';
          const gy = Math.max(2, Math.min(h - 2, yOf(anchor.y)));
          ghostYs[g.start] = gy / h;
          const x0 = opts.clip ? clampX(xOf(g.start)) : xOf(g.start);
          const x1 = opts.clip ? clampX(xOf(g.end)) : xOf(g.end);
          if (x1 - x0 < 0.5) return '';
          return `<line class="ghostline${gapWarn(g) ? ' warn' : ''}" x1="${x0.toFixed(2)}" x2="${x1.toFixed(2)}" y1="${gy.toFixed(2)}" y2="${gy.toFixed(2)}"/>`;
        }).join('');
      const zone = (metric && metric.zone) || (() => 'var(--accent)');
      const segs = [];
      let run = { color: zone(pts[0].y), coords: [`${xOf(pts[0].x).toFixed(2)},${yOf(pts[0].y).toFixed(2)}`] };
      for (let i = 1; i < pts.length; i++) {
        const gap = pts[i].x - pts[i - 1].x > GAP_MS;
        const color = zone(pts[i].y);
        const coord = `${xOf(pts[i].x).toFixed(2)},${yOf(pts[i].y).toFixed(2)}`;
        if (gap) { segs.push(run); run = { color, coords: [coord] }; continue; }
        run.coords.push(coord);
        if (color !== run.color) { segs.push(run); run = { color, coords: [coord] }; }
      }
      segs.push(run);
      const lines = segs.filter(s => s.coords.length > 1)
        .map(s => `<polyline points="${s.coords.join(' ')}" style="stroke:${s.color}"/>`)
        .join('');
      const grid = [];
      const yMajor = key === 'o2' ? 5 : (key === 'hr' ? 10 : 20);
      const yMinor = key === 'o2' ? 1 : yMajor;
      for (let value = Math.ceil(min / yMinor) * yMinor; value <= max; value += yMinor) {
        const y = yOf(value).toFixed(2);
        const major = Math.abs(value / yMajor - Math.round(value / yMajor)) < 0.001;
        grid.push(`<line class="chart-grid${major ? ' major' : ''}" x1="0" x2="${w}" y1="${y}" y2="${y}"/>`);
      }
      const xSpan = Math.max(1, t1 - t0);
      const xMinor = xSpan > 2 * 3600 * 1000 ? 15 * 60 * 1000 : (xSpan > 20 * 60 * 1000 ? 5 * 60 * 1000 : 30 * 1000);
      for (let t = Math.ceil(t0 / xMinor) * xMinor; t <= t1; t += xMinor) {
        const x = xOf(t).toFixed(2);
        grid.push(`<line class="chart-grid" x1="${x}" x2="${x}" y1="0" y2="${h}"/>`);
      }
      const clipPoly = `${xOf(pts[0].x).toFixed(1)},${h} `
        + pts.map(p => `${xOf(p.x).toFixed(1)},${yOf(p.y).toFixed(1)}`).join(' ')
        + ` ${xOf(pts[pts.length - 1].x).toFixed(1)},${h}`;
      const o2Overlay = wantsO2
        ? o2OverlayMarkup(t0, t1, dataStart, dataEnd, w, h, !!opts.clip, overlayId, clipPoly)
        : '';
      const yLabels = [];
      for (let value = Math.ceil(min / yMajor) * yMajor; value <= max; value += yMajor) {
        yLabels.push({ value, top: (yOf(value) / h) * 100 });
      }
      return { markup: feedShades + grid.join('') + o2Overlay + thresholds + ghosts + eventMarks + lines, min: domainMin, max: domainMax, ghostYs, yLabels };
    }

    // Tracker-style hypnogram: rounded bars in three lanes (awake / light / deep).
    function buildSleepMarkup(t0, t1, dataStart, dataEnd, w, h, opts = {}) {
      const xOf = t => ((t - t0) / (t1 - t0)) * w;
      const clampX = x => Math.max(0, Math.min(w, x));
      const eventMarks = careEvents
        .filter(e => e.x >= dataStart && e.x <= dataEnd && e.kind !== 'O₂ on' && e.kind !== 'O₂ off')
        .map(e => `<line class="evline" x1="${xOf(e.x).toFixed(2)}" x2="${xOf(e.x).toFixed(2)}" y1="0" y2="${h}"><title>${esc(eventMarkLabel(e))}</title></line>`
          + `<circle class="evflag" cx="${xOf(e.x).toFixed(2)}" cy="3" r="2"/>`)
        .join('');
      const feedShades = feedWindowMarkup(t0, t1, dataStart, dataEnd, w, h, !!opts.clip);
      const o2Overlay = '';
      const lanes = { awake: h * 0.2, light: h * 0.5, deep: h * 0.8 };
      // Gradients keyed to lane positions (userSpaceOnUse), so a connector
      // blends from one stage's color into the next no matter its direction —
      // the Apple Health transition look.
      const pid = opts.idPrefix || 'hyp';
      const laneColor = { awake: 'var(--awake)', light: 'var(--sleep-light)', deep: 'var(--sleep-deep)' };
      const pairs = [['awake', 'light'], ['light', 'deep'], ['awake', 'deep']];
      const defs = '<defs>' + pairs.map(([a, b]) =>
        `<linearGradient id="${pid}-${a}-${b}" gradientUnits="userSpaceOnUse" x1="0" x2="0" y1="${lanes[a].toFixed(2)}" y2="${lanes[b].toFixed(2)}">
          <stop offset="0" style="stop-color:${laneColor[a]}"/>
          <stop offset="1" style="stop-color:${laneColor[b]}"/>
        </linearGradient>`).join('') + '</defs>';
      const gradientFor = (a, b) => {
        const pair = pairs.find(p => (p[0] === a && p[1] === b) || (p[0] === b && p[1] === a));
        return `${pid}-${pair[0]}-${pair[1]}`;
      };
      const connectors = [];
      for (let i = 1; i < sleepRuns.length; i++) {
        const a = sleepRuns[i - 1], b = sleepRuns[i];
        if (a.level === b.level || b.start - a.end > GAP_MS * 3) continue;
        const xm = (a.end + b.start) / 2;
        if (xm < dataStart || xm > dataEnd) continue;
        const x = (opts.clip ? clampX(xOf(xm)) : xOf(xm)).toFixed(2);
        connectors.push(`<line class="sleepconn" x1="${x}" x2="${x}" y1="${lanes[a.level].toFixed(2)}" y2="${lanes[b.level].toFixed(2)}" stroke="url(#${gradientFor(a.level, b.level)})"/>`);
      }
      const bars = sleepRuns
        .filter(r => r.end >= dataStart && r.start <= dataEnd)
        .map(r => {
          const x0 = opts.clip ? clampX(xOf(r.start)) : xOf(r.start);
          const x1 = opts.clip ? clampX(xOf(r.end)) : xOf(r.end);
          if (x1 - x0 < 0.4) return '';
          const y = lanes[r.level].toFixed(2);
          return `<line class="sleepbar sleep-${r.level}" x1="${x0.toFixed(2)}" x2="${x1.toFixed(2)}" y1="${y}" y2="${y}" style="stroke-width:${opts.bar || 5}px"/>`;
        }).join('');
      const ghostYs = {};
      const ghosts = gaps
        .filter(g => g.end >= dataStart && g.start <= dataEnd && g.end - g.start > GAP_MS)
        .map(g => {
          const anchor = sleepRuns.filter(r => r.end <= g.start + 1000).pop()
            || sleepRuns.find(r => r.start >= g.end - 1000);
          if (!anchor) return '';
          ghostYs[g.start] = lanes[anchor.level] / h;
          const x0 = opts.clip ? clampX(xOf(g.start)) : xOf(g.start);
          const x1 = opts.clip ? clampX(xOf(g.end)) : xOf(g.end);
          if (x1 - x0 < 0.5) return '';
          const y = lanes[anchor.level].toFixed(2);
          return `<line class="ghostline${gapWarn(g) ? ' warn' : ''}" x1="${x0.toFixed(2)}" x2="${x1.toFixed(2)}" y1="${y}" y2="${y}"/>`;
        }).join('');
      return { markup: feedShades + defs + o2Overlay + ghosts + eventMarks + connectors.join('') + bars, ghostYs };
    }

    function renderChart(key) {
      const g = el(key + 'G'); if (!g) return;
      const end = chartEnd();
      const built = key === 'sleep'
        ? buildSleepMarkup(end - windowMs, end, end - 2 * windowMs, end + windowMs / 4, 100, 42)
        : buildSeriesMarkup(key, end - windowMs, end, end - 2 * windowMs, end + windowMs / 4, 100, 42);
      g.innerHTML = built.markup;
      g.removeAttribute('transform');
      const labels = el(key + 'Gaps');
      if (labels) { labels.innerHTML = gapLabelSpans(end - windowMs, end, 0.16, built.ghostYs); labels.style.transform = ''; }
    }
    function renderCharts() {
      anchorEnd = chartEnd();
      HERO_KEYS.forEach(renderChart);
      updateTimescale();
    }
    function applyPan() {
      const shift = ((anchorEnd - chartEnd()) / windowMs) * 100;
      if (Math.abs(shift) > 85) { renderCharts(); return; }
      const t = `translate(${shift.toFixed(3)} 0)`;
      HERO_KEYS.forEach(key => {
        el(key + 'G').setAttribute('transform', t);
        el(key + 'Gaps').style.transform = `translateX(${shift.toFixed(3)}%)`;
      });
      updateTimescale();
    }
    // While the graph is moving, a center reticle reads out whatever passes
    // beneath it — the big numbers become "the value at the middle".
    function panFocus() {
      inspectAtTime(chartEnd() - windowMs / 2, 0.5);
    }
    const fmtTick = date => {
      const label = fmtClock(date);
      return date.toDateString() === new Date().toDateString()
        ? label
        : `${date.getMonth() + 1}/${date.getDate()} ${label}`;
    };
    function updateTimescale() {
      const end = chartEnd();
      el('tsStart').textContent = fmtTick(new Date(end - windowMs));
      el('tsEnd').textContent = viewEnd == null ? 'now' : fmtTick(new Date(end));
      const chip = el('tsLive');
      chip.textContent = viewEnd != null ? '⟳ back to now'
        : !liveReadings.length || isStale(liveReadings[liveReadings.length - 1]) ? '○ no new readings' : '● live';
      chip.classList.toggle('paused', viewEnd != null);
    }
    el('tsLive').addEventListener('click', () => {
      stopMomentum();
      if (viewEnd == null) { clearInspect(); return; }
      viewEnd = null; clearInspect(); renderCharts();
    });

    // ---- window picker (top right): sets the span all four charts show ----
    function paintRangeSeg() {
      let preset = false;
      el('rangeSeg').querySelectorAll('button').forEach(button => {
        const hit = Number(button.dataset.mins) * 60 * 1000 === windowMs;
        button.classList.toggle('active', hit);
        preset = preset || hit;
      });
      el('rangeCustom').hidden = preset;
    }
    paintRangeSeg();
    el('rangeSeg').addEventListener('click', async event => {
      const mins = event.target.dataset && event.target.dataset.mins;
      if (!mins) return;
      stopMomentum();
      windowMs = Number(mins) * 60 * 1000;
      localStorage.setItem('owletTodayWindow', mins);
      viewEnd = null;             // a new span always starts back at "now"
      paintRangeSeg();
      clearInspect();
      renderCharts();
      await ensureHistoryHours(Math.ceil(windowMs / 3600000));
      renderCharts();
    });

    // ---- zoom: wheel and pinch; the picker shows "Custom" off-preset ----
    const MIN_WINDOW_MS = 10 * 60 * 1000, MAX_WINDOW_MS = 24 * 3600 * 1000;
    function zoomAround(anchorT, factor) {
      const next = Math.min(MAX_WINDOW_MS, Math.max(MIN_WINDOW_MS, windowMs * factor));
      if (next === windowMs) return;
      const end = chartEnd();
      const frac = (end - anchorT) / windowMs;   // anchor's distance from the right edge
      windowMs = next;
      let newEnd = anchorT + frac * windowMs;
      const nowMs = Date.now();
      viewEnd = newEnd >= nowMs - 5000 ? null : Math.min(newEnd, nowMs);
      paintRangeSeg();
      renderCharts();
      ensureHistoryHours(Math.ceil((Date.now() - (chartEnd() - windowMs)) / 3600000));
    }
    let pendingZoom = null;
    function scheduleZoom(anchorT, factor) {
      if (pendingZoom) { pendingZoom.factor *= factor; pendingZoom.anchorT = anchorT; return; }
      pendingZoom = { anchorT, factor };
      requestAnimationFrame(() => { const z = pendingZoom; pendingZoom = null; zoomAround(z.anchorT, z.factor); });
    }

    // ---- inspect (tap / hold) ----------------------------------------------
    function nearestPoint(pts, t) {
      if (!pts.length) return null;
      let lo = 0, hi = pts.length - 1;
      while (hi - lo > 1) { const mid = (lo + hi) >> 1; (pts[mid].x < t ? lo = mid : hi = mid); }
      const best = Math.abs(pts[lo].x - t) <= Math.abs(pts[hi].x - t) ? pts[lo] : pts[hi];
      return Math.abs(best.x - t) <= GAP_MS ? best : null;
    }
    function inspectAt(clientX, card) {
      const rect = card.getBoundingClientRect();
      const frac = Math.min(1, Math.max(0, (clientX - rect.left) / rect.width));
      const t = chartEnd() - windowMs + frac * windowMs;
      inspectAtTime(t, frac);
    }
    function inspectAtTime(t, frac) {
      const nearEvent = careEvents.find(e => Math.abs(e.x - t) <= 3 * 60 * 1000
        && e.kind !== 'O₂ on' && e.kind !== 'O₂ off');
      const nearLabel = nearEvent
        ? (nearEvent.kind === 'Dip note' && nearEvent.note ? nearEvent.note : nearEvent.kind)
        : '';
      const when = `at ${fmtClock(new Date(t))}`
        + (onO2At(t) ? ' · on O₂' : '')
        + (nearEvent ? ` · ⚑ ${esc(nearLabel)}` : '');
      const gap = gapAt(t);
      const gapLabel = gap ? gap.label : 'no reading';
      HERO_KEYS.forEach(key => {
        if (key === 'sleep') {
          const level = sleepLevelAt(t);
          el('sleepValue').textContent = level ? SLEEP_WORD[level] : '—';
          el('sleepBand').innerHTML = level ? when : `${gapLabel} ${when}`;
        } else {
          const metric = METRICS.find(m => m.key === key);
          const p = nearestPoint(points[key], t);
          el(key + 'Value').textContent = p ? metric.fmt(p.y) : '—';
          el(key + 'Band').innerHTML = p ? when : `${gapLabel} ${when}`;
        }
        el('card-' + key).classList.add('inspecting');
        const x = el(key + 'X');
        x.hidden = false; x.style.left = (frac * 100) + '%';
      });
    }
    function clearInspect() {
      HERO_KEYS.forEach(key => {
        el(key + 'X').hidden = true;
        el('card-' + key).classList.remove('inspecting');
      });
      updateHeroLive();
    }

    // ---- gestures: hold to inspect, pull to pan ------------------------------
    let gesture = null, holdTimer = 0, momentumRaf = 0, inspectFade = 0;
    function stopMomentum() { if (momentumRaf) cancelAnimationFrame(momentumRaf); momentumRaf = 0; }

    function onDown(event, card) {
      if (event.button != null && event.button !== 0) return;
      if (o2Placing && card.id === 'card-o2') {
        try { card.setPointerCapture(event.pointerId); } catch (error) { /* fine */ }
        gesture = { mode: 'place', card, pointerId: event.pointerId, hist: [] };
        inspectAt(event.clientX, card);
        return;
      }
      stopMomentum(); clearTimeout(inspectFade);
      try { card.setPointerCapture(event.pointerId); } catch (error) { /* keep the gesture even if capture fails */ }
      if (gesture && gesture.card === card && gesture.pointerId !== event.pointerId && gesture.mode !== 'pinch') {
        // Second finger: the gesture becomes a pinch on the shared window.
        clearTimeout(holdTimer); clearInspect();
        card.classList.remove('dragging');
        const rect = card.getBoundingClientRect();
        const firstX = gesture.hist.length ? gesture.hist[gesture.hist.length - 1].x : gesture.x0;
        const midFrac = Math.min(1, Math.max(0, (((firstX + event.clientX) / 2) - rect.left) / rect.width));
        gesture = {
          mode: 'pinch', card, rect,
          pts: new Map([[gesture.pointerId, firstX], [event.pointerId, event.clientX]]),
          startDist: Math.max(24, Math.abs(firstX - event.clientX)),
          startWindow: windowMs,
          anchorT: chartEnd() - windowMs + midFrac * windowMs,
          startEnd: chartEnd(),
        };
        return;
      }
      gesture = {
        mode: 'pending', card, pointerId: event.pointerId,
        x0: event.clientX, y0: event.clientY,
        end0: chartEnd(),
        msPerPx: windowMs / card.getBoundingClientRect().width,
        hist: [{ x: event.clientX, t: performance.now() }],
      };
      inspectAt(event.clientX, card);   // respond on pointer-down, not release
      holdTimer = setTimeout(() => { if (gesture && gesture.mode === 'pending') gesture.mode = 'scrub'; }, 220);
    }
    function onMove(event) {
      if (!gesture) return;
      if (gesture.mode === 'pinch') {
        if (!gesture.pts.has(event.pointerId)) return;
        gesture.pts.set(event.pointerId, event.clientX);
        const xs = [...gesture.pts.values()];
        if (xs.length < 2) return;
        const dist = Math.max(24, Math.abs(xs[0] - xs[1]));
        const next = Math.min(MAX_WINDOW_MS, Math.max(MIN_WINDOW_MS, gesture.startWindow * (gesture.startDist / dist)));
        const frac = (gesture.startEnd - gesture.anchorT) / gesture.startWindow;
        windowMs = next;
        const newEnd = gesture.anchorT + frac * windowMs;
        const nowMs = Date.now();
        viewEnd = newEnd >= nowMs - 5000 ? null : Math.min(newEnd, nowMs);
        paintRangeSeg();
        if (!gesture.renderQueued) {
          gesture.renderQueued = true;
          requestAnimationFrame(() => { if (gesture) gesture.renderQueued = false; renderCharts(); });
        }
        return;
      }
      const dx = event.clientX - gesture.x0, dy = event.clientY - gesture.y0;
      const now = performance.now();
      gesture.hist.push({ x: event.clientX, t: now });
      while (gesture.hist.length > 2 && now - gesture.hist[0].t > 120) gesture.hist.shift();
      if (gesture.mode === 'pending') {
        if (Math.abs(dx) > 10 && Math.abs(dx) > Math.abs(dy)) {
          gesture.mode = 'pan'; clearTimeout(holdTimer); clearInspect();
          gesture.card.classList.add('dragging');
          extendHistory();   // start pulling history the moment a drag begins
        } else if (Math.abs(dy) > 16) {   // vertical intent: hand back to the page
          clearTimeout(holdTimer); clearInspect(); gesture = null; return;
        }
      }
      if (gesture.mode === 'place') { inspectAt(event.clientX, gesture.card); return; }
      if (gesture.mode === 'scrub') { inspectAt(event.clientX, gesture.card); return; }
      if (gesture.mode === 'pan') {
        let end = gesture.end0 - dx * gesture.msPerPx;   // pull right → back in time
        const nowMs = Date.now();
        const minEnd = loadedStart() + windowMs;
        if (end > nowMs) end = nowMs + (end - nowMs) / 3;             // rubber-band at "now"
        if (end < minEnd) { end = minEnd + (end - minEnd) / 3; extendHistory(); }
        else if (end - windowMs < loadedStart() + windowMs / 4) extendHistory();
        viewEnd = end;
        applyPan();
        panFocus();
      }
    }
    function onUp(event) {
      clearTimeout(holdTimer);
      if (!gesture) return;
      if (gesture.mode === 'pinch') {
        gesture.pts.delete(event.pointerId);
        if (gesture.pts.size < 2) {
          gesture = null;
          ensureHistoryHours(Math.ceil((Date.now() - (chartEnd() - windowMs)) / 3600000));
          renderCharts();
        }
        return;
      }
      if (gesture.mode === 'place') {
        gesture = null;
        commitO2At(event.clientX);
        return;
      }
      gesture.card.classList.remove('dragging');
      const mode = gesture.mode, hist = gesture.hist, msPerPx = gesture.msPerPx;
      gesture = null;
      if (mode === 'pending') {           // plain tap: linger, then return to live
        inspectFade = setTimeout(clearInspect, 2500);
        return;
      }
      if (mode === 'scrub') { clearInspect(); return; }
      // pan: hand the finger's velocity to a decaying glide
      let vPx = 0;
      if (hist.length > 1) {
        const a = hist[0], b = hist[hist.length - 1];
        if (b.t > a.t) vPx = ((b.x - a.x) / (b.t - a.t)) * 1000;
      }
      startGlide(-vPx * msPerPx);
    }
    function startGlide(vMs) {   // velocity in window-ms per second
      const settle = () => {
        const nowMs = Date.now();
        let target = viewEnd;
        if (target != null && nowMs - target < 5000) target = null;
        if (target != null && target < loadedStart() + windowMs) target = loadedStart() + windowMs;
        viewEnd = target === null ? null : target;
        clearInspect();
        renderCharts();
      };
      if (Math.abs(vMs) < windowMs * 0.02) { settle(); return; }
      let last = performance.now();
      const step = t => {
        const dt = Math.min(64, t - last); last = t;
        vMs *= Math.pow(0.998, dt);
        let end = chartEnd() + vMs * (dt / 1000);
        const nowMs = Date.now(), minEnd = loadedStart() + windowMs;
        if (end >= nowMs) { viewEnd = null; settle(); return; }
        if (end <= minEnd) { viewEnd = minEnd; extendHistory(); settle(); return; }
        viewEnd = end;
        applyPan();
        panFocus();
        if (Math.abs(vMs) > windowMs * 0.01) momentumRaf = requestAnimationFrame(step);
        else settle();
      };
      momentumRaf = requestAnimationFrame(step);
    }
    HERO_KEYS.forEach(key => {
      const card = el('card-' + key);
      card.addEventListener('pointerdown', e => onDown(e, card));
      card.addEventListener('pointermove', onMove);
      card.addEventListener('pointerup', onUp);
      card.addEventListener('pointercancel', onUp);
      card.addEventListener('wheel', event => {
        event.preventDefault();
        const rect = card.getBoundingClientRect();
        const frac = Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width));
        const anchorT = chartEnd() - windowMs + frac * windowMs;
        scheduleZoom(anchorT, Math.exp(event.deltaY * 0.0016));
      }, { passive: false });
    });

    // ---- detail sheet --------------------------------------------------------
    let sheetRerender = null;   // the open sheet's own re-render, for after deletes
    function openSheet(title, bodyHtml) {
      el('sheetTitle').textContent = title;
      el('sheetBody').innerHTML = bodyHtml;
      el('sheetBackdrop').hidden = false;
    }
    function closeSheet() { el('sheetBackdrop').hidden = true; sheetRerender = null; }
    el('sheetClose').addEventListener('click', closeSheet);
    el('sheetBackdrop').addEventListener('click', event => {
      if (event.target === el('sheetBackdrop')) closeSheet();
    });
    document.addEventListener('keydown', event => { if (event.key === 'Escape') closeSheet(); });
    el('sheetBody').addEventListener('click', async event => {   // event-row delete (any sheet open)
      const ids = event.target.dataset && event.target.dataset.del;
      if (!ids) return;
      event.target.disabled = true;
      for (const id of String(ids).split(',')) {
        if (id) await window.owletFetch('/api/events/' + id, { method: 'DELETE' }).catch(() => {});
      }
      await loadEvents();
      if (sheetRerender) sheetRerender();   // sheet first — it's what the user is looking at
      refresh();
    });

    function todayWindow() {
      const start = new Date(); start.setHours(0, 0, 0, 0);
      return { start, end: new Date() };
    }

    // ---- the user's night window (default 7 PM -> 7 AM) --------------------
    let NIGHT = { start: 19 * 60, end: 7 * 60 };
    function nightWindowFrom(prefs) {
      const toMin = (value, fallback) => {
        const m = /^([01]?\\d|2[0-3]):([0-5]\\d)$/.exec(value || '');
        return m ? Number(m[1]) * 60 + Number(m[2]) : fallback;
      };
      const win = { start: toMin(prefs.night_start, 19 * 60), end: toMin(prefs.night_end, 7 * 60) };
      return win.start > win.end ? win : { start: 19 * 60, end: 7 * 60 }; // night must cross midnight
    }
    const clockOfMins = mins => {
      let h = Math.floor(mins / 60) % 24; const m = String(mins % 60).padStart(2, '0');
      const ap = h >= 12 ? 'PM' : 'AM'; h = h % 12 || 12;
      return `${h}:${m} ${ap}`;
    };

    // ---- "Ready for tonight?" — has the day built up enough sleep pressure? --
    function prepCardMarkup() {
      const now = new Date();
      const nowMins = now.getHours() * 60 + now.getMinutes();
      if (nowMins < NIGHT.end || nowMins >= NIGHT.start) return ''; // it IS night
      const dayStart = new Date(now);
      dayStart.setHours(Math.floor(NIGHT.end / 60), NIGHT.end % 60, 0, 0);
      const dayStartMs = dayStart.getTime();

      let awakeDay = 0;
      rollups.forEach(row => {
        if (Date.parse(row.bucket_start) >= dayStartMs) awakeDay += row.awake_seconds || 0;
      });

      // typical awake time by this clock hour, from the prior week
      const typicals = [];
      for (let back = 1; back <= 7; back++) {
        const from = dayStartMs - back * 86400000, to = Date.now() - back * 86400000;
        let awake = 0, signal = 0;
        rollups.forEach(row => {
          const t = Date.parse(row.bucket_start);
          if (t < from || t >= to) return;
          awake += row.awake_seconds || 0;
          signal += (row.awake_seconds || 0) + (row.sleep_seconds || 0);
        });
        if (signal >= 3 * 3600) typicals.push(awake);
      }
      const typical = typicals.length >= 3
        ? typicals.reduce((a, b) => a + b, 0) / typicals.length : null;

      const naps = I.sessions(rollups, dayStart, now)
        .filter(run => run.state === 'asleep' && run.buckets >= 3);
      const napTotal = naps.reduce((a, run) => a + (run.end - run.start) / 1000, 0);
      const lastNap = naps.length ? naps[naps.length - 1] : null;

      const feeds = careEvents.filter(e => e.kind === 'Feeding' && e.x >= dayStartMs)
        .sort((a, b) => a.x - b.x);

      let verdict = '';
      if (typical != null) {
        const delta = awakeDay - typical;
        verdict = Math.abs(delta) < 20 * 60
          ? 'Awake time is right in line with a typical day by this hour.'
          : delta > 0
            ? `That's ${fmtDur(delta)} more awake time than typical by this hour — good sleep pressure built up for tonight.`
            : `That's ${fmtDur(-delta)} less awake time than typical by this hour — bedtime may take a little longer to stick.`;
      }

      const untilNight = NIGHT.start - nowMins;
      const nightNote = untilNight <= 0 ? '' :
        untilNight < 60 ? `night starts in ${untilNight}m` : `night starts ${clockOfMins(NIGHT.start)}`;

      const napLine = naps.length
        ? `<span><b>${naps.length}</b> nap${naps.length === 1 ? '' : 's'} · <b>${fmtDur(napTotal)}</b>${lastNap ? `, last ended ${fmtClock(new Date(lastNap.end))}` : ''}</span>`
        : '<span>No naps registered yet today.</span>';
      const feedTotals = feedTotalsText(feeds);
      const feedLine = !FEEDS_ON ? ''
        : feeds.length
          ? `<span><b>${feeds.length}</b> feed${feeds.length === 1 ? '' : 's'}${feedTotals ? ' · <b>' + feedTotals + '</b>' : ''}, last at ${fmtClock(new Date(feeds[feeds.length - 1].x))}${SHARE_MODE ? '' : '<button class="prep-feed-btn" id="logFeedBtn">+ feed</button>'}</span>`
        : `<span>No feeds logged today.${SHARE_MODE ? '' : '<button class="prep-feed-btn" id="logFeedBtn">+ feed</button>'}</span>`;

      return `<div class="prep card">
        <div class="prep-top"><b>Ready for tonight?</b><span>${nightNote}</span></div>
        <div class="prep-facts">
          <span><b>${fmtDur(awakeDay)}</b> awake since ${fmtClock(dayStart)}</span>
          ${napLine}
          ${feedLine}
        </div>
        ${verdict ? `<p class="prep-note">${verdict}</p>` : ''}
      </div>`;
    }

    // ---- feeds: first-class logging with amounts ----------------------------
    const FEED_UNITS = window.OWLET_FEED || {};
    const feedAmountMl = feed => (window.owletFeedAmountMl ? window.owletFeedAmountMl(feed) : (feed && feed.amount_ml) || 0);
    const fmtMl = feedOrMl => (window.owletFormatFeedMl ? window.owletFormatFeedMl(feedOrMl) : '');
    const feedsSince = ms => careEvents
      .filter(e => e.kind === 'Feeding' && e.x >= ms)
      .sort((a, b) => a.x - b.x);
    function feedTotalsText(feeds) {
      const ml = feeds.reduce((a, f) => a + (feedAmountMl(f) || 0), 0);
      const mins = feeds.reduce((a, f) => a + (f.method === 'nursing' ? ((window.owletFeedDurationMin && window.owletFeedDurationMin(f)) || f.duration_min || 0) : 0), 0);
      const parts = [];
      if (ml) parts.push(fmtMl(ml) || (Math.round(ml) + ' ml'));
      if (mins) parts.push(Math.round(mins) + 'm nursed');
      return parts.join(' · ');
    }
    let feedType = localStorage.getItem('owletFeedType') || 'bottle';
    let feedMl = window.owletDefaultFeedMl ? window.owletDefaultFeedMl() : (FEED_UNITS.defaultMl || 90);
    let feedMin = Number(localStorage.getItem('owletFeedMin')) || 15;
    let feedTopUpOn = localStorage.getItem('owletFeedTopUp') === '1';
    let feedTopUpMl = Number(localStorage.getItem('owletFeedTopUpMl')) || (FEED_UNITS.topUpDefaultMl || 50);
    let feedThickenerOn = localStorage.getItem('owletFeedThickener') === '1';
    let feedThickenerMl = Number(localStorage.getItem('owletFeedThickenerMl')) || (FEED_UNITS.thickenerDefaultMl || 5);
    let feedThickenerName = localStorage.getItem('owletFeedThickenerName') || 'Nutilis';
    let feedCareNoteDraft = '';
    let feedSolidsNoteDraft = '';
    let feedStartDraft = '';
    let feedEndDraft = '';
    let feedUseDuration = false;
    let feedEditId = null;
    let skipFeedNoteCapture = false;

    function feedWhatText(f) {
      if (window.owletFormatFeedEvent) {
        const summary = window.owletFormatFeedEvent(f);
        return summary ? esc(summary) : (f.note ? esc(f.note) : 'feed');
      }
      const note = f.note ? ' · ' + esc(f.note) : '';
      if (f.method === 'nursing') {
        const topUp = feedAmountMl(f) ? ' · bottle top-up ' + (fmtMl(f) || '') : '';
        return 'nursing' + (f.duration_min ? ' · ' + Math.round(f.duration_min) + ' min' : '') + topUp + note;
      }
      if (f.method === 'solids') return 'solids' + note;
      if (feedAmountMl(f)) return 'bottle · ' + (fmtMl(f) || '') + note;
      return f.note ? esc(f.note) : 'feed';
    }
    function feedHistoryRows() {
      const feeds = careEvents
        .filter(e => e.kind === 'Feeding' && e.x >= Date.now() - 3 * 86400000)
        .sort((a, b) => b.x - a.x).slice(0, 14);
      return feeds.map(f => {
        const day = new Date(f.x).toDateString() === new Date().toDateString()
          ? '' : new Date(f.x).toLocaleDateString([], { month: 'short', day: 'numeric' }) + ' ';
        const windowLabel = day + (window.owletFormatFeedWindow ? window.owletFormatFeedWindow(f) : fmtClock(new Date(f.x)));
        const inProgress = window.owletFeedWindow && window.owletFeedWindow(f) && window.owletFeedWindow(f).inProgress;
        return `<div class="row feed-history-row${inProgress ? ' in-progress' : ''}" ${SHARE_MODE ? '' : `data-feed-edit="${f.id}"`}>
          <span>${esc(windowLabel)}</span>
          <span class="mut">${feedWhatText(f)}</span>
          <b></b>
          ${SHARE_MODE ? '' : `<button type="button" class="row-del" data-del="${f.id}" title="Remove this feed">✕</button>`}
        </div>`;
      }).join('');
    }

    // One 24h track with a mark per feed — bottle dot sized by millilitres, nursing
    // ring sized by minutes, solids as a small square. Combined nursing + top-up
    // keeps the nursing ring and uses the top-up volume for the bottle overlay.
    function feedMarks(feeds, dayStartMs, x, cy) {
      const refMl = FEED_UNITS.dotReferenceMl || 120;
      const fallbackMl = FEED_UNITS.dotFallbackMl || 60;
      const maxMl = Math.max(...feeds.map(f => feedAmountMl(f) || 0), refMl);
      return feeds.map(f => {
        const cx = x(f.x).toFixed(1);
        if (f.method === 'nursing') {
          const nurseMin = (window.owletFeedDurationMin && window.owletFeedDurationMin(f)) || f.duration_min || 10;
          const r = (3.5 + 3.5 * Math.min(1, nurseMin / 30)).toFixed(1);
          return `<circle cx="${cx}" cy="${cy}" r="${r}" class="fm-nurse"><title>${fmtClock(new Date(f.x))} — ${feedWhatText(f)}</title></circle>`;
        }
        if (f.method === 'solids') {
          return `<rect x="${(x(f.x) - 3.2).toFixed(1)}" y="${cy - 3.2}" width="6.4" height="6.4" rx="1.6" class="fm-solid"><title>${fmtClock(new Date(f.x))} — ${feedWhatText(f)}</title></rect>`;
        }
        const r = (3 + 4.5 * Math.sqrt(Math.min(1, (feedAmountMl(f) || fallbackMl) / maxMl))).toFixed(1);
        return `<circle cx="${cx}" cy="${cy}" r="${r}" class="fm-bottle"><title>${fmtClock(new Date(f.x))} — ${feedWhatText(f)}</title></circle>`;
      }).join('');
    }
    function feedDayStrip(feeds) {
      if (!feeds.length) return '';
      const dayStart = todayWindow().start.getTime();
      const W = 320, H = 30;
      const x = t => ((t - dayStart) / 86400000) * W;
      const nowX = x(Date.now()).toFixed(1);
      return `<svg viewBox="0 0 ${W} ${H}" class="feed-strip" preserveAspectRatio="none">
          <line x1="0" x2="${W}" y1="15" y2="15" class="fs-track"/>
          <line x1="${nowX}" x2="${nowX}" y1="3" y2="27" class="fs-now"/>
          ${feedMarks(feeds, dayStart, x, 15)}
        </svg>
        <div class="feed-strip-axis"><span>12 AM</span><span>6 AM</span><span>12 PM</span><span>6 PM</span><span>12 AM</span></div>`;
    }

    function captureFeedNoteDrafts() {
      if (skipFeedNoteCapture) {
        skipFeedNoteCapture = false;
        return;
      }
      if (el('feedCareNote')) feedCareNoteDraft = el('feedCareNote').value || '';
      if (el('feedNote')) feedSolidsNoteDraft = el('feedNote').value || '';
      if (el('feedStart')) feedStartDraft = el('feedStart').value || '';
      if (el('feedEnd')) feedEndDraft = el('feedEnd').value || '';
      if (el('feedUseDuration')) feedUseDuration = !!el('feedUseDuration').checked;
      if (el('feedDurationMin')) feedMin = Number(el('feedDurationMin').value) || feedMin;
    }
    function localDateTimeValue(date, withSeconds) {
      const stamp = `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
      return withSeconds ? `${stamp}:${pad(date.getSeconds())}` : stamp;
    }
    function parseLocalDateTime(value) {
      if (!value) return null;
      const parsed = new Date(value);
      return Number.isFinite(parsed.getTime()) ? parsed : null;
    }
    function feedSheet() {
      captureFeedNoteDrafts();
      sheetRerender = feedSheet;
      const today = feedsSince(todayWindow().start.getTime());
      const totals = feedTotalsText(today);
      const last = today.length ? today[today.length - 1] : null;
      const summary = today.length
        ? `<div class="o2-state"><b>${today.length} feed${today.length === 1 ? '' : 's'} today${totals ? ' · ' + totals : ''}</b>
            <span>last at ${fmtClock(new Date(last.x))} · ${fmtDur((Date.now() - last.x) / 1000)} ago</span></div>${feedDayStrip(today)}`
        : `<div class="o2-state"><b>No feeds logged today</b><span>${SHARE_MODE ? 'none recorded yet' : 'log the first one below'}</span></div>`;
      const typeSeg = [['bottle', 'Bottle'], ['nursing', 'Nursing'], ['solids', 'Solids']]
        .map(([value, label]) => `<button type="button" data-ftype="${value}" class="${feedType === value ? 'sel' : ''}">${label}</button>`)
        .join('');
      const minMl = FEED_UNITS.minMl || 10;
      const maxMl = FEED_UNITS.maxMl || 240;
      const stepMl = FEED_UNITS.stepMl || 5;
      const topUpMin = FEED_UNITS.topUpMinMl || 5;
      const thickMin = FEED_UNITS.thickenerMinMl || 1;
      const thickMax = FEED_UNITS.thickenerMaxMl || 30;
      const bottleQuick = (FEED_UNITS.quickAddMl || [30, 60, 90, 120, 150])
        .map(ml => `<button type="button" data-feed-ml="${ml}">${ml} ml</button>`).join('');
      const topUpQuick = (FEED_UNITS.topUpQuickAddMl || [20, 30, 50, 60, 90])
        .map(ml => `<button type="button" data-topup-ml="${ml}">${ml} ml</button>`).join('');
      const thickenerQuick = (FEED_UNITS.thickenerQuickNames || ['Nutilis', 'thickener'])
        .map(name => `<button type="button" data-thickener-name="${name}">${name}</button>`).join('');
      const feedNoteQuick = (FEED_UNITS.noteQuickPhrases || ['Spit up', 'Extra top-up', 'Restless after feed', 'Reflux'])
        .map(phrase => `<button type="button" data-feed-note-chip="${esc(phrase)}">${esc(phrase)}</button>`).join('');
      const noteMaxChars = FEED_UNITS.noteMaxChars || 4000;
      const noteMinHeight = FEED_UNITS.noteTextareaMinHeightPx || 72;
      const noteMaxHeight = FEED_UNITS.noteTextareaMaxHeightPx || 220;
      const growFeedNote = field => {
        if (!field) return;
        field.style.height = 'auto';
        const next = Math.min(Math.max(field.scrollHeight, noteMinHeight), noteMaxHeight);
        field.style.height = next + 'px';
      };
      const appendFeedPhrase = (field, phrase) => {
        if (!field || !phrase) return;
        const current = field.value || '';
        const spacer = current && !/\\s$/.test(current) ? ' ' : '';
        const next = current + spacer + phrase;
        if (next.length > noteMaxChars) return;
        field.value = next;
        growFeedNote(field);
        field.dispatchEvent(new Event('input'));
      };
      const thickenerBlock = `
        <label class="feed-check"><input type="checkbox" id="feedThickenerOn" ${feedThickenerOn ? 'checked' : ''} /> Thickener</label>
        ${feedThickenerOn ? `<div class="feed-ml-row">
            <input type="number" id="feedThickenerMl" min="${thickMin}" max="${thickMax}" step="1" value="${feedThickenerMl}" />
            <span>ml</span>
            <input type="text" id="feedThickenerName" class="feed-note" maxlength="40" value="${esc(feedThickenerName)}" placeholder="Nutilis" />
          </div>
          <div class="feed-quick" id="feedThickenerQuick">${thickenerQuick}</div>` : ''}`;
      let amountBlock = '';
      if (feedType === 'bottle') {
        amountBlock = `<div class="feed-amt-head"><h3 class="section-title">Amount (ml)</h3>
            <b id="feedAmtOut">${feedMl} ml</b></div>
          <div class="feed-ml-row">
            <input type="number" id="feedMlInput" min="${minMl}" max="${maxMl}" step="${stepMl}" value="${feedMl}" />
            <span>ml</span>
          </div>
          <input type="range" id="feedAmt" class="feed-slider" min="${minMl}" max="${maxMl}" step="${stepMl}" value="${feedMl}" />
          <div class="feed-slider-scale"><span>${minMl} ml</span><span>${Math.round((minMl + maxMl) / 2)} ml</span><span>${maxMl} ml</span></div>
          <div class="feed-quick" id="feedQuickMl">${bottleQuick}</div>
          ${thickenerBlock}`;
      } else if (feedType === 'nursing') {
        amountBlock = `${feedUseDuration ? `<div class="feed-amt-head"><h3 class="section-title">Time on</h3>
            <b id="feedAmtOut">${feedMin} min</b></div>
          <input type="range" id="feedAmt" class="feed-slider" min="1" max="45" step="1" value="${feedMin}" />
          <div class="feed-slider-scale"><span>1 min</span><span>20 min</span><span>45 min</span></div>` : ''}
          <div class="feed-topup">
            <label class="feed-check"><input type="checkbox" id="feedTopUpOn" ${feedTopUpOn ? 'checked' : ''} /> Bottle top-up (ml)</label>
            ${feedTopUpOn ? `<div class="feed-amt-head"><h3 class="section-title">Top-up amount (ml)</h3>
                <b id="feedTopUpOut">${feedTopUpMl} ml</b></div>
              <div class="feed-ml-row">
                <input type="number" id="feedTopUpInput" min="${topUpMin}" max="${maxMl}" step="${stepMl}" value="${feedTopUpMl}" />
                <span>ml</span>
              </div>
              <input type="range" id="feedTopUpAmt" class="feed-slider" min="${topUpMin}" max="${maxMl}" step="${stepMl}" value="${feedTopUpMl}" />
              <div class="feed-quick" id="feedTopUpQuick">${topUpQuick}</div>
              ${thickenerBlock}` : ''}
          </div>`;
      } else {
        amountBlock = `<h3 class="section-title" style="margin:14px 0 8px">What</h3>
          <textarea id="feedNote" class="feed-note" rows="3" placeholder="oatmeal, pears… (optional)">${esc(feedSolidsNoteDraft)}</textarea>`;
      }
      const now = new Date();
      const timeStep = FEED_UNITS.timeInputStepSeconds || 1;
      const startValue = feedStartDraft || localDateTimeValue(now, true);
      const endValue = feedEndDraft || '';
      const openFeed = careEvents.find(event => event.kind === 'Feeding' && window.owletFeedWindow && window.owletFeedWindow(event) && window.owletFeedWindow(event).inProgress);
      const inProgressBanner = openFeed
        ? `<div class="feed-in-progress"><b>Feed in progress</b>
            <span>${esc(window.owletFormatFeedWindow ? window.owletFormatFeedWindow(openFeed) : 'Feed in progress')}</span>
            ${SHARE_MODE ? '' : `<div class="feed-logrow"><button class="o2-action" id="feedEndNow" type="button" data-feed-end="${openFeed.id}">End feed now</button></div>`}</div>`
        : '';
      const history = feedHistoryRows();
      const startLabel = FEED_UNITS.startFieldLabel || 'Start';
      const endLabel = FEED_UNITS.endFieldLabel || 'End';
      const nowLabel = FEED_UNITS.nowButtonLabel || 'Now';
      const logForm = SHARE_MODE ? '' : `
        <h3 class="section-title" style="margin:14px 0 8px">Type</h3>
        <div class="flow-presets" id="feedTypes">${typeSeg}</div>
        ${amountBlock}
        <h3 class="section-title" style="margin:14px 0 8px">Note</h3>
        <div class="feed-note-chips" id="feedNoteChips">${feedNoteQuick}</div>
        <textarea id="feedCareNote" class="feed-note" rows="3" placeholder="spit-up, extra top-up… (optional)">${esc(feedCareNoteDraft)}</textarea>
        <div class="feed-time-block">
          <div class="feed-time-row">
            <label>${esc(startLabel)} <input type="datetime-local" id="feedStart" step="${timeStep}" value="${esc(startValue)}" /></label>
            <button type="button" class="feed-now-btn" id="feedStartNow">${esc(nowLabel)}</button>
          </div>
          <div class="feed-time-row">
            <label>${esc(endLabel)} <input type="datetime-local" id="feedEnd" step="${timeStep}" value="${esc(endValue)}" /></label>
            <button type="button" class="feed-now-btn" id="feedEndNowBtn">${esc(nowLabel)}</button>
          </div>
          <label class="feed-check"><input type="checkbox" id="feedUseDuration" ${feedUseDuration ? 'checked' : ''} /> Enter duration instead of an end time</label>
          ${feedUseDuration && feedType !== 'nursing' ? `<label>${esc(FEED_UNITS.durationFieldLabel || 'Duration (min)')} <input type="number" id="feedDurationMin" min="1" max="${FEED_UNITS.durationMaxMinutes || 180}" step="1" value="${feedMin}" /></label>` : ''}
          <p class="feed-duration-note" id="feedDurationNote">Leave End empty to start a feed now and finish it later. Duration is filled in from Start and End. Older entries can still use a duration.</p>
        </div>
        <div class="feed-logrow">
          <button class="o2-action" id="feedLog" type="button">${feedEditId ? 'Save feed' : 'Log feed'}</button>
          ${feedEditId ? '<button class="o2-action" id="feedEditCancel" type="button">Cancel edit</button>' : ''}
        </div>`;
      openSheet('Feeds',
        `${summary}
        ${inProgressBanner}
        ${logForm}
        ${history ? '<h3 class="section-title" style="margin-top:18px">Last few days</h3>' + history : ''}
        <p class="note">Feeds feed the insights: the prep card counts the day, the evening report
          totals it, and Rhythms watches how O₂ behaves around feeds.${SHARE_MODE ? '' : ' Tap a feed to edit the start and end. ✕ removes a mistake.'}</p>`);
      if (SHARE_MODE) return;
      const refreshDurationNote = () => {
        const note = el('feedDurationNote');
        if (!note) return;
        const start = parseLocalDateTime(el('feedStart') && el('feedStart').value);
        const end = parseLocalDateTime(el('feedEnd') && el('feedEnd').value);
        if (start && end && end > start) {
          const minutes = Math.round(((end - start) / 60000) * 10) / 10;
          note.textContent = `Duration ${minutes} min, from Start and End.`;
        } else if (start && !end && el('feedUseDuration') && el('feedUseDuration').checked) {
          note.textContent = `Using the duration entered above (${feedMin} min).`;
        } else if (start && !end) {
          note.textContent = 'No end yet — this will be saved as a feed in progress.';
        } else {
          note.textContent = 'Leave End empty to start a feed now and finish it later. Duration is filled in from Start and End.';
        }
      };
      const setNow = fieldId => {
        if (el(fieldId)) el(fieldId).value = localDateTimeValue(new Date(), true);
        refreshDurationNote();
      };
      if (el('feedStartNow')) el('feedStartNow').addEventListener('click', () => setNow('feedStart'));
      if (el('feedEndNowBtn')) el('feedEndNowBtn').addEventListener('click', () => setNow('feedEnd'));
      if (el('feedStart')) el('feedStart').addEventListener('change', refreshDurationNote);
      if (el('feedEnd')) el('feedEnd').addEventListener('change', refreshDurationNote);
      if (el('feedUseDuration')) el('feedUseDuration').addEventListener('change', () => {
        feedUseDuration = !!el('feedUseDuration').checked;
        skipFeedNoteCapture = false;
        captureFeedNoteDrafts();
        feedSheet();
      });
      if (el('feedDurationMin')) el('feedDurationMin').addEventListener('change', event => {
        feedMin = Math.max(1, Math.round(Number(event.target.value) || feedMin));
        localStorage.setItem('owletFeedMin', String(feedMin));
        refreshDurationNote();
      });
      refreshDurationNote();
      if (el('feedEndNow')) el('feedEndNow').addEventListener('click', async () => {
        const id = el('feedEndNow').getAttribute('data-feed-end');
        el('feedEndNow').disabled = true;
        try {
          const response = await window.owletFetch('/api/events/' + id, {
            method: 'PATCH', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ ends_at: new Date().toISOString() }),
          });
          if (!response.ok) throw new Error(String(response.status));
          feedStartDraft = '';
          feedEndDraft = '';
          skipFeedNoteCapture = true;
          await loadEvents();
          skipFeedNoteCapture = true;
          feedSheet();
          refresh();
        } catch (error) {
          el('feedEndNow').disabled = false;
          alert('Could not end the feed — try again.');
        }
      });
      if (el('feedEditCancel')) el('feedEditCancel').addEventListener('click', () => {
        feedEditId = null;
        feedStartDraft = '';
        feedEndDraft = '';
        feedUseDuration = false;
        feedCareNoteDraft = '';
        feedSolidsNoteDraft = '';
        skipFeedNoteCapture = true;
        feedSheet();
      });
      el('sheetBody').querySelectorAll('[data-feed-edit]').forEach(row => {
        row.addEventListener('click', event => {
          if (event.target.closest && event.target.closest('[data-del]')) return;
          const feed = careEvents.find(item => String(item.id) === String(row.getAttribute('data-feed-edit')));
          if (!feed) return;
          feedEditId = feed.id;
          feedType = feed.method || 'bottle';
          feedStartDraft = localDateTimeValue(new Date(feed.at), true);
          const windowInfo = window.owletFeedWindow ? window.owletFeedWindow(feed) : null;
          feedEndDraft = windowInfo && windowInfo.end && !windowInfo.inProgress
            ? localDateTimeValue(new Date(windowInfo.end), true) : '';
          feedUseDuration = !feedEndDraft && !!feed.duration_min;
          feedCareNoteDraft = feed.note || '';
          if (feed.amount_ml) feedMl = Math.round(feed.amount_ml);
          if (feed.duration_min) feedMin = Math.round(feed.duration_min);
          feedTopUpOn = feed.method === 'nursing' && !!feed.amount_ml;
          feedThickenerOn = !!feed.thickener_ml;
          if (feed.thickener_ml) feedThickenerMl = Math.round(feed.thickener_ml);
          if (feed.thickener_name) feedThickenerName = feed.thickener_name;
          skipFeedNoteCapture = true;
          feedSheet();
        });
      });
      el('feedTypes').addEventListener('click', event => {
        const type = event.target.dataset && event.target.dataset.ftype;
        if (!type) return;
        feedType = type;
        localStorage.setItem('owletFeedType', type);
        feedSheet();
      });
      const setBottleMl = value => {
        const clamped = window.owletClampFeedMl ? window.owletClampFeedMl(value) : Math.round(Number(value));
        if (clamped == null) return;
        feedMl = clamped;
        localStorage.setItem('owletFeedMl', String(feedMl));
        if (el('feedAmtOut')) el('feedAmtOut').textContent = feedMl + ' ml';
        if (el('feedAmt')) el('feedAmt').value = String(feedMl);
        if (el('feedMlInput')) el('feedMlInput').value = String(feedMl);
      };
      const setTopUpMl = value => {
        const clamped = window.owletClampTopUpMl ? window.owletClampTopUpMl(value) : Math.round(Number(value));
        if (clamped == null) return;
        feedTopUpMl = clamped;
        localStorage.setItem('owletFeedTopUpMl', String(feedTopUpMl));
        if (el('feedTopUpOut')) el('feedTopUpOut').textContent = feedTopUpMl + ' ml';
        if (el('feedTopUpAmt')) el('feedTopUpAmt').value = String(feedTopUpMl);
        if (el('feedTopUpInput')) el('feedTopUpInput').value = String(feedTopUpMl);
      };
      if (el('feedAmt')) el('feedAmt').addEventListener('input', event => {
        const amt = Number(event.target.value);
        if (feedType === 'bottle') setBottleMl(amt);
        else {
          feedMin = amt;
          localStorage.setItem('owletFeedMin', String(amt));
          el('feedAmtOut').textContent = amt + ' min';
        }
      });
      if (el('feedMlInput')) el('feedMlInput').addEventListener('change', event => setBottleMl(event.target.value));
      if (el('feedQuickMl')) el('feedQuickMl').addEventListener('click', event => {
        const ml = event.target.dataset && event.target.dataset.feedMl;
        if (ml) setBottleMl(ml);
      });
      if (el('feedTopUpOn')) el('feedTopUpOn').addEventListener('change', event => {
        feedTopUpOn = !!event.target.checked;
        localStorage.setItem('owletFeedTopUp', feedTopUpOn ? '1' : '0');
        if (!feedTopUpOn) {
          feedThickenerOn = false;
          localStorage.setItem('owletFeedThickener', '0');
        }
        feedSheet();
      });
      if (el('feedTopUpAmt')) el('feedTopUpAmt').addEventListener('input', event => setTopUpMl(event.target.value));
      if (el('feedTopUpInput')) el('feedTopUpInput').addEventListener('change', event => setTopUpMl(event.target.value));
      if (el('feedTopUpQuick')) el('feedTopUpQuick').addEventListener('click', event => {
        const ml = event.target.dataset && event.target.dataset.topupMl;
        if (ml) setTopUpMl(ml);
      });
      if (el('feedThickenerOn')) el('feedThickenerOn').addEventListener('change', event => {
        feedThickenerOn = !!event.target.checked;
        localStorage.setItem('owletFeedThickener', feedThickenerOn ? '1' : '0');
        feedSheet();
      });
      if (el('feedThickenerMl')) el('feedThickenerMl').addEventListener('change', event => {
        const ml = Math.round(Number(event.target.value));
        const min = FEED_UNITS.thickenerMinMl || 1;
        const max = FEED_UNITS.thickenerMaxMl || 30;
        if (ml >= min && ml <= max) {
          feedThickenerMl = ml;
          localStorage.setItem('owletFeedThickenerMl', String(ml));
        }
      });
      if (el('feedThickenerName')) el('feedThickenerName').addEventListener('change', event => {
        feedThickenerName = (event.target.value || '').trim() || 'Nutilis';
        localStorage.setItem('owletFeedThickenerName', feedThickenerName);
      });
      if (el('feedThickenerQuick')) el('feedThickenerQuick').addEventListener('click', event => {
        const name = event.target.dataset && event.target.dataset.thickenerName;
        if (!name) return;
        feedThickenerName = name;
        localStorage.setItem('owletFeedThickenerName', name);
        if (el('feedThickenerName')) el('feedThickenerName').value = name;
      });
      ['feedCareNote', 'feedNote'].forEach(id => {
        const field = el(id);
        if (!field) return;
        growFeedNote(field);
        field.addEventListener('input', () => {
          if (id === 'feedCareNote') feedCareNoteDraft = field.value || '';
          else feedSolidsNoteDraft = field.value || '';
          growFeedNote(field);
        });
      });
      if (el('feedNoteChips')) el('feedNoteChips').addEventListener('click', event => {
        const phrase = event.target.dataset && event.target.dataset.feedNoteChip;
        if (phrase) appendFeedPhrase(el('feedCareNote'), phrase);
      });
      el('feedLog').addEventListener('click', async () => {
        el('feedLog').disabled = true;
        const start = parseLocalDateTime(el('feedStart') && el('feedStart').value);
        const endText = (el('feedEnd') && el('feedEnd').value) || '';
        const end = endText ? parseLocalDateTime(endText) : null;
        if (!start) {
          el('feedLog').disabled = false;
          alert('Please choose a valid feed start time.');
          return;
        }
        if (endText && !end) {
          el('feedLog').disabled = false;
          alert('Please choose a valid feed end time.');
          return;
        }
        if (end && end <= start) {
          el('feedLog').disabled = false;
          alert('The feed end must be after the start.');
          return;
        }
        const payload = { kind: 'Feeding', at: start.toISOString(), method: feedType };
        if (end) payload.ends_at = end.toISOString();
        else if (feedEditId) payload.ends_at = null;
        if (!end && el('feedUseDuration') && el('feedUseDuration').checked && feedType !== 'nursing') {
          payload.duration_min = feedMin;
        }
        const careNote = (el('feedCareNote') && el('feedCareNote').value.trim()) || '';
        const solidsNote = (el('feedNote') && el('feedNote').value.trim()) || '';
        payload.note = [solidsNote, careNote].filter(Boolean).join(' · ');
        if (payload.note.length > noteMaxChars) {
          el('feedLog').disabled = false;
          alert('That feed note is too long. Shorten it and try again.');
          return;
        }
        if (feedType === 'bottle') {
          const amount = window.owletClampFeedMl ? window.owletClampFeedMl(el('feedMlInput') ? el('feedMlInput').value : feedMl) : feedMl;
          if (amount == null) {
            el('feedLog').disabled = false;
            alert('Enter a bottle amount in whole millilitres.');
            return;
          }
          payload.amount_ml = amount;
        } else if (feedType === 'nursing') {
          if (!end && el('feedUseDuration') && el('feedUseDuration').checked) payload.duration_min = feedMin;
          if (feedTopUpOn) {
            const topUp = window.owletClampTopUpMl
              ? window.owletClampTopUpMl(el('feedTopUpInput') ? el('feedTopUpInput').value : feedTopUpMl)
              : feedTopUpMl;
            if (topUp == null) {
              el('feedLog').disabled = false;
              alert('Enter the bottle top-up in whole millilitres.');
              return;
            }
            payload.amount_ml = topUp;
          }
        }
        if ((feedType === 'bottle' || (feedType === 'nursing' && feedTopUpOn)) && feedThickenerOn) {
          const thickMl = Math.round(Number(el('feedThickenerMl') ? el('feedThickenerMl').value : feedThickenerMl));
          const min = FEED_UNITS.thickenerMinMl || 1;
          const max = FEED_UNITS.thickenerMaxMl || 30;
          if (!(thickMl >= min && thickMl <= max)) {
            el('feedLog').disabled = false;
            alert('Enter the thickener amount in millilitres.');
            return;
          }
          payload.thickener_ml = thickMl;
          payload.thickener_name = ((el('feedThickenerName') && el('feedThickenerName').value) || feedThickenerName || 'Nutilis').trim();
        }
        try {
          const response = await window.owletFetch(feedEditId ? '/api/events/' + feedEditId : '/api/events', {
            method: feedEditId ? 'PATCH' : 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
          });
          if (!response.ok) throw new Error(String(response.status));
          feedCareNoteDraft = '';
          feedSolidsNoteDraft = '';
          feedStartDraft = '';
          feedEndDraft = '';
          feedUseDuration = false;
          feedEditId = null;
          skipFeedNoteCapture = true;
          await loadEvents();
          skipFeedNoteCapture = true;
          feedSheet();     // sheet reflects the new feed immediately
          refresh();       // chips/prep card catch up in the background
        } catch (error) {
          el('feedLog').disabled = false;
          alert('Could not save the feed — try again.');
        }
      });
    }

    function dipsSheet() {
      const today = todayWindow();
      const dips = [];
      let current = null;
      rollups.forEach(row => {
        const t = new Date(row.bucket_start);
        if (t < today.start) return;
        const recorded = row.suspect_oxygen_saturation != null ? row.suspect_oxygen_saturation : row.min_oxygen_saturation;
        const low = recorded != null && recorded < O2.warn;
        if (low) {
          const lowSec = row.low_oxygen_seconds != null ? row.low_oxygen_seconds : 300;
          if (!current) {
            current = { start: t, end: t, min: recorded, minAt: t, lowSec: 0,
                        clean: row.min_oxygen_saturation, changed: row.suspect_oxygen_saturation != null };
          } else {
            if (recorded < current.min) { current.min = recorded; current.minAt = t; }
            if (row.min_oxygen_saturation != null && (current.clean == null || row.min_oxygen_saturation < current.clean)) current.clean = row.min_oxygen_saturation;
            if (row.suspect_oxygen_saturation != null) current.changed = true;
          }
          current.lowSec += lowSec;
          current.end = t;
        } else if (current) { dips.push(current); current = null; }
      });
      if (current) dips.push(current);
      dips.forEach(d => {
        if (d.changed && (d.clean == null || d.clean > d.min)) {
          d.suspect = d.min;
          d.min = d.clean == null ? null : d.clean;
        }
      });
      const underText = d => d.lowSec < 50
        ? `~${Math.max(5, Math.round(d.lowSec / 5) * 5)}s under`
        : `${fmtDur(d.lowSec)} under`;
      const notesApi = window.owletDipNotes;
      const noteEvents = (notesApi && notesApi.cache()) || careEvents;
      const windows = dips.map(d => ({
        start: d.start.getTime(),
        end: d.end.getTime() + 5 * 60 * 1000
      }));
      const assigned = notesApi && notesApi.assign
        ? notesApi.assign(noteEvents, windows)
        : { attached: dips.map(() => []), unmatched: notesApi ? notesApi.unmatched(noteEvents, windows) : [] };
      const rows = dips.map((d, index) => {
        const notes = assigned.attached[index] || [];
        const prefix = 'today-dip-' + index;
        const inspect = window.owletShareHref
          ? window.owletShareHref('/data?focus=' + encodeURIComponent(new Date(d.minAt.getTime() + 150000).toISOString()) + '&span=45&label=' + encodeURIComponent((d.suspect != null ? 'Dip to ' + Math.round(d.suspect) + '% (suspect)' : 'Dip to ' + Math.round(d.min) + '%')))
          : '/data?focus=' + encodeURIComponent(new Date(d.minAt.getTime() + 150000).toISOString()) + '&span=45&label=' + encodeURIComponent((d.suspect != null ? 'Dip to ' + Math.round(d.suspect) + '% (suspect)' : 'Dip to ' + Math.round(d.min) + '%'));
        return `<div class="dip-note-row">
          <div class="row">
            <span>${fmtClock(d.start)}</span>
            <span class="mut">${underText(d)}</span>
            <b style="color:${d.min != null && d.min < O2.critical ? 'var(--bad)' : 'var(--warn)'}">low ${d.min == null ? '—' : Math.round(d.min) + '%'}${d.suspect != null ? ' (' + Math.round(d.suspect) + '% suspect)' : ''}</b>
            <a href="${inspect}">inspect →</a>
          </div>
          ${notesApi ? notesApi.listHtml(notes, prefix) : ''}
        </div>`;
      }).join('');
      const todayStart = today.start.getTime();
      const todayEnd = todayStart + 24 * 60 * 60 * 1000;
      const unmatched = (assigned.unmatched || []).filter(note => {
        const at = Date.parse(note.at);
        return Number.isFinite(at) && at >= todayStart && at < todayEnd;
      });
      const unmatchedHtml = unmatched.length
        ? '<h3 class="section-title" style="margin-top:16px">Other notes today</h3>'
          + unmatched.map(note => {
            const actions = SHARE_MODE || !notesApi ? ''
              : `<span class="dip-note-actions"><button type="button" data-note-edit="${note.id}">Edit</button>`
                + `<button type="button" data-note-delete="${note.id}">Delete</button></span>`;
            return `<div class="dip-note"><span>${fmtClock(new Date(note.at))} · ${esc(note.note || '')}</span>${actions}</div>`;
          }).join('')
        : '';
      const empty = dips.length ? '' : `<p class="note">No dips below ${O2.warn}% today. 🎉</p>`;
      const general = SHARE_MODE || !notesApi ? ''
        : `<div class="dip-note-actions"><button type="button" data-note-open="today-now">Add note at this time</button></div>`;
      openSheet('O₂ dips today', empty + rows + unmatchedHtml + general +
        `<p class="note">"Under" is the actual time below ${O2.warn}% — a momentary blip counts its seconds, not its whole 5-minute bucket. "Inspect" opens the raw data at that moment, including each individual dip to the second. Notes stay attached to a clock time, so they still match if dip detection later changes.</p>
         <p class="note"><a class="report-download" href="/api/reports/oxygen-dips.pdf">Download yesterday's O₂ dip PDF</a>
         · <a class="report-download" href="/api/reports/oxygen-dips.pdf?date=today">Download today's O₂ dip PDF</a>
         · <a class="report-download" href="/api/reports/oxygen-dips.pdf?min_duration_seconds=45">Summary PDF (≥45s) · yesterday</a>
         · <a class="report-download" href="/api/reports/oxygen-dips.pdf?date=today&amp;min_duration_seconds=45">Summary PDF (≥45s) · today</a>
         · <a class="report-download" href="/api/report/weekly">Weekly PDF · this week</a></p>`);
      sheetRerender = dipsSheet;
      bindDipNoteSheet(dips);
    }

    function bindDipNoteSheet(dips) {
      if (SHARE_MODE) return;
      const body = el('sheetBody');
      body.onclick = async event => {
        const notesApi = window.owletDipNotes;
        if (!notesApi) return;
        const openBtn = event.target.closest && event.target.closest('[data-note-open]');
        if (openBtn) {
          const prefix = openBtn.getAttribute('data-note-open');
          let at = new Date();
          let start = '';
          let end = '';
          const match = /^today-dip-(\d+)$/.exec(prefix || '');
          if (match && dips[Number(match[1])]) {
            const dip = dips[Number(match[1])];
            const bucketStart = dip.start.getTime();
            const bucketEnd = dip.end.getTime() + 5 * 60 * 1000;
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
          const atIso = at.toISOString();
          if (notesApi.openForm) notesApi.openForm(openBtn, notesApi.formHtml(prefix, atIso, start, end, null));
          else {
            openBtn.insertAdjacentHTML('afterend', notesApi.formHtml(prefix, atIso, start, end, null));
            const field = body.querySelector('textarea');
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
          const note = (notesApi.cache() || []).find(item => String(item.id) === String(editBtn.getAttribute('data-note-edit')));
          if (note) {
            editBtn.closest('.dip-note').insertAdjacentHTML('afterend', notesApi.formHtml('edit', note.at, note.dip_start_at || '', note.dip_end_at || '', note));
            const field = body.querySelector('form[data-note-id] textarea');
            if (field) field.focus();
          }
          return;
        }
        const deleteBtn = event.target.closest && event.target.closest('[data-note-delete]');
        if (deleteBtn) {
          await window.owletFetch('/api/events/' + deleteBtn.getAttribute('data-note-delete'), { method: 'DELETE' });
          await loadEvents();
          if (window.owletDipNotes) await window.owletDipNotes.load();
          dipsSheet();
        }
      };
      body.onsubmit = async event => {
        const form = event.target.closest && event.target.closest('form[data-note-form]');
        if (!form) return;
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
        await loadEvents();
        if (window.owletDipNotes) await window.owletDipNotes.load();
        dipsSheet();
      };
    }

    // ---- supplemental O2 sheet: on/off with a flow setting --------------------
    const FLOW_PRESETS = ['1/32 L', '1/16 L', '1/8 L', '1/4 L', '1/2 L', '1 L'];
    let pendingFlow = localStorage.getItem('owletO2Flow') || '1/16 L';
    async function logO2(kind, note, atMs) {
      const payload = { kind, note: note || '' };
      if (atMs) payload.at = new Date(atMs).toISOString();
      const response = await window.owletFetch('/api/events', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!response.ok) throw new Error(String(response.status));
      await loadEvents();
    }

    // ---- on-chart toggle: arm, tap a moment on the O2 graph, log it ----------
    let o2Placing = false;
    function paintO2Toggle() {
      const button = el('o2ToggleBtn');
      if (!button) return;
      button.textContent = 'O₂ ' + (o2State.on ? 'on' : 'off');
      button.className = 'vital-o2toggle' + (o2Placing ? ' arming' : o2State.on ? ' on' : '');
      const hint = el('placeHint');
      if (hint) {
        hint.hidden = !o2Placing;
        hint.textContent = `tap the moment O₂ went ${o2State.on ? 'off' : 'on'}`;
      }
      el('card-o2').classList.toggle('placing', o2Placing);
    }
    function exitO2Placing() { o2Placing = false; paintO2Toggle(); }
    function commitO2At(clientX) {
      const card = el('card-o2');
      const rect = card.getBoundingClientRect();
      const frac = Math.min(1, Math.max(0, (clientX - rect.left) / rect.width));
      let t = chartEnd() - windowMs + frac * windowMs;
      t = Math.min(t, Date.now());
      exitO2Placing();
      clearInspect();
      if (o2State.on) {
        logO2('O₂ off', '', t).catch(() => alert('Could not save — try again.'));
      } else {
        openFlowConfirm(t);
      }
    }
    function openFlowConfirm(atMs) {
      const flows = FLOW_PRESETS.map(flow =>
        `<button type="button" data-flow="${esc(flow)}" class="${flow === pendingFlow ? 'sel' : ''}">${esc(flow)}</button>`).join('');
      openSheet('O₂ on at ' + fmtClock(new Date(atMs)),
        `<h3 class="section-title" style="margin-bottom:8px">Flow</h3>
        <div class="flow-presets" id="confirmFlows">${flows}</div>
        <button class="o2-action" id="confirmO2" type="button">Log O₂ on · ${esc(pendingFlow)}</button>
        <p class="note">Logged at the moment you tapped on the chart.</p>`);
      el('confirmFlows').addEventListener('click', event => {
        const flow = event.target.dataset && event.target.dataset.flow;
        if (!flow) return;
        pendingFlow = flow;
        localStorage.setItem('owletO2Flow', flow);
        el('confirmFlows').querySelectorAll('button').forEach(b => b.classList.toggle('sel', b.dataset.flow === flow));
        el('confirmO2').textContent = 'Log O₂ on · ' + flow;
      });
      el('confirmO2').addEventListener('click', async () => {
        el('confirmO2').disabled = true;
        try { await logO2('O₂ on', pendingFlow, atMs); closeSheet(); }
        catch (error) { el('confirmO2').disabled = false; alert('Could not save — try again.'); }
      });
    }
    function o2HistoryRows() {
      const now = Date.now();
      return o2Spans.slice(-6).reverse().map(span => {
        const endText = span.end === Infinity ? 'now' : fmtClock(new Date(span.end));
        const duration = (span.end === Infinity ? now : span.end) - span.start;
        const day = new Date(span.start).toDateString() === new Date().toDateString()
          ? '' : new Date(span.start).toLocaleDateString([], { month: 'short', day: 'numeric' }) + ' ';
        const ids = [span.startId, span.endId].filter(Boolean).join(',');
        return `<div class="row">
          <span>${day}${fmtClock(new Date(span.start))} – ${endText}</span>
          <span class="mut">${esc(span.flow || '')}</span>
          <b>${fmtDur(duration / 1000)}</b>
          ${!SHARE_MODE && ids ? `<button type="button" class="row-del" data-del="${ids}" title="Remove this session from the log">✕</button>` : ''}
        </div>`;
      }).join('');
    }
    function o2Sheet() {
      const stateBlock = o2State.on
        ? `<div class="o2-state on"><b>On oxygen${o2State.flow ? ' · ' + esc(o2State.flow) : ''}</b>
            <span>since ${fmtClock(new Date(o2State.since))} · ${fmtDur((Date.now() - o2State.since) / 1000)}</span></div>`
        : `<div class="o2-state"><b>Off oxygen</b>
            <span>${o2State.since ? 'since ' + fmtClock(new Date(o2State.since)) : 'nothing logged yet'}</span></div>`;
      const flows = FLOW_PRESETS.map(flow =>
        `<button type="button" data-flow="${esc(flow)}" class="${flow === pendingFlow ? 'sel' : ''}">${esc(flow)}</button>`).join('');
      const action = o2State.on
        ? `<button class="o2-action stop" id="o2Action" type="button">Stop oxygen</button>`
        : `<button class="o2-action" id="o2Action" type="button">Start oxygen · ${esc(pendingFlow)}</button>`;
      const flowLabel = o2State.on ? 'Change flow (logs the change)' : 'Flow';
      const history = o2HistoryRows();
      sheetRerender = o2Sheet;
      const writeControls = SHARE_MODE ? '' : `
        <h3 class="section-title" style="margin-bottom:8px">${flowLabel}</h3>
        <div class="flow-presets" id="flowPresets">${flows}</div>
        ${action}`;
      openSheet('Supplemental O₂',
        `${stateBlock}
        ${writeControls}
        ${history ? '<h3 class="section-title" style="margin-top:18px">Recent sessions</h3>' + history : ''}
        <p class="note">Every on/off is a logged event — the charts shade on-O₂ time, and Rhythms
          compares how ${PRON.subj} ${PRON.does} on oxygen vs off.${SHARE_MODE ? '' : ' ✕ removes a mislogged session.'}</p>`);
      if (SHARE_MODE) return;
      el('flowPresets').addEventListener('click', async event => {
        const flow = event.target.dataset && event.target.dataset.flow;
        if (!flow) return;
        pendingFlow = flow;
        localStorage.setItem('owletO2Flow', flow);
        if (o2State.on && flow !== o2State.flow) {
          try { await logO2('O₂ on', flow); } catch (error) { alert('Could not log the flow change.'); }
        }
        o2Sheet();
      });
      el('o2Action').addEventListener('click', async () => {
        el('o2Action').disabled = true;
        try {
          if (o2State.on) await logO2('O₂ off');
          else await logO2('O₂ on', pendingFlow);
          o2Sheet();
        } catch (error) {
          el('o2Action').disabled = false;
          alert('Could not save — try again.');
        }
      });
    }

    // ---- metric detail sheet: bigger chart, stats, dip zoom -------------------    // ---- metric detail sheet: bigger chart, stats, dip zoom -------------------
    const SPANS = [
      { label: '30m', ms: 30 * 60 * 1000 },
      { label: '1h',  ms: 3600 * 1000 },
      { label: '3h',  ms: 3 * 3600 * 1000 },
      { label: '12h', ms: 12 * 3600 * 1000 },
      { label: '24h', ms: 24 * 3600 * 1000 },
    ];
    let msState = null;   // { key, spanMs, center } — center=null means "ends now"
    function msWindow() {
      if (msState.center != null) {
        const t1 = Math.min(Date.now(), msState.center + msState.spanMs / 2);
        return { t0: t1 - msState.spanMs, t1 };
      }
      return { t0: Date.now() - msState.spanMs, t1: Date.now() };
    }
    function openMetricSheet(key) {
      msState = { key, spanMs: 3 * 3600 * 1000, center: null };
      renderMetricSheet();
    }
    async function renderMetricSheet() {
      if (!msState) return;
      const metric = METRICS.find(m => m.key === msState.key);
      await ensureHistoryHours(Math.ceil((Date.now() - msWindow().t0) / 3600000));
      const { t0, t1 } = msWindow();
      const built = buildSeriesMarkup(msState.key, t0, t1, t0, t1, 360, 150, { clip: true, thresholds: true });
      const inWin = points[msState.key].filter(p => p.x >= t0 && p.x <= t1);

      let stats = '';
      if (inWin.length) {
        const values = inWin.map(p => p.y);
        const reliable = msState.key === 'o2' ? inWin.filter(p => !p.suspect).map(p => p.y) : values;
        const minV = reliable.length ? Math.min(...reliable) : null, maxV = Math.max(...values);
        const rawMin = Math.min(...values);
        const suspectMin = msState.key === 'o2' && (minV == null || rawMin < minV) ? rawMin : null;
        const avg = values.reduce((a, b) => a + b, 0) / values.length;
        const fourth = msState.key === 'o2'
          ? `<div><b>${Math.round((values.filter(v => v < 90).length / values.length) * 100)}%</b><span>time &lt;90</span></div>`
          : `<div><b>${values.length}</b><span>samples</span></div>`;
        stats = `<div class="ms-stats">
          <div><b>${minV == null ? '—' : metric.fmt(minV)}</b><span>min${suspectMin != null ? ' (' + metric.fmt(suspectMin) + '% suspect)' : ''}</span></div>
          <div><b>${metric.fmt(avg)}</b><span>avg</span></div>
          <div><b>${metric.fmt(maxV)}</b><span>max</span></div>
          ${fourth}</div>`;
      }

      // O₂ only: tap a dip to recenter a 30-minute window on it
      let dips = '';
      if (msState.key === 'o2') {
        const dipRuns = [];
        let run = null;
        for (const p of inWin) {
          if (p.y < 90) {
            if (!run) run = { start: p.x, end: p.x, min: p.suspect ? null : p.y, suspectMin: p.suspect ? p.y : null, count: 1 };
            else {
              run.end = p.x; run.count += 1;
              if (p.suspect) run.suspectMin = run.suspectMin == null ? p.y : Math.min(run.suspectMin, p.y);
              else run.min = run.min == null ? p.y : Math.min(run.min, p.y);
            }
          } else if (run) { if (run.count >= 2) dipRuns.push(run); run = null; }
        }
        if (run && run.count >= 2) dipRuns.push(run);
        if (dipRuns.length) {
          dips = '<div class="ms-dips">' + dipRuns.slice(-6).reverse().map(d =>
            `<button type="button" data-dip="${d.start}">
              <span>${fmtClock(new Date(d.start))} · ${fmtDur(Math.max(60, (d.end - d.start) / 1000))}</span>
              <b class="${d.min != null && d.min < O2.critical ? 'deep' : ''}">low ${d.min == null ? '—' : Math.round(d.min) + '%'}${d.suspectMin != null && (d.min == null || d.suspectMin < d.min) ? ' (' + Math.round(d.suspectMin) + '% suspect)' : ''}</b>
            </button>`).join('') + '</div>';
        }
      }

      const segButtons = SPANS.map(s =>
        `<button type="button" data-span="${s.ms}" class="${s.ms === msState.spanMs ? 'active' : ''}">${s.label}</button>`).join('');
      const focusIso = new Date(msState.center ?? (t1 - msState.spanMs / 2)).toISOString();
      openSheet(metric.label,
        `<div class="ms-top">
          <div class="ms-value" id="msValue">—<small> ${metric.unit}</small></div>
          <div class="ms-when" id="msWhen">touch the chart to read a moment</div>
        </div>
        <div class="ms-seg" id="msSeg">${segButtons}</div>
        <div class="ms-chartwrap" id="msChart">
          <svg viewBox="0 0 360 150" preserveAspectRatio="none" aria-hidden="true">${built.markup}</svg>
          ${(built.yLabels || []).map(item => `<span class="ms-ylab" style="top:calc(${item.top.toFixed(1)}% - 6px)">${metric.fmt(item.value)}${msState.key === 'o2' ? '%' : ''}</span>`).join('')}
          <div class="gaplabels">${gapLabelSpans(t0, t1, 0.08, built.ghostYs)}</div>
          <div class="ms-xline" id="msX" hidden></div>
        </div>
        <div class="ms-axis">${[0, 0.25, 0.5, 0.75, 1].map(frac => `<span>${fmtClock(new Date(t0 + frac * (t1 - t0)))}</span>`).join('')}</div>
        ${msState.key === 'o2' ? `<div class="ms-legend"><span><i></i>Oxygen</span><span class="warn">${O2.warn}% warning</span><span class="bad">${O2.critical}% critical</span></div>` : ''}
        ${stats}${dips}
        <a class="ms-link" data-workbench href="${(window.owletShareHref || (href => href))('/data?focus=' + encodeURIComponent(focusIso) + '&span=' + Math.round(msState.spanMs / 60000))}">Open in the Data workbench →</a>`);

      el('msSeg').addEventListener('click', event => {
        const span = event.target.dataset && event.target.dataset.span;
        if (!span) return;
        msState.spanMs = Number(span);
        msState.center = null;   // picking a span returns to "ends now"
        renderMetricSheet();
      });
      const dipRack = el('sheetBody').querySelector('.ms-dips');
      if (dipRack) dipRack.addEventListener('click', event => {
        const target = event.target.closest('[data-dip]');
        if (!target) return;
        msState.center = Number(target.dataset.dip);
        msState.spanMs = 30 * 60 * 1000;
        renderMetricSheet();
      });
      const chart = el('msChart');
      const scrub = event => {
        const rect = chart.getBoundingClientRect();
        const frac = Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width));
        const t = t0 + frac * (t1 - t0);
        const p = nearestPoint(points[msState.key], t);
        const gap = gapAt(t);
        el('msValue').innerHTML = (p ? metric.fmt(p.y) : '—') + `<small> ${metric.unit}</small>`;
        el('msWhen').textContent = p
          ? `at ${fmtClock(new Date(t))}`
          : `${gap ? gap.label : 'no reading'} at ${fmtClock(new Date(t))}`;
        const x = el('msX'); x.hidden = false; x.style.left = (frac * 100) + '%';
      };
      chart.addEventListener('pointerdown', event => {
        try { chart.setPointerCapture(event.pointerId); } catch (error) { /* fine */ }
        scrub(event);
      });
      chart.addEventListener('pointermove', scrub);
    }
    if (el('o2ToggleBtn') && !SHARE_MODE) {
      el('o2ToggleBtn').addEventListener('pointerdown', event => event.stopPropagation());
      el('o2ToggleBtn').addEventListener('click', event => {
        event.stopPropagation();
        o2Placing = !o2Placing;
        paintO2Toggle();
      });
      document.addEventListener('keydown', event => {
        if (event.key === 'Escape' && o2Placing) exitO2Placing();
      });
    }
    document.querySelectorAll('.vital-expand').forEach(button => {
      button.addEventListener('pointerdown', event => event.stopPropagation());
      button.addEventListener('click', event => {
        event.stopPropagation();
        if (button.dataset.expand === 'sleep') openSleepSheet();
        else openMetricSheet(button.dataset.expand);
      });
    });

    // ---- sleep detail sheet: bigger hypnogram, split, sessions ----------------
    let sleepSheetState = null;
    function openSleepSheet() {
      sleepSheetState = { spanMs: 12 * 3600 * 1000 };
      renderSleepSheet();
    }
    async function renderSleepSheet() {
      if (!sleepSheetState) return;
      await ensureHistoryHours(Math.ceil(sleepSheetState.spanMs / 3600000));
      const t1 = Date.now(), t0 = t1 - sleepSheetState.spanMs;
      const built = buildSleepMarkup(t0, t1, t0, t1, 360, 150, { clip: true, bar: 12, idPrefix: 'hyps' });
      const inWin = sleepRuns.filter(r => r.end > t0 && r.start < t1)
        .map(r => ({ level: r.level, start: Math.max(r.start, t0), end: Math.min(r.end, t1) }));
      const sum = level => inWin.filter(r => r.level === level).reduce((a, r) => a + (r.end - r.start), 0);
      const lightMs = sum('light'), deepMs = sum('deep');
      let wakeUps = 0;
      for (let i = 1; i < inWin.length - 1; i++) {
        if (inWin[i].level === 'awake' && inWin[i - 1].level !== 'awake' && inWin[i + 1].level !== 'awake') wakeUps += 1;
      }
      const stats = `<div class="ms-stats">
        <div><b>${fmtDur((lightMs + deepMs) / 1000)}</b><span>asleep</span></div>
        <div><b>${fmtDur(lightMs / 1000)}</b><span>light</span></div>
        <div><b>${fmtDur(deepMs / 1000)}</b><span>deep</span></div>
        <div><b>${wakeUps}</b><span>wake-ups</span></div></div>`;
      const naps = I.sessions(rollups, new Date(t0), new Date(t1))
        .filter(run => run.state === 'asleep' && run.buckets >= 2);
      const sessionRows = naps.slice(-8).reverse().map(run => {
        const ongoing = (Date.now() - run.end) < 10 * 60 * 1000;
        return `<div class="row">
          <span>${fmtClock(new Date(run.start))} – ${ongoing ? 'now' : fmtClock(new Date(run.end))}</span>
          <b>${fmtDur((run.end - run.start) / 1000)}</b>
        </div>`;
      }).join('');
      const spans = [3, 12, 24].map(h =>
        `<button type="button" data-hours="${h}" class="${h * 3600 * 1000 === sleepSheetState.spanMs ? 'active' : ''}">${h}h</button>`).join('');
      openSheet('Sleep',
        `<div class="ms-top">
          <div class="ms-value" id="msValue">—</div>
          <div class="ms-when" id="msWhen">touch the chart to read a moment</div>
        </div>
        <div class="ms-seg" id="msSeg">${spans}</div>
        <div class="ms-chartwrap" id="msChart">
          <svg viewBox="0 0 360 150" preserveAspectRatio="none" aria-hidden="true">${built.markup}</svg>
          <span class="ms-ylab" style="top:calc(20% - 6px)">awake</span>
          <span class="ms-ylab" style="top:calc(50% - 6px)">light</span>
          <span class="ms-ylab" style="top:calc(80% - 6px)">deep</span>
          <div class="gaplabels">${gapLabelSpans(t0, t1, 0.08, built.ghostYs)}</div>
          <div class="ms-xline" id="msX" hidden></div>
        </div>
        <div class="ms-axis"><span>${fmtClock(new Date(t0))}</span><span>now</span></div>
        ${stats}
        ${sessionRows ? '<h3 class="section-title" style="margin-top:16px">Sleep sessions</h3>' + sessionRows : ''}
        <a class="ms-link" href="${(window.owletShareHref || (href => href))('/night')}">Tonight's full report →</a>`);
      el('msSeg').addEventListener('click', event => {
        const hours = event.target.dataset && event.target.dataset.hours;
        if (!hours) return;
        sleepSheetState.spanMs = Number(hours) * 3600 * 1000;
        renderSleepSheet();
      });
      const chart = el('msChart');
      const scrub = event => {
        const rect = chart.getBoundingClientRect();
        const frac = Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width));
        const t = t0 + frac * (t1 - t0);
        const level = sleepLevelAt(t);
        const gap = gapAt(t);
        el('msValue').textContent = level ? SLEEP_WORD[level] : '—';
        el('msWhen').textContent = level
          ? `at ${fmtClock(new Date(t))}`
          : `${gap ? gap.label : 'no reading'} at ${fmtClock(new Date(t))}`;
        const x = el('msX'); x.hidden = false; x.style.left = (frac * 100) + '%';
      };
      chart.addEventListener('pointerdown', event => {
        try { chart.setPointerCapture(event.pointerId); } catch (error) { /* fine */ }
        scrub(event);
      });
      chart.addEventListener('pointermove', scrub);
    }

    // ---- live vitals + narrative --------------------------------------------
    const bandText = (band, unit) => band
      ? `typical ${baselineState} range ${Math.round(band.low)}–${Math.round(band.high)}${unit}`
      : `building ${PRON.poss} baseline — needs a couple of days`;

    let sleepSessionText = 'watching for the first session';
    function updateHeroLive() {
      if (el('card-o2').classList.contains('inspecting')) return;
      el('o2Value').textContent = latest.o2 != null ? Math.round(latest.o2) : '—';
      el('hrValue').textContent = latest.hr != null ? Math.round(latest.hr) : '—';
      el('sleepValue').textContent = latest.sleepLevel ? SLEEP_WORD[latest.sleepLevel] : '—';
      el('moveValue').textContent = latest.move != null ? moveWord(latest.move) : '—';
      el('o2Band').textContent = bandText(bands.o2, '%');
      el('hrBand').textContent = bandText(bands.hr, '');
      el('sleepBand').textContent = sleepSessionText;
      el('moveBand').textContent = 'wiggle level — spikes while awake are normal';
      // Compare against the ROUNDED bounds — the label prints "91–98%", so a
      // reading of 98 must count as inside even when the true band is 91.2–97.6.
      // Oxygen only warns on the LOW side: above the typical range is fine
      // (higher SpO₂ is good), so a high reading must never tint amber.
      const o2Out = bands.o2 && latest.o2 != null
        && Math.round(latest.o2) < Math.round(bands.o2.low);
      const hrOut = bands.hr && latest.hr != null
        && (Math.round(latest.hr) < Math.round(bands.hr.low) || Math.round(latest.hr) > Math.round(bands.hr.high));
      el('card-o2').className = 'vital card' +
        (latest.o2 != null && latest.o2 < O2.critical ? ' critical'
          : latest.o2 != null && latest.o2 < O2.warn ? ' low'
          : o2Out ? ' out' : '');
      el('card-hr').className = 'vital card' + (hrOut ? ' out' : '');
    }

    function render() {
      const readings = liveReadings;
      const latestRow = readings[readings.length - 1] || null;
      const stale = isStale(latestRow);
      const offline = latestRow ? stale || isOffline(latestRow) : true;
      const stateText = latestRow && !offline ? stateLabel(latestRow.sleep_state) : null;

      // --- current sleep/wake session ------------------------------------
      const today = todayWindow();
      const runs = I.sessions(rollups, new Date(Date.now() - 18 * 3600 * 1000), new Date());
      const currentRun = runs.length ? runs[runs.length - 1] : null;
      const sleepRunsToday = I.sessions(rollups, today.start, today.end)
        .filter(run => run.state === 'asleep' && run.buckets >= 2).length;

      // --- baselines -------------------------------------------------------
      // The live reading decides asleep vs awake for the baseline bands —
      // rollup sessions lag up to a bucket and load on their own cycle, so
      // two open windows could disagree ("typical awake" on one device,
      // "typical asleep" on the other). Rollups are only the fallback while
      // the sock is off.
      const liveLevel = latestRow && !offline
        ? ({ '8': 'asleep', '15': 'asleep' }[String(latestRow.sleep_state)] || 'awake')
        : null;
      baselineState = liveLevel || (currentRun && currentRun.state === 'asleep' ? 'asleep' : 'awake');
      bands.hr = I.baselineBand(rollups, 'hr', baselineState);
      bands.o2 = I.baselineBand(rollups, 'o2', baselineState);
      latest.hr = latestRow && !offline ? latestRow.heart_rate : null;
      latest.o2 = latestRow && !offline ? latestRow.oxygen_saturation : null;
      latest.temp = latestRow && !offline && latestRow.skin_temperature > 0 ? latestRow.skin_temperature : null;
      latest.sleepLevel = latestRow && !offline
        ? ({ '8': 'light', '15': 'deep' }[String(latestRow.sleep_state)] || 'awake')
        : null;
      const liveRun = currentStateSince(currentRun);
      sleepSessionText = stale ? 'no recent reading' : liveRun
        ? `${liveRun.asleep ? 'asleep' : 'awake'} for ${fmtDur((Date.now() - liveRun.start) / 1000)}`
        : currentRun && currentRun.state !== 'nodata'
          ? `${currentRun.state === 'asleep' ? 'asleep' : 'awake'} for ${fmtDur((Date.now() - currentRun.start) / 1000)}`
          : 'settling in';
      const recent = readings.slice(-24).filter(r => !isOffline(r));
      latest.move = !offline && recent.length
        ? recent.reduce((a, r) => a + (r.movement || 0), 0) / recent.length
        : null;
      latest.offline = offline;
      const temps = rollups.map(r => r.avg_skin_temperature).filter(v => v != null);
      tempRangeText = temps.length
        ? `${Math.min(...temps).toFixed(1)}–${Math.max(...temps).toFixed(1)}° over recent days`
        : '';
      updateHeroLive();

      // --- today so far ----------------------------------------------------
      let sleepToday = 0, dipsToday = 0, inDip = false;
      rollups.forEach(row => {
        const t = new Date(row.bucket_start);
        if (t < today.start) return;
        sleepToday += row.sleep_seconds || 0;
        const low = row.min_oxygen_saturation != null && row.min_oxygen_saturation < O2.warn;
        if (low && !inDip) dipsToday += 1;
        inDip = low;
      });

      // --- bedtime context (evenings) ---------------------------------------
      let bedtimeLine = '';
      const nowDate = new Date();
      const nowDateMins = nowDate.getHours() * 60 + nowDate.getMinutes();
      if (nowDateMins >= NIGHT.start || nowDateMins < NIGHT.end) {
        // Hunt for bedtime from an hour before the configured night start, so
        // an early night still registers; typicals use the same search start.
        const searchMin = Math.max(0, NIGHT.start - 60);
        const nightStart = new Date(nowDate); if (nowDateMins < NIGHT.start) nightStart.setDate(nightStart.getDate() - 1);
        nightStart.setHours(Math.floor(searchMin / 60), searchMin % 60, 0, 0);
        const bed = I.bedtime(rollups, nightStart, new Date());
        const typical = I.typicalBedtimeMinutes(rollups, 7, searchMin);
        if (bed && typical) {
          let minutes = bed.getHours() * 60 + bed.getMinutes(); if (minutes < 720) minutes += 1440;
          const delta = Math.round(minutes - typical.mean);
          if (Math.abs(delta) >= 10) bedtimeLine = ` Fell asleep ${fmtClock(bed)} — about ${Math.abs(delta)} min ${delta < 0 ? 'earlier' : 'later'} than usual.`;
          else bedtimeLine = ` Fell asleep ${fmtClock(bed)}, right on schedule.`;
        } else if (bed) bedtimeLine = ` Fell asleep ${fmtClock(bed)}.`;
      }

      // --- status sentence ---------------------------------------------------
      let status;
      if (stale) {
        const lastAt = new Date(latestRow.recorded_at);
        const ago = fmtDur((Date.now() - lastAt) / 1000);
        status = `No new readings for <b>${ago}</b> (last one at ${fmtTick(lastAt)}) — the collector or its connection may be down.`;
      } else if (offline) {
        status = `<b>${capitalized(deviceName)}</b>'s sock isn't reporting right now — it may be off or charging.`;
      } else {
        const sessionText = liveRun
          ? `${liveRun.asleep ? 'asleep' : 'awake'} for <b>${fmtDur((Date.now() - liveRun.start) / 1000)}</b>`
          : currentRun && currentRun.state !== 'nodata'
            ? `${currentRun.state === 'asleep' ? 'asleep' : 'awake'} for <b>${fmtDur((Date.now() - currentRun.start) / 1000)}</b>`
            : 'settling in';
        const nth = sleepRunsToday ? ` — sleep #${sleepRunsToday} today` : '';
        const o2Note = o2State.on ? ` On <b>${o2State.flow ? esc(o2State.flow) + ' ' : ''}O₂</b>.` : '';
        status = `<b>${capitalized(deviceName)}</b> is ${stateText || 'doing fine'}, ${sessionText}${nth}.${o2Note}${bedtimeLine}`;
      }
      const shortState = stale ? 'has no recent readings' : offline ? "isn't reporting"
        : liveRun ? (liveRun.asleep ? 'is asleep' : 'is awake')
        : currentRun && currentRun.state === 'asleep' ? 'is asleep'
        : latest.sleepLevel === 'light' || latest.sleepLevel === 'deep' ? 'is asleep'
        : 'is awake';
      el('statusLine').innerHTML = `<span class="st-full">${status}</span>`
        + `<span class="st-short"><b>${capitalized(deviceName)}</b> ${shortState}${o2State.on ? ' · O₂' : ''}</span>`;

      el('belowHero').innerHTML = `
        <div class="strip">
          <button class="chip card" id="chipSleep"><b>${fmtDur(sleepToday)}</b><span>sleep today</span><span class="sub">tap for sessions</span></button>
          <button class="chip card ${dipsToday ? 'warn' : 'good'}" id="chipDips"><b>${dipsToday}</b><span>O₂ dips today</span><span class="sub">tap for detail</span></button>
          <button class="chip card" id="chipTemp"><b>${latest.temp != null ? latest.temp.toFixed(1) + '°' : '—'}</b><span>skin temp</span><span class="sub">${tempRangeText || 'tap for history'}</span></button>
          <button class="chip card ${o2State.on ? 'o2-on' : ''}" id="chipO2">
            <b>${o2State.on ? 'O₂ on' : 'O₂ off'}</b>
            <span>${o2State.on && o2State.flow ? esc(o2State.flow) : 'supplemental oxygen'}</span>
            <span class="sub">${o2State.since
              ? `since ${fmtClock(new Date(o2State.since))} · ${fmtDur((Date.now() - o2State.since) / 1000)}`
              : (SHARE_MODE ? 'tap for detail' : 'tap to log on/off')}</span></button>
          ${(() => {
            if (!FEEDS_ON) return '';
            const feedsToday = feedsSince(today.start.getTime());
            const totals = feedTotalsText(feedsToday);
            const lastFeed = feedsToday.length ? feedsToday[feedsToday.length - 1] : null;
            return `<button class="chip card" id="chipFeeds">
              <b>${feedsToday.length}</b><span>feed${feedsToday.length === 1 ? '' : 's'} today</span>
              <span class="sub">${lastFeed
                ? `${totals ? totals + ' · ' : ''}last ${fmtDur((Date.now() - lastFeed.x) / 1000)} ago`
                : (SHARE_MODE ? 'tap for detail' : 'tap to log')}</span></button>`;
          })()}
        </div>
        ${prepCardMarkup()}
        <div class="doors">
          <a class="door card" href="${(window.owletShareHref || (href => href))('/night')}"><b>Last night's report →</b>
            <span>Sleep story, wake-ups, and every oxygen event, in plain language.</span></a>
          <a class="door card" href="${(window.owletShareHref || (href => href))('/data')}"><b>The raw data →</b>
            <span>Full charts, tables, exports — every reading behind these numbers.</span></a>
        </div>
        <div class="report-downloads">
          <a class="report-download" href="/api/reports/oxygen-dips.pdf">Download yesterday's O₂ dip PDF →</a>
          <a class="report-download" href="/api/reports/oxygen-dips.pdf?date=today">Download today's O₂ dip PDF →</a>
          <a class="report-download" href="/api/reports/oxygen-dips.pdf?min_duration_seconds=45">Summary PDF (≥45s) · yesterday →</a>
          <a class="report-download" href="/api/reports/oxygen-dips.pdf?date=today&amp;min_duration_seconds=45">Summary PDF (≥45s) · today →</a>
          <a class="report-download" href="/api/report/weekly">Weekly PDF · this week →</a>
        </div>`;
      el('chipSleep').addEventListener('click', openSleepSheet);
      el('chipTemp').addEventListener('click', () => openMetricSheet('temp'));
      el('chipDips').addEventListener('click', dipsSheet);
      el('chipO2').addEventListener('click', o2Sheet);
      if (el('chipFeeds')) el('chipFeeds').addEventListener('click', feedSheet);
      if (el('logFeedBtn')) el('logFeedBtn').addEventListener('click', feedSheet);
    }

    let readingsInFlight = false;
    async function refresh() {
      // Repaint first if what is on screen has aged out: the request below may
      // fail or hang, and old numbers must not keep looking current.
      if (isStale(liveReadings[liveReadings.length - 1])) { render(); updateTimescale(); }
      if (readingsInFlight) return;
      readingsInFlight = true;
      const controller = new AbortController();
      const deadline = setTimeout(() => controller.abort(), 10000);
      try {
        const response = await window.owletFetch('/api/readings?hours=1&limit=2000', { signal: controller.signal });
        if (!response.ok) throw new Error(`readings: ${response.status}`);
        liveReadings = await response.json();
        rebuildPoints();
        render();
        // a panned window stays frozen; live windows track the newest data
        if (!gesture && !momentumRaf && viewEnd == null) renderCharts();
      } catch (error) { /* keep the last render; it is marked once it ages out */ }
      finally { clearTimeout(deadline); readingsInFlight = false; }
    }

    async function boot() {
      // Rollups (baselines/sessions) can take seconds to compute server-side;
      // render live vitals immediately and fold history in when it arrives.
      const rollupsReady = window.owletFetch('/api/rollups?bucket=5m&hours=192&limit=100000')
        .then(r => r.json())
        .then(data => { rollups = data.rollups || []; })
        .catch(() => {});
      loadEvents();
      try {
        const [devices, accounts] = await Promise.all([
          window.owletFetch('/api/devices').then(r => r.json()),
          window.owletFetch('/api/accounts').then(r => r.json())
        ]);
        const account = window.owletSelectedFrom(accounts.accounts || []);
        const prefs = (account && account.dashboard_preferences) || {};
        if (prefs.baby_name) deviceName = window.owletEscapeHtml(prefs.baby_name);
        O2 = window.owletO2(prefs);
        PRON = window.owletPronouns(prefs);
        NIGHT = nightWindowFrom(prefs);
        DISPLAY = {
          o2: prefs.o2_display === 'smoothed' ? 'smoothed' : 'raw',
          move: prefs.movement_source === 'bucket' ? 'bucket' : 'raw'
        };
        FEEDS_ON = prefs.feed_tracking !== false;
        if (account && account.poll_interval_seconds) pollSeconds = account.poll_interval_seconds;
      } catch (error) {
        el('statusLine').textContent = 'Could not load readings — is the collector running?';
        return;
      }
      setInterval(refresh, Math.max(5, pollSeconds) * 1000);
      await refresh();
      ensureHistoryHours(Math.max(3, Math.ceil(windowMs / 3600000)));
      rollupsReady.then(refresh);
      setInterval(async () => {  // refresh baselines occasionally
        const data = await window.owletFetch('/api/rollups?bucket=5m&hours=192&limit=100000').then(r => r.json()).catch(() => null);
        if (data) rollups = data.rollups || rollups;
      }, 5 * 60 * 1000);
      setInterval(loadEvents, 5 * 60 * 1000);
      document.addEventListener('owlet:prefs-changed', event => {
        const prefs = (event.detail && event.detail.dashboard_preferences) || null;
        if (!prefs) return;
        deviceName = prefs.baby_name ? window.owletEscapeHtml(prefs.baby_name) : 'your little one';
        O2 = window.owletO2(prefs);
        PRON = window.owletPronouns(prefs);
        DISPLAY = {
          o2: prefs.o2_display === 'smoothed' ? 'smoothed' : 'raw',
          move: prefs.movement_source === 'bucket' ? 'bucket' : 'raw'
        };
        const feedsWere = FEEDS_ON;
        FEEDS_ON = prefs.feed_tracking !== false;
        rebuildPoints();
        updateHeroLive();       // retint the vitals against the new O₂ tiers at once
        if (!gesture) renderCharts();
        if (feedsWere !== FEEDS_ON) refresh();   // add/remove the feeds chip now
      });
    }
    boot();
  </script>"""


def render_now_page(*, share_mode: bool = False, share_base: str = "") -> str:
    return render_shell(
        view="now",
        title="Today",
        head=NOW_HEAD,
        body=NOW_BODY,
        scripts=NOW_SCRIPTS,
        share_mode=share_mode,
        share_base=share_base,
    )
