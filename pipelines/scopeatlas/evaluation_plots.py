"""Render calibration diagnostics as self-contained SVG files."""

from __future__ import annotations


def _plot(points, title, x_label, y_label, diagonal=False):
    def x(v):
        return 60 + 340 * v

    def y(v):
        return 350 - 300 * v

    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="440" height="410" viewBox="0 0 440 410">',
        '<rect width="440" height="410" fill="white"/>',
        f'<text x="220" y="25" text-anchor="middle" font-size="17">{title}</text>',
        '<path d="M60 50 V350 H400" fill="none" stroke="#333"/>',
    ]
    for tick in range(6):
        value = tick / 5
        parts.append(
            f'<text x="{x(value):.1f}" y="367" text-anchor="middle" font-size="11">{value:.1f}</text>'
        )
        parts.append(
            f'<text x="52" y="{y(value) + 4:.1f}" text-anchor="end" font-size="11">{value:.1f}</text>'
        )
    if diagonal:
        parts.append(
            '<path d="M60 350 L400 50" stroke="#888" stroke-dasharray="4 4" fill="none"/>'
        )
    if points:
        coords = " ".join(f"{x(a):.2f},{y(b):.2f}" for a, b in points)
        parts.append(
            f'<polyline points="{coords}" fill="none" stroke="#1769aa" stroke-width="2"/>'
        )
        for a, b in points:
            parts.append(
                f'<circle cx="{x(a):.2f}" cy="{y(b):.2f}" r="3" fill="#1769aa"/>'
            )
    parts.extend(
        [
            f'<text x="230" y="397" text-anchor="middle" font-size="13">{x_label}</text>',
            f'<text transform="translate(15 200) rotate(-90)" text-anchor="middle" font-size="13">{y_label}</text>',
            "</svg>",
        ]
    )
    return "\n".join(parts) + "\n"


def write_calibration_plots(report, directory):
    directory.mkdir(parents=True, exist_ok=True)
    for name, metrics in report["calibration_metrics"].items():
        if metrics["status"] != "evaluated":
            continue
        reliability = [
            (b["confidence"], b["accuracy"]) for b in metrics["reliability"] if b["n"]
        ]
        risk = [(p["coverage"], p["risk"]) for p in metrics["risk_coverage"]]
        (directory / f"{name}-reliability.svg").write_text(
            _plot(
                reliability,
                "Reliability diagram",
                "Confidence",
                "Accuracy",
                diagonal=True,
            )
        )
        (directory / f"{name}-risk-coverage.svg").write_text(
            _plot(risk, "Risk versus coverage", "Coverage", "Risk")
        )
