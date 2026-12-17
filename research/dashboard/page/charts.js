// Charts. Each drawing redraws its own element from the data.
(function () {
  const M = window.MA;
  const { num, pct, fx, color, SHORT } = M;

  // ---------- headline sentence
  function best(by, keys) {
    const m = M.metricsByKey();
    let k0 = null;
    for (const k of keys) if (m[k] && (k0 === null || num(m[k][by]) > num(m[k0][by]))) k0 = k;
    return k0;
  }
  function leadText(el, txt) { el.textContent = txt; }
  dash.draw('lead-best-name', (el) => { if (!M.ok('metrics')) return leadText(el, '—'); leadText(el, M.label(best('CAGR', M.STRAT))); });
  dash.draw('lead-best-cagr', (el) => {
    if (!M.ok('metrics')) return leadText(el, '—');
    const k = best('CAGR', M.STRAT); el.setAttribute('data-where', 'key=' + k); leadText(el, pct(num(M.metricsByKey()[k].CAGR)));
  });
  dash.draw('lead-bm-cagr', (el) => { leadText(el, M.ok('metrics') ? pct(num(M.metricsByKey().N500.CAGR)) : '—'); });
  dash.draw('lead-bm-dd', (el) => { leadText(el, M.ok('metrics') ? pct(num(M.metricsByKey().N500.MaxDD)) : '—'); });
  dash.draw('lead-sharpe-name', (el) => { leadText(el, M.ok('metrics') ? M.label(best('Sharpe', M.STRAT)) : '—'); });
  dash.draw('lead-sharpe', (el) => {
    if (!M.ok('metrics')) return leadText(el, '—');
    const k = best('Sharpe', M.STRAT); el.setAttribute('data-where', 'key=' + k); leadText(el, fx(num(M.metricsByKey()[k].Sharpe)));
  });
  dash.draw('lead-sharpe-dd', (el) => {
    if (!M.ok('metrics')) return leadText(el, '—');
    const k = best('Sharpe', M.STRAT); el.setAttribute('data-where', 'key=' + k); leadText(el, pct(num(M.metricsByKey()[k].MaxDD)));
  });

  // ---------- risk-return bubble chart
  dash.draw('rr', (el) => {
    if (!M.ok('metrics')) return M.placeholder(el, ['metrics']);
    el.replaceChildren();
    const rows = (M.data('metrics').data || []).filter((r) => M.sel.has(r.key));
    const H = 360; const { s, w } = M.svg(el, H); const m = { l: 48, r: 20, t: 16, b: 34 };
    const x = d3.scaleLinear().domain([d3.min(rows, (r) => num(r.Volatility)) * 0.85, d3.max(rows, (r) => num(r.Volatility)) * 1.08]).nice().range([m.l, w - m.r]);
    const y = d3.scaleLinear().domain([d3.min(rows, (r) => num(r.CAGR)) * 0.85, d3.max(rows, (r) => num(r.CAGR)) * 1.08]).nice().range([H - m.b, m.t]);
    const rad = d3.scaleSqrt().domain([0, 0.6]).range([0, 26]);
    s.append('g').attr('class', 'gridline').attr('transform', `translate(${m.l},0)`).call(d3.axisLeft(y).ticks(6).tickFormat(d3.format('.0%')).tickSize(-(w - m.l - m.r)));
    s.append('g').attr('class', 'axis').attr('transform', `translate(0,${H - m.b})`).call(d3.axisBottom(x).ticks(6).tickFormat(d3.format('.0%')));
    s.append('text').attr('x', w - m.r).attr('y', H - 4).attr('text-anchor', 'end').text('Volatility (yearly) →');
    s.append('text').attr('x', m.l + 4).attr('y', m.t + 2).text('↑ CAGR');
    const tp = M.tip(el);
    const g = s.append('g').selectAll('g').data(rows.sort((a, b) => num(b.MaxDD) - num(a.MaxDD))).join('g')
      .attr('transform', (r) => `translate(${x(num(r.Volatility))},${y(num(r.CAGR))})`);
    g.append('circle').attr('r', (r) => rad(Math.abs(num(r.MaxDD)))).style('fill', (r) => color(r.key)).style('fill-opacity', 0.35)
      .style('stroke', (r) => color(r.key)).style('stroke-width', 1.5)
      .on('pointermove', (ev, r) => {
        const [px, py] = d3.pointer(ev, el);
        tp.show(px, py, r.name, [[color(r.key), `CAGR ${pct(num(r.CAGR))}`], [null, `Volatility ${pct(num(r.Volatility))}`],
          [null, `Sharpe ${fx(num(r.Sharpe))}`], [null, `Worst fall ${pct(num(r.MaxDD))}`], [null, `After tax ${pct(num(r.AfterTaxCAGR))}`]]);
      }).on('pointerleave', () => tp.hide());
    // labels above the bubble, or below when another label is already there
    const placed = [];
    g.append('text').attr('text-anchor', 'middle').text((r) => SHORT[r.key] || r.key)
      .attr('y', (r) => {
        const px = x(num(r.Volatility)), py = y(num(r.CAGR)), rr = rad(Math.abs(num(r.MaxDD)));
        const up = py - rr - 4, down = py + rr + 12;
        const clash = placed.some((q) => Math.abs(q.x - px) < 70 && Math.abs(q.y - up) < 13);
        const ly = clash ? down : up; placed.push({ x: px, y: ly });
        return ly - py;
      });
  });

  // ---------- growth, drawdown, volatility
  const nav = (el) => {
    if (!M.ok('nav')) return M.placeholder(el, ['nav']);
    M.lines(el, M.data('nav').data, M.shown(), { x: 'date', parse: M.parseDate, log: true, height: 360,
      tickValues: [1e5, 1.5e5, 2e5, 3e5, 5e5, 7e5, 1e6, 1.5e6, 2e6, 3e6, 5e6, 7e6, 1e7],
      yFmt: (v) => '₹' + d3.format('~')(v / 1e5) + 'L', tipFmt: M.rupees, tipTitle: d3.utcFormat('%d %b %Y') });
  };
  dash.draw('nav', nav);
  dash.draw('nav-legend', (el) => {
    el.replaceChildren();
    for (const k of M.shown()) {
      const s = document.createElement('span');
      const sw = document.createElement('span'); sw.className = 'sw'; sw.style.background = color(k);
      s.appendChild(sw); s.appendChild(document.createTextNode(SHORT[k] || k)); el.appendChild(s);
    }
  });
  dash.draw('dd', (el) => {
    if (!M.ok('drawdown')) return M.placeholder(el, ['drawdown']);
    M.lines(el, M.data('drawdown').data, M.shown(), { x: 'date', parse: M.parseDate, zero: true, area: true, height: 260,
      yFmt: d3.format('.0%'), tipFmt: (v) => pct(v), tipTitle: d3.utcFormat('%d %b %Y') });
  });
  dash.draw('vol', (el) => {
    if (!M.ok('vol1y')) return M.placeholder(el, ['vol1y']);
    M.lines(el, M.data('vol1y').data, M.shown(), { x: 'date', parse: M.parseDate, height: 200,
      yFmt: d3.format('.0%'), tipFmt: (v) => pct(v), tipTitle: d3.utcFormat('%d %b %Y') });
  });
  dash.draw('roll3', (el) => {
    if (!M.ok('rolling3y')) return M.placeholder(el, ['rolling3y']);
    M.lines(el, M.data('rolling3y').data, M.shown(), { x: 'month', parse: M.parseMonth, zero: true, height: 340,
      yFmt: d3.format('.0%'), tipFmt: (v) => pct(v), tipTitle: (d) => '3 years to ' + d3.utcFormat('%b %Y')(d) });
  });

  // ---------- rolling-return box plots
  dash.draw('box', (el) => {
    if (!M.ok('rolling_dist')) return M.placeholder(el, ['rolling_dist']);
    el.replaceChildren();
    const keys = M.shown(); const wins = ['3Y', '5Y', '7Y'];
    const rows = (M.data('rolling_dist').data || []).filter((r) => keys.includes(r.key));
    const H = 340; const { s, w } = M.svg(el, H); const m = { l: 44, r: 8, t: 10, b: 26 };
    const x0 = d3.scaleBand().domain(wins).range([m.l, w - m.r]).padding(0.12);
    const x1 = d3.scaleBand().domain(keys).range([0, x0.bandwidth()]).padding(0.25);
    const y = d3.scaleLinear().domain([Math.min(0, d3.min(rows, (r) => num(r.min))), d3.max(rows, (r) => num(r.max))]).nice().range([H - m.b, m.t]);
    s.append('g').attr('class', 'gridline').attr('transform', `translate(${m.l},0)`).call(d3.axisLeft(y).ticks(6).tickFormat(d3.format('.0%')).tickSize(-(w - m.l - m.r)));
    s.append('g').attr('class', 'axis').attr('transform', `translate(0,${H - m.b})`).call(d3.axisBottom(x0));
    s.append('line').attr('x1', m.l).attr('x2', w - m.r).attr('y1', y(0)).attr('y2', y(0)).style('stroke', 'var(--cds-chart-reference)');
    const tp = M.tip(el);
    for (const r of rows) {
      const cx = x0(r.window) + x1(r.key); const bw = x1.bandwidth(); const c = color(r.key);
      const g = s.append('g');
      g.append('line').attr('x1', cx + bw / 2).attr('x2', cx + bw / 2).attr('y1', y(num(r.min))).attr('y2', y(num(r.max))).style('stroke', c);
      g.append('rect').attr('x', cx).attr('width', bw).attr('y', y(num(r.q3))).attr('height', Math.max(1, y(num(r.q1)) - y(num(r.q3))))
        .style('fill', c).style('fill-opacity', 0.3).style('stroke', c);
      g.append('line').attr('x1', cx).attr('x2', cx + bw).attr('y1', y(num(r.median))).attr('y2', y(num(r.median))).style('stroke', c).style('stroke-width', 2);
      g.append('rect').attr('x', cx).attr('width', bw).attr('y', m.t).attr('height', H - m.t - m.b).style('fill', 'transparent')
        .on('pointermove', (ev) => { const [px, py] = d3.pointer(ev, el);
          tp.show(px, py, `${M.label(r.key)}, ${r.window} windows`, [[c, `Median ${pct(num(r.median))}`], [null, `Middle half ${pct(num(r.q1))} to ${pct(num(r.q3))}`],
            [null, `Worst ${pct(num(r.min))}, best ${pct(num(r.max))}`], [null, `Average ${pct(num(r.mean))}`]]); })
        .on('pointerleave', () => tp.hide());
    }
  });

  // ---------- head to head charts
  const A = () => M.state.h2hA, B = () => M.state.h2hB;
  ['h2h-a-name', 'h2h-a-name2'].forEach((n) => dash.draw(n, (el) => { el.textContent = M.ok('metrics') ? M.label(A()) : SHORT[A()]; }));
  ['h2h-b-name', 'h2h-b-name2'].forEach((n) => dash.draw(n, (el) => { el.textContent = M.ok('metrics') ? M.label(B()) : SHORT[B()]; }));

  dash.draw('h2h-years', (el) => {
    if (!M.ok('yearly')) return M.placeholder(el, ['yearly']);
    el.replaceChildren();
    const rows = M.data('yearly').data; const ks = [A(), B()];
    const H = 340; const { s, w } = M.svg(el, H); const m = { l: 40, r: 8, t: 22, b: 24 };
    const x0 = d3.scaleBand().domain(rows.map((r) => r.year)).range([m.l, w - m.r]).padding(0.18);
    const x1 = d3.scaleBand().domain(ks).range([0, x0.bandwidth()]).padding(0.08);
    const vals = rows.flatMap((r) => ks.map((k) => num(r[k])));
    const y = d3.scaleLinear().domain([Math.min(0, d3.min(vals)), d3.max(vals)]).nice().range([H - m.b, m.t]);
    s.append('g').attr('class', 'gridline').attr('transform', `translate(${m.l},0)`).call(d3.axisLeft(y).ticks(6).tickFormat(d3.format('.0%')).tickSize(-(w - m.l - m.r)));
    s.append('g').attr('class', 'axis').attr('transform', `translate(0,${H - m.b})`).call(d3.axisBottom(x0).tickValues(x0.domain().filter((d, i) => w > 560 || i % 2 === 0)).tickFormat((d) => "'" + String(d).slice(2)));
    const ca = color(A()), cb = color(B()) === color(A()) ? 'var(--color-fg-muted)' : color(B());
    const tp = M.tip(el);
    rows.forEach((r) => ks.forEach((k, j) => {
      const v = num(r[k]); if (v === null) return;
      s.append('rect').attr('x', x0(r.year) + x1(k)).attr('width', x1.bandwidth()).attr('y', y(Math.max(0, v))).attr('height', Math.abs(y(v) - y(0)))
        .style('fill', j ? cb : ca).style('fill-opacity', j ? 0.55 : 0.9)
        .on('pointermove', (ev) => { const [px, py] = d3.pointer(ev, el); tp.show(px, py, String(r.year), [[ca, `${M.label(A())}: ${pct(num(r[A()]))}`], [cb, `${M.label(B())}: ${pct(num(r[B()]))}`]]); })
        .on('pointerleave', () => tp.hide());
    }));
    s.append('line').attr('x1', m.l).attr('x2', w - m.r).attr('y1', y(0)).attr('y2', y(0)).style('stroke', 'var(--cds-chart-reference)');
    const lg = s.append('g').attr('transform', `translate(${m.l},10)`);
    [[A(), ca], [B(), cb]].forEach(([k, c], i) => { lg.append('rect').attr('x', i * 170).attr('y', -8).attr('width', 10).attr('height', 10).style('fill', c);
      lg.append('text').attr('x', i * 170 + 14).attr('y', 1).text(SHORT[k] || k); });
  });

  function heat(el, key) {
    if (!M.ok('monthly')) return M.placeholder(el, ['monthly']);
    el.replaceChildren();
    const rows = M.data('monthly').data;
    const years = [...new Set(rows.map((r) => r.month.slice(0, 4)))];
    const mons = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    const cw0 = Math.max(280, el.clientWidth); const m = { l: 36, r: 4, t: 16, b: 4 };
    const cw = (cw0 - m.l - m.r) / 12; const ch = 18; const H = m.t + years.length * ch + m.b;
    const { s } = M.svg(el, H);
    mons.forEach((mm, i) => s.append('text').attr('x', m.l + i * cw + cw / 2).attr('y', 11).attr('text-anchor', 'middle').text(cw > 34 ? mm : mm[0]));
    years.forEach((yv, j) => s.append('text').attr('x', m.l - 4).attr('y', m.t + j * ch + 13).attr('text-anchor', 'end').text(yv));
    const tp = M.tip(el);
    for (const r of rows) {
      const v = num(r[key]); const j = years.indexOf(r.month.slice(0, 4)); const i = +r.month.slice(5, 7) - 1;
      s.append('rect').attr('x', m.l + i * cw + 1).attr('y', m.t + j * ch + 1).attr('width', cw - 2).attr('height', ch - 2).attr('rx', 2)
        .style('fill', M.heatColor(v, 0.12))
        .on('pointermove', (ev) => { const [px, py] = d3.pointer(ev, el); tp.show(px, py, `${mons[i]} ${r.month.slice(0, 4)}`, [[null, `${M.label(key)}: ${pct(v)}`], [null, `Trend signal: ${r.regime || '—'}`]]); })
        .on('pointerleave', () => tp.hide());
      if (cw > 30 && v !== null) s.append('text').attr('x', m.l + i * cw + cw / 2).attr('y', m.t + j * ch + 13).attr('text-anchor', 'middle')
        .style('fill', '#1a1a1a').style('font-size', '10px').style('pointer-events', 'none').text((v * 100).toFixed(1));
    }
  }
  dash.draw('heat-a', (el) => heat(el, A()));
  dash.draw('heat-b', (el) => heat(el, B()));

  dash.draw('h2h-hist', (el) => {
    if (!M.ok('monthly')) return M.placeholder(el, ['monthly']);
    el.replaceChildren();
    const rows = M.data('monthly').data; const ks = [A(), B()];
    const H = 200; const { s, w } = M.svg(el, H); const m = { l: 36, r: 8, t: 8, b: 24 };
    const all = rows.flatMap((r) => ks.map((k) => num(r[k]))).filter((v) => v !== null);
    const x = d3.scaleLinear().domain(d3.extent(all)).nice().range([m.l, w - m.r]);
    const bins = d3.bin().domain(x.domain()).thresholds(x.ticks(30));
    const hs = ks.map((k) => bins(rows.map((r) => num(r[k])).filter((v) => v !== null)));
    const y = d3.scaleLinear().domain([0, d3.max(hs.flat(), (b) => b.length)]).nice().range([H - m.b, m.t]);
    s.append('g').attr('class', 'gridline').attr('transform', `translate(${m.l},0)`).call(d3.axisLeft(y).ticks(4).tickSize(-(w - m.l - m.r)));
    s.append('g').attr('class', 'axis').attr('transform', `translate(0,${H - m.b})`).call(d3.axisBottom(x).ticks(8).tickFormat(d3.format('.0%')));
    const cs = [color(A()), color(B()) === color(A()) ? 'var(--color-fg-muted)' : color(B())];
    hs.forEach((h, j) => s.append('g').selectAll('rect').data(h).join('rect').attr('x', (b) => x(b.x0) + 1).attr('width', (b) => Math.max(0, x(b.x1) - x(b.x0) - 2))
      .attr('y', (b) => y(b.length)).attr('height', (b) => y(0) - y(b.length)).style('fill', cs[j]).style('fill-opacity', 0.45));
    s.append('line').attr('x1', x(0)).attr('x2', x(0)).attr('y1', m.t).attr('y2', H - m.b).style('stroke', 'var(--cds-chart-reference)');
    const tp = M.tip(el);
    s.append('rect').attr('x', m.l).attr('y', m.t).attr('width', w - m.l - m.r).attr('height', H - m.t - m.b).style('fill', 'transparent')
      .on('pointermove', (ev) => { const [px, py] = d3.pointer(ev, el); const vb = el.querySelector('svg').getBoundingClientRect(); const xv = x.invert(px * w / vb.width);
        const i = hs[0].findIndex((b) => xv >= b.x0 && xv < b.x1); if (i < 0) return;
        tp.show(px, py, `${pct(hs[0][i].x0, 0)} to ${pct(hs[0][i].x1, 0)} a month`, ks.map((k, j) => [cs[j], `${M.label(k)}: ${hs[j][i] ? hs[j][i].length : 0} months`])); })
      .on('pointerleave', () => tp.hide());
  });

  // ---------- correlation matrix
  dash.draw('corr', (el) => {
    if (!M.ok('correlation')) return M.placeholder(el, ['correlation']);
    el.replaceChildren();
    const keys = M.shown(); const rows = M.data('correlation').data;
    const val = {}; for (const r of rows) val[r.a + '|' + r.b] = num(r.corr);
    const W0 = Math.max(280, el.clientWidth); const m = { l: 96, t: 70 };
    const cell = Math.min(52, (W0 - m.l - 4) / keys.length); const H = m.t + cell * keys.length + 4;
    const { s } = M.svg(el, H);
    keys.forEach((k, i) => {
      s.append('text').attr('x', m.l - 6).attr('y', m.t + i * cell + cell / 2 + 4).attr('text-anchor', 'end').text(SHORT[k]);
      s.append('text').attr('transform', `translate(${m.l + i * cell + cell / 2},${m.t - 6}) rotate(-45)`).text(SHORT[k]);
    });
    const tp = M.tip(el);
    keys.forEach((a, i) => keys.forEach((b, j) => {
      const v = val[a + '|' + b];
      s.append('rect').attr('x', m.l + j * cell + 1).attr('y', m.t + i * cell + 1).attr('width', cell - 2).attr('height', cell - 2).attr('rx', 2)
        .style('fill', d3.interpolateRdBu(0.5 - v / 2.2))
        .on('pointermove', (ev) => { const [px, py] = d3.pointer(ev, el); tp.show(px, py, `${M.label(a)} vs ${M.label(b)}`, [[null, `Correlation ${fx(v)}`]]); })
        .on('pointerleave', () => tp.hide());
      if (cell > 26) s.append('text').attr('x', m.l + j * cell + cell / 2).attr('y', m.t + i * cell + cell / 2 + 4).attr('text-anchor', 'middle')
        .style('fill', Math.abs(v) > 0.6 ? '#fff' : '#1a1a1a').style('pointer-events', 'none').text(fx(v));
    }));
  });

  // ---------- holdings timeline
  dash.draw('timeline', (el) => {
    if (!M.ok('timeline')) return M.placeholder(el, ['timeline']);
    el.replaceChildren();
    const rows = M.data('timeline').data.filter((r) => r.strategy === M.state.tl);
    const assets = [...new Set(rows.map((r) => r.asset))].sort((a, b) => (a === 'CASH') - (b === 'CASH') || a.localeCompare(b));
    const W0 = Math.max(280, el.clientWidth); const m = { l: 110, r: 10, t: 6, b: 24 }; const rh = 26; const H = m.t + assets.length * rh + m.b;
    const { s, w } = M.svg(el, H);
    const x = d3.scaleUtc().domain([M.parseDate('2014-01-01'), d3.max(rows, (r) => M.parseDate(r.end))]).range([m.l, w - m.r]);
    s.append('g').attr('class', 'axis').attr('transform', `translate(0,${H - m.b})`).call(d3.axisBottom(x).ticks(Math.floor(w / 90)));
    const pal = dash.colors || [];
    const tp = M.tip(el);
    assets.forEach((a, i) => {
      s.append('text').attr('x', m.l - 6).attr('y', m.t + i * rh + rh / 2 + 4).attr('text-anchor', 'end').text(a === 'CASH' ? 'Liquid fund' : a);
      const c = a === 'CASH' ? 'var(--color-fg-muted)' : pal[i % pal.length];
      for (const r of rows.filter((r) => r.asset === a)) {
        const x0 = x(M.parseDate(r.start)), x1 = x(M.parseDate(r.end));
        s.append('rect').attr('x', x0).attr('y', m.t + i * rh + 4).attr('width', Math.max(2, x1 - x0)).attr('height', rh - 8).attr('rx', 2).style('fill', c)
          .on('pointermove', (ev) => { const [px, py] = d3.pointer(ev, el); tp.show(px, py, a === 'CASH' ? 'Liquid fund' : a, [[c, `${r.start} to ${r.end}`], [null, `${r.days} days`]]); })
          .on('pointerleave', () => tp.hide());
      }
    });
  });

  // ---------- robustness: two halves
  dash.draw('split', (el) => {
    if (!M.ok('metrics')) return M.placeholder(el, ['metrics']);
    el.replaceChildren();
    const rows = (M.data('metrics').data || []).filter((r) => M.sel.has(r.key));
    const rh = 26; const m = { l: 120, r: 16, t: 22, b: 24 }; const H = m.t + rows.length * rh + m.b;
    const { s, w } = M.svg(el, H);
    const vals = rows.flatMap((r) => [num(r.CAGR_2014_2019), num(r.CAGR_2020_2026)]);
    const x = d3.scaleLinear().domain([Math.min(0, d3.min(vals)), d3.max(vals)]).nice().range([m.l, w - m.r]);
    s.append('g').attr('class', 'gridline').attr('transform', `translate(0,${H - m.b})`).call(d3.axisBottom(x).ticks(6).tickFormat(d3.format('.0%')).tickSize(-(H - m.t - m.b)));
    s.append('circle').attr('cx', m.l + 4).attr('cy', 8).attr('r', 4).style('fill', 'var(--color-fg-muted)'); s.append('text').attr('x', m.l + 12).attr('y', 12).text('2014-2019');
    s.append('circle').attr('cx', m.l + 90).attr('cy', 8).attr('r', 4).style('fill', 'var(--color-fg)'); s.append('text').attr('x', m.l + 98).attr('y', 12).text('2020-2026');
    const tp = M.tip(el);
    rows.forEach((r, i) => {
      const yy = m.t + i * rh + rh / 2; const a = num(r.CAGR_2014_2019), b = num(r.CAGR_2020_2026);
      s.append('text').attr('x', m.l - 6).attr('y', yy + 4).attr('text-anchor', 'end').text(SHORT[r.key] || r.key);
      s.append('line').attr('x1', x(a)).attr('x2', x(b)).attr('y1', yy).attr('y2', yy).style('stroke', color(r.key)).style('stroke-width', 2);
      s.append('circle').attr('cx', x(a)).attr('cy', yy).attr('r', 5).style('fill', 'var(--color-fg-muted)');
      s.append('circle').attr('cx', x(b)).attr('cy', yy).attr('r', 5).style('fill', 'var(--color-fg)');
      s.append('rect').attr('x', m.l).attr('y', yy - rh / 2).attr('width', w - m.l - m.r).attr('height', rh).style('fill', 'transparent')
        .on('pointermove', (ev) => { const [px, py] = d3.pointer(ev, el); tp.show(px, py, r.name, [[null, `2014-2019: ${pct(a)}`], [null, `2020-2026: ${pct(b)}`]]); })
        .on('pointerleave', () => tp.hide());
    });
  });

  // ---------- tax drag
  dash.draw('tax', (el) => {
    if (!M.ok('metrics')) return M.placeholder(el, ['metrics']);
    el.replaceChildren();
    const rows = (M.data('metrics').data || []).filter((r) => M.sel.has(r.key) && r.AfterTaxCAGR !== null && r.AfterTaxCAGR !== '');
    const rh = 24; const m = { l: 120, r: 50, t: 4, b: 22 }; const H = m.t + rows.length * rh + m.b;
    const { s, w } = M.svg(el, H);
    const x = d3.scaleLinear().domain([0, d3.max(rows, (r) => num(r.CAGR))]).nice().range([m.l, w - m.r]);
    s.append('g').attr('class', 'gridline').attr('transform', `translate(0,${H - m.b})`).call(d3.axisBottom(x).ticks(6).tickFormat(d3.format('.0%')).tickSize(-(H - m.t - m.b)));
    const tp = M.tip(el);
    rows.forEach((r, i) => {
      const yy = m.t + i * rh; const pre = num(r.CAGR), post = num(r.AfterTaxCAGR);
      s.append('text').attr('x', m.l - 6).attr('y', yy + rh / 2 + 4).attr('text-anchor', 'end').text(SHORT[r.key] || r.key);
      s.append('rect').attr('x', m.l).attr('y', yy + 4).attr('width', x(pre) - m.l).attr('height', rh - 8).style('fill', color(r.key)).style('fill-opacity', 0.3);
      s.append('rect').attr('x', m.l).attr('y', yy + 4).attr('width', x(post) - m.l).attr('height', rh - 8).style('fill', color(r.key));
      s.append('text').attr('x', x(pre) + 4).attr('y', yy + rh / 2 + 4).text('−' + (100 * (pre - post)).toFixed(1) + ' pts');
      s.append('rect').attr('x', m.l).attr('y', yy).attr('width', w - m.l - m.r).attr('height', rh).style('fill', 'transparent')
        .on('pointermove', (ev) => { const [px, py] = d3.pointer(ev, el); tp.show(px, py, r.name, [[null, `Before tax ${pct(pre)}`], [null, `After tax ${pct(post)}`]]); })
        .on('pointerleave', () => tp.hide());
    });
  });
})();
