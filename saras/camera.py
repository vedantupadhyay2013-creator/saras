"""
SARAS's eyes: a USB webcam + face recognition.

To keep the Pi cool, the camera is NOT filming all the time. SARAS takes a
single photo only when needed:
  - right after "Hey SARAS" (to see who is talking)
  - when you ask "what do you see?"
  - when you say "remember my face"

Face recognition uses two tiny AI models from OpenCV:
  YuNet  - finds faces in the photo
  SFace  - turns a face into 128 numbers (a "face fingerprint")
Two photos of the same person give similar fingerprints, so SARAS can
recognise people. Fingerprints are saved in data/faces.json on the Pi only;
photos are never saved.
"""
import json
import os
import threading
import time

import numpy as np

from . import config

os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")  # hide harmless OpenCV warnings

MATCH_THRESHOLD = 0.40   # how similar two faces must be (0-1). Higher = stricter.
MAX_SAMPLES = 5          # face fingerprints kept per person


class Camera:
    def __init__(self, index=config.CAMERA_INDEX):
        self.index = index
        self.lock = threading.Lock()

    def capture(self):
        """Take one photo. Returns an OpenCV image (BGR) or None."""
        import cv2
        with self.lock:
            cap = cv2.VideoCapture(self.index, cv2.CAP_V4L2)
            if not cap.isOpened():
                cap = cv2.VideoCapture(self.index)
            if not cap.isOpened():
                print(f"[camera] Can't open webcam {self.index}")
                return None
            try:
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
                frame = None
                # The first frames are often dark while the camera adjusts its
                # brightness, so we take a few and keep the last one.
                deadline = time.time() + 2.0
                for _ in range(6):
                    ok, img = cap.read()
                    if ok:
                        frame = img
                    if time.time() > deadline:
                        break
                return frame
            finally:
                cap.release()


def to_jpeg(frame, quality=80):
    import cv2
    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
    return buf.tobytes() if ok else None


class FaceBook:
    """Remembers faces by name."""

    def __init__(self):
        import cv2
        self.ok = config.FACE_DETECT_MODEL.exists() and config.FACE_RECOGNIZE_MODEL.exists()
        if not self.ok:
            print("[faces] Face models missing (run ./scripts/download_models.sh)")
            return
        self.detector = cv2.FaceDetectorYN.create(str(config.FACE_DETECT_MODEL), "", (320, 320), 0.8)
        self.recognizer = cv2.FaceRecognizerSF.create(str(config.FACE_RECOGNIZE_MODEL), "")
        self.lock = threading.Lock()
        try:
            self.people = json.loads(config.FACES_FILE.read_text())
        except (FileNotFoundError, json.JSONDecodeError):
            self.people = {}

    def _biggest_face(self, frame):
        h, w = frame.shape[:2]
        self.detector.setInputSize((w, h))
        _, faces = self.detector.detect(frame)
        if faces is None or len(faces) == 0:
            return None
        return max(faces, key=lambda f: f[2] * f[3])  # largest = closest person

    def _fingerprint(self, frame):
        face = self._biggest_face(frame)
        if face is None:
            return None
        aligned = self.recognizer.alignCrop(frame, face)
        feature = self.recognizer.feature(aligned).flatten()
        return feature / (np.linalg.norm(feature) + 1e-9)

    def count_faces(self, frame):
        h, w = frame.shape[:2]
        self.detector.setInputSize((w, h))
        _, faces = self.detector.detect(frame)
        return 0 if faces is None else len(faces)

    def identify(self, frame):
        """Returns (name, similarity) for the closest face, ("", 0) if unknown,
        or (None, 0) if no face is visible."""
        if not self.ok or frame is None:
            return None, 0.0
        with self.lock:
            fp = self._fingerprint(frame)
            if fp is None:
                return None, 0.0
            best_name, best = "", 0.0
            for name, samples in self.people.items():
                score = max(float(np.dot(fp, np.array(s))) for s in samples)
                if score > best:
                    best_name, best = name, score
        return (best_name, best) if best >= MATCH_THRESHOLD else ("", best)

    def learn(self, name, frame):
        """Remember the face in `frame` as `name`. Returns True on success."""
        if not self.ok or frame is None or not name.strip():
            return False
        name = name.strip().title()
        with self.lock:
            fp = self._fingerprint(frame)
            if fp is None:
                return False
            samples = self.people.setdefault(name, [])
            samples.append([round(float(x), 5) for x in fp])
            self.people[name] = samples[-MAX_SAMPLES:]
            self._save()
        print(f"[faces] Learned face of {name} ({len(self.people[name])} samples)")
        return True

    def forget(self, name):
        with self.lock:
            for key in list(self.people):
                if key.lower() == name.strip().lower():
                    del self.people[key]
                    self._save()
                    return True
        return False

    def _save(self):
        config.FACES_FILE.parent.mkdir(parents=True, exist_ok=True)
        config.FACES_FILE.write_text(json.dumps(self.people))
