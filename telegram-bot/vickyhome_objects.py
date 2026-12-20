#!/usr/bin/env python3
"""vickyhome_objects - optional object/animal tagging for the security camera.

Uses OpenCV's dnn module (no new dependencies) with either model family:
  * MobileNet-SSD (Caffe: deploy.prototxt + .caffemodel) - 20 classes, Apache-2.0
  * YOLO (ONNX: .onnx, e.g. yolov8n) - 80 COCO classes

The model files are NOT bundled - point SECURITY_OBJECT_MODEL (and
SECURITY_OBJECT_WEIGHTS for the Caffe weights) at them.

Only the motion path runs the detector (not the 24/7 CCTV segments), and the
pure parsing helpers below are unit-tested without a model.
"""

import os
import sys

COCO_LABELS = [
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck", "boat",
    "traffic light", "fire hydrant", "stop sign", "parking meter", "bench", "bird", "cat",
    "dog", "horse", "sheep", "cow", "elephant", "bear", "zebra", "giraffe", "backpack",
    "umbrella", "handbag", "tie", "suitcase", "frisbee", "skis", "snowboard", "sports ball",
    "kite", "baseball bat", "baseball glove", "skateboard", "surfboard", "tennis racket",
    "bottle", "wine glass", "cup", "fork", "knife", "spoon", "bowl", "banana", "apple",
    "sandwich", "orange", "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair",
    "couch", "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse",
    "remote", "keyboard", "cell phone", "microwave", "oven", "toaster", "sink", "refrigerator",
    "book", "clock", "vase", "scissors", "teddy bear", "hair drier", "toothbrush",
]

VOC_LABELS = [
    "background", "aeroplane", "bicycle", "bird", "boat", "bottle", "bus", "car", "cat",
    "chair", "cow", "diningtable", "dog", "horse", "motorbike", "person", "pottedplant",
    "sheep", "sofa", "train", "tvmonitor",
]


def _iou(box_a, box_b):
    """Pure: intersection-over-union of (x1, y1, x2, y2) boxes."""
    ax1, ay1, ax2, ay2 = box_a
    bx1, by1, bx2, by2 = box_b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    union = (ax2 - ax1) * (ay2 - ay1) + (bx2 - bx1) * (by2 - by1) - inter
    return inter / union if union > 0 else 0.0


def _nms(boxes, scores, iou_threshold=0.45):
    """Pure: greedy non-maximum suppression. Returns kept indices, strongest first."""
    order = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
    keep = []
    while order:
        i = order.pop(0)
        keep.append(i)
        order = [j for j in order if _iou(boxes[i], boxes[j]) < iou_threshold]
    return keep


def parse_ssd_output(output, conf_threshold=0.35, labels=None):
    """MobileNet-SSD output (1, 1, N, 7) -> [(label, conf, (x1, y1, x2, y2))] normalized, NMSed."""
    labels = labels or VOC_LABELS
    boxes, scores, names = [], [], []
    try:
        rows = output[0][0]
    except (IndexError, TypeError):
        return []
    for row in rows:
        try:
            cls, conf = int(row[1]), float(row[2])
        except (IndexError, TypeError, ValueError):
            continue
        if conf < conf_threshold or cls <= 0 or cls >= len(labels):
            continue
        boxes.append((float(row[3]), float(row[4]), float(row[5]), float(row[6])))
        scores.append(conf)
        names.append(labels[cls])
    keep = _nms(boxes, scores)
    return [(names[i], scores[i], boxes[i]) for i in keep]


def parse_yolo_output(output, conf_threshold=0.35, labels=None):
    """YOLO ONNX output (1, 4+classes, N) -> [(label, conf, (x1, y1, x2, y2))] in input pixels."""
    labels = labels or COCO_LABELS
    try:
        preds = output[0]
        n_cols = len(preds[0])
    except (IndexError, TypeError):
        return []
    boxes, scores, names = [], [], []
    for i in range(n_cols):
        try:
            cx, cy, w, h = float(preds[0][i]), float(preds[1][i]), float(preds[2][i]), float(preds[3][i])
        except (IndexError, TypeError, ValueError):
            continue
        best_c, best_s = -1, 0.0
        for c in range(len(labels)):
            try:
                s = float(preds[4 + c][i])
            except (IndexError, TypeError, ValueError):
                break
            if s > best_s:
                best_s, best_c = s, c
        if best_s < conf_threshold or best_c < 0:
            continue
        boxes.append((cx - w / 2.0, cy - h / 2.0, cx + w / 2.0, cy + h / 2.0))
        scores.append(best_s)
        names.append(labels[best_c] if best_c < len(labels) else f"class{best_c}")
    keep = _nms(boxes, scores)
    return [(names[i], scores[i], boxes[i]) for i in keep]


