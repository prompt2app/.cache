/* Prompt2App 主题图表 theme-charts.js：不依赖任何库，颜色取当前主题的变量（--c1..--c4、--primary），换主题图表跟着换。
   用法（el 是一个 .t-chart 容器，高度由样式定，例如 style="height:280px"）：
     tCharts.line(el,  {labels:["1日","2日"], series:[{name:"巡检", data:[12,18]}], unit:"次"})   折线（默认带渐变面积）
     tCharts.bar(el,   {labels:[...], series:[{name, data}], unit})                              柱状（多组并排）
     tCharts.donut(el, {data:[{name:"正常", value:120}, ...], unit, centerLabel:"设备总数"})       环形占比 + 图例
     tCharts.gauge(el, {value:86, max:100, unit:"%", label:"今日完成率"})                         半圆仪表盘
     tCharts.spark(el, [3,5,4,8,6], {color:"c2"})                                                 统计卡里的小趋势线
   数据变了再调用一次就会重画；容器变宽变窄自动重画。可选 fmt:function(v){...} 自定义数字格式。
   只能用在有网页 DOM 的地方（Tauri、uni-app H5）；小程序页面用 t-rank 排行条和 t-progress。

   主题切换（配合 biz-all.css）：
     tTheme.init("biz-dark")       启动时调用一次：用这个用户上次选的主题，没选过就用参数里的默认主题
     tTheme.picker(el)             在 el（顶栏右边的一个空 span）里画「主题」按钮和下拉菜单
     tTheme.set("biz-classic")     直接换；换完图表自动按新颜色重画 */
