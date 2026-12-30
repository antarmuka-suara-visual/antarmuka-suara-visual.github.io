"""Pelacak pengguna robot: SAPAAN dan KUNCI dipisah.

Sapaan  : orang yang dekat + menatap robot + wajah terbaca selama `engage_frames` = "engaged". Setiap kunjungan baru
          (`visit_id`, dipisah jeda `visit_gap_s`) cukup disapa sekali. Tidak mengunci siapa pun.
Kunci   : dibuat saat robot DIPAKAI (robot melaporkan busy=True: sentuhan layar, dialog suara, perjalanan), pada orang terdekat
          yang cukup dekat (`lock_max_m`) dalam `lock_window_s` sejak mulai dipakai. Perjalanan pulang ke lobi bukan "dipakai".
          Dilepas otomatis bila robot tidak dipakai (`idle_release_s`; hilang: `lost_release_s`). Status 'dipakai' tidak
          diketahui (None) = tidak mengunci dan tidak melepas (gagal-aman).

IDLE -> DETECTED -> APPROACHING (diagnostik) ; LOCKED -> LOST_SHORT -> SEARCHING -> (LOCKED | IDLE)

Identitas target = galeri embedding wajah + galeri embedding tubuh (Re-ID).
 - Wajah terlihat: wajah menentukan (kuat) dan bisa memveto tubuh.
 - Wajah tidak terlihat (membelakangi kamera): tubuh dipakai, dengan ambang lebih ketat.
Selama LOCKED identitas diverifikasi terus, sehingga ID tracker yang berpindah ke orang lain terdeteksi.
Re-lock dicoba sejak target hilang dan hanya diberikan ke kandidat yang cocok dan unggul jelas dari yang lain.
Pengguna BARU yang mulai memakai robot (busy naik lagi) setelah target lama hilang MENGGANTIKAN kunci lama.

Pengaman terhadap salah kunci ke orang lain (mis. teman) saat target membelakangi kamera:
 - track "tepercaya": sejak terakhir wajah terverifikasi, bbox target tidak pernah menyentuh orang lain.
   Selama tepercaya, perubahan tampilan (berbalik) dipelajari, bukan dianggap orang lain.
   Begitu berdempetan dengan orang lain, kepercayaan hilang dan tubuh harus cocok dengan galeri.
 - kohort: embedding orang-orang lain yang terlihat saat target terkunci disimpan; kandidat harus lebih mirip
   target daripada kohort. Track yang pernah muncul bersama target (tepercaya) di-blacklist sebagai bukan target.
 - re-lock lewat tubuh bersifat "belum terverifikasi" (verified=False) sampai wajah cocok terlihat.
"""
import time
from collections import deque

import numpy as np

from .clothing import clothing_similarity
from .perception import Person, iou

IDLE, DETECTED, APPROACHING, LOCKED, LOST_SHORT, SEARCHING = (
    "IDLE", "DETECTED", "APPROACHING", "LOCKED", "LOST_SHORT", "SEARCHING")


def _touch(a, b):
    """True jika dua bbox bersentuhan/tumpang tindih (sedikit saja)."""
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


