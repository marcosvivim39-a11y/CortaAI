from __future__ import annotations

import statistics
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import subprocess


@dataclass
class ReframeDecision:
    mode: str  # "crop" or "blur"
    center_x: float | None = None
    confidence: float = 0.0
    reason: str = ""
    width: int = 0
    height: int = 0


def _even(value: float) -> int:
    n = max(2, int(round(value)))
    return n if n % 2 == 0 else n - 1


def analyze_vertical_reframe(
    video_path: str | Path,
    start: float,
    end: float,
    sample_interval: float = 0.55,
) -> ReframeDecision:
    """Escolhe um enquadramento vertical seguro para um corte.

    - uma pessoa / grupo compacto -> crop 9:16 centrado nos rostos;
    - nenhum rosto confiavel ou pessoas muito afastadas -> fundo desfocado.

    CORTAAI_FAST_REFRAME_V3:
    FFmpeg faz a amostragem temporal e entrega somente frames reduzidos
    ao detector facial. O arquivo final continua usando a fonte original.
    """
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return ReframeDecision("blur", reason="video_nao_abriu")

    try:
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    finally:
        cap.release()

    if width <= 0 or height <= 0:
        return ReframeDecision(
            "blur",
            reason="dimensoes_invalidas",
            width=width,
            height=height,
        )

    # Fonte vertical ou quase vertical: nao faz crop agressivo.
    if (width / max(1, height)) <= 0.72:
        return ReframeDecision(
            "blur",
            reason="fonte_ja_vertical",
            width=width,
            height=height,
        )

    cascade_path = (
        cv2.data.haarcascades
        + "haarcascade_frontalface_default.xml"
    )

    detector = cv2.CascadeClassifier(cascade_path)

    if detector.empty():
        return ReframeDecision(
            "blur",
            reason="detector_indisponivel",
            width=width,
            height=height,
        )

    start = max(0.0, float(start or 0.0))
    end = max(start + 0.25, float(end or start + 0.25))
    interval = max(0.30, float(sample_interval or 0.55))

    duration = max(0.25, end - start)
    crop_width = height * 9.0 / 16.0

    detect_scale = min(
        1.0,
        720.0 / max(1.0, float(width)),
    )

    sample_width = max(
        2,
        int(width * detect_scale),
    )

    sample_height = max(
        2,
        int(height * detect_scale),
    )

    sample_fps = 1.0 / interval

    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel", "error",
        "-ss", f"{start:.3f}",
        "-i", str(video_path),
        "-t", f"{duration:.3f}",
        "-vf",
        (
            f"fps={sample_fps:.8f},"
            f"scale={sample_width}:{sample_height}"
        ),
        "-pix_fmt", "bgr24",
        "-f", "rawvideo",
        "pipe:1",
    ]

    frame_bytes = sample_width * sample_height * 3

    centers: list[float] = []
    group_spans: list[float] = []
    samples = 0

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    stderr_text = ""

    try:
        while True:
            raw = proc.stdout.read(frame_bytes)

            if len(raw) < frame_bytes:
                break

            frame = np.frombuffer(
                raw,
                dtype=np.uint8,
            ).reshape(
                (sample_height, sample_width, 3)
            )

            samples += 1

            gray = cv2.cvtColor(
                frame,
                cv2.COLOR_BGR2GRAY,
            )

            gray = cv2.equalizeHist(gray)

            min_face = max(
                28,
                int(min(gray.shape[:2]) * 0.055),
            )

            faces = detector.detectMultiScale(
                gray,
                scaleFactor=1.10,
                minNeighbors=5,
                minSize=(min_face, min_face),
            )

            if len(faces) == 0:
                continue

            inv = 1.0 / detect_scale

            boxes = [
                (
                    float(x) * inv,
                    float(y) * inv,
                    float(w) * inv,
                    float(h) * inv,
                )
                for (x, y, w, h) in faces
            ]

            max_area = max(
                w * h
                for _, _, w, h in boxes
            )

            boxes = [
                box
                for box in boxes
                if (box[2] * box[3])
                >= max_area * 0.28
            ]

            left = min(
                x
                for x, _, _, _ in boxes
            )

            right = max(
                x + w
                for x, _, w, _ in boxes
            )

            group_span = right - left
            center = (left + right) / 2.0

            centers.append(center)
            group_spans.append(group_span)

    finally:
        if proc.stdout:
            proc.stdout.close()

        if proc.stderr:
            stderr_text = proc.stderr.read().decode(
                "utf-8",
                errors="replace",
            )

        return_code = proc.wait()

    if return_code != 0:
        print(
            "[smart-reframe] FFmpeg sampler falhou: "
            + stderr_text[-1000:],
            flush=True,
        )

        return ReframeDecision(
            "blur",
            reason="sampler_ffmpeg_falhou",
            width=width,
            height=height,
        )

    if not centers:
        return ReframeDecision(
            "blur",
            reason="nenhum_rosto",
            width=width,
            height=height,
        )

    confidence = len(centers) / max(1, samples)
    median_span = statistics.median(group_spans)

    if median_span > crop_width * 0.82:
        return ReframeDecision(
            "blur",
            confidence=confidence,
            reason="grupo_largo",
            width=width,
            height=height,
        )

    min_hits = 2 if samples >= 2 else 1

    if (
        len(centers) < min_hits
        or confidence < 0.18
    ):
        return ReframeDecision(
            "blur",
            confidence=confidence,
            reason="deteccao_instavel",
            width=width,
            height=height,
        )

    center_x = float(statistics.median(centers))

    half = crop_width / 2.0

    center_x = max(
        half,
        min(width - half, center_x),
    )

    return ReframeDecision(
        "crop",
        center_x=center_x,
        confidence=confidence,
        reason="rostos_detectados",
        width=width,
        height=height,
    )


def vertical_crop_filter(decision: ReframeDecision) -> str:
    width = max(2, int(decision.width))
    height = max(2, int(decision.height))
    crop_w = _even(min(width, height * 9.0 / 16.0))
    crop_h = _even(height)
    center_x = float(decision.center_x if decision.center_x is not None else width / 2.0)
    x = _even(max(0.0, min(width - crop_w, center_x - crop_w / 2.0)))
    return f"crop={crop_w}:{crop_h}:{x}:0,scale=1080:1920"


def vertical_blur_filter(subtitle_filter: str | None = None) -> tuple[str, str]:
    """Retorna (filter_complex, video_map)."""
    chain = (
        "[0:v]split=2[bg][fg];"
        "[bg]scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,gblur=sigma=28[bg2];"
        "[fg]scale=1080:1920:force_original_aspect_ratio=decrease[fg2];"
        "[bg2][fg2]overlay=(W-w)/2:(H-h)/2[base]"
    )
    if subtitle_filter:
        chain += f";[base]{subtitle_filter}[vout]"
        return chain, "[vout]"
    return chain, "[base]"
