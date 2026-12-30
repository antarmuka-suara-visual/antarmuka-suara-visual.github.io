/* Peta semantik di layar "Sedang Mengantar" (canvas). Data: /api/nav_map (sekali) + /api/navigation (tiap ~350 ms: pose, jalur, tujuan).
   Dipasang otomatis oleh MutationObserver saat elemen .navigation-content muncul; tidak mengubah kode UI React. */
(function () {
  'use strict';
  if (window.__navMapInstalled) return;
  window.__navMapInstalled = true;

  var STYLES = {
    chair:    ['#fff0d2', '#f0bd62', 'Kursi'],
    desk:     ['#f1e6cf', '#cfae7a', 'Meja'],
    monitor:  ['#d6e3f8', '#8fa9d8', 'Layar & laptop'],
    tv:       ['#d6e3f8', '#8fa9d8', 'Layar & laptop'],
    laptop:   ['#d6e3f8', '#8fa9d8', 'Layar & laptop'],
    keyboard: ['#e6ecf3', '#b3bfce', 'Lainnya'],
    mouse:    ['#e6ecf3', '#b3bfce', 'Lainnya'],
    person:   ['#ffc7cc', '#e27a85', 'Orang']
  };
  var FALLBACK = ['#e3e9f0', '#9aa9ba', 'Lainnya'];
  var BLUE = '#2f6bff', NAVY = '#17365d', TEAL = '#0fa87a', RED = '#ff5a4e', SPEED = 0.25;
  var bundlePromise = null, bundleImage = null;

  function api(path) { return window.robotAPI ? window.robotAPI(path) : Promise.reject(new Error('API belum siap')); }
  function loadBundle() {
    if (!bundlePromise) {
      bundlePromise = api('/api/nav_map').then(function (b) {
        return new Promise(function (ok) { var im = new Image(); im.onload = function () { bundleImage = im; ok(b); }; im.src = b.image; });
      }).catch(function (e) { bundlePromise = null; throw e; });
    }
    return bundlePromise;
  }

  var ICON = '<svg viewBox="0 0 24 24"><path d="M9 4 3 6.5v13L9 17l6 2.5 6-2.5v-13L15 7 9 4z"/><path d="M9 4v13M15 7v12.5"/></svg>';

  function mount(host) {
    var panel = document.createElement('div');
    panel.className = 'nav-map-panel white-panel';
    panel.innerHTML =
      '<div class="nm-head"><div class="nm-title"><i>' + ICON + '</i>Peta Perjalanan</div>' +
      '<div class="nm-stats"><span class="nm-chip nm-dist" hidden></span><span class="nm-chip alt nm-eta" hidden></span></div></div>' +
      '<div class="nm-stage"><canvas></canvas><div class="nm-note">Memuat peta…</div></div>' +
      '<div class="nm-legend"></div>';
    host.appendChild(panel);
    run(panel);
  }

  function run(panel) {
    var canvas = panel.querySelector('canvas'), note = panel.querySelector('.nm-note'), ctx = canvas.getContext('2d');
    var distChip = panel.querySelector('.nm-dist'), etaChip = panel.querySelector('.nm-eta'), legend = panel.querySelector('.nm-legend');
    var bundle = null, nav = null, W = 0, H = 0, dpr = 1, alive = true, t0 = performance.now();
    var robot = null;                         // pose yang dihaluskan {x,y,yaw}
    var cam = null;                           // {cx, cy, s} dihaluskan
    var poll = null;

    var U = 1;                  // satuan ukuran relatif layar: semua marker/huruf/garis dikali U
    function resize() {
      var r = canvas.getBoundingClientRect();
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      W = Math.max(1, Math.min(r.width, 4000)); H = Math.max(1, Math.min(r.height, 4000));
      canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
      U = Math.max(0.8, Math.min(2.2, Math.sqrt(W * H) / 620));
    }
    var ro = window.ResizeObserver ? new ResizeObserver(resize) : null;
    if (ro) ro.observe(canvas); else window.addEventListener('resize', resize);
    resize();

    function buildLegend() {
      var seen = {}, items = [['dot', BLUE, '#fff', 'Robot'], ['dot', RED, '#fff', 'Tujuan']];
      bundle.objects.forEach(function (o) { var st = STYLES[o.c] || FALLBACK; if (!seen[st[2]]) { seen[st[2]] = 1; items.push(['', st[1], st[0], st[2]]); } });
      legend.innerHTML = items.map(function (i) {
        return '<span><b class="' + i[0] + '" style="background:' + i[2] + ';border-color:' + i[1] + '"></b>' + i[3] + '</span>';
      }).join('');
    }

    function fetchNav() {
      if (!alive) return;
      api('/api/navigation').then(function (n) { nav = n; }).catch(function () {});
    }

    loadBundle().then(function (b) {
      if (!alive) return;
      bundle = b; note.remove(); buildLegend();
      fetchNav(); poll = setInterval(fetchNav, 350);
    }).catch(function () { note.textContent = 'Peta belum tersedia'; });

    // ---- koordinat dunia -> layar --------------------------------------------------------
    function toScreen(x, y) { return [(x - cam.cx) * cam.s + W / 2, (cam.cy - y) * cam.s + H / 2]; }

    function targetCamera() {
      var b = bundle.bounds, pts = [];
      if (nav && nav.path && nav.path.length > 1) { pts = nav.path.slice(); if (robot) pts.push([robot.x, robot.y]); }
      var bx0, by0, bx1, by1;
      if (pts.length > 1) {
        bx0 = Math.min.apply(null, pts.map(function (p) { return p[0]; })); bx1 = Math.max.apply(null, pts.map(function (p) { return p[0]; }));
        by0 = Math.min.apply(null, pts.map(function (p) { return p[1]; })); by1 = Math.max.apply(null, pts.map(function (p) { return p[1]; }));
        var pad = 1.6, minSpan = 11.0;                         // jangan terlalu dekat: konteks ruangan tetap terlihat
        var w = Math.max(bx1 - bx0 + 2 * pad, minSpan), h = Math.max(by1 - by0 + 2 * pad, minSpan * H / W);
        var cx = (bx0 + bx1) / 2, cy = (by0 + by1) / 2;
        var s = Math.min(W / w, H / h);
        // ruang untuk label (px): tujuan 'Tujuan · Nama' lebar ~ 400U dan di atas pin ~ 125U; robot di bawah ~ 90U
        var mx = 215 * U, mt = 125 * U, mb = 90 * U;
        var sFit = Math.min((W - 2 * mx) / Math.max(bx1 - bx0, 0.5), (H - mt - mb) / Math.max(by1 - by0, 0.5));
        if (isFinite(sFit) && sFit > 0 && sFit < s) s = sFit;        // hanya menjauh bila label tidak muat
        var full = Math.min((W - 24) / (b[2] - b[0]), (H - 24) / (b[3] - b[1]));
        s = Math.max(s, full);                                 // tidak pernah lebih jauh dari tampilan penuh
        if (s > full * 1.001) cy += (mt - mb) / (2 * s);       // tampilan bergeser sedikit ke atas: label tujuan di atas pin ikut masuk (bukan saat seluruh peta sudah terlihat)
        return { cx: cx, cy: cy, s: s };
      }
      var fw = b[2] - b[0], fh = b[3] - b[1];
      return { cx: (b[0] + b[2]) / 2, cy: (b[1] + b[3]) / 2, s: Math.min((W - 24) / fw, (H - 24) / fh) };
    }

    // ---- gambar ----------------------------------------------------------------------------------
    function roundRect(x, y, w, h, r) {
      r = Math.min(r, w / 2, h / 2); ctx.beginPath();
      ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
      ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
    }

    function drawObjects() {
      var minPx = 8 * U;
      bundle.objects.forEach(function (o) {
        var st = STYLES[o.c] || FALLBACK, p = toScreen(o.o[0], o.o[1]);
        var w = Math.max(o.s[0] * cam.s, minPx), h = Math.max(o.s[1] * cam.s, minPx);
        if (p[0] < -60 || p[0] > W + 60 || p[1] < -60 || p[1] > H + 60) return;
        ctx.save(); ctx.translate(p[0], p[1]); ctx.rotate(-o.a * Math.PI / 180);
        ctx.shadowColor = 'rgba(23,54,93,.14)'; ctx.shadowBlur = 4; ctx.shadowOffsetY = 1;
        roundRect(-w / 2, -h / 2, w, h, Math.min(w, h) * (o.c === 'chair' ? .4 : .22));
        ctx.fillStyle = st[0]; ctx.fill(); ctx.shadowColor = 'transparent';
        ctx.lineWidth = Math.max(1, cam.s * .018); ctx.strokeStyle = st[1]; ctx.stroke();
        ctx.restore();
      });
    }

    function trimPath(path) {      // bagian jalur yang belum dilalui (mulai dari titik terdekat robot)
      if (!robot) return { done: [], left: path };
      var bi = 0, bd = 1e9;
      for (var i = 0; i < path.length; i++) { var d = Math.hypot(path[i][0] - robot.x, path[i][1] - robot.y); if (d < bd) { bd = d; bi = i; } }
      return { done: path.slice(0, bi + 1), left: [[robot.x, robot.y]].concat(path.slice(bi + 1)) };
    }

    function strokePath(pts, width, style, dash, offset) {
      if (pts.length < 2) return;
      ctx.beginPath();
      pts.forEach(function (q, i) { var s = toScreen(q[0], q[1]); if (i) ctx.lineTo(s[0], s[1]); else ctx.moveTo(s[0], s[1]); });
      ctx.lineWidth = width; ctx.strokeStyle = style; ctx.lineCap = 'round'; ctx.lineJoin = 'round';
      ctx.setLineDash(dash || []); ctx.lineDashOffset = offset || 0; ctx.stroke(); ctx.setLineDash([]);
    }

    function drawRoute(t) {
      if (!nav || !nav.path || nav.path.length < 2) return;
      var tp = trimPath(nav.path);
      if (tp.done) strokePath(tp.done, 7 * U, 'rgba(120,150,190,.35)');               // jejak yang sudah dilalui
      var left = tp.left || nav.path;
      strokePath(left, 22 * U, 'rgba(47,107,255,.16)');                                  // cahaya lembut
      strokePath(left, 9 * U, BLUE);
      strokePath(left, 3.6 * U, 'rgba(255,255,255,.95)', [2 * U, 15 * U], -t * 42 * U);  // titik-titik bergerak = arah jalan
    }

    var placed = [], LB = { pts: [], dest: null, robot: null };
    function labelBox(text, x, y, big, optional) {      // posisi label: tetap di dalam kanvas & tidak menimpa label lain (tujuan didahulukan); optional: dilewati bila bentrok
      ctx.font = '700 ' + Math.round((big ? 23 : 17) * U) + 'px system-ui,Segoe UI,Roboto,sans-serif';
      var w = ctx.measureText(text).width + (big ? 32 : 22) * U, h = (big ? 40 : 30) * U, m = 6;
      var l = Math.max(m, Math.min(W - m - w, x - w / 2)), t = Math.max(m, Math.min(H - m - h, y - h));
      for (var k = 0; k < 10; k++) {
        var hit = null;
        for (var i = 0; i < placed.length; i++) {
          var q = placed[i];
          if (l < q.l + q.w + 3 && l + w + 3 > q.l && t < q.t + q.h + 3 && t + h + 3 > q.t) { hit = q; break; }
        }
        if (!hit) break;
        if (optional) return null;                                 // label biasa yang bentrok tidak dipaksakan (pin tetap tampil)
        t = hit.t - h - 4;                                        // geser ke atas; bila mentok, ke bawah
        if (t < m) { t = hit.t + hit.h + 4; if (t + h > H - m) { t = H - m - h; break; } }
      }
      var b = { text: text, l: l, t: t, w: w, h: h, big: big };
      placed.push(b); return b;
    }

    function drawLabel(b, color) {
      var big = b.big;
      ctx.font = '700 ' + Math.round((big ? 23 : 17) * U) + 'px system-ui,Segoe UI,Roboto,sans-serif';
      ctx.save(); ctx.shadowColor = 'rgba(23,54,93,.25)'; ctx.shadowBlur = 8; ctx.shadowOffsetY = 2;
      roundRect(b.l, b.t, b.w, b.h, b.h / 2); ctx.fillStyle = '#fff'; ctx.fill(); ctx.restore();
      ctx.lineWidth = 2.2 * U; ctx.strokeStyle = color; roundRect(b.l, b.t, b.w, b.h, b.h / 2); ctx.stroke();
      ctx.fillStyle = NAVY; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText(b.text, b.l + b.w / 2, b.t + b.h / 2 + 1);
    }

    function robotRadius() { return Math.max(0.3 * cam.s, 24 * U); }

    function drawAllLabels() {                // semua label di atas robot & pin: teks tidak pernah tertutup
      LB.pts.forEach(function (it) { if (it.b) drawLabel(it.b, it.p.k === 'lobi' ? TEAL : '#7d8fa8'); });
      if (LB.robot) drawLabel(LB.robot, BLUE);
      if (LB.dest) drawLabel(LB.dest, RED);
    }

    function planLabels() {                   // dipanggil sekali per frame sebelum menggambar titik/robot
      placed = []; LB = { pts: [], dest: null, robot: null };
      var dest = nav && (nav.target || (nav.key === 'lobby' ? 'Lobi' : null));
      var goal = nav && nav.goal_xy && nav.goal_xy[0] != null ? nav.goal_xy : null, dp = null;
      bundle.points.forEach(function (p) { if (p.n === dest) dp = p; });
      var gx = goal ? goal[0] : dp ? dp.x : null, gy = goal ? goal[1] : dp ? dp.y : null;
      if (gx != null) { var g = toScreen(gx, gy); LB.dest = labelBox('Tujuan · ' + (dest || 'Lobi'), g[0], g[1] - 62 * U, true); }
      if (robot) { var r = toScreen(robot.x, robot.y); LB.robot = labelBox(window.ROBOT_NAME || 'Robot', r[0], r[1] + robotRadius() + 34 * U, false); }
      bundle.points.forEach(function (p) {
        if (p.n === dest) return;
        var q = toScreen(p.x, p.y);
        if (q[0] < 8 || q[0] > W - 8 || q[1] < 8 || q[1] > H - 8) return;      // pin di luar tampilan: tanpa label menempel di tepi
        LB.pts.push({ p: p, b: labelBox(p.n, q[0], q[1] - 37 * U, false, true) });
      });
    }

    function pin(x, y, color, r) {
      ctx.save(); ctx.translate(x, y); ctx.shadowColor = 'rgba(0,0,0,.3)'; ctx.shadowBlur = 8; ctx.shadowOffsetY = 3;
      ctx.beginPath(); ctx.moveTo(0, 0); ctx.bezierCurveTo(-r * .2, -r * .7, -r, -r * 1.0, -r, -r * 1.7);
      ctx.arc(0, -r * 1.7, r, Math.PI, 0); ctx.bezierCurveTo(r, -r * 1.0, r * .2, -r * .7, 0, 0);
      ctx.fillStyle = color; ctx.fill(); ctx.shadowColor = 'transparent';
      ctx.beginPath(); ctx.arc(0, -r * 1.7, r * .42, 0, 7); ctx.fillStyle = '#fff'; ctx.fill(); ctx.restore();
    }

    function drawPoints(t) {
      var dest = nav && (nav.target || (nav.key === 'lobby' ? 'Lobi' : null));
      var goal = nav && nav.goal_xy && nav.goal_xy[0] != null ? nav.goal_xy : null;
      LB.pts.forEach(function (it) {
        var p = it.p, s = toScreen(p.x, p.y);
        pin(s[0], s[1], p.k === 'lobi' ? TEAL : '#7d8fa8', 11 * U);
      });
      bundle.points.forEach(function (p) {                                                   // pin titik di luar daftar label tetap digambar bila terlihat
        if (p.n === dest || LB.pts.some(function (it) { return it.p === p; })) return;
        var s = toScreen(p.x, p.y);
        if (s[0] >= -20 && s[0] <= W + 20 && s[1] >= -20 && s[1] <= H + 20) pin(s[0], s[1], p.k === 'lobi' ? TEAL : '#7d8fa8', 11 * U);
      });
      var dp = null;
      bundle.points.forEach(function (p) { if (p.n === dest) dp = p; });
      var gx = goal ? goal[0] : dp ? dp.x : null, gy = goal ? goal[1] : dp ? dp.y : null;
      if (gx == null) return;
      var s2 = toScreen(gx, gy), pulse = (Math.sin(t * 3.2) + 1) / 2;
      ctx.beginPath(); ctx.arc(s2[0], s2[1], (18 + pulse * 26) * U, 0, 7); ctx.fillStyle = 'rgba(255,90,78,' + (0.28 - pulse * 0.22) + ')'; ctx.fill();
      pin(s2[0], s2[1], RED, 17 * U);
    }

    function drawRobot(t) {
      if (!robot) return;
      var s = toScreen(robot.x, robot.y), pulse = (Math.sin(t * 4) + 1) / 2;
      var R = robotRadius();                                  // setengah lebar badan robot sebenarnya, tapi tidak pernah kecil
      ctx.beginPath(); ctx.arc(s[0], s[1], R * (1.25 + pulse * 0.9), 0, 7); ctx.fillStyle = 'rgba(47,107,255,' + (0.30 - pulse * 0.25) + ')'; ctx.fill();
      ctx.save(); ctx.translate(s[0], s[1]);
      ctx.shadowColor = 'rgba(0,0,0,.38)'; ctx.shadowBlur = 14 * U; ctx.shadowOffsetY = 4 * U;
      ctx.beginPath(); ctx.arc(0, 0, R, 0, 7); ctx.fillStyle = '#fff'; ctx.fill(); ctx.shadowColor = 'transparent';
      ctx.beginPath(); ctx.arc(0, 0, R * 0.8, 0, 7); ctx.fillStyle = BLUE; ctx.fill();
      ctx.rotate(-robot.yaw);                                  // panah arah hadap robot
      ctx.beginPath(); ctx.moveTo(R * 0.62, 0); ctx.lineTo(-R * 0.34, -R * 0.46); ctx.lineTo(-R * 0.1, 0); ctx.lineTo(-R * 0.34, R * 0.46); ctx.closePath();
      ctx.fillStyle = '#fff'; ctx.fill(); ctx.restore();
    }

    function updateStats() {
      var left = null;
      if (nav && nav.path && nav.path.length > 1 && robot) {
        var tp = trimPath(nav.path); left = 0;
        for (var i = 1; i < tp.left.length; i++) left += Math.hypot(tp.left[i][0] - tp.left[i - 1][0], tp.left[i][1] - tp.left[i - 1][1]);
      } else if (nav && typeof nav.distance === 'number') left = nav.distance;
      if (left == null || !isFinite(left)) { distChip.hidden = etaChip.hidden = true; return; }
      distChip.hidden = etaChip.hidden = false;
      distChip.textContent = 'Sisa ' + left.toFixed(1).replace('.', ',') + ' m';
      var sec = Math.max(1, Math.round(left / (nav && nav.simulation ? 2.0 : SPEED)));   // simulasi dipercepat (SIM_SPEED)
      etaChip.textContent = '≈ ' + (sec >= 60 ? Math.floor(sec / 60) + ' mnt ' + (sec % 60) + ' dtk' : sec + ' dtk');
    }

    function frame(now) {
      if (!alive) return;
      if (!document.body.contains(panel)) {                    // layar berganti: bersihkan
        alive = false; clearInterval(poll); if (ro) ro.disconnect(); else window.removeEventListener('resize', resize); return;
      }
      requestAnimationFrame(frame);
      if (!bundle) return;
      var t = (now - t0) / 1000;
      if (nav && nav.pose) {                                    // haluskan pose (poll 350 ms -> gerak mulus 60 fps)
        var p = nav.pose;
        if (!robot) robot = { x: p.x, y: p.y, yaw: p.yaw };
        else {
          var k = 0.14, dy = Math.atan2(Math.sin(p.yaw - robot.yaw), Math.cos(p.yaw - robot.yaw));
          robot.x += (p.x - robot.x) * k; robot.y += (p.y - robot.y) * k; robot.yaw += dy * k;
        }
      }
      var tc = targetCamera();
      if (!cam) cam = tc; else { var c = 0.06; cam.cx += (tc.cx - cam.cx) * c; cam.cy += (tc.cy - cam.cy) * c; cam.s += (tc.s - cam.s) * c; }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H);
      var b = bundle.bounds, tl = toScreen(b[0], b[3]), br = toScreen(b[2], b[1]);
      ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = 'high';
      ctx.drawImage(bundleImage, tl[0], tl[1], br[0] - tl[0], br[1] - tl[1]);
      planLabels(); drawObjects(); drawRoute(t); drawPoints(t); drawRobot(t); drawAllLabels(); updateStats();
    }
    requestAnimationFrame(frame);
  }

  window.NavMapUI = { mount: mount };   // dipakai layar 'robot kembali ke lobi' (ui/nav_return.js)
  function check() {
    var host = document.querySelector('.navigation-content');
    if (host && !host.querySelector('.nav-map-panel')) mount(host);
  }
  function start() {
    new MutationObserver(check).observe(document.body, { childList: true, subtree: true });
    check();
  }
  if (document.body) start(); else document.addEventListener('DOMContentLoaded', start);
})();
