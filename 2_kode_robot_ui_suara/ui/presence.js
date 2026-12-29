/* Reaksi layar terhadap kehadiran pengguna (kamera). Seluruhnya digerakkan backend (/api/presence), jadi tetap benar
   bila halaman dimuat ulang. Tidak mengubah UI React: hanya memakai window.__robotGo dan window.__robotScreen.
   - Backend menyapa (suara "welcome") lalu menaikkan greet_id -> layar idle pindah ke home (sama seperti disentuh).
   - Lama tidak ada orang & tidak disentuh -> backend mengirim go_idle -> layar kembali ke idle.
   - Robot berhenti menunggu pengguna yang tertinggal (hold) -> banner informasi. */
(function () {
  if (window.__presenceInstalled) return; window.__presenceInstalled = true;
  var lastGreet = null, fails = 0;
  var IDLE_FROM = ['home', 'destinations', 'lecturers', 'detail'];   // bukan talk/listening/navigating/arrived

  function screen() { return window.__robotScreen || ''; }

  var banner = null;   // robot berhenti menunggu pengunjung yang tertinggal (tidak menangkap sentuhan)
  function setHold(on) {
    if (on) {
      if (!banner) {
        banner = document.createElement('div'); banner.id = 'presence-hold';
        banner.style.cssText = 'position:fixed;left:50%;bottom:6vh;transform:translateX(-50%);z-index:99998;max-width:90vw;' +
          'background:rgba(10,60,140,.95);color:#fff;font:600 2.4vh/1.35 system-ui,sans-serif;padding:1.6vh 3vh;border-radius:2vh;' +
          'box-shadow:0 1vh 3vh rgba(0,0,0,.35);text-align:center;pointer-events:none';
        banner.textContent = 'Robot berhenti menunggu Anda. Silakan kembali dekat robot.';
        document.body.appendChild(banner);
      }
      banner.style.display = 'block';
    } else if (banner) { banner.style.display = 'none'; }
  }

  function apply(r) {
    if (!r || !r.enabled) return;
    setHold(!!r.hold);
    if (lastGreet === null) { lastGreet = r.greet_id; }              // halaman baru dimuat: abaikan sapaan lama
    else if (r.greet_id !== lastGreet) {
      lastGreet = r.greet_id;
      if (screen() === 'idle' && window.__robotGo) window.__robotGo('home');
    }
    if (r.go_idle && IDLE_FROM.indexOf(screen()) >= 0 && window.__robotGo) window.__robotGo('idle');
  }

  function poll() {
    var s = screen(), next = 500;
    if (!window.robotAPI) { setTimeout(poll, 1000); return; }
    window.robotAPI('/api/presence' + (s ? '?screen=' + encodeURIComponent(s) : ''))
      .then(function (r) { fails = 0; apply(r); })
      .catch(function () { fails++; next = Math.min(500 * Math.pow(2, fails), 5000); })   // backend sibuk/mati: jangan membanjiri
      .then(function () { setTimeout(poll, next); });
  }
  poll();
})();
