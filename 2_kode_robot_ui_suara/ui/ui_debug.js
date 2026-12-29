/* Pengukur geometri layar (hanya aktif bila aplikasi dijalankan dengan UI_DEBUG=1). Menampilkan ukuran jendela, tinggi halaman,
   posisi header/scene/footer, dan elemen yang keluar dari layar, di SEMUA layar UI. */
(function () {
  var box = document.createElement('pre');
  box.style.cssText = 'position:fixed;left:6px;bottom:6px;z-index:99999;background:rgba(255,255,255,.93);color:#a00;font:13px monospace;padding:6px 8px;margin:0;max-width:680px;white-space:pre-wrap;pointer-events:none;border-radius:6px';
  function rc(el) { if (!el) return '-'; var r = el.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom].map(Math.round).join(','); }
  function tick() {
    if (!document.body) return;
    if (!box.parentNode) document.body.appendChild(box);
    var de = document.documentElement, out = [], W = innerWidth, H = innerHeight;
    document.querySelectorAll('body *').forEach(function (e) {
      if (e === box || e.closest('pre') === box || out.length >= 6) return;
      var r = e.getBoundingClientRect(), cs = getComputedStyle(e);
      if (r.width < 4 || r.height < 4 || cs.position === 'fixed' || cs.visibility === 'hidden' || cs.display === 'none') return;
      if (r.right > W + 2 || r.left < -2 || (r.bottom > H + 2 && e.tagName !== 'CANVAS' && !e.closest('.campus-scene'))) out.push((e.className || e.tagName).toString().slice(0, 26) + '[' + rc(e) + ']');
    });
    box.textContent = 'win ' + W + 'x' + H + ' scroll ' + de.scrollWidth + 'x' + de.scrollHeight + (de.scrollHeight > H ? '  <<< BISA DIGULIR' : '  ok') + '\n' +
      'header [' + rc(document.querySelector('.campus-header')) + ']\nscene  [' + rc(document.querySelector('.campus-scene')) + ']\nfooter [' + rc(document.querySelector('.idle-footer,.guide-foot')) + ']' +
      (out.length ? '\nKELUAR LAYAR:\n ' + out.join('\n ') : '');
  }
  setInterval(tick, 600);
})();
