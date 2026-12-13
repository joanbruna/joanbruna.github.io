/* Publications page: text filter + interactive research map (assets/data/pubmap.json). */
(function () {
  'use strict';
  var input = document.getElementById('pub-filter');
  var items = Array.prototype.slice.call(document.querySelectorAll('.year-group .pub'));
  var groups = Array.prototype.slice.call(document.querySelectorAll('.year-group'));
  var count = document.getElementById('pub-count');
  var empty = document.getElementById('pub-empty');
  var byKey = {};
  items.forEach(function (li) { byKey[li.getAttribute('data-key')] = li; });

  var state = { terms: [], theme: null, colorBy: 'theme' };
  var points = [];          // {el, key, theme, li}
  var themeButtons = [];
  var mapData = null;

  function textOk(li) {
    if (!li) return state.terms.length === 0;
    var hay = li.getAttribute('data-search');
    return state.terms.every(function (t) { return hay.indexOf(t) !== -1; });
  }
  function themeOk(theme) { return state.theme === null || theme === state.theme; }

  function apply() {
    state.terms = (input ? input.value : '').toLowerCase().split(/\s+/).filter(Boolean);
    var shown = 0;
    items.forEach(function (li) {
      var t = li.hasAttribute('data-theme') ? Number(li.getAttribute('data-theme')) : null;
      var ok = textOk(li) && (state.theme === null || t === state.theme);
      li.hidden = !ok; if (ok) shown++;
    });
    groups.forEach(function (g) { g.hidden = !g.querySelector('.pub:not([hidden])'); });
    var filtered = state.terms.length || state.theme !== null;
    if (count) count.textContent = filtered ? shown + ' of ' + items.length : items.length + ' papers';
    if (empty) empty.hidden = shown !== 0;
    points.forEach(function (p) {
      var on = textOk(p.li) && themeOk(p.theme);
      p.el.classList.toggle('is-dim', filtered && !on);
      p.el.classList.toggle('is-hit', filtered && on);
    });
    themeButtons.forEach(function (b) {
      b.setAttribute('aria-pressed', String(Number(b.getAttribute('data-theme')) === state.theme));
    });
  }
  if (input) {
    input.addEventListener('input', apply);
    var q = new URLSearchParams(location.search).get('q');
    if (q) input.value = q;
  }
  apply();

  /* ---------------------------------------------------------------- map */
  var box = document.getElementById('pubmap');
  if (!box || !window.fetch) return;
  var svgNS = 'http://www.w3.org/2000/svg';
  var tip = document.getElementById('pubmap-tip');
  var legend = document.getElementById('pubmap-legend');
  var yearKey = document.getElementById('pubmap-years');

  function cssVar(name, fallback) {
    var v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return v || fallback;
  }
  function themeColor(i) { return cssVar('--t' + (i % 9), '#888'); }
  function hexToRgb(h) { h = h.replace('#', ''); return [0, 2, 4].map(function (i) { return parseInt(h.substr(i, 2), 16); }); }
  function yearColor(y, y0, y1) {
    var stops = [cssVar('--year-0', '#00a99d'), cssVar('--year-1', '#ffb400'), cssVar('--year-2', '#ff2e63')].map(hexToRgb);
    var t = (y - y0) / Math.max(1, y1 - y0), seg = t < 0.5 ? 0 : 1, u = t < 0.5 ? t / 0.5 : (t - 0.5) / 0.5;
    var a = stops[seg], b = stops[seg + 1];
    return 'rgb(' + a.map(function (c, i) { return Math.round(c + (b[i] - c) * u); }).join(',') + ')';
  }

  function render() {
    var W = box.clientWidth, H = Math.round(W > 720 ? W * 0.58 : W * 0.95);
    var pad = W > 720 ? 46 : 26;
    box.innerHTML = '';
    var svg = document.createElementNS(svgNS, 'svg');
    svg.setAttribute('viewBox', '0 0 ' + W + ' ' + H);
    svg.setAttribute('width', W); svg.setAttribute('height', H);
    svg.setAttribute('role', 'group');
    svg.setAttribute('aria-label', 'Map of publications: each dot is a paper, placed by similarity of content');
    var ys = mapData.papers.map(function (p) { return p.year; });
    var y0 = Math.min.apply(null, ys), y1 = Math.max.apply(null, ys);
    function X(x) { return pad + (x + 1) / 2 * (W - 2 * pad); }
    function Y(y) { return pad + (1 - (y + 1) / 2) * (H - 2 * pad); }

    var gDots = document.createElementNS(svgNS, 'g'); gDots.setAttribute('class', 'pm-dots');
    var gLabels = document.createElementNS(svgNS, 'g'); gLabels.setAttribute('class', 'pm-labels'); gLabels.setAttribute('aria-hidden', 'true');
    points = [];
    var sorted = mapData.papers.slice().sort(function (a, b) { return b.citations - a.citations; });
    sorted.forEach(function (p) {
      var a = document.createElementNS(svgNS, 'a');
      if (p.url) a.setAttribute('href', p.url);
      a.setAttribute('class', 'pm-dot');
      a.setAttribute('aria-label', p.title + '. ' + p.venue + ', ' + p.year + '.');
      var c = document.createElementNS(svgNS, 'circle');
      var r = W > 720 ? 4.5 + 2.4 * Math.log10(1 + p.citations) : 2.6 + 1.5 * Math.log10(1 + p.citations);
      c.setAttribute('cx', X(p.x).toFixed(1)); c.setAttribute('cy', Y(p.y).toFixed(1)); c.setAttribute('r', r.toFixed(1));
      c.setAttribute('fill', state.colorBy === 'theme' ? themeColor(p.theme) : yearColor(p.year, y0, y1));
      a.appendChild(c);
      if (p.note && /Best|Award/.test(p.note)) {
        var ring = document.createElementNS(svgNS, 'circle');
        ring.setAttribute('cx', c.getAttribute('cx')); ring.setAttribute('cy', c.getAttribute('cy'));
        ring.setAttribute('r', (r + 5).toFixed(1)); ring.setAttribute('class', 'pm-award');
        a.appendChild(ring);
      }
      gDots.appendChild(a);
      var pt = { el: a, key: p.key, theme: p.theme, li: byKey[p.key], data: p, cx: X(p.x), cy: Y(p.y), r: r };
      points.push(pt);
      a.addEventListener('pointerenter', function () { show(pt); });
      a.addEventListener('pointerleave', hide);
      a.addEventListener('focus', function () { show(pt); });
      a.addEventListener('blur', hide);
      a.addEventListener('pointerdown', function (e) { pt.lastPointer = e.pointerType; });
      a.addEventListener('click', function (e) {
        if (pt.lastPointer === 'touch' && tip.getAttribute('data-key') !== pt.key) { e.preventDefault(); show(pt); }
      });
    });

    svg.appendChild(gDots); svg.appendChild(gLabels);
    box.appendChild(svg);

    // theme labels: measure the real text, then nudge apart so they do not overlap
    // on phones the legend below names the themes; label only the selected one on the map
    var labels = mapData.themes.filter(function (t) { return W >= 560 || state.theme === t.id; }).map(function (t) {
      var tx = document.createElementNS(svgNS, 'text');
      tx.setAttribute('text-anchor', 'middle');
      tx.setAttribute('class', 'pm-label' + (state.theme === t.id ? ' is-active' : ''));
      tx.textContent = t.name;
      gLabels.appendChild(tx);
      var bb = tx.getBBox();
      return { t: t, el: tx, x: X(t.x), y: Y(t.y) - 14, w: bb.width || t.name.length * 7.6, h: bb.height || 15 };
    });
    function clamp(L) {
      L.x = Math.max(pad / 2 + L.w / 2, Math.min(W - pad / 2 - L.w / 2, L.x));
      L.y = Math.max(pad / 2 + L.h, Math.min(H - 8, L.y));
    }
    labels.forEach(clamp);
    for (var it = 0; it < 80; it++) {
      var moved = false;
      labels.forEach(function (a, i) {
        labels.forEach(function (b, j) {
          if (j <= i) return;
          var ox = (a.w + b.w) / 2 + 10 - Math.abs(a.x - b.x), oy = (a.h + b.h) / 2 + 4 - Math.abs(a.y - b.y);
          if (ox <= 0 || oy <= 0) return;
          moved = true;
          if (ox < oy) { var sx = a.x < b.x ? -1 : 1; a.x += sx * ox / 2; b.x -= sx * ox / 2; }
          else { var sy = a.y < b.y ? -1 : 1; a.y += sy * oy / 2; b.y -= sy * oy / 2; }
          clamp(a); clamp(b);
        });
      });
      if (!moved) break;
    }
    labels.forEach(function (L) {
      L.el.setAttribute('x', L.x.toFixed(1)); L.el.setAttribute('y', L.y.toFixed(1));
    });
    box.appendChild(tip);
    yearKey.hidden = state.colorBy !== 'year';
    if (state.colorBy === 'year') {
      yearKey.querySelector('.pm-y0').textContent = y0;
      yearKey.querySelector('.pm-y1').textContent = y1;
    }
    apply();
  }

  function show(pt) {
    var p = pt.data;
    tip.setAttribute('data-key', p.key);
    tip.innerHTML = '';
    var t = document.createElement('p'); t.className = 'pm-tip-title'; t.textContent = p.title;
    var m = document.createElement('p'); m.className = 'pm-tip-meta';
    m.textContent = p.venue + ' · ' + p.year + (p.citations ? ' · ' + p.citations + ' citations' : '');
    var th = document.createElement('p'); th.className = 'pm-tip-theme';
    var th_name = (mapData.themes.filter(function (x) { return x.id === p.theme; })[0] || {}).name || '';
    th.innerHTML = '<span class="theme-dot" style="background:' + themeColor(p.theme) + '"></span>';
    th.appendChild(document.createTextNode(th_name));
    tip.appendChild(t); tip.appendChild(m); tip.appendChild(th);
    if (p.note) { var n = document.createElement('p'); n.className = 'pm-tip-note'; n.textContent = p.note; tip.appendChild(n); }
    tip.hidden = false;
    var bw = box.clientWidth, tw = Math.min(320, bw - 16);
    tip.style.width = tw + 'px';
    var left = Math.min(Math.max(8, pt.cx - tw / 2), bw - tw - 8);
    var top = pt.cy - pt.r - 12 - tip.offsetHeight;
    if (top < 8) top = pt.cy + pt.r + 12;
    tip.style.left = left + 'px'; tip.style.top = top + 'px';
  }
  function hide() { tip.hidden = true; tip.removeAttribute('data-key'); }

  function buildLegend() {
    legend.innerHTML = '';
    themeButtons = mapData.themes.map(function (t) {
      var b = document.createElement('button');
      b.type = 'button'; b.className = 'pm-theme'; b.setAttribute('data-theme', t.id); b.setAttribute('aria-pressed', 'false');
      b.innerHTML = '<span class="theme-dot" style="background:' + themeColor(t.id) + '"></span>';
      b.appendChild(document.createTextNode(t.name + ' '));
      var c = document.createElement('span'); c.className = 'pm-count'; c.textContent = t.count; b.appendChild(c);
      b.addEventListener('click', function () {
        state.theme = state.theme === t.id ? null : t.id;
        render();
      });
      legend.appendChild(b);
      return b;
    });
  }

  fetch(box.getAttribute('data-src')).then(function (r) { return r.json(); }).then(function (d) {
    mapData = d;
    d.papers.forEach(function (p) {
      var li = byKey[p.key];
      if (!li) return;
      li.setAttribute('data-theme', p.theme);
      var title = li.querySelector('.pub-title');
      var dot = document.createElement('span'); dot.className = 'theme-dot'; dot.setAttribute('aria-hidden', 'true');
      dot.style.background = themeColor(p.theme);
      title.insertBefore(dot, title.firstChild);
    });
    buildLegend();
    document.querySelectorAll('[data-color-by]').forEach(function (b) {
      b.addEventListener('click', function () {
        state.colorBy = b.getAttribute('data-color-by');
        document.querySelectorAll('[data-color-by]').forEach(function (o) { o.setAttribute('aria-pressed', String(o === b)); });
        render();
      });
    });
    document.getElementById('pubmap-wrap').hidden = false;  // unhide first: render() measures the box
    render();
    var rt, lastW = box.clientWidth;
    window.addEventListener('resize', function () {
      clearTimeout(rt);
      rt = setTimeout(function () { if (box.clientWidth !== lastW) { lastW = box.clientWidth; render(); } }, 150);
    });
  }).catch(function () { /* map is optional: the list still works */ });
})();
