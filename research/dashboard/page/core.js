// Shared state and helpers for the strategy dashboard. Everything shared lives on window.MA.
(function () {
  const STRAT = ['A', 'B', 'C', 'D', 'E', 'F', 'G'];
  const ALL = [...STRAT, 'N500', 'N50', 'MOM30', 'LV30', 'EW500', 'GOLD', 'MON100'];
  const SHORT = { A: 'A. Momentum', B: 'B. Mom + trend', C: 'C. Mom + low vol', D: 'D. Dual mom', E: 'E. AAA', F: 'F. Factor rot.', G: 'G. Core-sat.',
    N500: 'Nifty 500 TRI', N50: 'Nifty 50 TRI', MOM30: 'Momentum 30', LV30: 'Low-vol 30', EW500: 'EW Nifty 500', GOLD: 'GOLDBEES', MON100: 'MON100' };
  const sel = new Set(['A', 'B', 'C', 'D', 'E', 'F', 'G', 'N500']);
  const state = { sel, sortKey: 'CAGR', sortDir: -1, h2hA: 'G', h2hB: 'N500', tl: 'E' };

  function color(k) {
    const c = dash.colors || [];
    const i = STRAT.indexOf(k);
    if (i >= 0) return c[i % c.length] || 'currentColor';
    if (k === 'N500') return 'var(--color-fg)';
    if (k === 'N50') return 'var(--color-fg-muted)';
    const j = ['MOM30', 'LV30', 'EW500', 'GOLD', 'MON100'].indexOf(k);
    return c[(7 + j) % Math.max(c.length, 1)] || 'currentColor';
  }
  function dashArr(k) { return k === 'N50' ? '4 3' : (['MOM30', 'LV30', 'EW500', 'GOLD', 'MON100'].includes(k) ? '2 3' : null); }
  function width(k) { return k === 'N500' ? 2.2 : 1.6; }

  const num = (v) => (v === null || v === undefined || v === '' ? null : +v);
  const pct = (v, d = 1) => (v === null || v === undefined || isNaN(v) ? '—' : (v * 100).toFixed(d) + '%');
  const fx = (v, d = 2) => (v === null || v === undefined || isNaN(v) ? '—' : (+v).toFixed(d));
  const rupees = (v) => (v === null || isNaN(v) ? '—' : '₹' + (v >= 1e7 ? (v / 1e7).toFixed(2) + ' cr' : (v / 1e5).toFixed(1) + ' lakh'));
  const parseDate = d3.utcParse('%Y-%m-%d');
  const parseMonth = d3.utcParse('%Y-%m');

  function data(id) { return dash.data(id); }
  function ok(...ids) { return ids.every((id) => data(id).status === 'ok'); }
  function failed(...ids) { return ids.some((id) => data(id).status === 'error'); }
  function placeholder(el, ids) {
    el.replaceChildren();
    const p = document.createElement('p');
    p.className = 'muted';
    p.textContent = failed(...ids) ? 'This chart could not load its data.' : '—';
    el.appendChild(p);
  }
  function metricsByKey() {
    const m = {};
    for (const r of data('metrics').data || []) m[r.key] = r;
    return m;
  }
  function label(k) { const m = metricsByKey()[k]; return m ? m.name : SHORT[k] || k; }
  function shown(keys) { return (keys || ALL).filter((k) => sel.has(k)); }

  // Tooltip that lives inside the chart's own box.
  function tip(el) {
    let t = el.querySelector(':scope > .tip');
    if (!t) { t = document.createElement('div'); t.className = 'tip'; t.style.display = 'none'; el.appendChild(t); }
    return {
      show(x, y, title, lines) {
        t.replaceChildren();
        const h = document.createElement('div'); h.className = 't'; h.textContent = title; t.appendChild(h);
        for (const [c, txt] of lines) {
          const row = document.createElement('div');
          if (c) { const s = document.createElement('span'); s.className = 'sw'; s.style.background = c; row.appendChild(s); }
          row.appendChild(document.createTextNode(txt)); t.appendChild(row);
        }
        t.style.display = 'block';
        const w = el.clientWidth, tw = t.offsetWidth, th = t.offsetHeight;
        t.style.left = Math.max(0, Math.min(w - tw, x + 12)) + 'px';
        t.style.top = Math.max(0, y - th - 8) + 'px';
      },
      hide() { t.style.display = 'none'; },
    };
  }
  function svg(el, h) {
    const w = Math.max(280, el.clientWidth);
    const s = d3.select(el).append('svg').attr('viewBox', `0 0 ${w} ${h}`).attr('width', w).attr('height', h)
      .attr('role', 'img').attr('aria-label', el.getAttribute('aria-label') || 'chart');
    return { s, w, h };
  }
  function heatColor(v, lim) {
    if (v === null || isNaN(v)) return 'transparent';
    const t = Math.max(-1, Math.min(1, v / lim));
    return d3.interpolateRdYlGn(0.5 + t * 0.42);
  }
  function enc(s) { return encodeURIComponent(String(s)); }

  // Generic multi-line time chart with a hover crosshair.
  function lines(el, rows, keys, o) {
    el.replaceChildren();
    const H = o.height || 300;
    const { s, w } = svg(el, H);
    const m = { l: 52, r: 12, t: 10, b: 26 };
    const pts = rows.map((r) => ({ d: o.parse(r[o.x]), r }));
    const x = d3.scaleUtc().domain(d3.extent(pts, (p) => p.d)).range([m.l, w - m.r]);
    const vals = [];
    for (const p of pts) for (const k of keys) { const v = num(p.r[k]); if (v !== null && isFinite(v)) vals.push(v); }
    if (!vals.length) { placeholder(el, []); return; }
    let ext = d3.extent(vals);
    if (o.zero) ext = [Math.min(0, ext[0]), Math.max(0, ext[1])];
    const y = (o.log ? d3.scaleLog().domain([ext[0] * 0.95, ext[1] * 1.08]) : d3.scaleLinear().domain(ext).nice()).range([H - m.b, m.t]);
    s.append('g').attr('class', 'gridline').attr('transform', `translate(${m.l},0)`)
      .call((o.tickValues ? d3.axisLeft(y).tickValues(o.tickValues.filter((t) => t >= y.domain()[0] && t <= y.domain()[1])) : d3.axisLeft(y).ticks(5)).tickSize(-(w - m.l - m.r)).tickFormat(o.yFmt));
    s.append('g').attr('class', 'axis').attr('transform', `translate(0,${H - m.b})`).call(d3.axisBottom(x).ticks(Math.max(3, Math.floor(w / 90))));
    if (o.zero) s.append('line').attr('x1', m.l).attr('x2', w - m.r).attr('y1', y(0)).attr('y2', y(0)).style('stroke', 'var(--cds-chart-reference)');
    for (const k of keys) {
      const ln = d3.line().defined((p) => num(p.r[k]) !== null && (!o.log || num(p.r[k]) > 0)).x((p) => x(p.d)).y((p) => y(num(p.r[k])));
      if (o.area && keys.length <= 2) {
        const ar = d3.area().defined((p) => num(p.r[k]) !== null).x((p) => x(p.d)).y0(y(0)).y1((p) => y(num(p.r[k])));
        s.append('path').datum(pts).attr('d', ar).style('fill', color(k)).style('opacity', 0.12);
      }
      s.append('path').datum(pts).attr('d', ln).style('fill', 'none').style('stroke', color(k))
        .style('stroke-width', width(k)).style('stroke-dasharray', dashArr(k));
    }
    const tp = tip(el);
    const v = s.append('line').attr('y1', m.t).attr('y2', H - m.b).style('stroke', 'var(--cds-chart-reference)').style('display', 'none');
    const bis = d3.bisector((p) => p.d).center;
    s.append('rect').attr('x', m.l).attr('y', m.t).attr('width', w - m.l - m.r).attr('height', H - m.t - m.b).style('fill', 'transparent')
      .on('pointermove', (ev) => {
        const [px, py] = d3.pointer(ev, el);
        const vb = el.querySelector('svg').getBoundingClientRect(); const sc = w / vb.width;
        const i = bis(pts, x.invert(px * sc)); const p = pts[i]; if (!p) return;
        v.attr('x1', x(p.d)).attr('x2', x(p.d)).style('display', null);
        const ls = keys.map((k) => ({ k, v: num(p.r[k]) })).filter((a) => a.v !== null).sort((a, b) => b.v - a.v)
          .map((a) => [color(a.k), `${SHORT[a.k] || a.k}: ${o.tipFmt(a.v)}`]);
        tp.show(px, py, o.tipTitle(p.d), ls);
      })
      .on('pointerleave', () => { v.style('display', 'none'); tp.hide(); });
  }

  window.MA = { STRAT, ALL, SHORT, state, sel, color, dashArr, width, num, pct, fx, rupees, parseDate, parseMonth, data, ok, failed,
    placeholder, metricsByKey, label, shown, tip, svg, heatColor, enc, lines };

  // ---- controls (listen, and set only class / style / value)
  const DRAWN_BY_SEL = ['rr', 'metrics-body', 'nav', 'nav-legend', 'dd', 'vol', 'box', 'roll3', 'ep-head', 'ep-body', 'rg-head', 'rg-body', 'corr', 'split', 'tax'];
  function paintChips() {
    document.querySelectorAll('.ma .chip').forEach((b) => {
      const k = b.getAttribute('data-k');
      b.classList.toggle('on', sel.has(k));
      b.setAttribute('aria-pressed', sel.has(k) ? 'true' : 'false');
      const dot = b.querySelector('.dot');
      if (dot) dot.style.background = sel.has(k) ? color(k) : 'var(--color-border-line)';
    });
  }
  document.querySelectorAll('.ma .chip').forEach((b) => {
    b.addEventListener('click', () => {
      const k = b.getAttribute('data-k');
      if (sel.has(k)) { if (sel.size > 1) sel.delete(k); } else sel.add(k);
      paintChips();
      DRAWN_BY_SEL.forEach((n) => dash.draw(n));
    });
  });
  paintChips();
  const H2H = ['h2h-a-name', 'h2h-b-name', 'h2h-a-name2', 'h2h-b-name2', 'h2h-body', 'h2h-years', 'heat-a', 'heat-b', 'h2h-hist'];
  document.querySelectorAll('#h2h-a').forEach((s) => { s.value = state.h2hA; s.addEventListener('change', () => { state.h2hA = s.value; H2H.forEach((n) => dash.draw(n)); }); });
  document.querySelectorAll('#h2h-b').forEach((s) => { s.value = state.h2hB; s.addEventListener('change', () => { state.h2hB = s.value; H2H.forEach((n) => dash.draw(n)); }); });
  document.querySelectorAll('#tl-pick').forEach((s) => { s.value = state.tl; s.addEventListener('change', () => { state.tl = s.value; ['timeline', 'holdsum', 'signals', 'sig-date'].forEach((n) => dash.draw(n)); }); });
  document.querySelectorAll('#metrics-table th[data-sort]').forEach((th) => {
    th.addEventListener('click', () => {
      const k = th.getAttribute('data-sort');
      if (state.sortKey === k) state.sortDir *= -1; else { state.sortKey = k; state.sortDir = k === 'name' ? 1 : -1; }
      dash.draw('metrics-body');
    });
  });
  // jump to a section named in the link
  dash.onData(() => {
    const h = (location.hash || '').slice(1);
    if (h && !window.__maJumped) { const t = document.getElementById(h); if (t) { window.__maJumped = true; t.scrollIntoView(); } }
  });
  document.querySelectorAll('.ma .nav a').forEach((a) => a.addEventListener('click', () => { const id = a.getAttribute('href').slice(1); if (dash.setLink) dash.setLink(id); }));
})();