class Tracker:
    def __init__(self, cfg, on_event=print):
        self.z, self.l = cfg["zones"], cfg["lock"]
        self.on_event = on_event
        self.face_profile = deque(maxlen=self.l["profile_samples"])
        self.body_profile = deque(maxlen=self.l["body_profile_samples"])
        self.cloth_profile = deque(maxlen=self.l["body_profile_samples"])
        self.negatives = deque(maxlen=self.l["negative_samples"])     # (embedding, pakaian) orang lain (kohort)
        self.last_box = None
        self.last_distance = None
        self.lock_id = 0          # naik setiap ada pengguna baru terkunci (bukan saat re-lock orang yang sama)
        self.robot_busy = None    # True/False dari robot; None = tidak diketahui (jangan mengunci/melepas)
        self.last_busy, self.busy_rise, self._prev_busy = None, None, False
        self.lock_since = None
        self.fs_hist = deque(maxlen=30)          # (waktu, skor wajah target) terbaru
        self.other_face = (0.0, None)            # (waktu, skor wajah tertinggi orang LAIN vs profil target): data untuk menyetel ambang
        self._now = 0.0
        # sapaan (independen dari kunci; tidak ikut di-reset saat kunci dilepas)
        self.engaged, self.engage_id, self.engage_count = False, None, 0
        self.engage_since, self.engage_last = None, 0.0     # mulai & terakhir terlihat menatap (untuk syarat menatap LAMA)
        self.engage_seen, self.engage_dist, self.engaged_off_since = 0.0, None, -1e9
        self.visit_id = 0
        self.reset()

    def reset(self):
        self.state = IDLE
        self.target_id = None
        self.face_profile.clear()
        self.body_profile.clear()
        self.cloth_profile.clear()
        self.negatives.clear()
        self.not_target_ids = set()
        self.last_neg = {}
        self.trusted = False
        self.verified = False
        self.can_body_reverify = False           # True hanya setelah GAP/berdempetan pada track yang sama (bukan setelah re-lock via tubuh)
        self._was_touching = False
        self.switch_id, self.switch_count = None, 0   # kandidat pemindahan kunci (ID pelacak tertukar)
        self.pending, self.pending_id = [], None
        self.cand_id, self.cand_kind, self.cand_count = None, None, 0
        self.mismatch = {"face": 0, "body": 0}
        self.last_seen = 0.0
        self.last_add = {"face": 0.0, "body": 0.0}
        self.prev_dist = {}

    # ---------- util ----------
    def _emit(self, name, **kw):
        self.on_event({"event": name, "state": self.state, "target": self.target_id, **kw})

    @staticmethod
    def _best(emb, gallery):
        return max(float(np.dot(emb, g)) for g in gallery)

    def _fuse(self, emb_sim, cloth_sim):
        """Skor tubuh gabungan OSNet + pakaian; pakaian yang jelas beda menekan skor (veto)."""
        if emb_sim is None:
            return None
        if cloth_sim is None:
            return emb_sim
        w = self.l["body_embed_weight"]
        fused = w * emb_sim + (1 - w) * cloth_sim
        return min(fused, cloth_sim) if cloth_sim < self.l["clothing_veto"] else fused

    def cloth_score(self, p: Person):
        if not self.cloth_profile or p.clothing is None:
            return None
        sims = [clothing_similarity(p.clothing, c) for c in self.cloth_profile]
        sims = [x for x in sims if x is not None]
        return max(sims) if sims else None

    def scores(self, p: Person):
        """(skor wajah | None, skor tubuh gabungan | None) terhadap profil target."""
        fs = self._best(p.face_emb, self.face_profile) if (self.face_profile and p.face_emb is not None) else None
        os_ = (self._best(p.body_emb, self.body_profile)
               if (self.l["body_reid"] and self.body_profile and p.body_emb is not None) else None)
        return fs, self._fuse(os_, self.cloth_score(p))

    def _neg_score(self, p: Person):
        """Kemiripan tertinggi kandidat dengan orang-orang lain yang pernah terlihat (kohort)."""
        best = -1.0
        for emb, cl in self.negatives:
            cs = clothing_similarity(p.clothing, cl) if (p.clothing is not None and cl is not None) else None
            best = max(best, self._fuse(float(np.dot(p.body_emb, emb)), cs))
        return best

    def face_score(self):
        """Skor wajah target terbaik dalam 1,5 dtk terakhir (None = wajah belum terlihat/tidak ada profil)."""
        recent = [s for t, s in self.fs_hist if self._now - t <= 1.5]
        return round(max(recent), 3) if recent else None

    def other_face_max(self):
        t, v = self.other_face
        return round(v, 3) if v is not None and self._now - t <= 3.0 else None

    def snapshot(self):
        return {"state": self.state, "target": self.target_id, "box": self.last_box,
                "distance": self.last_distance, "verified": self.verified, "lock_id": self.lock_id,
                "engaged": self.engaged, "visit_id": self.visit_id,
                "face_score": self.face_score(), "other_face_max": self.other_face_max(),
                "engaged_distance": self.engage_dist if self.engaged else None}

    def update(self, people: list[Person], now=None):
        now = time.time() if now is None else now
        self._now = now
        self._track_busy(now)
        self._engage(people, now)                     # sapaan: independen dari kunci
        if self.state in (LOCKED, LOST_SHORT, SEARCHING) and self._release_if_unused(now):
            return self.state
        if self.state in (IDLE, DETECTED, APPROACHING):
            self._pre_lock(people, now)
        elif self.state == LOCKED:
            self._locked(people, now)
        else:
            self._lost(people, now)
        return self.state

    def _track_busy(self, now):
        busy = self.robot_busy is True
        if busy:
            if not self._prev_busy:
                self.busy_rise = now                  # robot mulai dipakai
            self.last_busy = now
        self._prev_busy = busy

    def _engage(self, people, now):
        """Engaged: dekat + menatap + wajah terbaca selama engage_frames. Sekali engaged, TETAP engaged selama orang yang sama
        masih berada dekat robot walau menunduk ke layar; berakhir bila ia pergi/hilang > engage_drop_s.
        Jarak dari WAJAH (andal), bukan dari tubuh terpotong."""
        z, l = self.z, self.l
        live = [p for p in people if not p.coasting]
        # hitungan "menatap lama" HANYA berjalan selama orangnya benar-benar dalam jarak near_m: yang menatap dari jauh tidak disapa,
        # baru disapa setelah mendekat. Batas longgar near_exit_m hanya untuk MEMPERTAHANKAN status sesudah engaged (lihat 'stay').
        cands = [p for p in live if p.face_emb is not None and p.looking and p.distance_m is not None
                 and p.distance_m < z["near_m"]]
        stay = None
        if self.engaged and self.engage_id is not None:      # orang yang tadi engaged masih di sekitar robot?
            stay = next((p for p in live if p.track_id == self.engage_id
                         and (p.distance_m is None or p.distance_m < z["near_exit_m"] + 0.6)), None)
        if cands or stay is not None:
            best = min(cands, key=lambda p: p.distance_m) if cands else stay
            if cands and best.track_id != self.engage_id:
                self.engage_id, self.engage_count, self.engage_since = best.track_id, 0, now
            if cands:
                if self.engage_since is None:
                    self.engage_since = now
                self.engage_count += 1
                self.engage_last = now
            self.engage_seen = now
            if best.distance_m is not None:
                self.engage_dist = best.distance_m
            # sapaan hanya untuk yang menatap LAMA (engage_hold_s), bukan sekadar menoleh sebentar
            if (not self.engaged and self.engage_count >= l["engage_frames"] and self.engage_since is not None
                    and now - self.engage_since >= l["engage_hold_s"]):
                self.engaged = True
                if now - self.engaged_off_since >= l["visit_gap_s"]:      # kunjungan baru -> disapa; jeda singkat = kunjungan sama
                    self.visit_id += 1
                    self._emit("person_engaged", visit=self.visit_id, distance=round(best.distance_m, 2))
        else:
            if now - self.engage_last > l["engage_gap_s"]:      # kedipan deteksi sangat singkat tidak memutus tatapan; lebih lama = mulai ulang
                self.engage_count, self.engage_since = 0, None
            if self.engaged and now - self.engage_seen > l["engage_drop_s"]:
                self.engaged, self.engage_id = False, None
                self.engaged_off_since = now

    def _release_if_unused(self, now):
        """Lepas kunci bila robot tidak dipakai (hanya bila robot MELAPORKAN tidak dipakai; None = tidak tahu)."""
        if self.robot_busy is not False:
            return False
        ref = max(t for t in (self.lock_since, self.last_busy, 0.0) if t is not None)
        if self.state == LOCKED:
            if now - ref >= self.l["idle_release_s"]:
                self._release("tidak_dipakai")
                return True
        elif now - self.last_seen >= self.l["lost_release_s"] and now - ref >= self.l["lost_release_s"]:
            self._release("hilang_tidak_dipakai")
            return True
        return False

    def _release(self, reason):
        old = self.target_id
        self.reset()
        self._emit("lock_released", reason=reason, released=old)

    # ---------- sebelum terkunci ----------
    def _pre_lock(self, people, now):
        live = [p for p in people if not p.coasting]
        cands = [p for p in live if p.distance_m is not None]
        # diagnostik (DETECTED/APPROACHING): tidak memengaruhi sapaan maupun kunci
        if not people or not cands:
            if self.state != IDLE and not people:
                self.state = IDLE
                self._emit("person_lost_before_lock")
        else:
            best = min(cands, key=lambda p: p.distance_m)
            prev = self.prev_dist.get(best.track_id)
            self.prev_dist = {p.track_id: p.distance_m for p in cands}
            if self.state == IDLE:
                self.state = DETECTED
                self._emit("person_detected", distance=round(best.distance_m, 2))
            if (self.state == DETECTED and prev is not None
                    and prev - best.distance_m > self.z["approach_delta_m"]):
                self.state = APPROACHING
                self._emit("person_approaching", distance=round(best.distance_m, 2))

        # penyangga identitas: orang berwajah terdekat yang cukup dekat (bahan galeri bila nanti dikunci)
        near_face = [p for p in live if p.face_emb is not None and p.distance_m is not None
                     and p.distance_m <= self.z["lock_max_m"]]
        if near_face:
            pb = min(near_face, key=lambda p: p.distance_m)
            if pb.track_id != self.pending_id:
                self.pending, self.pending_id = [], pb.track_id
            if pb.looking:                      # hanya wajah menatap (yaw & pitch kecil) yang layak jadi acuan identitas
                self.pending.append((pb.face_emb, pb.body_emb, pb.clothing))
                del self.pending[:-self.l["profile_samples"]]
        else:
            self.pending, self.pending_id = [], None

        # kunci HANYA saat robot dipakai
        if self._can_lock(now):
            cand = self._lock_candidate(live)
            if cand is not None:
                self._lock(cand, now)

    def _can_lock(self, now):
        return (self.robot_busy is True and self.busy_rise is not None
                and now - self.busy_rise <= self.l["lock_window_s"])

    def _lock_candidate(self, live):
        """Pemakai robot = orang terdekat (dalam lock_max_m) yang punya ciri wajah/tubuh; yang menatap didahulukan."""
        c = [p for p in live if p.distance_m is not None and p.distance_m <= self.z["lock_max_m"]
             and (p.face_emb is not None or p.body_emb is not None)]
        return min(c, key=lambda p: (0 if p.looking else 1, p.distance_m)) if c else None

    def _lock(self, p, now):
        self.face_profile.clear(), self.body_profile.clear(), self.cloth_profile.clear(), self.negatives.clear()
        self.not_target_ids, self.last_neg = set(), {}
        items = self.pending if self.pending_id == p.track_id and self.pending else [(p.face_emb, p.body_emb, p.clothing)]
        if p.face_emb is not None and not p.looking:
            # wajah saat ini miring/menunduk: jangan jadikan acuan identitas bila tidak ada sampel menatap yang lebih baik
            items = [it for it in items if it[0] is not p.face_emb] or [(None, p.body_emb, p.clothing)]
        for fe, be, cl in items:
            if fe is not None:
                self.face_profile.append(fe)
            if be is not None:
                self.body_profile.append(be)
            if cl is not None:
                self.cloth_profile.append(cl)
        self.pending, self.pending_id = [], None
        self.target_id = p.track_id
        self.mismatch = {"face": 0, "body": 0}
        self.verified = True          # pengguna = orang yang MEMAKAI robot (menyentuh/menekan tujuan); gap/mismatch nanti bisa mencabutnya
        self.trusted = True
        self.can_body_reverify = True
        self.switch_id, self.switch_count = None, 0
        self.fs_hist.clear()
        self.lock_since = now
        self.lock_id += 1
        self._mark_seen(p, now)
        self.state = LOCKED
        self._emit("person_locked", distance=None if p.distance_m is None else round(p.distance_m, 2),
                   verified=self.verified)

    def _mark_seen(self, p, now):
        self.last_seen, self.last_box = now, p.box
        if p.distance_m is not None:
            self.last_distance = p.distance_m

    # ---------- terkunci ----------
    def _locked(self, people, now):
        p = next((q for q in people if q.track_id == self.target_id), None)
        if p is None:
            self.state = LOST_SHORT
            self._emit("target_lost", reason="track_gone", last_box=self.last_box)
            return
        others = [q for q in people if q is not p]
        if p.gap >= self.l["gap_untrust_frames"]:
            # track tersambung lagi setelah sempat hilang: bisa saja orang lain yang masuk ke posisi yang sama dan mewarisi ID.
            # Identitas harus dibuktikan ulang (wajah cocok, atau tubuh sangat mirip); sebelum itu tidak dianggap pengikut.
            self.trusted = self.verified = False
            self.can_body_reverify = True
            self.mismatch = {"face": 0, "body": 0}
            self._emit("target_gap", gap=p.gap)
        if self.face_profile:
            sc = [self._best(q.face_emb, self.face_profile) for q in others if q.face_emb is not None]
            if sc:
                self.other_face = (now, max(sc))
        touching = [q for q in others if iou(p.box, q.box) >= self.l["overlap_iou"]]
        if touching:
            # berdempetan: ID bisa tertukar. Kepercayaan DAN verifikasi dicabut; identitas harus dibuktikan lagi setelah berpisah
            # (wajah >= face_reverify, atau tubuh+pakaian >= body_reverify). Selama berdempetan bukti tidak dihitung.
            if not self._was_touching:
                self._emit("target_overlap", with_id=touching[0].track_id)
            self.trusted = self.verified = False
            self.can_body_reverify = True
            for q in touching:
                self.not_target_ids.discard(q.track_id)     # identitas yang bersentuhan jadi ambigu
        elif self.trusted:
            self._learn_others(others, now)
        self._was_touching = bool(touching)
        touching_now = bool(touching)
        isolated = not any(iou(p.box, q.box) >= 0.1 for q in others)

        fs, bs = self.scores(p)
        # pengenalan di antara SEMUA orang yang terlihat (wajah, tubuh, pakaian atasan+celana): skor tiap orang terhadap profil pengguna
        osc = [(q,) + self.scores(q) for q in others if not q.coasting]
        max_o_fs = max((f for _, f, _ in osc if f is not None), default=0.0)
        max_o_bs = max((b for _, _, b in osc if b is not None), default=0.0)
        if self._maybe_switch(p, fs, bs, osc, now):
            return
        if fs is not None:
            self.fs_hist.append((now, fs))
            # wajah terlihat: wajah menentukan
            self.mismatch["body"] = 0
            if fs < self.l["face_mismatch"]:
                # sidik wajah hanya sah sebagai BUKTI "bukan target" bila kualitasnya baik: cukup frontal (yaw & pitch),
                # kepala tidak terpotong tepi atas bingkai (pengguna yang menunduk ke tablet dalam jarak <0,7 m).
                good = (abs(p.yaw) <= self.l["verify_max_yaw_deg"] and abs(p.pitch) <= self.l["verify_max_pitch_deg"]
                        and p.box[1] > 4)
                if good:
                    self.mismatch["face"] += 1
                    # track yang tepercaya & satu-satunya orang di bingkai hampir mustahil tertukar: butuh bukti jauh lebih banyak
                    need = self.l["verify_frames"] * (self.l["verify_trusted_factor"] if self.trusted and not others else 1)
                    if self.mismatch["face"] >= need:
                        self._lose("identity_mismatch_face")
                        return
                self._mark_seen(p, now)     # target masih terlihat walau sidiknya belum meyakinkan
                return
            self.mismatch["face"] = 0
            # sudah terverifikasi: ambang biasa; sedang tak terverifikasi (habis berdempetan/gap): ambang pembuktian ulang yang lebih ketat
            need = self.l["face_accept"] if self.verified else self.l["face_reverify"]
            # pengguna harus JELAS lebih cocok daripada semua orang lain yang terlihat (margin), dan bukan sedang bertumpuk berat
            if fs >= need and not touching_now and fs - max_o_fs >= self.l["verify_margin"]:
                self.trusted = True
                if not self.verified:
                    self.verified = True
                    self._emit("target_verified", score=round(fs, 2), how="face")
            if fs >= 0.5:
                self._add("face", p.face_emb, self.face_profile, now)
                if p.body_emb is not None and isolated:
                    self._add_body(p, now)   # belajar tampak depan
        elif bs is not None:
            # wajah tidak terlihat (membelakangi): andalkan kepercayaan track + tubuh
            if self.trusted:
                self.mismatch["body"] = 0
                # pelajari sudut baru (mis. tampak belakang) HANYA bila pakaiannya konsisten dengan pengguna: orang yang berbalik tetap
                # berbaju sama, sedangkan orang lain yang memegang track ini berbaju beda. Tanpa ini galeri tercemar & orang lain
                # ikut "dikenali sebagai pengguna". Pakaian tak terbaca (None) = perilaku lama (boleh belajar).
                cs = self.cloth_score(p)
                if isolated and (cs is None or cs >= self.l["learn_cloth_min"]):
                    self._add_body(p, now)
            elif (self.can_body_reverify and not touching_now and bs >= self.l["body_reverify"]
                  and bs - max_o_bs >= self.l["verify_body_margin"]):   # tanpa wajah: tubuh+pakaian SANGAT mirip & jelas beda dari orang lain
                self.mismatch["body"] = 0              # (bukti tubuh lebih lemah dari wajah: TIDAK menaikkan 'trusted')
                if not self.verified:
                    self.verified = True
                    self._emit("target_verified", score=round(bs, 2), how="body")
                if isolated:
                    self._add_body(p, now)
            elif bs < self.l["body_mismatch"]:
                self.mismatch["body"] += 1
                if self.mismatch["body"] >= self.l["body_verify_frames"]:
                    self._lose("identity_mismatch_body")
                return
        self._mark_seen(p, now)

    def _maybe_switch(self, p, fs, bs, osc, now):
        """ID pelacak tertukar (mis. dua orang bersilangan): identitas pengguna ternyata ada pada track orang lain.
        Pindahkan kunci ke track itu bila ia JELAS lebih cocok selama beberapa frame (wajah, atau tubuh+pakaian bila tanpa wajah)."""
        l = self.l
        cand = None
        faced = sorted(((q, f) for q, f, _ in osc if f is not None), key=lambda t: -t[1])
        if faced:
            q, f = faced[0]
            second = faced[1][1] if len(faced) > 1 else 0.0
            mine = fs if fs is not None else 0.0
            if f >= l["switch_face_min"] and f - mine >= l["switch_face_margin"] and f - second >= l["verify_margin"]:
                cand = (q, "face", f)
        if cand is None and (fs is None or fs < l["face_accept"]):
            bodies = sorted(((q, b) for q, f, b in osc if b is not None and f is None), key=lambda t: -t[1])
            if bodies:
                q, b = bodies[0]
                second = bodies[1][1] if len(bodies) > 1 else 0.0
                mine = bs if bs is not None else 0.0
                if (b >= l["switch_body_min"] and b - mine >= l["switch_body_margin"]
                        and b - second >= l["verify_body_margin"]):
                    cand = (q, "body", b)
        if cand is None:
            self.switch_id, self.switch_count = None, 0
            return False
        q, kind, score = cand
        if q.track_id != self.switch_id:
            self.switch_id, self.switch_count = q.track_id, 0
        self.switch_count += 1
        if self.switch_count < l["switch_frames"]:
            return False
        old = self.target_id
        self.target_id = q.track_id
        self.mismatch = {"face": 0, "body": 0}
        self.verified, self.trusted, self.can_body_reverify = True, False, True
        self.switch_id, self.switch_count = None, 0
        self.fs_hist.clear()
        if kind == "face":
            self.fs_hist.append((now, score))
        self._mark_seen(q, now)
        self._emit("target_switched", from_id=old, to_id=q.track_id, how=kind, score=round(score, 2))
        return True

    def _learn_others(self, others, now):
        """Orang lain yang terlihat bersama target (track tepercaya) = bukan target. Simpan sebagai kohort."""
        for q in others:
            self.not_target_ids.add(q.track_id)
            if q.body_emb is not None and now - self.last_neg.get(q.track_id, 0.0) >= self.l["negative_interval_s"]:
                self.negatives.append((q.body_emb, q.clothing))
                self.last_neg[q.track_id] = now

    def _lose(self, reason):
        self.state = LOST_SHORT
        self.mismatch = {"face": 0, "body": 0}
        self.trusted = False
        self._emit("target_lost", reason=reason, last_box=self.last_box)

    def _add_body(self, p, now):
        if now - self.last_add["body"] >= self.l["body_add_interval_s"]:
            self.body_profile.append(p.body_emb)
            if p.clothing is not None:
                self.cloth_profile.append(p.clothing)
            self.last_add["body"] = now

    def _add(self, kind, emb, gallery, now):
        if now - self.last_add[kind] >= (self.l["profile_add_interval_s"] if kind == "face"
                                         else self.l["body_add_interval_s"]):
            gallery.append(emb)
            self.last_add[kind] = now

    # ---------- hilang / mencari ----------
    def _lost(self, people, now):
        gone = now - self.last_seen
        # robot mulai dipakai LAGI sesudah target lama hilang: itu pengguna baru; kunci lama diganti
        if self._can_lock(now) and self.busy_rise > self.last_seen:
            cand = self._lock_candidate([p for p in people if not p.coasting])
            if cand is not None:
                self.reset()
                self._lock(cand, now)
                return
        # Selama robot masih DIPAKAI (mengantar/menunggu pengguna yang tertinggal) pelacak TIDAK boleh menyerah di give_up_s:
        # robot menunggu sampai ~45 dtk dan pengguna yang kembali (mungkin di antara banyak orang) harus tetap bisa dikenali.
        limit = self.l["give_up_busy_s"] if self.robot_busy is True else self.l["give_up_s"]
        if gone > limit:
            self.reset()
            self._emit("give_up")
            return
        if self.state == LOST_SHORT and gone > self.l["lost_short_s"]:
            self.state = SEARCHING
            self._emit("searching", last_box=self.last_box)

        faces, bodies = [], []
        for p in people:
            if p.track_id in self.not_target_ids:
                continue                        # pernah terlihat bersama target: pasti bukan target
            fs, bs = self.scores(p)
            if fs is not None:
                if fs >= self.l["face_mismatch"]:      # di bawah itu = pasti orang lain (veto)
                    faces.append((fs, p))
            elif bs is not None:
                neg = self._neg_score(p) if self.negatives else -1.0
                if bs - neg >= self.l["body_neg_margin"]:   # harus lebih mirip target daripada kohort
                    bodies.append((bs, p))
        pick = None
        if faces:
            faces.sort(key=lambda t: -t[0])
            s1, best = faces[0]
            s2 = faces[1][0] if len(faces) > 1 else 0.0
            if s1 >= self.l["face_accept"] and s1 - s2 >= self.l["face_margin"]:
                pick = ("face", s1, best, self.l["face_confirm_frames"])
        if pick is None and bodies and self.l["body_reid"]:
            bodies.sort(key=lambda t: -t[0])
            s1, best = bodies[0]
            s2 = bodies[1][0] if len(bodies) > 1 else 0.0
            if s1 >= self.l["body_accept"] and s1 - s2 >= self.l["body_margin"]:
                pick = ("body", s1, best, self.l["body_confirm_frames"])

        if pick is None:
            self.cand_id, self.cand_kind, self.cand_count = None, None, 0
            return
        kind, score, best, need = pick
        if best.track_id == self.cand_id and kind == self.cand_kind:
            self.cand_count += 1
        else:
            self.cand_id, self.cand_kind, self.cand_count = best.track_id, kind, 1
        if self.cand_count >= need:
            self.target_id = best.track_id
            self.mismatch = {"face": 0, "body": 0}
            self.lock_since = now
            self.fs_hist.clear()
            if kind == "face":
                self.fs_hist.append((now, score))
            self.can_body_reverify = False            # re-lock via tubuh: baru terverifikasi bila WAJAH cocok terlihat
            # re-lock via tubuh: belum terverifikasi sampai wajah cocok; via wajah skor 0,40-0,50: terkunci tetapi BELUM terverifikasi
            self.trusted = self.verified = kind == "face" and score >= self.l["face_reverify"]
            self._mark_seen(best, now)
            self.cand_id, self.cand_kind, self.cand_count = None, None, 0
            self.state = LOCKED
            self._emit("target_reacquired", how=kind, score=round(score, 2), gone_s=round(gone, 1),
                       verified=self.verified)