(function (root) {
  "use strict";
  var NS = "http://www.w3.org/2000/svg", uid = 0;
  var ZH = /^zh/i.test((document.documentElement.lang || navigator.language || ""));
  function v(el, name, fb) { var s = getComputedStyle(el).getPropertyValue(name).trim(); return s || fb; }
  function palette(el) { return [v(el, "--ch1", v(el, "--c1", "#3b82f6")), v(el, "--ch2", v(el, "--c2", "#10b981")), v(el, "--ch3", v(el, "--c3", "#8b5cf6")), v(el, "--ch4", v(el, "--c4", "#f59e0b")), v(el, "--primary", v(el, "--link", "#06b6d4"))]; }
  function color(el, c, i, pal) { if (c && /^c\d$/.test(c)) return v(el, "--ch" + c.slice(1), v(el, "--" + c, pal[0])); return c || pal[i % pal.length]; }  // "c2" = 主题第 2 个颜色（有 --ch2 用它）
  function S(tag, attrs, parent) { var n = document.createElementNS(NS, tag); for (var k in attrs) n.setAttribute(k, attrs[k]); if (parent) parent.appendChild(n); return n; }
  function H(tag, cls, parent) { var n = document.createElement(tag); if (cls) n.className = cls; if (parent) parent.appendChild(n); return n; }
  function r(x) { return Math.round(x * 10) / 10; }
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return "&#" + c.charCodeAt(0) + ";"; }); }
  function nice(max) { if (!(max > 0)) return 1; var p = Math.pow(10, Math.floor(Math.log10(max))), n = max / p; return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10) * p; }
  function short(x) {
    var a = Math.abs(x);
    if (ZH) { if (a >= 1e8) return +(x / 1e8).toFixed(1) + "亿"; if (a >= 1e4) return +(x / 1e4).toFixed(1) + "万"; }
    else { if (a >= 1e9) return +(x / 1e9).toFixed(1) + "B"; if (a >= 1e6) return +(x / 1e6).toFixed(1) + "M"; if (a >= 1e4) return +(x / 1e3).toFixed(1) + "k"; }
    return String(+(+x).toFixed(2));
  }
  function val(o, x) { return (o.fmt ? o.fmt(+x || 0) : short(+x || 0)) + (o.unit || ""); }

  var mounted = [];
  function mount(el, opts, draw) {
    if (el.__tc && el.__tc.ro) el.__tc.ro.disconnect();
    var st = el.__tc = {};
    el.classList.add("t-chart");
    function render() { el.innerHTML = ""; draw(el, opts, el.clientWidth || 320, el.clientHeight || 240); }
    st.render = render;
    if (mounted.indexOf(el) < 0) mounted.push(el);
    render();
    if (root.ResizeObserver) {
      var last = el.clientWidth;
      st.ro = new ResizeObserver(function () { if (Math.abs(el.clientWidth - last) > 2) { last = el.clientWidth; render(); } });
      st.ro.observe(el);
    }
  }

  function legend(el, items, pal) {
    if (items.length < 2) return;
    var box = H("div", "t-legend", el);
    items.forEach(function (s, i) { var it = H("span", "", box); it.innerHTML = '<i style="background:' + color(el, s.color, i, pal) + '"></i>' + esc(s.name); });
  }

  // 坐标轴：横向网格线 + 左边刻度 + 底部标签（点模式给折线，带模式给柱状）
  function axes(el, o, w, h, band) {
    var series = o.series || [], labels = o.labels || [], n = labels.length;
    var top = series.length > 1 ? 34 : 14, bottom = 26, right = 10, ticks = 4, max = 0;
    series.forEach(function (s) { (s.data || []).forEach(function (d) { if (+d > max) max = +d; }); });
    // 刻度取整：试 3/4/5 格，选顶端最贴近最大值的那个（24 → 0/5/10/…/25，而不是 0/6.25/…）
    var ymax = Infinity, lw = 0;
    [5, 4, 3].forEach(function (t) { var top2 = nice(max / t) * t; if (top2 < ymax - 1e-9) { ymax = top2; ticks = t; } });
    if (!(max > 0)) { ymax = 4; ticks = 4; }
    for (var i = 0; i <= ticks; i++) lw = Math.max(lw, short(ymax * i / ticks).length);
    var left = Math.max(30, 12 + lw * 7), pw = Math.max(10, w - left - right), ph = Math.max(10, h - top - bottom);
    var svg = S("svg", { width: w, height: h, viewBox: "0 0 " + w + " " + h }, el);
    for (i = 0; i <= ticks; i++) {
      var y = r(top + ph * (1 - i / ticks));
      S("line", { x1: left, x2: w - right, y1: y, y2: y, "class": i ? "t-ch-grid" : "t-ch-base" }, svg);
      S("text", { x: left - 8, y: y + 4, "text-anchor": "end", "class": "t-ch-axis" }, svg).textContent = short(ymax * i / ticks);
    }
    var X = band ? function (k) { return left + pw * (k + 0.5) / n; } : function (k) { return left + (n < 2 ? pw / 2 : pw * k / (n - 1)); };
    var step = Math.max(1, Math.ceil(n / Math.max(1, Math.floor(pw / 58))));
    labels.forEach(function (lab, k) {
      if (k % step) return;
      var anchor = band ? "middle" : (k === 0 ? "start" : (k === n - 1 ? "end" : "middle"));
      S("text", { x: r(X(k)), y: h - 6, "text-anchor": anchor, "class": "t-ch-axis" }, svg).textContent = lab;
    });
    return { svg: svg, left: left, top: top, pw: pw, ph: ph, ymax: ymax, n: n, X: X, Y: function (d) { return r(top + ph * (1 - (+d || 0) / ymax)); } };
  }

  // 鼠标悬停：竖线 + 提示框，列出这一列每个系列的数
  function hover(el, a, o, pal) {
    if (!a.n) return;
    var guide = S("line", { "class": "t-ch-guide", y1: a.top, y2: a.top + a.ph, x1: -9999, x2: -9999 }, a.svg);
    var hit = S("rect", { x: a.left, y: 0, width: a.pw, height: a.top + a.ph, fill: "transparent" }, a.svg);
    var tip = H("div", "t-chart-tip", el);
    hit.addEventListener("mousemove", function (ev) {
      var x = ev.clientX - a.svg.getBoundingClientRect().left, best = 0, bd = 1e9;
      for (var k = 0; k < a.n; k++) { var d = Math.abs(a.X(k) - x); if (d < bd) { bd = d; best = k; } }
      var gx = r(a.X(best));
      guide.setAttribute("x1", gx); guide.setAttribute("x2", gx);
      tip.innerHTML = "<b>" + esc(o.labels[best]) + "</b>" + o.series.map(function (s, i) {
        return '<span><i style="background:' + color(el, s.color, i, pal) + '"></i>' + esc(s.name || "") + "<em>" + esc(val(o, (s.data || [])[best])) + "</em></span>";
      }).join("");
      tip.style.display = "block";
      var tw = tip.offsetWidth, left = gx + 14;
      if (left + tw > el.clientWidth) left = gx - tw - 14;
      tip.style.left = Math.max(0, left) + "px"; tip.style.top = a.top + "px";
    });
    hit.addEventListener("mouseleave", function () { tip.style.display = "none"; guide.setAttribute("x1", -9999); guide.setAttribute("x2", -9999); });
  }

  function smooth(p) {
    if (!p.length) return "";
    var d = "M" + p[0][0] + "," + p[0][1];
    for (var i = 1; i < p.length; i++) { var mx = r((p[i - 1][0] + p[i][0]) / 2); d += "C" + mx + "," + p[i - 1][1] + " " + mx + "," + p[i][1] + " " + p[i][0] + "," + p[i][1]; }
    return d;
  }
  function areaGrad(defs, col, a1, a2) {
    var id = "tcg" + (++uid), g = S("linearGradient", { id: id, x1: 0, y1: 0, x2: 0, y2: 1 }, defs);
    S("stop", { offset: "0%", "stop-color": col, "stop-opacity": a1 }, g); S("stop", { offset: "100%", "stop-color": col, "stop-opacity": a2 }, g);
    return "url(#" + id + ")";
  }

  function line(el, o) {
    mount(el, o, function (el, o, w, h) {
      var pal = palette(el), a = axes(el, o, w, h, false), defs = S("defs", {}, a.svg), base = a.top + a.ph;
      (o.series || []).forEach(function (s, i) {
        var col = color(el, s.color, i, pal), pts = (s.data || []).map(function (d, k) { return [r(a.X(k)), a.Y(d)]; });
        if (!pts.length) return;
        var d = smooth(pts);
        if (o.area !== false && o.series.length < 3) S("path", { d: d + "L" + pts[pts.length - 1][0] + "," + base + "L" + pts[0][0] + "," + base + "Z", fill: areaGrad(defs, col, 0.22, 0), "class": "t-ch-area" }, a.svg);
        S("path", { d: d, fill: "none", stroke: col, "stroke-width": 2, "stroke-linecap": "round", "stroke-linejoin": "round", "class": "t-ch-line", style: "color:" + col }, a.svg);
        var lp = pts[pts.length - 1];  // 最新一天：实心点 + 光圈
        S("circle", { cx: lp[0], cy: lp[1], r: 8, fill: col, "class": "t-ch-halo" }, a.svg);
        S("circle", { cx: lp[0], cy: lp[1], r: 3.5, fill: col, "class": "t-ch-dot" }, a.svg);
      });
      legend(el, o.series || [], pal);
      hover(el, a, o, pal);
    });
  }

  function bar(el, o) {
    mount(el, o, function (el, o, w, h) {
      var pal = palette(el), a = axes(el, o, w, h, true), defs = S("defs", {}, a.svg), ns = (o.series || []).length || 1;
      var band = a.pw / Math.max(1, a.n), bw = Math.max(4, Math.min(22, band * 0.42 / ns)), gap = ns > 1 ? 3 : 0, base = a.top + a.ph;
      (o.series || []).forEach(function (s, i) {
        var col = color(el, s.color, i, pal), fill = areaGrad(defs, col, 1, 0.45);
        (s.data || []).forEach(function (d, k) {
          if (ns === 1) S("rect", { x: r(a.X(k) - bw / 2), y: a.top, width: r(bw), height: a.ph, rx: Math.min(4, bw / 2), "class": "t-ch-col" }, a.svg);
          var x = a.X(k) - (ns * bw + (ns - 1) * gap) / 2 + i * (bw + gap), y = a.Y(d), hh = Math.max(0, base - y), rr = Math.min(4, bw / 2, hh);
          S("path", { d: "M" + r(x) + "," + base + "V" + r(y + rr) + "Q" + r(x) + "," + y + " " + r(x + rr) + "," + y + "H" + r(x + bw - rr) + "Q" + r(x + bw) + "," + y + " " + r(x + bw) + "," + r(y + rr) + "V" + base + "Z", fill: fill, "class": "t-ch-bar", style: "color:" + col }, a.svg);
          if (ns === 1 && a.n <= 12) S("text", { x: r(x + bw / 2), y: r(y - 6), "text-anchor": "middle", "class": "t-ch-val" }, a.svg).textContent = o.fmt ? o.fmt(+d || 0) : short(+d || 0);
        });
      });
      legend(el, o.series || [], pal);
      hover(el, a, o, pal);
    });
  }

  function donut(el, o) {
    mount(el, o, function (el, o, w, h) {
      var pal = palette(el), data = o.data || [], total = 0;
      data.forEach(function (d) { total += +d.value || 0; });
      var wrap = H("div", "t-ch-donut", el), size = Math.max(80, Math.min(h, w * 0.48)), R = size / 2 - 4, sw = Math.max(8, r(R * 0.14)), rr = R - sw / 2, C = 2 * Math.PI * rr;
      var svg = S("svg", { width: size, height: size, viewBox: "0 0 " + size + " " + size }, wrap), c = size / 2, off = 0;
      S("circle", { cx: c, cy: c, r: rr, fill: "none", "stroke-width": sw, "class": "t-ch-track" }, svg);
      data.forEach(function (d, i) {
        var col = color(el, d.color, i, pal), len = total ? C * (+d.value || 0) / total : 0, g = data.length > 1 && len > 4 ? 2 : 0;
        S("circle", { cx: c, cy: c, r: rr, fill: "none", stroke: col, "stroke-width": sw, "stroke-dasharray": r(Math.max(0, len - g)) + " " + r(C), "stroke-dashoffset": r(-off), transform: "rotate(-90 " + c + " " + c + ")", "class": "t-ch-arc", style: "color:" + col }, svg);
        off += len;
      });
      S("text", { x: c, y: c + 2, "text-anchor": "middle", "class": "t-ch-big", style: "font-size:" + Math.max(16, Math.round(size / 7)) + "px" }, svg).textContent = o.center != null ? o.center : val(o, total);
      S("text", { x: c, y: c + Math.max(18, size / 7), "text-anchor": "middle", "class": "t-ch-axis" }, svg).textContent = o.centerLabel || (ZH ? "合计" : "Total");
      var list = H("div", "t-ch-list", wrap);
      data.forEach(function (d, i) {
        var it = H("div", "t-ch-li", list), pct = total ? Math.round((+d.value || 0) * 1000 / total) / 10 : 0;
        it.innerHTML = '<i style="background:' + color(el, d.color, i, pal) + '"></i><span>' + esc(d.name) + "</span>" + (w < 370 ? "" : "<em>" + pct + "%</em>") + "<b>" + esc(val(o, d.value)) + "</b>";
      });
    });
  }

  function gauge(el, o) {
    mount(el, o, function (el, o, w, h) {
      var pal = palette(el), max = o.max || 100, p = Math.max(0, Math.min(1, (+o.value || 0) / max));
      var R = Math.max(30, Math.min(w / 2 - 14, h - 46)), sw = Math.max(8, r(R * 0.09)), cx = w / 2, cy = r(14 + R);
      var svg = S("svg", { width: w, height: h, viewBox: "0 0 " + w + " " + h }, el), defs = S("defs", {}, svg), id = "tcg" + (++uid);
      var g = S("linearGradient", { id: id, x1: cx - R, y1: 0, x2: cx + R, y2: 0, gradientUnits: "userSpaceOnUse" }, defs);
      S("stop", { offset: "0%", "stop-color": color(el, o.color, 0, pal) }, g); S("stop", { offset: "100%", "stop-color": color(el, o.color2, 1, pal) }, g);
      var arc = "M" + r(cx - R) + "," + cy + "A" + R + "," + R + " 0 0 1 " + r(cx + R) + "," + cy;
      S("path", { d: arc, fill: "none", "stroke-width": sw, "stroke-linecap": "round", "class": "t-ch-track" }, svg);
      for (var i = 0; i <= 10; i++) {
        var ang = Math.PI * (1 - i / 10), r1 = R - sw / 2 - 6, r2 = r1 - (i % 5 ? 4 : 8);
        S("line", { x1: r(cx + r1 * Math.cos(ang)), y1: r(cy - r1 * Math.sin(ang)), x2: r(cx + r2 * Math.cos(ang)), y2: r(cy - r2 * Math.sin(ang)), "class": "t-ch-tick" }, svg);
      }
      if (p > 0) S("path", { d: arc, fill: "none", stroke: "url(#" + id + ")", "stroke-width": sw, "stroke-linecap": "round", pathLength: 100, "stroke-dasharray": r(p * 100) + " 200", "class": "t-ch-line", style: "color:" + color(el, o.color, 0, pal) }, svg);
      S("text", { x: cx, y: cy - 6, "text-anchor": "middle", "class": "t-ch-big", style: "font-size:" + Math.max(20, Math.round(R / 3.4)) + "px" }, svg).textContent = (o.fmt ? o.fmt(+o.value || 0) : short(+o.value || 0)) + (o.unit || "");
      if (o.label) S("text", { x: cx, y: cy + 22, "text-anchor": "middle", "class": "t-ch-axis", style: "font-size:13px" }, svg).textContent = o.label;
    });
  }

  function spark(el, data, o) {
    o = o || {};
    mount(el, data, function (el, data, w, h) {
      var col = color(el, o.color || v(el, "--primary", v(el, "--link", "#3b82f6")), 0, palette(el)), min = Math.min.apply(null, data), max = Math.max.apply(null, data), span = max - min || 1, n = data.length;
      var svg = S("svg", { width: w, height: h, viewBox: "0 0 " + w + " " + h }, el), defs = S("defs", {}, svg);
      var pts = data.map(function (d, k) { return [r(n < 2 ? w / 2 : 2 + (w - 4) * k / (n - 1)), r(3 + (h - 6) * (1 - (d - min) / span))]; });
      var d = smooth(pts);
      S("path", { d: d + "L" + pts[n - 1][0] + "," + h + "L" + pts[0][0] + "," + h + "Z", fill: areaGrad(defs, col, 0.28, 0), "class": "t-ch-area" }, svg);
      S("path", { d: d, fill: "none", stroke: col, "stroke-width": 1.8, "stroke-linecap": "round", "class": "t-ch-line", style: "color:" + col }, svg);
    });
  }

  function redrawAll() {
    mounted = mounted.filter(function (el) { return el.isConnected; });
    mounted.forEach(function (el) { if (el.__tc && el.__tc.render) el.__tc.render(); });
  }

  // ---------- 主题切换 ----------
  // th: the thumbnail in the menu: page, menu, card, accent, line; nav: where the menu is (top / side / float / rail).
  var THEMES = [
    { id: "biz-dark", zh: "暗色科技", en: "Dark tech", nav: "top", th: ["#070b17", "#0d1526", "#131d33", "#22d3ee", "#33415c"] },
    { id: "biz-classic", zh: "经典后台", en: "Classic admin", nav: "side", th: ["#f3f5f9", "#0f1f3d", "#ffffff", "#1677ff", "#d5dbe6"] },
    { id: "biz-modern", zh: "简洁现代", en: "Clean modern", nav: "side", th: ["#ffffff", "#f1f1f3", "#f7f7f8", "#18181b", "#d4d4d8"] },
    { id: "biz-fresh", zh: "清新企业", en: "Fresh business", nav: "rail", th: ["#eaf0fd", "#ffffff", "#ffffff", "#3370ff", "#cfdaf3"] },
    { id: "biz-glass", zh: "液态玻璃", en: "Liquid Glass", nav: "float", th: ["#e3e4fd", "#f8f8ff", "#ffffff", "#5a58ec", "#c9cdec"] },
    { id: "biz-clay", zh: "柔和立体", en: "Soft clay", nav: "float", th: ["#dfe3f4", "#f7f8fe", "#f7f8fe", "#5b6cff", "#ffb59f"] },
    { id: "biz-aurora", zh: "极光", en: "Aurora", nav: "side", th: ["#1a1046", "#0c0b26", "#29205f", "#ff5cd6", "#5b55a0"] },
    { id: "biz-frost", zh: "暖夜磨砂", en: "Warm frost", nav: "float", th: ["#3a1f16", "#1a100d", "#4a2d22", "#ffa24f", "#7a5a49"] }
  ];
  function thumb(t) {
    var c = t.th, top = t.nav === "top", w = top ? 0 : t.nav === "rail" ? 14 : 32, x = w + 8, W = 128 - x - 8, y = top ? 20 : 9, s = "";
    function R(x, y, w, h, f, rx) { s += '<rect x="' + x + '" y="' + y + '" width="' + w + '" height="' + h + '" rx="' + (rx || 0) + '" fill="' + f + '"/>'; }
    R(0, 0, 128, 80, c[0]);
    if (top) { R(0, 0, 128, 13, c[1]); R(6, 4, 5, 5, c[3], 1.5); for (var i = 0; i < 4; i++) R(18 + i * 15, 5.5, 10, 2.5, i ? c[4] : c[3], 1.2); }
    else { if (t.nav === "float") R(2, 2, w - 1, 76, c[1], 5); else R(0, 0, w, 80, c[1]); R(4, 6, 6, 6, c[3], 2); for (var k = 0; k < 4; k++) R(4, 20 + k * 9, w - 8, t.nav === "rail" ? 5 : 3, k ? c[4] : c[3], 1.5); }
    var g = (W - 8) / 3; for (var n = 0; n < 3; n++) R(x + n * (g + 4), y, g, 15, n ? c[2] : c[3], 2.5);
    R(x, y + 20, W, 71 - y - 20, c[2], 2.5);
    s += '<path d="M' + (x + 5) + " 62L" + (x + W * 0.3) + " " + (y + 32) + "L" + (x + W * 0.55) + " 56L" + (x + W - 5) + " " + (y + 28) + '" fill="none" stroke="' + c[3] + '" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>';
    return '<svg viewBox="0 0 128 80" aria-hidden="true">' + s + "</svg>";
  }
  var KEY = "p2a-theme", pickers = [];
  function cur() { return document.documentElement.getAttribute("data-theme"); }
  function set(id, quiet) {
    document.documentElement.setAttribute("data-theme", id);
    THEMES.forEach(function (t) { if (t.id === id) document.documentElement.setAttribute("data-nav", t.nav); });
    try { if (!quiet) localStorage.setItem(KEY, id); } catch (e) {}
    pickers.forEach(function (f) { f(); });
    if (root.requestAnimationFrame) requestAnimationFrame(redrawAll); else redrawAll();
    try { root.dispatchEvent(new CustomEvent("t-theme", { detail: id })); } catch (e) {}
  }
  function init(def) {
    var saved = null;
    try { saved = localStorage.getItem(KEY); } catch (e) {}
    var ok = THEMES.some(function (t) { return t.id === saved; });
    set(ok ? saved : (def || cur() || "biz-dark"), true);
  }
  function picker(el) {
    el.classList.add("t-theme-pick");
    el.innerHTML = '<button type="button" class="t-theme-btn" aria-haspopup="true" aria-expanded="false" title="' + (ZH ? "切换主题" : "Theme") + '">' +
      '<svg class="t-ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3a9 9 0 1 0 0 18c1.1 0 1.6-.8 1.6-1.6 0-.5-.2-.9-.5-1.2-.3-.3-.5-.7-.5-1.2 0-.9.7-1.6 1.6-1.6H16a5 5 0 0 0 5-5c0-4.1-4-7.4-9-7.4z"/><circle cx="7.5" cy="11" r="1"/><circle cx="10.5" cy="7.5" r="1"/><circle cx="15" cy="7.5" r="1"/></svg>' +
      "<span>" + (ZH ? "主题" : "Theme") + "</span></button>" +
      '<div class="t-theme-menu" role="menu" hidden>' + THEMES.map(function (t) {
        return '<button type="button" role="menuitemradio" data-id="' + t.id + '">' + thumb(t) + "<span>" + (ZH ? t.zh : t.en) + "</span></button>";
      }).join("") + "</div>";
    var btn = el.querySelector(".t-theme-btn"), menu = el.querySelector(".t-theme-menu");
    function sync() { [].forEach.call(menu.children, function (b) { var on = b.getAttribute("data-id") === cur(); b.classList.toggle("on", on); b.setAttribute("aria-checked", on); }); }
    function open(v) { menu.hidden = !v; btn.setAttribute("aria-expanded", v); }
    btn.addEventListener("click", function (e) { e.stopPropagation(); open(menu.hidden); });
    menu.addEventListener("click", function (e) { var b = e.target.closest("[data-id]"); if (b) { set(b.getAttribute("data-id")); open(false); } });
    document.addEventListener("click", function (e) { if (!el.contains(e.target)) open(false); });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape") open(false); });
    pickers.push(sync); sync();
  }

  root.tCharts = { line: line, bar: bar, donut: donut, gauge: gauge, spark: spark, redraw: redrawAll };
  root.tTheme = { init: init, set: set, picker: picker, list: THEMES, current: cur };
})(typeof window !== "undefined" ? window : this);