def filter_classes(detections, allowed=()):
    """Pure: keep only the allowed class names (empty list = keep all)."""
    names = {str(a).strip().lower() for a in (allowed or []) if str(a).strip()}
    if not names:
        return list(detections)
    return [d for d in detections if str(d[0]).lower() in names]


class ObjectDetector:
    """Thin wrapper around a cv2.dnn net for one frame at a time."""

    def __init__(self, net, kind, labels, input_size, conf=0.35, classes=()):
        self.net = net
        self.kind = kind
        self.labels = labels
        self.input_size = input_size
        self.conf = conf
        self.classes = tuple(c.lower() for c in classes or ())

    def detect(self, frame):
        """Return [(label, conf, (x1, y1, x2, y2))] in frame coordinates."""
        try:
            import cv2
            import numpy as np
        except Exception:
            return []
        h, w = frame.shape[:2]
        iw, ih = self.input_size
        scale = min(iw / float(w), ih / float(h))
        nw, nh = max(1, int(w * scale)), max(1, int(h * scale))
        resized = cv2.resize(frame, (nw, nh))
        canvas = np.full((ih, iw, 3), 114, dtype=np.uint8)
        px, py = (iw - nw) // 2, (ih - nh) // 2
        canvas[py:py + nh, px:px + nw] = resized

        if self.kind == "ssd":
            blob = cv2.dnn.blobFromImage(canvas, 0.007843, (iw, ih), (127.5, 127.5, 127.5), swapRB=True)
        else:
            blob = cv2.dnn.blobFromImage(canvas, 1.0 / 255.0, (iw, ih), swapRB=True)
        self.net.setInput(blob)
        output = self.net.forward()

        if self.kind == "ssd":
            raw = parse_ssd_output(output, self.conf, self.labels)
            to_frame = lambda b: (b[0] * w, b[1] * h, b[2] * w, b[3] * h)  # noqa: E731
        else:
            raw = parse_yolo_output(output, self.conf, self.labels)
            to_frame = lambda b: ((b[0] - px) / scale, (b[1] - py) / scale, (b[2] - px) / scale, (b[3] - py) / scale)  # noqa: E731

        out = []
        for label, conf, box in filter_classes(raw, self.classes):
            x1, y1, x2, y2 = to_frame(box)
            out.append((label, conf, (int(x1), int(y1), int(x2), int(y2))))
        return out


def load_object_detector(model_path, weights_path="", conf=0.35, classes=()):
    """Build a detector from an ONNX (YOLO) or prototxt+caffemodel (SSD) pair. None if unusable."""
    if not model_path or not os.path.exists(model_path):
        return None
    try:
        import cv2
    except Exception:
        print("[objects] OpenCV is not available - object tagging disabled", file=sys.stderr, flush=True)
        return None
    try:
        ext = os.path.splitext(model_path)[1].lower()
        if ext == ".onnx":
            net = cv2.dnn.readNetFromONNX(model_path)
            return ObjectDetector(net, "yolo", list(COCO_LABELS), (640, 640), conf, classes)
        if ext == ".prototxt" and weights_path and os.path.exists(weights_path):
            net = cv2.dnn.readNetFromCaffe(model_path, weights_path)
            return ObjectDetector(net, "ssd", list(VOC_LABELS), (300, 300), conf, classes)
        print(f"[objects] unsupported model files: {model_path} {weights_path}", file=sys.stderr, flush=True)
    except Exception as e:
        print(f"[objects] model load error: {e}", file=sys.stderr, flush=True)
    return None
