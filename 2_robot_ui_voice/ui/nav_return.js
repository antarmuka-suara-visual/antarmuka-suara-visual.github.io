/* Layar penuh setelah robot tiba ("Sudah selesai?") dan selama robot kembali ke lobi (sentuhan dikunci).
   Seluruhnya digerakkan oleh status backend (/api/navigation), jadi tetap benar bila halaman dimuat ulang. Tidak mengubah UI React. */
(function () {
  if (window.__navReturnInstalled) return; window.__navReturnInstalled = true;
  var SVG = {
    check: '<svg viewBox="0 0 24 24"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>',
    home: '<svg viewBox="0 0 24 24"><path d="M3 11l9-7 9 7"/><path d="M5.5 9.5V20h13V9.5"/><path d="M10 20v-6h4v6"/></svg>',
    nav: '<svg viewBox="0 0 24 24"><path d="M21 3L3 10.5l7 2.5 2.5 7z"/></svg>',
    lock: '<svg viewBox="0 0 24 24"><rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 018 0v3"/></svg>',
    wait: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/></svg>'
  };
  var ov = null, view = '', busy = false, hideTimer = null, lastNav = null, lastOk = Date.now(), doneShown = {}, localErr = '';

  function api(path, data) {
    if (!window.robotAPI) return Promise.reject(new Error('API belum siap'));
    return data === undefined ? window.robotAPI(path) : window.robotAPI(path, data);
  }
  function el() {
    if (ov) return ov;
    ov = document.createElement('div'); ov.className = 'nr-ov'; ov.setAttribute('aria-live', 'polite');
    ['pointerdown', 'pointerup', 'touchstart', 'touchmove', 'wheel', 'contextmenu', 'dblclick'].forEach(function (n) {
      ov.addEventListener(n, function (e) { if (!e.target.closest || !e.target.closest('.nr-btn')) { e.preventDefault(); } e.stopPropagation(); }, { passive: false });
    });
    document.body.appendChild(ov); place(); window.addEventListener('resize', place);
    return ov;
  }
  function place() {         // menutup area di antara header dan footer UI
    if (!ov) return;
    var h = document.querySelector('.campus-header'), f = document.querySelector('.idle-footer,.guide-foot');
    ov.style.top = (h ? Math.round(h.getBoundingClientRect().bottom) : Math.round(innerHeight * .12)) + 'px';
    ov.style.bottom = (f ? Math.max(0, Math.round(innerHeight - f.getBoundingClientRect().top)) : 0) + 'px';
  }
  function mmss(s) { s = Math.max(0, s | 0); return (s / 60 | 0) + ':' + ('0' + (s % 60)).slice(-2); }
  function esc(t) { return String(t == null ? '' : t).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }

  function hide() {
    if (hideTimer) { clearTimeout(hideTimer); hideTimer = null; }
    if (ov) { ov.classList.remove('on'); ov.innerHTML = ''; }
    view = '';
  }
  function show(name, html, after) {
    var o = el(); place();
    if (view !== name) { o.innerHTML = html; view = name; o.classList.add('on'); if (name === 'return') mountMap(); }
    if (hideTimer) { clearTimeout(hideTimer); hideTimer = null; }
    if (after) hideTimer = setTimeout(hide, after);
  }
  function mountMap() {
    var box = ov.querySelector('.nr-mapbox');
    if (box && window.NavMapUI) window.NavMapUI.mount(box);
  }

  function askHtml(nav) {
    var place = nav.place ? nav.place.charAt(0).toUpperCase() + nav.place.slice(1) : (nav.room || '');
    var hint = nav.key !== 'lobby'
      ? '<p class="nr-hint">Jika ' + esc(nav.target || 'beliau') + ' sedang tidak di tempat, silakan tanya ke meja terdekat.</p>' : '';
    return '<div class="nr-col"><div class="nr-ico">' + SVG.check + '</div>' +
      '<h1 class="nr-h1">Tiba di Tujuan</h1><p class="nr-sub">' + esc(place) + '</p>' + hint +
      '<div class="nr-card"><p class="nr-q">Apakah informasinya sudah jelas?</p>' +
      '<div class="nr-btns"><button class="nr-btn primary" data-act="yes">' + SVG.check + 'Ya, sudah jelas</button>' +
      '<button class="nr-btn ghost" data-act="no">' + SVG.wait + 'Belum, saya masih butuh bantuan</button></div>' +
      '<p class="nr-err"></p><p class="nr-count"></p></div></div>';
  }
  function retHtml(nav) {
    return '<div class="nr-ret"><div class="nr-card"><div class="nr-ico pulse">' + SVG.nav + '</div>' +
      '<h1 class="nr-h1">Robot sedang kembali ke lobi</h1>' +
      '<p class="nr-sub">Terima kasih sudah dipandu oleh ' + esc(window.ROBOT_NAME || 'robot') + '.</p>' +
      '<span class="nr-lock">' + SVG.lock + 'Layar dikunci sampai robot tiba</span></div><div class="nr-mapbox"></div></div>';
  }
  function msgHtml(icon, title, sub) {
    return '<div class="nr-col"><div class="nr-ico">' + icon + '</div><h1 class="nr-h1">' + esc(title) + '</h1><p class="nr-sub">' + esc(sub) + '</p></div>';
  }

  function decide(done, btn) {
    if (busy) return;
    busy = true; localErr = '';
    ov.querySelectorAll('.nr-btn').forEach(function (b) { b.disabled = true; });
    var path = '/api/navigation/finish';
    api(path, { done: done }).then(function () {
      busy = false;
      if (!done) { hide(); if (window.__robotGo) window.__robotGo('home'); }   // 'Belum': ke halaman awal untuk memilih lagi
      tick();
    }).catch(function (e) {
      busy = false; localErr = (e && e.message) || 'Maaf, robot belum bisa kembali ke lobi. Silakan hubungi petugas.';
      if (/Failed to fetch|NetworkError|JSON|API/i.test(localErr)) localErr = 'Maaf, belum tersambung ke robot. Silakan coba lagi.';
      view = ''; tick();
    });
  }
  document.addEventListener('click', function (e) {
    var b = e.target.closest && e.target.closest('.nr-btn');
    if (b && ov && ov.contains(b)) decide(b.getAttribute('data-act') === 'yes', b);
  });

  function render(nav) {
    var st = nav && nav.status;
    if (!nav) { if (view) hide(); return; }
    var active = st === 'preparing' || st === 'starting' || st === 'navigating' || st === 'cancelling';
    if (nav.return && active) { show('return', retHtml(nav)); return; }
    if (nav.return && st === 'arrived') {
      if (!doneShown[nav.id]) { doneShown[nav.id] = 1; show('home', msgHtml(SVG.home, 'Robot sudah di lobi', 'Terima kasih! Layar siap digunakan kembali.'), 3500); }
      else if (view !== 'home') hide();
      return;
    }
    if (nav.return && (st === 'failed' || st === 'cancelled')) {
      if (!doneShown[nav.id]) { doneShown[nav.id] = 1; show('fail', msgHtml(SVG.lock, 'Robot belum bisa sampai ke lobi', 'Silakan hubungi petugas. Layar bisa digunakan kembali.'), 7000); }
      else if (view !== 'fail') hide();
      return;
    }
    if (st === 'arrived' && nav.finish) {
      if (nav.finish === 'starting') { show('start', msgHtml(SVG.nav, 'Menyiapkan jalur pulang…', 'Mohon tunggu sebentar.')); return; }
      if (busy) { show('wait', msgHtml(SVG.wait, 'Sebentar ya…', 'Robot sedang memproses pilihan Anda.')); return; }
      if (nav.finish === 'waiting') { if (view) hide(); return; }   // robot menunggu di tempat; layar dipakai pengunjung
      show('ask', askHtml(nav));
      var err = ov.querySelector('.nr-err'), cnt = ov.querySelector('.nr-count');
      if (err) err.textContent = localErr || nav.finish_error || '';
      if (cnt) cnt.textContent = nav.auto_return_in == null ? '' : 'Tanpa pilihan, robot kembali ke lobi dalam ' + (nav.auto_return_in | 0) + ' detik.';
      return;
    }
    if (view === 'home' || view === 'fail') return;   // biarkan pesan singkat selesai sendiri
    if (view) hide();
  }

  function tick() {
    api('/api/navigation').then(function (nav) {
      lastOk = Date.now(); lastNav = nav; render(nav);
    }).catch(function () {   // koneksi putus: jangan mengunci layar selamanya
      if (view === 'return' && Date.now() - lastOk > 20000) hide();
    });
  }
  function start() { setInterval(tick, 400); tick(); }
  if (document.body) start(); else document.addEventListener('DOMContentLoaded', start);
})();
