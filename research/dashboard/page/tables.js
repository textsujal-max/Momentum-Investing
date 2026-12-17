// Tables. Each one is a drawing that fills its own <tbody>/<thead>.
(function () {
  const M = window.MA;
  const { num, pct, fx, SHORT } = M;

  function td(tr, text, opts = {}) {
    const c = document.createElement(opts.th ? 'th' : 'td');
    c.textContent = text;
    if (opts.cls) c.className = opts.cls;
    if (opts.bg) { c.style.background = opts.bg; c.classList.add('heat'); }
    if (opts.src) { c.setAttribute('data-source', opts.src); c.setAttribute('data-field', opts.field); c.setAttribute('data-where', opts.where); }
    if (opts.title) c.title = opts.title;
    tr.appendChild(c);
    return c;
  }
  function failRow(el, ids, cols) {
    el.replaceChildren();
    const tr = document.createElement('tr'); const c = td(tr, M.failed(...ids) ? 'This table could not load its data.' : '—');
    c.colSpan = cols; el.appendChild(tr);
  }

  // ---------- main metrics table (marked once on the <table>)
  const COLS = [
    ['CAGR', pct], ['AfterTaxCAGR', pct], ['Volatility', pct], ['Sharpe', fx], ['Sortino', fx], ['Calmar', fx], ['MaxDD', pct],
    ['LongestUnderwaterDays', (v) => (v === null ? '—' : d3.format(',')(v))], ['Roll3Avg', pct], ['Roll3Min', pct], ['Pct3yBeatBM', (v) => pct(v, 0)],
    ['Beta', fx], ['Alpha', pct], ['UpCapture', (v) => pct(v, 0)], ['DownCapture', (v) => pct(v, 0)], ['VaR95', pct], ['TstatVsBM', fx],
  ];
  dash.draw('metrics-body', (el) => {
    if (!M.ok('metrics')) return failRow(el, ['metrics'], COLS.length + 1);
    el.replaceChildren();
    const st = M.state;
    const rows = (M.data('metrics').data || []).filter((r) => M.sel.has(r.key)).slice()
      .sort((a, b) => (st.sortKey === 'name' ? a.name.localeCompare(b.name) : ((num(a[st.sortKey]) ?? -1e9) - (num(b[st.sortKey]) ?? -1e9))) * st.sortDir);
    const bm = M.metricsByKey().N500;
    for (const r of rows) {
      const tr = document.createElement('tr'); tr.setAttribute('data-key', r.key);
      td(tr, r.name);
      for (const [f, fmt] of COLS) {
        const v = num(r[f]); let cls = '';
        if (r.key !== 'N500' && bm && v !== null && ['CAGR', 'Sharpe', 'Sortino', 'Calmar', 'MaxDD', 'Roll3Min', 'AfterTaxCAGR'].includes(f)) cls = v > num(bm[f]) ? 'good' : 'bad';
        if (f === 'DownCapture' && v !== null && r.key !== 'N500') cls = v < 1 ? 'good' : 'bad';
        td(tr, fmt(v), { cls });
      }
      el.appendChild(tr);
    }
  });

  // ---------- head to head table (cells marked one by one)
  const H2H = [
    ['CAGR', 'CAGR', pct], ['AfterTaxCAGR', 'CAGR after tax', pct], ['FinalValue', '₹2 lakh became', M.rupees], ['Volatility', 'Volatility', pct],
    ['Sharpe', 'Sharpe', fx], ['Sortino', 'Sortino', fx], ['Calmar', 'Calmar (CAGR ÷ worst fall)', fx], ['MaxDD', 'Worst fall', pct],
    ['LongestUnderwaterDays', 'Longest under water (days)', (v) => d3.format(',')(v)], ['CurrentDD', 'Below peak today', pct],
    ['VaR95', 'Daily VaR 95%', pct], ['CVaR95', 'Average of worst 5% days', pct], ['BestYear', 'Best year', pct], ['WorstYear', 'Worst year', pct],
    ['PctPositiveMonths', 'Months up', (v) => pct(v, 0)], ['Roll3Avg', '3Y rolling average', pct], ['Roll5Avg', '5Y rolling average', pct],
    ['Roll7Avg', '7Y rolling average', pct], ['Roll3Min', 'Worst 3Y', pct], ['Roll5Min', 'Worst 5Y', pct], ['Beta', 'Beta vs Nifty 500', fx],
    ['Alpha', 'Alpha a year', pct], ['UpCapture', 'Up capture', (v) => pct(v, 0)], ['DownCapture', 'Down capture', (v) => pct(v, 0)],
    ['ExcessVsBM', 'Extra return over Nifty 500 a year', pct], ['TstatVsBM', 't-stat of that extra return', fx], ['PSR', 'Chance the Sharpe is above 0', (v) => pct(v, 0)],
  ];
  dash.draw('h2h-body', (el) => {
    if (!M.ok('metrics')) return failRow(el, ['metrics'], 3);
    el.replaceChildren();
    const m = M.metricsByKey(); const a = M.state.h2hA, b = M.state.h2hB;
    for (const [f, lbl, fmt] of H2H) {
      const va = m[a] ? num(m[a][f]) : null, vb = m[b] ? num(m[b][f]) : null;
      if (va === null && vb === null) continue;
      const tr = document.createElement('tr'); td(tr, lbl);
      td(tr, va === null ? '—' : fmt(va), { src: 'metrics', field: f, where: 'key=' + a });
      td(tr, vb === null ? '—' : fmt(vb), { src: 'metrics', field: f, where: 'key=' + b });
      el.appendChild(tr);
    }
  });

  // ---------- episodes (pivot: episode x series)
  dash.draw('ep-head', (el) => {
    el.replaceChildren(); const tr = document.createElement('tr');
    td(tr, 'Episode', { th: true }); td(tr, 'Dates', { th: true });
    for (const k of M.shown()) td(tr, SHORT[k] || k, { th: true });
    el.appendChild(tr);
  });
  dash.draw('ep-body', (el) => {
    if (!M.ok('episodes')) return failRow(el, ['episodes'], 3);
    el.replaceChildren();
    const rows = M.data('episodes').data; const eps = [...new Set(rows.map((r) => r.episode))];
    const look = {}; for (const r of rows) look[r.episode + '|' + r.key] = r;
    for (const e of eps) {
      const any = rows.find((r) => r.episode === e);
      const tr = document.createElement('tr');
      const c0 = td(tr, e + ' '); const tg = document.createElement('span'); tg.className = 'tag'; tg.textContent = any.kind; c0.appendChild(tg);
      td(tr, d3.utcFormat('%b %y')(M.parseDate(any.start)) + ' – ' + d3.utcFormat('%b %y')(M.parseDate(any.end)), { cls: 'muted' });
      for (const k of M.shown()) {
        const r = look[e + '|' + k]; const v = r ? num(r.ret) : null;
        td(tr, pct(v, 0), { bg: M.heatColor(v, 1.2), src: 'episodes', field: 'ret', where: 'episode=' + M.enc(e) + '&key=' + k });
      }
      el.appendChild(tr);
    }
  });

  // ---------- regimes (pivot: regime x series)
  dash.draw('rg-head', (el) => {
    el.replaceChildren(); const tr = document.createElement('tr');
    td(tr, 'Signal at month start', { th: true }); td(tr, 'Months', { th: true });
    for (const k of M.shown()) td(tr, SHORT[k] || k, { th: true });
    el.appendChild(tr);
  });
  dash.draw('rg-body', (el) => {
    if (!M.ok('regimes')) return failRow(el, ['regimes'], 3);
    el.replaceChildren();
    const rows = M.data('regimes').data; const look = {}; for (const r of rows) look[r.regime + '|' + r.key] = r;
    for (const g of ['Bull', 'Sideways', 'Bear']) {
      const tr = document.createElement('tr'); td(tr, g);
      const any = look[g + '|N500']; td(tr, any ? any.months : '—', any ? { src: 'regimes', field: 'months', where: 'regime=' + g + '&key=N500' } : {});
      for (const k of M.shown()) {
        const r = look[g + '|' + k]; const v = r ? num(r.ann_return) : null;
        td(tr, pct(v, 0), { bg: M.heatColor(v, 0.6), src: 'regimes', field: 'ann_return', where: 'regime=' + g + '&key=' + k,
          title: r ? `Up in ${pct(num(r.hit), 0)} of these months; beat the Nifty 500 in ${pct(num(r.vs_bm), 0)}` : '' });
      }
      el.appendChild(tr);
    }
  });

  // ---------- holdings summary + latest signal
  dash.draw('holdsum', (el) => {
    if (!M.ok('timeline')) return failRow(el, ['timeline'], 4);
    el.replaceChildren();
    const rows = M.data('timeline').data.filter((r) => r.strategy === M.state.tl);
    const total = (d3.max(rows, (r) => +M.parseDate(r.end)) - d3.min(rows, (r) => +M.parseDate(r.start))) / 864e5;
    const g = d3.rollups(rows, (v) => ({ n: v.length, d: d3.sum(v, (r) => num(r.days)) }), (r) => r.asset).sort((a, b) => b[1].d - a[1].d);
    for (const [a, v] of g) {
      const tr = document.createElement('tr');
      td(tr, a === 'CASH' ? 'Liquid fund' : a); td(tr, String(v.n)); td(tr, d3.format(',')(v.d)); td(tr, pct(v.d / total, 0));
      el.appendChild(tr);
    }
  });
  dash.draw('signals', (el) => {
    if (!M.ok('signals')) return failRow(el, ['signals'], 3);
    el.replaceChildren();
    const rows = M.data('signals').data.filter((r) => r.strategy === M.state.tl).slice().sort((a, b) => num(b.score) - num(a.score));
    for (const r of rows) {
      const tr = document.createElement('tr');
      td(tr, r.asset === 'CASH' ? 'Liquid fund (hurdle)' : r.asset);
      td(tr, pct(num(r.score)), { src: 'signals', field: 'score', where: 'strategy=' + r.strategy + '&asset=' + M.enc(r.asset) });
      td(tr, r.held === 'yes' ? 'Yes' : '', { cls: r.held === 'yes' ? 'good' : '' });
      el.appendChild(tr);
    }
  });
  dash.draw('sig-date', (el) => {
    const d = M.ok('signals') ? M.data('signals').data.find((r) => r.strategy === M.state.tl) : null;
    el.textContent = d ? d3.utcFormat('%d %b %Y')(M.parseDate(d.signal_date)) : '—';
  });

  // ---------- sensitivity grid
  dash.draw('grid', (el) => {
    if (!M.ok('sensitivity')) return failRow(el, ['sensitivity'], 5);
    el.replaceChildren();
    const rows = M.data('sensitivity').data; const look = {};
    for (const r of rows) look[`${r.topn}|${r.freq}|${r.trend}`] = r;
    const cagrs = rows.map((r) => num(r.CAGR)); const mid = d3.median(cagrs);
    for (const n of [...new Set(rows.map((r) => r.topn))]) {
      const tr = document.createElement('tr'); td(tr, n + ' stocks');
      for (const [f, t] of [['monthly', 'none'], ['monthly', 'half_cash'], ['quarterly', 'none'], ['quarterly', 'half_cash']]) {
        const r = look[`${n}|${f}|${t}`];
        if (!r) { td(tr, '—'); continue; }
        const c = td(tr, pct(num(r.CAGR)), { bg: M.heatColor(num(r.CAGR) - mid, 0.12), src: 'sensitivity', field: 'CAGR', where: `topn=${n}&freq=${f}&trend=${t}`,
          title: `Sharpe ${fx(num(r.Sharpe))}, turnover ${fx(num(r.turnover), 1)}x a year` });
        const sm = document.createElement('span'); sm.style.opacity = '0.7'; sm.textContent = ' (' + pct(num(r.MaxDD), 0) + ')'; c.appendChild(sm);
      }
      el.appendChild(tr);
    }
  });
})();
