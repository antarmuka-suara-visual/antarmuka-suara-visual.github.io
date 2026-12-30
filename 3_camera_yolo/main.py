"""Tampilan kamera pemandu dengan overlay (kotak, ID, jarak, tatapan, status kunci).
  python main.py [--no-gui] [--local] [--config config.yaml]
Secara bawaan memakai video dari robot (config robot.mode=remote); --local = kamera komputer ini.
Tombol: q keluar, r reset kunci (hanya untuk tampilan ini; tidak memengaruhi robot)."""
import argparse
import json
import os

import yaml

for _d in ("/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/dejavu"):   # bungkam peringatan font Qt milik OpenCV
    if os.path.isdir(_d):
        os.environ.setdefault("QT_QPA_FONTDIR", _d)
        break

import cv2  # noqa: E402

from guide.robothost import resolve
from guide.runner import GuideRunner

COLORS = {"IDLE": (150, 150, 150), "DETECTED": (0, 200, 255), "APPROACHING": (0, 165, 255),
          "LOCKED": (0, 255, 0), "LOST_SHORT": (0, 0, 255), "SEARCHING": (255, 0, 255)}


def draw(frame, runner, people, state):
    t = runner.tracker
    for p in people:
        is_t = p.track_id == t.target_id and state == "LOCKED"
        col = (0, 255, 0) if is_t else (200, 200, 200)
        x1, y1, x2, y2 = p.box
        cv2.rectangle(frame, (x1, y1), (x2, y2), col, 3 if is_t else 1)
        d = f"{p.distance_m:.1f}m" if p.distance_m else "?"
        txt = (f"#{p.track_id} {d} {'LIHAT' if p.looking else ''} "
               f"{'W' if p.face_emb is not None else ''}{'B' if p.body_emb is not None else ''}")
        cv2.putText(frame, txt, (x1, max(y1 - 6, 14)), cv2.FONT_HERSHEY_SIMPLEX, 0.55, col, 2)
        if (is_t or state in ("LOST_SHORT", "SEARCHING")) and t.face_profile:
            fs, bs = t.scores(p)
            cs = t.cloth_score(p)
            m = " ".join(x for x in (f"wajah {fs:.2f}" if fs is not None else "",
                                     f"tubuh {bs:.2f}" if bs is not None else "",
                                     f"baju {cs:.2f}" if cs is not None else "") if x)
            if m:
                cv2.putText(frame, m, (x1, min(y2 + 18, frame.shape[0] - 6)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.55, col, 2)
    if state in ("LOST_SHORT", "SEARCHING") and t.last_box:
        x1, y1, x2, y2 = t.last_box
        cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 0, 255), 1)
    cv2.putText(frame, f"{state}  target={t.target_id}  {runner.fps:.0f}fps", (10, 28),
                cv2.FONT_HERSHEY_SIMPLEX, 0.8, COLORS[state], 2)
    busy = {True: "DIPAKAI", False: "tidak dipakai", None: "?"}[t.robot_busy]
    cv2.putText(frame, f"{'ENGAGED ' if t.engaged else ''}kunjungan={t.visit_id}  robot: {busy}", (10, 56),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--no-gui", action="store_true")
    ap.add_argument("--local", action="store_true", help="pakai kamera di komputer ini, bukan video dari robot")
    args = ap.parse_args()
    cfg = yaml.safe_load(open(args.config))
    rb = cfg.get("robot", {})
    if rb.get("mode") == "remote" and not args.local and not cfg["camera"].get("url"):
        host = resolve(rb.get("host", "auto"), rb.get("stream_port", 8767), rb.get("presence_port", 8766))
        cfg["camera"]["url"] = f"http://{host}:{rb.get('stream_port', 8767)}/stream"
        print(f"video dari robot: {cfg['camera']['url']}", flush=True)
    runner = GuideRunner(cfg, on_event=lambda e: print(json.dumps(e, default=str), flush=True))
    try:
        while True:
            out = runner.step()
            if out is None:
                continue
            if args.no_gui:
                continue
            frame, people, state = out
            draw(frame, runner, people, state)
            cv2.imshow("kamera pemandu", frame)
            k = cv2.waitKey(1) & 0xFF
            if k == ord("q"):
                break
            if k == ord("r"):
                runner.tracker.reset()
    except KeyboardInterrupt:
        pass
    finally:
        runner.close()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
