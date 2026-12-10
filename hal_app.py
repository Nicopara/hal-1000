import json
import math
import os
import random
import re
import secrets
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path
from typing import Callable

from PySide6.QtCore import (
    QAbstractAnimation,
    QObject,
    QBuffer,
    QEasingCurve,
    QEvent,
    Property,
    QParallelAnimationGroup,
    QPropertyAnimation,
    QPoint,
    QPointF,
    QRect,
    QSize,
    QRectF,
    Qt,
    QThread,
    QTimer,
    QUrl,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QFont,
    QKeySequence,
    QIcon,
    QLinearGradient,
    QRadialGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QShortcut,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGraphicsOpacityEffect,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMenu,
    QSystemTrayIcon,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

def _frozen_dirs() -> tuple[Path, Path]:
    """Where state goes and where bundled assets live, once PyInstaller is in the picture.

    A frozen app must not write into its own bundle: state belongs beside the exe, while prompts and
    gate scripts ship inside the archive. Unfrozen, both are simply the folder this file sits in.
    """
    if getattr(sys, "frozen", False):
        state = Path(sys.executable).resolve().parent
        assets = Path(getattr(sys, "_MEIPASS", state))
        return state, assets
    here = Path(__file__).resolve().parent
    return here, here


def _seed_assets(state: Path, assets: Path) -> None:
    """Copy prompts/ and tools/ out of the bundle once, so every path in the app stays ordinary."""
    if state == assets:
        return
    for name in ("prompts", "presets", "tools"):
        source, target = assets / name, state / name
        if source.is_dir() and not target.exists():
            try:
                shutil.copytree(source, target)
            except OSError:
                pass


APP_DIR, ASSET_DIR = _frozen_dirs()
_seed_assets(APP_DIR, ASSET_DIR)
CONFIG_FILE = APP_DIR / "hal_config.json"
QUEUE_FILE = APP_DIR / "AUDIT_QUEUE.json"
PROMPTS_DIR = APP_DIR / "prompts"
PRESETS_DIR = APP_DIR / "presets"
TOOLS_DIR = APP_DIR / "tools"

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from hal.audit import (  # noqa: E402
    CODE_EXTS,
    build_auditor_toml,
    number_lines,
    slice_changed_functions,
    static_pre_gate,
    strip_comments_preserve_lines,
)
from hal.engine import Engine, EngineCallbacks  # noqa: E402
from hal.findings import (  # noqa: E402
    FINDING_SEVERITIES,
    extract_json_block,
    parse_findings,
    parse_findings_report,
    tasks_from_text,
    verify_finding,
)
from hal.backends import Backend  # noqa: E402
from hal.capture import (  # noqa: E402
    Capture,
    CaptureStore,
    in_engine_capture_task,
    repo_meta,
)
from hal.chat import (  # noqa: E402
    ChatSession,
    ChatThread,
    critic_specs,
    promote_to_rubric,
    run_three_step,
    unified_diff,
)
from hal.gate_registry import DEFAULT_GATE, gate_spec, gates  # noqa: E402
from hal.gates import normalize_file_to_head, parse_seeds, run_gate  # noqa: E402
from hal.presets import (
    DEFAULT_PRESET,
    apply_preset,
    available as available_presets,
    ensure_prompts,
    matching_preset,
)  # noqa: E402
from hal.frames import (
    SPACE_MODE,
    artifact_label,
    extract_frames,
    find_arms,
    find_artifacts,
    load_artifact,
    summarize,
)  # noqa: E402
from hal.history import history_path, load_points  # noqa: E402
from hal.memory import digest as history_digest  # noqa: E402
from hal.memory import latest_transcript, read_transcript, transcripts  # noqa: E402
from hal.stacks import (  # noqa: E402
    load_stacks,
    stack_defaults,
    stack_for_gate,
)
from hal.pipeline import (  # noqa: E402
    PipelineState,
    RunPaths,
    read_intent,
    runs_dir,
    build_plan_prompt,
    changed_files,
    is_enabled,
    latest_run,
    merge_queue,
    new_run,
    optional_tasks,
    read_findings,
    step_for_artifacts,
    step_for_stage,
    with_ids,
    write_findings,
    write_intent,
    write_plan,
)
from hal.reviews import (  # noqa: E402
    REVIEW_TO_SPEC,
    build_record,
    build_rewrite_prompt,
    load_latest,
    parse_rewrites,
    save_review,
)
from hal.specs import first_problem, spec_report  # noqa: E402
from hal.specs_wizard import (  # noqa: E402
    SPEC_BLOCKS,
    apply_draft,
    build_wizard_prompt,
    diff_for,
    draft_text,
    drafts_dir,
    missing_required,
    parse_blocks,
    write_drafts,
)
from hal.telemetry import (  # noqa: E402
    format_age,
    gate_cadence,
    phase_color,
    phase_split,
    role_breakdown,
    spend_rate,
    split_live,
)
from hal.plans import PlanStore  # noqa: E402
from hal.proc import no_window_flags, resolve_bin  # noqa: E402
from hal.contexts import WorkspaceContext
from hal.workspace import Workspace  # noqa: E402
from hal.profiles import Profile, ProfileStore, apply_to_config, slugify  # noqa: E402
from hal.runs import RunStore, finding_key, resume_cost  # noqa: E402
from hal.sounds import SoundBank  # noqa: E402
from hal.runlog import RunLog  # noqa: E402
from hal.handoff import Handoff, handoff_message, handoff_task, read_handoff, write_handoff  # noqa: E402
from hal.integrity import PinStore, gate_targets, pin_store_path  # noqa: E402
from hal.notify import (  # noqa: E402
    DESKTOP_TIMEOUT_MS,
    Notification,
    Notifier,
    audit_note,
    desktop_notifier_from_cfg,
    format_message,
    review_note,
    run_end_note,
    selected_events,
    split_message,
    toast_kind,
)
from hal.theme import (  # noqa: E402
    DEFAULT_THEME,
    build_stylesheet,
    overlay_style,
    rain_mode,
    theme_names,
    resolve,
    tokens_for,
)


class TaskDetailDialog(QDialog):
    def __init__(self, task: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Task Details — {task.get('title', 'Finding')}")
        self.resize(580, 420)
        lay = QVBoxLayout(self)

        self.ed_title = QLineEdit(task.get("title", ""))
        self.ed_details = QPlainTextEdit(task.get("details", ""))
        lay.addWidget(QLabel("Title:"))
        lay.addWidget(self.ed_title)
        lay.addWidget(QLabel("Verbatim Finding & Fix Spec (passed directly to Builder):"))
        lay.addWidget(self.ed_details, 1)

        self.ed_plan = QLineEdit(str(task.get("plan_path", "") or ""))
        self.ed_plan.setPlaceholderText("plans/<slug>.md (blank = no plan section)")
        lay.addWidget(QLabel("Plan (.md, inlined into this task's builder prompt):"))
        lay.addWidget(self.ed_plan)

        btns = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)


class MetricCard(QFrame):
    def __init__(self, label: str, value: str = "0", sub: str = "", accent: str = "#38bdf8"):
        super().__init__()
        self.setObjectName("MetricCard")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(2)

        self.lbl_title = QLabel(label.upper())
        self.lbl_title.setStyleSheet("color: #94a3b8; font-size: 10px; font-weight: 700;")
        self.lbl_val = QLabel(value)
        self.lbl_val.setStyleSheet(f"color: {accent}; font-size: 19px; font-weight: 700;")
        self.lbl_sub = QLabel(sub)
        self.lbl_sub.setStyleSheet("color: #64748b; font-size: 10px;")

        layout.addWidget(self.lbl_title)
        layout.addWidget(self.lbl_val)
        layout.addWidget(self.lbl_sub)

    def set_metric(self, value: str, sub: str = ""):
        # Text is compared first: these cards are refreshed four times a second.
        if self.lbl_val.text() != value:
            self.lbl_val.setText(value)
        if sub is not None and self.lbl_sub.text() != sub:
            self.lbl_sub.setText(sub)


class SparklineWidget(QWidget):
    def __init__(self):
        super().__init__()
        self.points: list[float] = []
        self.setMinimumHeight(64)
        self.setMaximumHeight(84)

    def add_point(self, ms: float):
        self.points.append(ms)
        if len(self.points) > 30:
            self.points = self.points[-30:]
        self.update()

    def clear_points(self):
        self.points.clear()
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = self.rect().adjusted(1, 1, -1, -1)
        painter.fillRect(rect, QColor("#0d1016"))
        painter.setPen(QPen(QColor("#283042"), 1))
        painter.drawRoundedRect(rect, 6, 6)

        painter.setPen(QColor("#64748b"))
        painter.setFont(QFont("Segoe UI", 8))
        painter.drawText(rect.adjusted(8, 4, -8, -4), Qt.AlignTop | Qt.AlignLeft, "FRAME TIME (MEDIAN MS)")

        if not self.points:
            painter.drawText(rect, Qt.AlignCenter, "Waiting for Godot benchmark samples...")
            return

        lo = min(self.points)
        hi = max(self.points)
        span = max(hi - lo, 0.01)
        pad_x, pad_top, pad_bot = 12, 22, 10
        w = max(rect.width() - pad_x * 2, 1)
        h = max(rect.height() - pad_top - pad_bot, 1)

        coords = []
        n = len(self.points)
        for i, val in enumerate(self.points):
            x = pad_x + (w * i / max(n - 1, 1)) if n > 1 else pad_x + w / 2
            y = pad_top + h - ((val - lo) / span) * h
            coords.append((x, y))

        if len(coords) > 1:
            path = QPainterPath()
            path.moveTo(*coords[0])
            for pt in coords[1:]:
                path.lineTo(*pt)
            painter.setPen(QPen(QColor("#22c55e"), 2))
            painter.drawPath(path)

        painter.setBrush(QColor("#38bdf8"))
        painter.setPen(Qt.NoPen)
        for x, y in coords:
            painter.drawEllipse(int(x) - 3, int(y) - 3, 6, 6)

        painter.setPen(QColor("#94a3b8"))
        painter.drawText(
            rect.adjusted(8, 4, -8, -4),
            Qt.AlignTop | Qt.AlignRight,
            f"min {lo:.2f}ms | latest {self.points[-1]:.2f}ms",
        )


class GateTrendChart(QWidget):
    """p50 and p99 across gate attempts, read from the trend book.

    The sparkline above shows the current run; this shows the profile's history, so a regression that
    creeps in over ten rounds is visible as a slope instead of a single point.
    """

    MAX_POINTS = 40

    def __init__(self):
        super().__init__()
        self.points: list[dict] = []
        self.setMinimumHeight(96)
        self.setMaximumHeight(150)

    def set_points(self, points: list[dict]) -> None:
        self.points = [p for p in points if isinstance(p.get("p50_ms"), (int, float))][-self.MAX_POINTS:]
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = self.rect().adjusted(1, 1, -1, -1)
        painter.fillRect(rect, QColor("#0d1016"))
        painter.setPen(QPen(QColor("#283042"), 1))
        painter.drawRoundedRect(rect, 6, 6)

        painter.setPen(QColor("#64748b"))
        painter.setFont(QFont("Segoe UI", 8))
        painter.drawText(
            rect.adjusted(8, 4, -8, -4),
            Qt.AlignTop | Qt.AlignLeft,
            "GATE TREND (p50 GREEN / p99 AMBER, PER ATTEMPT)",
        )

        if not self.points:
            painter.drawText(rect, Qt.AlignCenter, "No gate attempts recorded yet.")
            return

        p50 = [float(p["p50_ms"]) for p in self.points]
        p99 = [float(p["p99_ms"]) if isinstance(p.get("p99_ms"), (int, float)) else float(p["p50_ms"]) for p in self.points]
        lo = min(p50 + p99)
        hi = max(p50 + p99)
        span = max(hi - lo, 0.01)
        pad_x, pad_top, pad_bot = 14, 24, 16
        width = max(rect.width() - pad_x * 2, 1)
        height = max(rect.height() - pad_top - pad_bot, 1)

        for frac in (0.0, 0.5, 1.0):
            y = pad_top + height * frac
            painter.setPen(QPen(QColor("#1b2230"), 1))
            painter.drawLine(pad_x, int(y), pad_x + width, int(y))
            painter.setPen(QColor("#475569"))
            painter.drawText(2, int(y) + 3, f"{hi - span * frac:.1f}")

        def coords(values: list[float]) -> list[tuple[float, float]]:
            n = len(values)
            return [
                (
                    pad_x + (width * i / max(n - 1, 1) if n > 1 else width / 2),
                    pad_top + height - ((v - lo) / span) * height,
                )
                for i, v in enumerate(values)
            ]

        for values, color, dashed in ((p99, QColor("#f59e0b"), True), (p50, QColor("#22c55e"), False)):
            pts = coords(values)
            if len(pts) > 1:
                path = QPainterPath()
                path.moveTo(*pts[0])
                for point in pts[1:]:
                    path.lineTo(*point)
                pen = QPen(color, 2)
                if dashed:
                    pen.setStyle(Qt.DashLine)
                    pen.setWidthF(1.4)
                painter.setPen(pen)
                painter.drawPath(path)
            pen = QPen(color, 1)
            painter.setBrush(color)
            painter.setPen(pen if not dashed else Qt.NoPen)
            radius = 2 if dashed else 3
            for x, y in pts:
                painter.drawEllipse(int(x) - radius, int(y) - radius, radius * 2, radius * 2)

        failed = [i for i, point in enumerate(self.points) if not point.get("passed", True)]
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#ef4444"))
        for i in failed:
            x = pad_x + (width * i / max(len(self.points) - 1, 1) if len(self.points) > 1 else width / 2)
            painter.drawRect(int(x) - 1, int(pad_top + height) + 3, 2, 5)

        painter.setPen(QColor("#94a3b8"))
        painter.setFont(QFont("Segoe UI", 8))
        painter.drawText(
            rect.adjusted(8, 4, -8, -4),
            Qt.AlignTop | Qt.AlignRight,
            f"{len(self.points)} attempt(s) | now p50 {p50[-1]:.2f} p99 {p99[-1]:.2f} ms",
        )


class FrameTimelineChart(QWidget):
    """Every frame of one audit artifact, with the frame budget and the hitch threshold drawn in.

    A human view over a file the gate already wrote. The numbers it recomputes are display-only: the
    builder never sees them and the refuter is still judged against the compact artifact.
    """

    def __init__(self):
        super().__init__()
        self.frames: list = []
        self.summary: dict = {}
        self.setMinimumHeight(150)
        self.setMaximumHeight(260)

    def set_frames(self, frames, summary) -> None:
        self.frames = list(frames)
        self.summary = dict(summary or {})
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = self.rect().adjusted(1, 1, -1, -1)
        painter.fillRect(rect, QColor("#0d1016"))
        painter.setPen(QPen(QColor("#283042"), 1))
        painter.drawRoundedRect(rect, 6, 6)

        painter.setPen(QColor("#64748b"))
        painter.setFont(QFont("Segoe UI", 8))
        painter.drawText(
            rect.adjusted(8, 4, -8, -4),
            Qt.AlignTop | Qt.AlignLeft,
            "FRAME SERIES (MS PER FRAME · SPACE MODE MARKED GREY)",
        )

        if not self.frames:
            painter.drawText(rect, Qt.AlignCenter, "No series in this artifact.")
            return

        pad_left, pad_top, pad_bottom = 36, 24, 16
        width = max(rect.width() - pad_left - 10, 1)
        height = max(rect.height() - pad_top - pad_bottom, 1)

        values = [float(frame.frame_ms) for frame in self.frames]
        top = max(max(values), 16.7, float(self.summary.get("hitch_threshold") or 0.0), 1.0)
        count = len(self.frames)
        columns = max(1, min(count, width))
        buckets: list[tuple[float, bool]] = []
        for column in range(columns):
            start = int(column * count / columns)
            end = max(start + 1, int((column + 1) * count / columns))
            chunk = self.frames[start:end]
            buckets.append(
                (
                    max(float(frame.frame_ms) for frame in chunk),
                    all(frame.mode == SPACE_MODE for frame in chunk),
                )
            )

        def y_for(ms: float) -> float:
            return pad_top + height - (ms / top) * height

        for ms, color, style, label in (
            (16.7, QColor("#22c55e"), Qt.DashLine, "16.7"),
            (float(self.summary.get("hitch_threshold") or 0.0), QColor("#f87171"), Qt.DotLine, "hitch"),
        ):
            if ms <= 0.0:
                continue
            pen = QPen(color, 1)
            pen.setStyle(style)
            painter.setPen(pen)
            y = int(y_for(ms))
            painter.drawLine(pad_left, y, pad_left + width, y)
            painter.setPen(color)
            painter.drawText(2, y + 3, label)

        painter.setPen(QColor("#475569"))
        for ms in (0.0, top / 2, top):
            painter.drawText(2, int(y_for(ms)) + 3, f"{ms:.1f}")

        points = [
            (
                pad_left + (width * index / max(columns - 1, 1) if columns > 1 else width / 2),
                y_for(bucket_ms),
            )
            for index, (bucket_ms, _space) in enumerate(buckets)
        ]
        if len(points) > 1:
            path = QPainterPath()
            path.moveTo(*points[0])
            for point in points[1:]:
                path.lineTo(*point)
            painter.setPen(QPen(QColor("#38bdf8"), 1.6))
            painter.drawPath(path)

        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#475569"))
        for index, (_bucket_ms, space) in enumerate(buckets):
            if space:
                x = pad_left + (width * index / max(columns - 1, 1) if columns > 1 else width / 2)
                painter.drawRect(int(x), pad_top, 1, 5)

        threshold = float(self.summary.get("hitch_threshold") or 0.0)
        painter.setBrush(QColor("#ef4444"))
        for (bucket_ms, space), point in zip(buckets, points):
            if not space and threshold > 0.0 and bucket_ms > threshold:
                painter.drawEllipse(int(point[0]) - 2, int(point[1]) - 2, 4, 4)

        painter.setPen(QColor("#94a3b8"))
        painter.setFont(QFont("Segoe UI", 8))
        painter.drawText(
            rect.adjusted(8, 4, -8, -4),
            Qt.AlignTop | Qt.AlignRight,
            f"{count} frames · p50 {float(self.summary.get('p50') or 0.0):.2f} · "
            f"p99 {float(self.summary.get('p99') or 0.0):.2f} ms · "
            f"{int(self.summary.get('hitch_count') or 0)} hitch(es)",
        )


class FrameSeriesDialog(QDialog):
    """Pick one attempt and one seed artifact, then look at every frame it recorded."""

    def __init__(self, repo: Path, history: list[dict] | None = None, parent=None):
        super().__init__(parent)
        self.repo = Path(repo)
        self.history = list(history or [])
        self.setWindowTitle("HAL · Frame series")
        self.resize(940, 600)

        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(QLabel("Attempt:"))
        self.cb_arm = QComboBox()
        self.cb_arm.setMinimumWidth(280)
        self.cb_arm.currentIndexChanged.connect(self._refresh_artifacts)
        row.addWidget(self.cb_arm, 2)
        row.addWidget(QLabel("Run:"))
        self.cb_artifact = QComboBox()
        self.cb_artifact.currentIndexChanged.connect(self._load_selected)
        row.addWidget(self.cb_artifact, 1)
        btn_open = WhimsyButton("Open JSON...")
        btn_open.clicked.connect(self._open_file)
        row.addWidget(btn_open)
        layout.addLayout(row)

        self.lbl_stats = QLabel("Pick an attempt.")
        self.lbl_stats.setWordWrap(True)
        self.lbl_stats.setStyleSheet("color: #cbd5e1; font-size: 11px;")
        layout.addWidget(self.lbl_stats)

        self.chart = FrameTimelineChart()
        layout.addWidget(self.chart, 1)

        self.lbl_worst = QLabel("")
        self.lbl_worst.setWordWrap(True)
        self.lbl_worst.setStyleSheet("color: #94a3b8; font-size: 11px;")
        layout.addWidget(self.lbl_worst)

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._populate_arms()

    def _populate_arms(self) -> None:
        tasks = {row.get("arm"): row.get("task") for row in self.history}
        arms = find_arms(self.repo)
        self.cb_arm.blockSignals(True)
        self.cb_arm.clear()
        for arm in arms:
            task = str(tasks.get(arm) or "").strip()
            self.cb_arm.addItem(f"{arm} - {task[:40]}" if task else arm, arm)
        self.cb_arm.blockSignals(False)
        if arms:
            self._refresh_artifacts()
        else:
            self.lbl_stats.setText(
                f"No Artifacts/audit folder under {self.repo} yet. Run a gate, or open a JSON file."
            )

    def _refresh_artifacts(self, *_args) -> None:
        arm = str(self.cb_arm.currentData() or "")
        files = find_artifacts(self.repo, arm) if arm else []
        self.cb_artifact.blockSignals(True)
        self.cb_artifact.clear()
        for path in files:
            self.cb_artifact.addItem(artifact_label(path), str(path))
        self.cb_artifact.blockSignals(False)
        if files:
            self._load_selected()
        else:
            self.lbl_stats.setText(f"No seed artifacts in attempt '{arm}'.")

    def _load_selected(self, *_args) -> None:
        path = str(self.cb_artifact.currentData() or "")
        if path:
            self._render(path)

    def _open_file(self) -> None:
        start = self.repo / "Artifacts" / "audit"
        path, _filter = QFileDialog.getOpenFileName(
            self, "Open audit artifact", str(start if start.is_dir() else self.repo), "JSON (*.json)"
        )
        if path:
            self._render(path)

    def _render(self, path: str) -> None:
        artifact = load_artifact(path)
        frames = extract_frames(artifact)
        summary = summarize(frames)
        self.chart.set_frames(frames, summary)
        if not frames:
            self.lbl_stats.setText(f"{Path(path).name}: no 'series' array in this artifact.")
            self.lbl_worst.setText("")
            return
        self.lbl_stats.setText(
            f"{Path(path).name} · recomputed from series: p50 {summary['p50']:.2f} · "
            f"p95 {summary['p95']:.2f} · p99 {summary['p99']:.2f} · max {summary['max']:.2f} ms · "
            f"{summary['hitch_count']} frame(s) above {summary['hitch_threshold']:.2f} ms\n"
            f"artifact claims: p50 {artifact.get('p50Ms', '-')} · p99 {artifact.get('p99Ms', '-')} · "
            f"frames {artifact.get('frames', '-')} · space {summary['space']} · "
            f"clipped {summary['clipped']} · rss peak {summary['rss_max_mb']} MB · "
            f"meshes {summary['meshes_min']}-{summary['meshes_max']} · "
            f"modes {', '.join(f'{k}:{v}' for k, v in summary['modes'].items()) or '-'}"
        )
        if summary["hitches"]:
            worst = " | ".join(
                f"#{item['index']} {item['frame_ms']:.2f} ms ({item['mode']}, t={item['t']:.2f}s)"
                for item in summary["hitches"][:6]
            )
            self.lbl_worst.setText(f"Worst frames: {worst}")
        else:
            self.lbl_worst.setText("No frame above the hitch threshold.")


class RainWidget(QWidget):
    """Ambient overlay: soap bubbles, glyph rain, or ad-astra sparkles.

    One timer and one paint path for every look, and an intensity the shell raises while agents
    work. It is switched off entirely during a benchmark, because anything repainting while frame
    times are measured would perturb the very numbers the gate judges.
    """

    INTERVAL_MS = 66
    INTERVAL_CALM = 66
    INTERVAL_BUSY = 52
    COLUMN_WIDTH = 14

    def __init__(self, parent=None, glyph_color: str = "#22c55e", style: str = "glyphs"):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._glyphs = "01<>[]{}/|=+-*"
        self._drops: list[list[int]] = []
        self._bubbles: list[list[float]] = []
        self._sparkles: list[list[float]] = []
        self._intensity = 0.45
        self._color = QColor(glyph_color)
        self._style = style
        self._timer = QTimer(self)
        self._timer.setInterval(self.INTERVAL_MS)
        self._timer.timeout.connect(self._tick)
        self._active = False
        self.hide()

    def set_glyph_color(self, color: str) -> None:
        self._color = QColor(color)
        self.update()

    def set_style(self, style: str) -> None:
        if style != self._style:
            self._style = style
            self._bubbles.clear()
            self._sparkles.clear()
            self.update()

    def set_intensity(self, value: float) -> None:
        """0.0 = barely drifting, 1.0 = lively. Clamped so a theme cannot stall the UI."""
        self._intensity = max(0.0, min(1.0, float(value)))
        if self._active:
            self._timer.setInterval(self._interval_for(self._intensity))

    def _busy_factor(self) -> float:
        """Particle multiplier: 1.0 at the calm intensity, up to 1.7x once agents are running."""
        span = max(0.0, min(1.0, (self._intensity - 0.4) / 0.5))
        return 1.0 + 0.7 * span

    def _interval_for(self, intensity: float) -> int:
        span = max(0.0, min(1.0, (float(intensity) - 0.4) / 0.5))
        return int(round(self.INTERVAL_CALM - (self.INTERVAL_CALM - self.INTERVAL_BUSY) * span))

    def style(self) -> str:
        return self._style

    def is_active(self) -> bool:
        return self._active

    def set_active(self, active: bool) -> None:
        self._active = bool(active)
        if self._active:
            self.show()
            self.raise_()
            self._timer.setInterval(self._interval_for(self._intensity))
            self._timer.start()
        else:
            self._timer.stop()
            self.hide()

    def _ensure_drops(self) -> None:
        columns = max(self.width() // self.COLUMN_WIDTH, 1)
        while len(self._drops) < columns:
            self._drops.append([random.randint(0, 40), random.randint(2, 7)])

    def _ensure_bubbles(self) -> None:
        """Roughly one bubble per 26k px², capped so a big window stays cheap."""
        target = min(78, max(6, int((self.width() * self.height()) // 26_000 * self._busy_factor())))
        while len(self._bubbles) < target:
            radius = random.uniform(3.0, 11.0)
            self._bubbles.append(
                [
                    random.uniform(0, max(self.width(), 1)),  # x
                    random.uniform(0, max(self.height(), 1)),  # y
                    radius,
                    random.uniform(0.25, 1.1) * (radius / 7.0),  # rise speed, small bubbles faster
                    random.uniform(0, 6.283),  # wobble phase
                    random.uniform(0.25, 0.75),  # base alpha
                ]
            )
        while len(self._bubbles) > target:
            self._bubbles.pop()

    def _ensure_sparkles(self) -> None:
        """Stars per 18k px², capped: a 1080p window gets ~110 points, which one painter handles."""
        target = min(200, max(12, int((self.width() * self.height()) // 18_000 * self._busy_factor())))
        while len(self._sparkles) < target:
            self._sparkles.append(
                [
                    random.uniform(0, max(self.width(), 1)),
                    random.uniform(0, max(self.height(), 1)),
                    random.uniform(0.6, 2.4),
                    random.uniform(0.10, 0.55),
                    random.uniform(0, 6.283),
                    random.uniform(0.25, 0.95),
                ]
            )
        while len(self._sparkles) > target:
            self._sparkles.pop()

    def _tick(self) -> None:
        if self._style == "sparkles":
            self._ensure_sparkles()
            speed = 0.25 + 1.4 * self._intensity
            height = max(self.height(), 1)
            for star in self._sparkles:
                star[1] -= star[3] * speed
                star[4] += 0.08 + 0.22 * self._intensity
                if star[1] < -4:
                    star[0] = random.uniform(0, max(self.width(), 1))
                    star[1] = height + 4
            self.update()
            return
        if self._style == "bubbles":
            self._ensure_bubbles()
            height = max(self.height(), 1)
            for bubble in self._bubbles:
                bubble[1] -= bubble[3]
                bubble[4] += 0.06
                if bubble[1] + bubble[2] < 0:
                    bubble[0] = random.uniform(0, max(self.width(), 1))
                    bubble[1] = height + bubble[2]
            self.update()
            return
        self._ensure_drops()
        limit = self.height() // self.COLUMN_WIDTH + 20
        for drop in self._drops:
            drop[0] += drop[1]
            if drop[0] > limit:
                drop[0] = random.randint(-10, 0)
                drop[1] = random.randint(2, 7)
        self.update()

    def _paint_bubbles(self, painter: QPainter) -> None:
        self._ensure_bubbles()
        painter.setRenderHint(QPainter.Antialiasing, True)
        for x, y, radius, _speed, phase, alpha in self._bubbles:
            wobble = math.sin(phase) * 4.0
            cx, cy, r = int(x + wobble), int(y), int(radius)
            if r <= 0:
                continue
            fill = QColor(self._color)
            fill.setAlphaF(min(0.30, alpha * 0.30))
            painter.setBrush(fill)
            rim = QColor(self._color)
            rim.setAlphaF(min(0.85, alpha))
            painter.setPen(QPen(rim, 1.2))
            painter.drawEllipse(cx - r, cy - r, r * 2, r * 2)
            # A single specular dot is what makes it read as soap rather than a circle.
            highlight = QColor("#ffffff")
            highlight.setAlphaF(min(0.55, alpha * 0.8))
            painter.setBrush(highlight)
            painter.setPen(Qt.NoPen)
            dot = max(1, r // 3)
            painter.drawEllipse(cx - r // 2 - dot // 2, cy - r // 2 - dot // 2, dot, dot)

    def _paint_glyphs(self, painter: QPainter) -> None:
        painter.setPen(self._color)
        painter.setFont(QFont("Consolas", 9))
        self._ensure_drops()
        for column, (row, _speed) in enumerate(self._drops):
            x = column * self.COLUMN_WIDTH + 4
            for offset in range(8):
                y = (row - offset) * self.COLUMN_WIDTH
                if y < 0 or y > self.height():
                    continue
                painter.setOpacity(max(0.04, 0.30 - offset * 0.03))
                painter.drawText(x, y, random.choice(self._glyphs))
        painter.setOpacity(1.0)

    def _paint_sparkles(self, painter: QPainter) -> None:
        self._ensure_sparkles()
        painter.setRenderHint(QPainter.Antialiasing, True)
        glow = 0.35 + 0.65 * self._intensity
        for x, y, size, _speed, phase, alpha in self._sparkles:
            twinkle = 0.55 + 0.45 * math.sin(phase)
            colour = QColor(self._color)
            colour.setAlphaF(max(0.04, min(0.9, alpha * twinkle * glow)))
            painter.setPen(Qt.NoPen)
            painter.setBrush(colour)
            radius = size * (0.7 + 0.5 * twinkle)
            painter.drawEllipse(QRectF(x - radius, y - radius, radius * 2, radius * 2))
            if size > 1.6:
                pen = QPen(QColor(255, 255, 255, int(150 * twinkle * glow)), 0.9)
                painter.setPen(pen)
                painter.drawLine(QPoint(int(x - radius * 2.4), int(y)), QPoint(int(x + radius * 2.4), int(y)))
                painter.drawLine(QPoint(int(x), int(y - radius * 2.4)), QPoint(int(x), int(y + radius * 2.4)))

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        if self._style == "bubbles":
            self._paint_bubbles(painter)
        elif self._style == "sparkles":
            self._paint_sparkles(painter)
        else:
            self._paint_glyphs(painter)


class WhimsyButton(QPushButton):
    """QPushButton with a hover glow and a press ring.

    QSS cannot tween, so the parts that move are painted here and driven by two float properties.
    Only the animating button repaints, and disabled buttons never animate at all.
    """

    BLIP_GROUP = "blip"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._glow = 0.0
        self._press = 0.0
        self._accent = QColor(tokens_for(DEFAULT_THEME)["accent"])
        self._glow_anim = QPropertyAnimation(self, b"glow", self)
        self._glow_anim.setDuration(140)
        self._press_anim = QPropertyAnimation(self, b"press", self)
        self._press_anim.setDuration(260)
        self._press_anim.setStartValue(0.0)
        self._press_anim.setKeyValueAt(0.25, 1.0)
        self._press_anim.setEndValue(0.0)

    # -- animatable properties -------------------------------------------
    def get_glow(self) -> float:
        return self._glow

    def set_glow(self, value: float) -> None:
        self._glow = float(value)
        self.update()

    glow = Property(float, get_glow, set_glow)

    def get_press(self) -> float:
        return self._press

    def set_press(self, value: float) -> None:
        self._press = float(value)
        self.update()

    press = Property(float, get_press, set_press)

    def set_accent(self, color: str) -> None:
        self._accent = QColor(color)
        self.update()

    # -- events ----------------------------------------------------------
    def enterEvent(self, event):
        if self.isEnabled():
            self._animate_glow(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._animate_glow(0.0)
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if self.isEnabled():
            self._press_anim.stop()
            self._press_anim.start()
        super().mousePressEvent(event)

    def _animate_glow(self, target: float) -> None:
        self._glow_anim.stop()
        self._glow_anim.setStartValue(self._glow)
        self._glow_anim.setEndValue(target)
        self._glow_anim.start()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._glow <= 0.01 and self._press <= 0.01:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        radius = 6.0
        if self._glow > 0.01:
            ring = QColor(self._accent)
            ring.setAlphaF(min(0.75, 0.55 * self._glow))
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(ring, 1.4 * self._glow))
            painter.drawRoundedRect(
                self.rect().adjusted(1, 0, -1, -1), radius, radius
            )
        if self._press > 0.01:
            spread = 2.0 + 10.0 * self._press
            ripple = QColor(self._accent)
            ripple.setAlphaF(max(0.0, 0.45 * (1.0 - self._press)))
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(ripple, 2.0))
            painter.drawRoundedRect(
                QRectF(self.rect()).adjusted(-spread, -spread, spread, spread), radius + spread, radius + spread
            )
        painter.end()


class StatusPill(QLabel):
    """Status label that breathes when idle, sweeps while working and shakes once on error."""

    def __init__(self, text: str = "IDLE", parent=None):
        super().__init__(text, parent)
        self._phase = 0.0
        self._shake = 0.0
        self._mode = "idle"
        self._bg = QColor("#1e293b")
        self._fg = QColor("#e2e8f0")
        self._accent = QColor("#38bdf8")
        self._anim = QVariantAnimation(self)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setDuration(1600)
        self._anim.valueChanged.connect(self._on_phase)
        self._anim.setLoopCount(-1)
        self._shake_anim = QPropertyAnimation(self, b"shake", self)
        self._shake_anim.setDuration(320)
        self._shake_anim.setStartValue(0.0)
        self._shake_anim.setKeyValueAt(0.2, 1.0)
        self._shake_anim.setKeyValueAt(0.4, -0.8)
        self._shake_anim.setKeyValueAt(0.6, 0.6)
        self._shake_anim.setKeyValueAt(0.8, -0.3)
        self._shake_anim.setEndValue(0.0)

    def get_shake(self) -> float:
        return self._shake

    def set_shake(self, value: float) -> None:
        self._shake = float(value)
        self.update()

    shake = Property(float, get_shake, set_shake)

    def _on_phase(self, value) -> None:
        self._phase = float(value)
        self.update()

    def apply_theme(self, tokens: dict) -> None:
        self._bg = QColor(tokens["status_bg"])
        self._fg = QColor(tokens["status_fg"])
        self._accent = QColor(tokens["accent"])
        self.update()

    def set_state(self, status: str, motion: bool) -> None:
        upper = status.strip().upper()
        if upper == "ERROR":
            self._mode = "error"
        elif upper in ("GRINDING", "AUDITING", "DIRTY TREE"):
            self._mode = "busy"
        else:
            self._mode = "idle"
        if motion and self._mode in ("idle", "busy"):
            if self._anim.state() != QAbstractAnimation.Running:
                self._anim.start()
        else:
            self._anim.stop()
        if self._mode == "error" and motion:
            self._shake_anim.stop()
            self._shake_anim.start()
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        shift = self._shake * 3.0
        painter.translate(shift, 0)
        background = QColor(self._bg)
        if self._mode == "error":
            background = QColor(self._accent)
            background.setAlphaF(0.25 + 0.35 * abs(self._shake))
        painter.setBrush(background)
        painter.setPen(QPen(self._accent, 1.0 if self._mode != "idle" else 0.6))
        painter.drawRoundedRect(rect, 9, 9)
        if self._mode == "busy":
            # A highlight sweeping left to right is the only motion allowed during a run.
            sweep = QRectF(rect)
            width = rect.width() * 0.35
            x = rect.left() - width + (rect.width() + width) * self._phase
            sweep.setLeft(x)
            sweep.setWidth(width)
            painter.save()
            painter.setClipRect(rect)
            glow = QColor(self._accent)
            glow.setAlphaF(0.18)
            painter.setBrush(glow)
            painter.setPen(Qt.NoPen)
            painter.drawRect(sweep)
            painter.restore()
        colour = self._fg
        if self._mode == "idle":
            breathe = 0.75 + 0.25 * math.sin(self._phase * 2 * math.pi)
            colour = QColor(self._fg)
            colour.setAlphaF(breathe)
        painter.setPen(colour)
        painter.setFont(self.font())
        painter.drawText(rect, Qt.AlignCenter, self.text())
        painter.end()


ACCENT_STATE_FOR_STATUS = {
    "": "idle",
    "IDLE": "idle",
    "READY": "idle",
    "DONE": "done",
    "CONVERGED": "done",
    "CLEAN": "done",
    "PAUSED": "warn",
    "STOPPED": "warn",
    "BLOCKED": "warn",
    "DIRTY TREE": "warn",
    "WARN": "warn",
    "ERROR": "error",
    "FAILED": "error",
    "REFUSED": "error",
}


def accent_state(status: str) -> str:
    """Busy is the fallback: any status the map does not know is, by definition, work in flight."""
    return ACCENT_STATE_FOR_STATUS.get(str(status or "").strip().upper(), "busy")


class StepBar(QWidget):
    """The pipeline as a full-width band: what is done, where you are, where it broke.

    It owns the width of the window on purpose. A rail squeezed beside the title could not stay
    legible, and this is the app's spine: intent, audit, plan, loop, one click each.
    """

    step_clicked = Signal(int)
    LABELS = ("Intent", "Audit", "Plan", "Loop")
    CAPTIONS = (
        "what to look for",
        "read-only findings",
        "3 core, 6 optional",
        "build, gate, refute",
    )
    HINTS = (
        "1. Intent: what the audit must answer",
        "2. Audit: read-only findings over the whole repo",
        "3. Plan: three core tranches, up to six optional",
        "4. Loop: builder -> gate -> refuter, per tranche",
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("StepBar")
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        self.setFixedHeight(54)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.current = 0
        self.states = ["active", "pending", "pending", "pending"]
        self._error = ""
        self._hover = -1
        self._motion = True
        self._pulse = 0.0
        base = tokens_for(DEFAULT_THEME)
        self._theme = {
            "accent": base["accent"],
            "text": base["text"],
            "muted": base["text_dim"],
            "ok": base["ok"],
            "err": base["err"],
            "panel": base["panel_alt"],
            "border": base["border"],
            "surface": base["bg"],
        }
        self._anim = QVariantAnimation(self)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setDuration(1600)
        self._anim.setLoopCount(-1)
        self._anim.valueChanged.connect(self._on_pulse)
        self.setToolTip(self.HINTS[0])

    # -- theme -------------------------------------------------------------
    def apply_theme(self, tokens: dict) -> None:
        self._theme = {
            "accent": tokens.get("accent") or "#38bdf8",
            "text": tokens.get("text") or "#e2e8f0",
            "muted": tokens.get("text_dim") or "#64748b",
            "ok": tokens.get("ok") or "#22c55e",
            "err": tokens.get("err") or "#ef4444",
            "panel": tokens.get("panel_alt") or tokens.get("panel") or "#101a26",
            "border": tokens.get("border") or "#243044",
            "surface": tokens.get("bg") or "#08131f",
        }
        self.update()

    # -- state -------------------------------------------------------------
    def _on_pulse(self, value) -> None:
        self._pulse = float(value)
        self.update()

    def set_motion(self, on: bool) -> None:
        self._motion = bool(on)
        if self._motion and self.states[self.current] == "active":
            if self._anim.state() != QAbstractAnimation.Running:
                self._anim.start()
        else:
            self._anim.stop()
        self.update()

    def set_step(self, index: int, error: str = "") -> None:
        index = max(0, min(len(self.LABELS) - 1, int(index)))
        self.current = index
        self._error = str(error or "")
        states = []
        for i in range(len(self.LABELS)):
            if i < index:
                states.append("done")
            elif i == index:
                states.append("error" if self._error else "active")
            else:
                states.append("pending")
        self.states = states
        line = self.HINTS[index]
        if self._error:
            line += "\nfailed: " + self._error
        self.setToolTip(line)
        if self._motion and not self._error:
            if self._anim.state() != QAbstractAnimation.Running:
                self._anim.start()
        elif self._error:
            self._anim.stop()
        self.update()

    # -- geometry ----------------------------------------------------------
    def slot_width(self) -> float:
        """Every step gets the same slice of the band; labels are fitted to it, never clipped."""
        return max(1.0, (self.width() - 16.0) / len(self.LABELS))

    def _slot_rect(self, index: int) -> QRectF:
        slot = self.slot_width()
        return QRectF(8.0 + slot * index, 7.0, slot - 10.0, self.height() - 14.0)

    def _index_at(self, x: float) -> int:
        slot = self.slot_width()
        return max(0, min(len(self.LABELS) - 1, int((x - 8.0) / slot)))

    # -- input -------------------------------------------------------------
    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.step_clicked.emit(self._index_at(event.position().x()))
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        index = self._index_at(event.position().x())
        if index != self._hover:
            self._hover = index
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._hover = -1
        self.update()
        super().leaveEvent(event)

    # -- paint -------------------------------------------------------------
    def paintEvent(self, event):
        """Inline stepper: dot, label and (when there is room) a caption, one pill for the active step."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        colour = {key: QColor(value) for key, value in self._theme.items()}

        # the same surface as the chrome above, closed by one hairline: one bar, two tiers
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(self._theme["surface"]))
        painter.drawRect(self.rect())
        painter.setPen(QPen(colour["border"], 1))
        painter.drawLine(QPointF(0, 0.5), QPointF(self.width(), 0.5))

        cy = self.height() / 2.0
        label_font = QFont(self.font())
        label_font.setPointSizeF(max(10.0, label_font.pointSizeF() + 1.5))
        label_font.setBold(True)
        caption_font = QFont(self.font())
        caption_font.setPointSizeF(max(8.0, caption_font.pointSizeF() - 0.5))
        painter.setFont(label_font)
        label_metrics = painter.fontMetrics()
        painter.setFont(caption_font)
        caption_metrics = painter.fontMetrics()
        dot = 6.0
        tall = self.height() >= 58

        first = self._slot_rect(0)
        last = self._slot_rect(len(self.LABELS) - 1)
        painter.setPen(QPen(colour["border"], 2))
        painter.drawLine(QPointF(first.left() + 12, cy), QPointF(last.right() - 4, cy))
        if self.current > 0:
            filled_to = self._slot_rect(self.current)
            painter.setPen(QPen(QColor(colour["ok"]), 2))
            painter.drawLine(QPointF(first.left() + 12, cy), QPointF(filled_to.left() + 12, cy))

        for i, label in enumerate(self.LABELS):
            state = self.states[i]
            box = self._slot_rect(i)
            if state == "done":
                dot_fill, ink = colour["ok"], colour["muted"]
            elif state == "error":
                dot_fill, ink = colour["err"], colour["err"]
            elif state == "active":
                dot_fill, ink = colour["accent"], colour["text"]
            else:
                dot_fill, ink = QColor(0, 0, 0, 0), colour["muted"]

            if state in ("active", "error") or i == self._hover:
                wash = QColor(dot_fill if state != "pending" else colour["accent"])
                wash.setAlphaF(0.18 if state == "active" else 0.22 if i == self._hover else 0.12)
                painter.setPen(QPen(dot_fill if state != "pending" else colour["border"], 1.2))
                painter.setBrush(wash)
                painter.drawRoundedRect(box, 9, 9)
            elif i:
                rule = QColor(colour["border"])
                rule.setAlphaF(0.55)
                painter.setPen(QPen(rule, 1))
                painter.setBrush(Qt.NoBrush)
                inset = box.height() * 0.22
                painter.drawLine(
                    QPointF(box.left() - 4, box.top() + inset),
                    QPointF(box.left() - 4, box.bottom() - inset),
                )

            x = box.left() + 14.0
            painter.setPen(QPen(dot_fill if state != "pending" else colour["muted"], 1.6))
            painter.setBrush(dot_fill)
            painter.drawEllipse(QPointF(x, cy), dot, dot)
            if state == "active" and self._motion:
                halo = QColor(colour["accent"])
                halo.setAlphaF(max(0.0, 0.45 * (1.0 - self._pulse)))
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(halo, 1.4))
                radius = dot + 2.0 + 3.4 * self._pulse
                painter.drawEllipse(QPointF(x, cy), radius, radius)

            text_left = x + dot + 9.0
            room = max(10, int(box.right() - text_left))
            caption = self.CAPTIONS[i]
            with_caption = tall and room >= 140
            painter.setFont(label_font)
            painter.setPen(ink)
            if with_caption:
                painter.drawText(
                    QRectF(text_left, box.top(), room, box.height() * 0.6),
                    Qt.AlignBottom | Qt.AlignLeft,
                    label_metrics.elidedText(label, Qt.ElideRight, room),
                )
                caption_ink = QColor(colour["err"] if state == "error" else colour["muted"])
                caption_ink.setAlphaF(0.9 if state == "active" else 0.65)
                painter.setFont(caption_font)
                painter.setPen(caption_ink)
                painter.drawText(
                    QRectF(text_left, box.top() + box.height() * 0.56, room, box.height() * 0.44),
                    Qt.AlignTop | Qt.AlignLeft,
                    caption_metrics.elidedText(caption, Qt.ElideRight, room),
                )
            else:
                painter.drawText(
                    QRectF(text_left, box.top(), room, box.height()),
                    Qt.AlignVCenter | Qt.AlignLeft,
                    label_metrics.elidedText(label, Qt.ElideRight, room),
                )
        painter.end()


class PhaseSplitBar(QWidget):
    """Where the agent seconds went, as one stacked strip under the metric cards."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(26)
        self._rows: list[tuple[str, float]] = []
        self.setToolTip("no agent time recorded yet")

    def set_data(self, timings: dict | None) -> None:
        self._rows = phase_split(timings)
        if self._rows:
            total = sum(seconds for _phase, seconds in self._rows)
            self.setToolTip(
                f"{total:.1f}s of agent time · "
                + " · ".join(f"{phase} {seconds:.1f}s" for phase, seconds in self._rows)
            )
        else:
            self.setToolTip("no agent time recorded yet")
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.NoPen)
        bar_top = self.height() - 10
        painter.fillRect(0, bar_top, self.width(), 10, QColor("#1e293b"))
        if not self._rows:
            painter.setPen(QColor("#64748b"))
            painter.setFont(QFont("Segoe UI", 8))
            painter.drawText(0, 0, self.width(), bar_top - 2, Qt.AlignLeft | Qt.AlignVCenter, "AGENT TIME —")
            return
        total = sum(seconds for _phase, seconds in self._rows) or 1.0
        x = 0.0
        for index, (phase, seconds) in enumerate(self._rows):
            width = self.width() * (seconds / total)
            colour = QColor(phase_color(phase, index))
            painter.fillRect(int(x), bar_top, max(1, int(width)), 10, colour)
            x += width
        painter.setPen(QColor("#94a3b8"))
        painter.setFont(QFont("Segoe UI", 8))
        label = " · ".join(f"{phase} {seconds:.0f}s" for phase, seconds in self._rows[:3])
        painter.drawText(0, 0, self.width(), bar_top - 2, Qt.AlignLeft | Qt.AlignVCenter, f"AGENT TIME {total:.1f}s — {label}")


class AccentBar(QWidget):
    """Thin bar under the header: still when idle, sweeping while work runs.

    Five states, five colours, and motion only where there is something to say - a bar that
    always drifts cannot tell you whether an agent is running.
    """

    FIXED_COLOURS = {
        "done": "#34d399",
        "warn": "#fbbf24",
        "error": "#ef4444",
    }
    SPEEDS = {"busy": 2400, "warn": 4200, "error": 900}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(2)
        self._offset = 0.0
        self._mode = "idle"
        self._accent = QColor("#38bdf8")
        self._anim = QVariantAnimation(self)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setDuration(2400)
        self._anim.setLoopCount(-1)
        self._anim.valueChanged.connect(self._on_offset)

    @property
    def accent(self) -> QColor:
        return self._accent

    def mode(self) -> str:
        return self._mode

    def _on_offset(self, value) -> None:
        self._offset = float(value)
        self.update()

    def apply_theme(self, tokens: dict) -> None:
        self._accent = QColor(tokens["accent"])
        self.update()

    def _colour(self) -> QColor:
        fixed = self.FIXED_COLOURS.get(self._mode)
        return QColor(fixed) if fixed else QColor(self._accent)

    def set_state(self, status: str, motion: bool) -> None:
        self._mode = accent_state(status)
        moving = bool(motion) and self._mode in self.SPEEDS
        if moving:
            self._anim.setDuration(self.SPEEDS[self._mode])
            if self._anim.state() != QAbstractAnimation.Running:
                self._anim.start()
        else:
            self._anim.stop()
            self._offset = 0.0
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 0))
        colour = self._colour()
        base = QColor(colour)
        base.setAlphaF(0.22 if self._mode == "idle" else 0.35)
        painter.fillRect(self.rect(), base)
        if self._mode not in self.SPEEDS or not self.isVisible():
            painter.end()
            return
        width = max(80, self.width() // 3)
        x = -width + (self.width() + width) * self._offset
        glow = QColor(colour)
        glow.setAlphaF(0.9 if self._mode == "busy" else 0.8)
        gradient = QLinearGradient(x, 0, x + width, 0)
        transparent = QColor(glow)
        transparent.setAlphaF(0.0)
        gradient.setColorAt(0.0, transparent)
        gradient.setColorAt(0.5, glow)
        gradient.setColorAt(1.0, transparent)
        painter.fillRect(self.rect(), gradient)
        painter.end()


class PipelineWorker(QThread):
    """Qt adapter: owns a Qt-free Engine and re-emits its callbacks as signals."""

    log_line = Signal(str, str)
    status_changed = Signal(str)
    telemetry_update = Signal(dict)
    audit_tasks_ready = Signal(list)
    task_status = Signal(int, str)
    frame_sample = Signal(float)

    def __init__(
        self,
        mode: str,
        cfg: dict,
        tasks: list[dict],
        md_specs: dict,
        chat_busy: Callable[[], bool] | None = None,
        profile: dict | None = None,
        base_dir: Path | None = None,
    ):
        super().__init__()
        self.base_dir = Path(base_dir) if base_dir else APP_DIR
        self.mode = str(mode or "")
        self._last_status = "IDLE"
        self.engine = Engine(
            mode,
            cfg,
            tasks,
            md_specs,
            EngineCallbacks(
                log=lambda level, text: self.log_line.emit(level, text),
                status=self._on_status,
                metrics=lambda snapshot: self.telemetry_update.emit(snapshot),
                audit_tasks=lambda found: self.audit_tasks_ready.emit(found),
                task_status=lambda idx, value: self.task_status.emit(idx, value),
                frame=lambda ms: self.frame_sample.emit(ms),
            ),
            base_dir=self.base_dir,
            chat_busy=chat_busy,
            profile=profile,
        )

    def _on_status(self, value: str) -> None:
        self._last_status = value
        self.status_changed.emit(value)

    # Compatibility surface the UI and the stage-1 tests rely on.
    @property
    def cfg(self) -> dict:
        return self.engine.cfg

    @property
    def tasks(self) -> list[dict]:
        return self.engine.tasks

    @property
    def metrics(self) -> dict:
        return self.engine.metrics

    @property
    def active_proc(self):
        return self.engine.active_proc

    def emit_metrics(self) -> None:
        self.engine.emit_metrics()

    def request_stop(self) -> None:
        self.engine.request_stop()

    def run(self) -> None:
        repo = Path(str(self.engine.cfg.get("repo_path", "") or "."))
        runlog = RunLog(
            self.base_dir,
            getattr(self.engine, "mode", "run"),
            repo,
            keep=int(self.engine.cfg.get("keep_logs", 20) or 20),
        )
        self.log_line.connect(runlog.write)
        try:
            self.engine.run()
        except Exception:
            self.engine.active_proc = None
            self.log_line.emit("err", "WORKER CRASH:\n" + traceback.format_exc())
            self.status_changed.emit("ERROR")
        finally:
            self.engine.active_proc = None
            runlog.finish(self._last_status, self.engine.metrics, self.engine.tasks)
            self.log_line.disconnect(runlog.write)


class ProbeWorker(QThread):
    """Probe every chat backend off the UI thread; vendors retire auth tiers without notice."""

    probe_done = Signal(str, str)

    def __init__(self, session):
        super().__init__()
        self.session = session

    def run(self) -> None:
        try:
            backend = self.session.ensure_backend(force=True)
        except Exception as exc:
            self.probe_done.emit("", str(exc))
            return
        self.probe_done.emit(backend.label(), "")


class ChatWorker(QThread):
    """One conversational turn, off the UI thread, against the persistent ACP session."""

    chunk = Signal(str)
    turn_done = Signal(dict)

    def __init__(self, session, plan, active_run=None):
        super().__init__()
        self.session = session
        self.plan = plan
        self.active_run = active_run

    def run(self) -> None:
        try:
            reply = self.session.send(
                self.plan,
                on_chunk=lambda text: self.chunk.emit(text),
                active_run=self.active_run,
            )
        except Exception:
            self.turn_done.emit({"text": "", "error": traceback.format_exc()})
            return
        self.turn_done.emit(
            {
                "text": reply.text,
                "error": reply.error,
                "stop_reason": reply.stop_reason,
                "duration_s": reply.duration_s,
                "turns": reply.turns,
            }
        )


class ThreeStepWorker(QThread):
    """One question, three critics in parallel, one deterministic merge.

    Each critic owns its session, so a refusal or a stall in one lane cannot silence the others;
    HAL merges the three bodies without asking a fourth model.
    """

    chunk = Signal(str, str)
    done = Signal(dict)

    def __init__(self, cfg, repo, question, paths, frame, backend, history_md, should_stop):
        super().__init__()
        self.cfg = dict(cfg)
        self.repo = repo
        self.question = question
        self.paths = list(paths)
        self.frame = frame
        self.backend = backend
        self.history_md = history_md
        self.should_stop = should_stop

    def run(self) -> None:
        try:
            merged, critics = run_three_step(
                self.cfg,
                self.repo,
                self.question,
                self.paths,
                frame=self.frame,
                backend=self.backend,
                history_md=self.history_md,
                should_stop=self.should_stop,
                on_chunk=lambda label, text: self.chunk.emit(label, text),
            )
        except Exception:
            self.done.emit({"text": "", "error": traceback.format_exc(), "critics": []})
            return
        self.done.emit({"text": merged, "error": "", "critics": critics})


class SpecWizardWorker(QThread):
    """One throwaway turn that proposes the six spec files. It cannot write: HAL does that."""

    done = Signal(dict)

    def __init__(self, cfg, repo, contract, facts, backend=None):
        super().__init__()
        self.cfg = dict(cfg)
        self.repo = repo
        self.contract = contract
        self.facts = dict(facts)
        self.backend = backend

    def run(self) -> None:
        session = None
        try:
            prompt = build_wizard_prompt(self.contract, self.facts)
            thread = ChatThread(self.repo, rubric_md="", transcript_dir=None, max_turns=2)
            session = ChatSession(self.cfg, self.repo, thread)
            if self.backend is not None:
                session.backend = self.backend
            reply = session.send(session.plan(prompt, []))
            self.done.emit({"text": reply.text or "", "error": reply.error or ""})
        except Exception:
            self.done.emit({"text": "", "error": traceback.format_exc()})
        finally:
            if session is not None:
                try:
                    session.close()
                except Exception:
                    pass


class MarkdownSpecPane(QWidget):
    """Reusable swappable .md file selector + live text editor."""

    def __init__(self, label: str, default_path: Path, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        top = QHBoxLayout()
        lbl = QLabel(label)
        lbl.setStyleSheet("color: #94a3b8; font-weight: 700; font-size: 11px;")
        self.ed_path = QLineEdit(str(default_path))
        btn_load = WhimsyButton("Load .md")
        btn_save = WhimsyButton("Save .md")
        btn_load.clicked.connect(self.browse_and_load)
        btn_save.clicked.connect(self.save_to_file)

        top.addWidget(lbl)
        top.addWidget(self.ed_path, 1)
        top.addWidget(btn_load)
        top.addWidget(btn_save)
        lay.addLayout(top)

        self.editor = QPlainTextEdit()
        self.editor.setFont(QFont("Consolas", 9))
        lay.addWidget(self.editor, 1)

        self.load_from_current_path()

    def load_from_current_path(self):
        p = Path(self.ed_path.text().strip())
        if p.is_file():
            self.editor.setPlainText(p.read_text(encoding="utf-8", errors="replace"))

    def browse_and_load(self):
        chosen, _ = QFileDialog.getOpenFileName(
            self, "Select Markdown Spec", str(PROMPTS_DIR), "Markdown (*.md);;Text (*.txt);;All (*.*)"
        )
        if chosen:
            self.ed_path.setText(chosen)
            self.load_from_current_path()

    def save_to_file(self):
        path_str = self.ed_path.text().strip()
        if not path_str:
            chosen, _ = QFileDialog.getSaveFileName(
                self, "Save Markdown Spec", str(PROMPTS_DIR), "Markdown (*.md)"
            )
            if not chosen:
                return
            path_str = chosen
            self.ed_path.setText(path_str)
        p = Path(path_str)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(self.editor.toPlainText(), encoding="utf-8")

    def text(self) -> str:
        return self.editor.toPlainText()

    def path_str(self) -> str:
        return self.ed_path.text().strip()


class SpecDraftsDialog(QDialog):
    """One row per drafted file, its diff, and an explicit Apply. Nothing lands without a click."""

    def __init__(self, base_dir, cfg, on_applied=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Spec drafts")
        self.resize(960, 600)
        self.base_dir = Path(base_dir)
        self.cfg = cfg
        self.on_applied = on_applied
        self._kinds: list[str] = []

        lay = QVBoxLayout(self)
        head = QLabel(
            "Drafts live in prompts/drafts/. Applying a file copies the current one into "
            "prompts/history/ first. The agent that wrote these never touched the disk."
        )
        head.setWordWrap(True)
        head.setStyleSheet("color:#94a3b8; font-size:11px;")
        lay.addWidget(head)

        body = QHBoxLayout()
        lay.addLayout(body, 1)
        self.list = QListWidget()
        self.list.setMaximumWidth(280)
        self.list.currentRowChanged.connect(self.on_select)
        body.addWidget(self.list)

        right = QVBoxLayout()
        body.addLayout(right, 1)
        self.diff = QPlainTextEdit()
        self.diff.setReadOnly(True)
        self.diff.setFont(QFont("Consolas", 9))
        right.addWidget(self.diff, 1)
        row = QHBoxLayout()
        self.btn_apply = WhimsyButton("Apply this file")
        self.btn_apply.clicked.connect(self.apply_current)
        self.btn_apply_all = WhimsyButton("Apply all changed")
        self.btn_apply_all.setObjectName("PrimaryBtn")
        self.btn_apply_all.clicked.connect(self.apply_all)
        btn_close = WhimsyButton("Close")
        btn_close.clicked.connect(self.accept)
        row.addWidget(self.btn_apply)
        row.addWidget(self.btn_apply_all)
        row.addStretch()
        row.addWidget(btn_close)
        right.addLayout(row)
        self.refresh()

    # -- state -------------------------------------------------------------
    def _current_path(self, kind: str) -> Path | None:
        raw = str(self.cfg.get(SPEC_BLOCKS[kind][1], "") or "").strip()
        return Path(raw) if raw else None

    def _old_text(self, kind: str) -> str:
        target = self._current_path(kind)
        if target is not None and target.is_file():
            return target.read_text(encoding="utf-8", errors="replace")
        return ""

    def status_for(self, kind: str) -> str:
        new = draft_text(self.base_dir, kind)
        old = self._old_text(kind)
        if not old.strip():
            return "new"
        return "unchanged" if old == new else "changed"

    def refresh(self) -> None:
        current = self.list.currentRow()
        self.list.blockSignals(True)
        self.list.clear()
        self._kinds = []
        for kind, (label, _key, _required) in SPEC_BLOCKS.items():
            if not draft_text(self.base_dir, kind).strip():
                continue
            item = QListWidgetItem(f"{label} — {self.status_for(kind)}")
            item.setData(Qt.UserRole, kind)
            self.list.addItem(item)
            self._kinds.append(kind)
        self.list.blockSignals(False)
        changed = [kind for kind in self._kinds if self.status_for(kind) != "unchanged"]
        self.btn_apply_all.setEnabled(bool(changed))
        if self._kinds:
            self.list.setCurrentRow(min(max(current, 0), len(self._kinds) - 1))
        else:
            self.diff.setPlainText("No drafts yet. Run 'Draft the specs (agent)' first.")

    def on_select(self, row: int) -> None:
        if row < 0 or row >= len(self._kinds):
            return
        kind = self._kinds[row]
        self.diff.setPlainText(
            diff_for(kind, self._old_text(kind), draft_text(self.base_dir, kind)) or "(identical)"
        )

    # -- apply -------------------------------------------------------------
    def _apply(self, kinds: list[str]) -> int:
        applied = 0
        for kind in kinds:
            target, backup = apply_draft(kind, self.base_dir, self.cfg)
            if target is None:
                continue
            applied += 1
            if self.on_applied is not None:
                self.on_applied(kind, target, backup)
        self.refresh()
        return applied

    def apply_current(self) -> None:
        row = self.list.currentRow()
        if 0 <= row < len(self._kinds):
            self._apply([self._kinds[row]])

    def apply_all(self) -> None:
        self._apply([kind for kind in self._kinds if self.status_for(kind) != "unchanged"])


EYE_COLORS = {
    "working": "#ff3b30",
    "warn": "#fbbf24",
    "done": "#34d399",
    "idle": "#c0392b",
}
EYE_STATE_FOR_STATUS = {
    "GRINDING": "working",
    "AUDITING": "working",
    "BUILDING": "working",
    "CONVERGED": "done",
    "PAUSED": "warn",
    "STOPPED": "warn",
    "BLOCKED": "warn",
    "ERROR": "warn",
    "IDLE": "idle",
}


class HalEye(QWidget):
    """Procedural HAL eye: a lit iris whose brightness follows agent activity."""

    clicked = Signal()
    context_requested = Signal(QPoint)

    def __init__(self, parent=None, size: int = 30, interactive: bool = True):
        super().__init__(parent)
        self._size = size
        self._interactive = bool(interactive)
        self._press_pos: QPoint | None = None
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self._state = "idle"
        self._activity = 0.25
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(70)
        self._timer.timeout.connect(self._pulse)
        self._timer.start()

    def state(self) -> str:
        return self._state

    def set_state(self, state: str) -> None:
        if state in EYE_COLORS:
            self._state = state
        self.update()

    def set_scale(self, scale: float) -> None:
        size = max(24, int(round(84 * max(0.5, min(2.0, float(scale))))))
        self._size = size
        self.setFixedSize(size, size)

    def set_activity(self, value: float) -> None:
        self._activity = max(0.0, min(1.0, float(value)))
        self.update()

    def _pulse(self) -> None:
        self._phase += 0.22
        if self._state == "working":
            self.update()

    def mousePressEvent(self, event) -> None:
        """A press on the eye must not reach ChromeBar, which would enter a system move.

        The header eye sits inside the title bar, so the default (ignored) press propagates to the
        parent and starts a window drag. Accepting it here is what separates a click from a drag.
        """
        if not self._interactive:
            super().mousePressEvent(event)
            return
        if event.button() == Qt.LeftButton:
            self._press_pos = event.globalPosition().toPoint()
            event.accept()
            return
        if event.button() == Qt.RightButton:
            self.context_requested.emit(event.globalPosition().toPoint())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if not self._interactive:
            super().mouseReleaseEvent(event)
            return
        if event.button() == Qt.LeftButton and self._press_pos is not None:
            moved = (event.globalPosition().toPoint() - self._press_pos).manhattanLength()
            self._press_pos = None
            event.accept()
            if moved < 4:
                self.clicked.emit()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        colour = QColor(EYE_COLORS[self._state])
        if self._state == "working":
            flicker = 0.75 + 0.25 * math.sin(self._phase)
        else:
            flicker = 0.55 + 0.45 * self._activity
        radius = self.width() / 2.0 - 1.0
        centre = QRectF(1.0, 1.0, radius * 2, radius * 2)

        glow = QColor(colour)
        glow.setAlphaF(0.18 + 0.32 * flicker)
        painter.setPen(Qt.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(centre.adjusted(-1.5, -1.5, 1.5, 1.5))

        iris = QRadialGradient(centre.center(), radius)
        bright = QColor(colour)
        bright.setAlphaF(min(1.0, 0.55 + 0.45 * flicker))
        iris.setColorAt(0.0, bright)
        dark = QColor(colour).darker(230)
        dark.setAlphaF(0.95)
        iris.setColorAt(0.75, dark)
        iris.setColorAt(1.0, QColor("#0a0d12"))
        painter.setBrush(iris)
        painter.drawEllipse(centre)

        pupil = QRectF(centre.center().x() - radius * 0.30, centre.center().y() - radius * 0.30,
                       radius * 0.60, radius * 0.60)
        painter.setBrush(QColor("#05070a"))
        painter.drawEllipse(pupil)

        highlight = QColor("#ffffff")
        highlight.setAlphaF(min(0.85, 0.35 + 0.5 * flicker))
        painter.setBrush(highlight)
        dot = max(2.0, radius * 0.20)
        painter.drawEllipse(
            QRectF(centre.center().x() - radius * 0.45, centre.center().y() - radius * 0.5, dot, dot)
        )


class HalEyeWindow(QWidget):
    """The folded HAL: a small frameless eye that stays above other windows."""

    def __init__(self, parent=None, size: int = 96):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(2)
        self.eye = HalEye(self, size, interactive=False)
        self.lbl = QLabel("HAL-1000")
        self.lbl.setAlignment(Qt.AlignCenter)
        self.lbl.setStyleSheet("color: #e8eeff; font-size: 10px; font-weight: 700;")
        lay.addWidget(self.eye, 0, Qt.AlignHCenter)
        lay.addWidget(self.lbl)
        self._drag = None
        self.setToolTip("HAL is folded. Click the eye to unfold; drag to move.")

    def state(self) -> str:
        return self.eye.state()

    def set_state(self, state: str) -> None:
        self.eye.set_state(state)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._drag = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self._drag is not None:
            moved = (event.globalPosition().toPoint() - self.frameGeometry().topLeft() - self._drag).manhattanLength()
            self._drag = None
            if moved < 4:
                self.eye.clicked.emit()
        super().mouseReleaseEvent(event)


class FoldOverlay(QWidget):
    """Mechanical origami: a few panels fold inward while the window collapses."""

    FRAMES = 30

    def __init__(self, parent, colour: str):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._colour = QColor(colour)
        self._step = 0
        self.setGeometry(parent.rect())
        self._timer = QTimer(self)
        self._timer.setInterval(14)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self.show()

    def _tick(self) -> None:
        self._step += 1
        if self._step >= self.FRAMES:
            self._timer.stop()
            self.hide()
            self.deleteLater()
            return
        self.update()

    def paintEvent(self, _event) -> None:
        progress = min(1.0, self._step / float(self.FRAMES))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        width, height = self.width(), self.height()
        panels = 5
        for index in range(panels):
            fold = max(0.0, progress - index * 0.06)
            if fold <= 0:
                continue
            y0 = height * index / panels
            y1 = height * (index + 1) / panels
            inset = width * 0.5 * fold
            colour = QColor(self._colour)
            colour.setAlphaF(0.10 + 0.35 * (1.0 - fold))
            painter.setBrush(colour)
            painter.setPen(QPen(QColor(255, 255, 255, 40), 1.0))
            painter.drawPolygon(
                QPolygonF(
                    [
                        QPointF(inset, y0 + height * 0.02 * fold),
                        QPointF(width - inset, y0),
                        QPointF(width - inset, y1),
                        QPointF(inset, y1 - height * 0.02 * fold),
                    ]
                )
            )


class ChatCard(QFrame):
    """One message in the transcript. Reviewer cards can hand themselves to the pipeline."""

    def __init__(
        self,
        role: str,
        text: str = "",
        parent=None,
        on_review=None,
        on_promote=None,
        on_queue=None,
    ):
        super().__init__(parent)
        self.setObjectName("ChatCard")
        self._role = role
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(4)

        head = QHBoxLayout()
        self.lbl_role = QLabel(role.upper())
        self.lbl_role.setStyleSheet("color: #94a3b8; font-weight: 700; font-size: 10px;")
        head.addWidget(self.lbl_role)
        head.addStretch()
        if role == "reviewer":
            btn_review = WhimsyButton("Send to 3-step review")
            btn_review.setToolTip("Ask the three specs this same question, in parallel")
            btn_review.clicked.connect(lambda: on_review(self.text()) if on_review else None)
            btn_promote = WhimsyButton("Promote into...")
            btn_promote.setToolTip("Write this answer into the rubric, contract, invariants or a plan")
            btn_promote.clicked.connect(lambda: on_promote(self.text()) if on_promote else None)
            head.addWidget(btn_review)
            if on_queue is not None:
                btn_queue = WhimsyButton("Queue")
                btn_queue.setToolTip("Parse this answer into queue tasks")
                btn_queue.clicked.connect(lambda: on_queue(self.text()))
                head.addWidget(btn_queue)
            head.addWidget(btn_promote)
        lay.addLayout(head)

        self.body = QLabel(text)
        self.body.setWordWrap(True)
        self.body.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.body.setStyleSheet("color: #e8f6ff;")
        lay.addWidget(self.body)

    def text(self) -> str:
        return self.body.text()

    def append(self, delta: str) -> None:
        self.body.setText(self.body.text() + delta)


class ChatTranscript(QScrollArea):
    """Read-only card list: scrollback, streaming, and a button on every reviewer answer."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ChatPane")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self._host = QWidget()
        self._lay = QVBoxLayout(self._host)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(6)
        self._lay.addStretch()
        self.setWidget(self._host)
        self._on_review = None
        self._on_promote = None
        self._on_queue = None
        self._stream: ChatCard | None = None
        self._named: dict[str, ChatCard] = {}

    def set_handlers(self, on_review, on_promote, on_queue=None) -> None:
        self._on_review = on_review
        self._on_promote = on_promote
        self._on_queue = on_queue

    def isReadOnly(self) -> bool:
        return True

    def toPlainText(self) -> str:
        """Compatibility for the many places that only want the transcript text."""
        return self.plain_text()

    def cards(self) -> list[ChatCard]:
        return self.findChildren(ChatCard)

    def add_message(self, role: str, text: str) -> ChatCard:
        card = ChatCard(role, text, self._host, self._on_review, self._on_promote, self._on_queue)
        self._lay.insertWidget(self._lay.count() - 1, card)
        self._stream = None
        self._scroll_to_end()
        return card

    def begin_stream(self, role: str = "reviewer") -> ChatCard:
        card = ChatCard(role, "", self._host, self._on_review, self._on_promote, self._on_queue)
        self._lay.insertWidget(self._lay.count() - 1, card)
        self._stream = card
        self._scroll_to_end()
        return card

    def append_stream(self, text: str) -> None:
        if self._stream is None:
            self.begin_stream("reviewer")
        assert self._stream is not None
        self._stream.append(text)
        self._scroll_to_end()

    def begin_named_stream(self, key: str, label: str) -> ChatCard:
        """One card per critic, so three parallel answers stream into their own lanes."""
        card = ChatCard(
            f"critic · {label}", "", self._host, self._on_review, self._on_promote, self._on_queue
        )
        self._lay.insertWidget(self._lay.count() - 1, card)
        self._named[key] = card
        self._stream = None
        self._scroll_to_end()
        return card

    def append_named(self, key: str, text: str) -> None:
        card = self._named.get(key)
        if card is None:
            card = self.begin_named_stream(key, key)
        card.append(text)
        self._scroll_to_end()

    def named_text(self, key: str) -> str:
        card = self._named.get(key)
        return card.text() if card is not None else ""

    def clear_named(self) -> None:
        self._named.clear()

    def plain_text(self) -> str:
        return "\n\n".join(card.text() for card in self.cards() if card.text().strip())

    def clear_log(self) -> None:
        for card in self.cards():
            card.setParent(None)
            card.deleteLater()
        self._stream = None
        self._named.clear()

    def _scroll_to_end(self) -> None:
        bar = self.verticalScrollBar()
        bar.setValue(bar.maximum())


class BurstOverlay(QWidget):
    """One expanding ring drawn over the window while a brother process boots."""

    FRAME_MS = 16
    FRAMES = 24

    def __init__(self, parent, center: QPoint, color: str = "#38bdf8"):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._center = center
        self._color = QColor(color)
        self._step = 0
        self.setGeometry(parent.rect())
        self._timer = QTimer(self)
        self._timer.setInterval(self.FRAME_MS)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self.show()

    def _tick(self) -> None:
        self._step += 1
        if self._step >= self.FRAMES:
            self._timer.stop()
            self.hide()
            self.deleteLater()
            return
        self.update()

    def paintEvent(self, _event) -> None:
        progress = self._step / float(self.FRAMES)
        radius = 14.0 + 110.0 * progress
        colour = QColor(self._color)
        colour.setAlpha(int(200 * (1.0 - progress)))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        pen = QPen(colour, 3.0)
        painter.setPen(pen)
        painter.drawEllipse(self._center, int(radius), int(radius))
        inner = QColor(self._color)
        inner.setAlpha(int(120 * (1.0 - progress)))
        painter.setPen(QPen(inner, 1.5))
        painter.drawEllipse(self._center, int(radius * 0.55), int(radius * 0.55))


class RevealText:
    """Reveal text letter by letter into a setter; any interaction finishes it instantly."""

    def __init__(
        self,
        setter: Callable[[str], None],
        interval_ms: int = 16,
        chars_per_tick: int = 4,
        parent: QWidget | None = None,
    ):
        self._setter = setter
        self._chars = max(1, int(chars_per_tick))
        self._text = ""
        self._index = 0
        self._timer = QTimer(parent)
        self._timer.setInterval(int(interval_ms))
        self._timer.timeout.connect(self._tick)

    def start(self, text: str) -> None:
        self._timer.stop()
        self._text = str(text or "")
        self._index = 0
        if not self._text:
            try:
                self._setter("")
            except RuntimeError:
                pass
            return
        try:
            self._setter("")
        except RuntimeError:
            return
        self._timer.start()

    def finish(self) -> None:
        self._timer.stop()
        if self._text:
            try:
                self._setter(self._text)
            except RuntimeError:
                return
            self._index = len(self._text)

    def is_running(self) -> bool:
        return self._timer.isActive()

    def _tick(self) -> None:
        self._index = min(len(self._text), self._index + self._chars)
        try:
            self._setter(self._text[: self._index])
        except RuntimeError:
            self._timer.stop()
            return
        if self._index >= len(self._text):
            self._timer.stop()



DOT_STATE_FOR_STATUS = {
    "GRINDING": "working",
    "AUDITING": "working",
    "BUILDING": "working",
    "CONVERGED": "done",
    "DONE": "done",
    "PAUSED": "warn",
    "STOPPED": "warn",
    "BLOCKED": "warn",
    "ERROR": "error",
    "FAILED": "error",
    "REFUSED": "error",
    "IDLE": "idle",
}


class ActivityDots(QWidget):
    """Three lights for what the agents are doing: still, breathing, or one red on a refusal."""

    COLORS = {
        "idle": QColor("#475569"),
        "working": QColor("#ff3b30"),
        "warn": QColor("#fbbf24"),
        "error": QColor("#ef4444"),
        "done": QColor("#34d399"),
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self._state = "idle"
        self._phase = 0.0
        self.setFixedSize(34, 18)
        self.setToolTip("Idle")
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._tick)

    def state(self) -> str:
        return self._state

    def set_state(self, state: str) -> None:
        state = state if state in self.COLORS else "idle"
        if state == self._state:
            return
        self._state = state
        self.setToolTip(
            {
                "idle": "Idle",
                "working": "An agent is working",
                "warn": "Stopped or blocked",
                "error": "Refused or failed",
                "done": "Done",
            }[state]
        )
        if state == "working":
            self._timer.start()
        else:
            self._timer.stop()
            self._phase = 0.0
        self.update()

    def _tick(self) -> None:
        self._phase = (self._phase + 0.12) % 1.0
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        centre_y = self.height() / 2
        colour = self.COLORS[self._state]
        for index in range(3):
            if self._state == "working":
                wave = 0.5 + 0.5 * math.sin((self._phase + index * 0.22) * 2 * math.pi)
                dot = QColor(colour)
                dot.setAlphaF(0.35 + 0.65 * wave)
                radius = 2.5 + 1.5 * wave
            elif self._state == "error":
                dot = QColor(colour) if index == 2 else QColor("#334155")
                radius = 3.5 if index == 2 else 2.5
            elif self._state == "warn":
                dot = QColor(colour)
                radius = 3.0
            elif self._state == "done":
                dot = QColor(colour)
                radius = 3.0
            else:
                dot = QColor(colour)
                radius = 2.5
            painter.setBrush(dot)
            x = 7 + index * 10
            painter.drawEllipse(
                int(x - radius), int(centre_y - radius), int(radius * 2), int(radius * 2)
            )


class WindowButton(QPushButton):
    """Flat title-bar button: hover fill, red for close. No theme dependency on purpose."""

    def __init__(self, glyph: str, danger: bool = False, parent=None):
        super().__init__(glyph, parent)
        self._scale = 1.0
        self.setFixedSize(40, 28)
        self.setFlat(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setToolTip({"✕": "Close", "□": "Maximize", "–": "Minimize", "⋯": "More"}.get(glyph, glyph))
        self._danger = danger

    def set_scale(self, scale: float) -> None:
        self._scale = max(0.5, min(2.0, float(scale)))
        self.setFixedSize(
            max(22, int(round(40 * self._scale))), max(16, int(round(28 * self._scale)))
        )
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if self.underMouse():
            painter.fillRect(self.rect(), QColor("#e81123" if self._danger else "#243044"))
            painter.setPen(QColor("#ffffff"))
        else:
            painter.setPen(QColor("#94a3b8"))
        painter.setFont(QFont("Segoe UI", max(8, int(round(10 * self._scale)))))
        painter.drawText(self.rect(), Qt.AlignCenter, self.text())


class ChromeBar(QWidget):
    """The window's own title bar: drag to move, double-click to maximize."""

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self._window = window
        self.setObjectName("ChromeBar")
        self._scale = 1.0
        self.setFixedHeight(96)

    def set_scale(self, scale: float) -> None:
        self._scale = max(0.5, min(2.0, float(scale)))
        self.setFixedHeight(max(48, int(round(96 * self._scale))))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            handle = self._window.windowHandle()
            if handle is not None and hasattr(handle, "startSystemMove"):
                handle.startSystemMove()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._window.toggle_maximized()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class ResizeGrip(QWidget):
    """Invisible edge strip that hands resizing to the window manager, so snap and DPI stay native."""

    def __init__(self, window, edges, cursor, parent=None):
        super().__init__(parent)
        self._window = window
        self._edges = edges
        self.setCursor(cursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            handle = self._window.windowHandle()
            if handle is not None and hasattr(handle, "startSystemResize"):
                handle.startSystemResize(self._edges)
                event.accept()
                return
        super().mousePressEvent(event)


ZOOM_MIN = 0.75
ZOOM_MAX = 1.75
ZOOM_STEP = 0.1

WS_THICKFRAME = 0x00040000
WS_MAXIMIZEBOX = 0x00010000
WS_MINIMIZEBOX = 0x00020000
WS_SYSMENU = 0x00080000
WM_NCCALCSIZE = 0x0083
WM_GETMINMAXINFO = 0x0024
GWL_STYLE = -16


def clamp_zoom(value, default: float = 1.0) -> float:
    """UI zoom stays in a range that cannot make the window unusable."""
    try:
        zoom = float(value)
    except (TypeError, ValueError):
        return default
    return max(ZOOM_MIN, min(ZOOM_MAX, round(zoom, 2)))


_WIN_STRUCTS: dict = {}


def _win_structs() -> dict:
    """ctypes mirrors of the two Windows structs the chrome has to answer, built once."""
    if _WIN_STRUCTS:
        return _WIN_STRUCTS
    import ctypes

    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    class RECT(ctypes.Structure):
        _fields_ = [
            ("left", ctypes.c_long),
            ("top", ctypes.c_long),
            ("right", ctypes.c_long),
            ("bottom", ctypes.c_long),
        ]

    class MINMAXINFO(ctypes.Structure):
        _fields_ = [
            ("ptReserved", POINT),
            ("ptMaxSize", POINT),
            ("ptMaxPosition", POINT),
            ("ptMinTrackSize", POINT),
            ("ptMaxTrackSize", POINT),
        ]

    class MONITORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", ctypes.c_ulong),
            ("rcMonitor", RECT),
            ("rcWork", RECT),
            ("dwFlags", ctypes.c_ulong),
        ]

    _WIN_STRUCTS.update(
        {"POINT": POINT, "RECT": RECT, "MINMAXINFO": MINMAXINFO, "MONITORINFO": MONITORINFO}
    )
    return _WIN_STRUCTS


def enable_native_snap(window) -> bool:
    """Give a frameless window the styles Windows needs to snap it to a screen edge.

    A `FramelessWindowHint` window is created without WS_THICKFRAME/WS_MAXIMIZEBOX, and Windows
    silently refuses to run its drag-snap and double-click-maximize logic for it. Adding the styles
    back (and handling WM_NCCALCSIZE ourselves) restores native moving, snapping and resizing while
    the header stays ours.
    """
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        hwnd = wintypes.HWND(int(window.winId()))
        get_long = getattr(user32, "GetWindowLongPtrW", None) or user32.GetWindowLongW
        set_long = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
        get_long.restype = ctypes.c_ssize_t
        get_long.argtypes = [wintypes.HWND, ctypes.c_int]
        set_long.restype = ctypes.c_ssize_t
        set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        style = int(get_long(hwnd, GWL_STYLE))
        wanted = style | WS_THICKFRAME | WS_MAXIMIZEBOX | WS_MINIMIZEBOX | WS_SYSMENU
        if wanted != style:
            set_long(hwnd, GWL_STYLE, wanted)
        user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x0020 | 0x0001 | 0x0002 | 0x0004 | 0x0010)
        return True
    except Exception:
        return False


class ZoomWheelFilter(QObject):
    """One Ctrl+wheel filter for the whole process.

    Installing the window itself as an application filter works for a single window and gets
    quadratic once a few exist (every event visits every filter), so the app owns exactly one and
    each window is found from the widget under the pointer.
    """

    _instance: "ZoomWheelFilter | None" = None

    @classmethod
    def instance(cls) -> "ZoomWheelFilter | None":
        return cls._instance

    @classmethod
    def install(cls) -> "ZoomWheelFilter | None":
        if cls._instance is not None:
            return cls._instance
        app = QApplication.instance()
        if app is None:
            return None
        cls._instance = cls(app)
        app.installEventFilter(cls._instance)
        return cls._instance

    @staticmethod
    def _window_for(obj):
        widget = obj if isinstance(obj, QWidget) else None
        window = widget.window() if widget is not None else None
        if isinstance(window, CompanionApp):
            return window
        active = QApplication.activeWindow()
        return active if isinstance(active, CompanionApp) else None

    def eventFilter(self, obj, event):
        if event.type() != QEvent.Wheel or not (event.modifiers() & Qt.ControlModifier):
            return False
        window = self._window_for(obj)
        if window is None or not hasattr(window, "_zoom_with_wheel"):
            return False
        return window._zoom_with_wheel(event)


def round_window_corners(window) -> bool:
    """Ask DWM for Windows 11 rounded corners and a dark frame; a no-op everywhere else."""
    if os.name != "nt":
        return False
    try:
        import ctypes

        dwm = ctypes.windll.dwmapi
        hwnd = ctypes.c_void_p(int(window.winId()))
        preference = ctypes.c_int(2)  # DWMWCP_ROUND
        dwm.DwmSetWindowAttribute(hwnd, ctypes.c_int(33), ctypes.byref(preference), ctypes.sizeof(preference))
        dark = ctypes.c_int(1)
        dwm.DwmSetWindowAttribute(hwnd, ctypes.c_int(20), ctypes.byref(dark), ctypes.sizeof(dark))
        return True
    except Exception:
        return False


DITHER_CELL = 16
DITHER_FRAMES = 22
DITHER_TICK_MS = 16

BANNER_INFO_MS = 6000
BANNER_WARN_MS = 12000
BANNER_COLORS = {"info": "#38bdf8", "warn": "#fbbf24", "error": "#ef4444"}


class BannerLabel(QLabel):
    """The header banner: clickable to dismiss, and it must not sit there forever."""

    clicked = Signal()
    hovered = Signal(bool)

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def enterEvent(self, event):
        super().enterEvent(event)
        self.hovered.emit(True)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.hovered.emit(False)


class DitherOverlay(QWidget):
    """Star-granular dither dissolve for window open and close only.

    Every cell carries its own random threshold, so the edge looks scattered instead of a shrinking
    box. ``mode="in"`` is a child widget painting dark cells that evaporate off the live window;
    ``mode="out"`` is a frameless top-level painting a snapshot cell by cell onto the desktop, since
    a child widget cannot reveal what is behind its window.
    """

    finished = Signal()

    def __init__(self, parent=None, mode: str = "in", snapshot: QPixmap | None = None, accent: str = "#38bdf8"):
        super().__init__(parent)
        self.mode = mode
        self._snapshot = snapshot
        self._accent = QColor(accent)
        self.progress = 0.0
        self._frame = 0
        self._cells: list[tuple[QRect, float]] = []
        self._grid_for = (0, 0)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        if mode == "out":
            self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
            self.setAttribute(Qt.WA_TranslucentBackground, True)
            self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self._timer = QTimer(self)
        self._timer.setInterval(DITHER_TICK_MS)
        self._timer.timeout.connect(self._tick)
        self._rebuild()

    # -- geometry ---------------------------------------------------------
    def _rebuild(self) -> None:
        width = max(1, self.width())
        height = max(1, self.height())
        self._grid_for = (width, height)
        cols = max(6, width // DITHER_CELL)
        rows = max(4, height // DITHER_CELL)
        cell_w = width / cols
        cell_h = height / rows
        rng = random.Random(0xC0FFEE)
        self._cells = [
            (
                QRect(
                    int(col * cell_w),
                    int(row * cell_h),
                    int(cell_w) + 1,
                    int(cell_h) + 1,
                ),
                rng.random() * 0.82,
            )
            for row in range(rows)
            for col in range(cols)
        ]

    def cells(self) -> list[tuple[QRect, float]]:
        self._ensure_cells()
        return list(self._cells)

    def _ensure_cells(self) -> None:
        """A child that has not been shown yet can resize without Qt delivering resizeEvent."""
        if self._grid_for != (max(1, self.width()), max(1, self.height())):
            self._rebuild()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._rebuild()

    # -- animation --------------------------------------------------------
    def _local(self, threshold: float) -> float:
        # 0.18 so even the last cell (threshold 0.82) is fully gone at progress 1.0.
        span = 0.18
        return max(0.0, min(1.0, (self.progress - threshold) / span))

    def paintEvent(self, event) -> None:
        self._ensure_cells()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, False)
        snapshot = self._snapshot
        ratio = snapshot.devicePixelRatio() if snapshot is not None else 1.0
        dark = QColor(6, 8, 14)
        for rect, threshold in self._cells:
            local = self._local(threshold)
            if local >= 1.0:
                continue
            if self.mode == "out" and snapshot is not None:
                painter.setOpacity(1.0 - local)
                source = QRect(
                    int(rect.x() * ratio),
                    int(rect.y() * ratio),
                    int(rect.width() * ratio),
                    int(rect.height() * ratio),
                )
                painter.drawPixmap(rect, snapshot, source)
            else:
                dark.setAlphaF(1.0 - local)
                painter.fillRect(rect, dark)
            if 0.02 < local < 0.98:
                glint = QColor(self._accent)
                glint.setAlphaF(math.sin(math.pi * local) * 0.9)
                painter.setOpacity(1.0)
                painter.setPen(QPen(glint, 1))
                centre = rect.center()
                radius = max(1, rect.width() // 4)
                painter.drawLine(centre.x() - radius, centre.y(), centre.x() + radius, centre.y())
                painter.drawLine(centre.x(), centre.y() - radius, centre.x(), centre.y() + radius)

    def _tick(self) -> None:
        self._frame += 1
        self.progress = min(1.0, self._frame / DITHER_FRAMES)
        self.update()
        if self._frame >= DITHER_FRAMES:
            self._timer.stop()
            self.hide()
            self.finished.emit()

    def start(self) -> None:
        self.progress = 0.0
        self._frame = 0
        self.show()
        self.raise_()
        self.update()
        self._timer.start()


class WorkspaceRail(QWidget):
    """Left rail: known workspaces on top, audit profiles below, and a spine when collapsed."""

    chosen = Signal(str)
    profile = Signal(str)
    new_workspace = Signal()
    open_folder = Signal()
    collapsed = Signal(bool)

    EXPANDED = 200
    SPINE = 44

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("WorkspaceRail")
        self.setFixedWidth(self.EXPANDED)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 6, 4, 6)
        lay.setSpacing(4)

        head = QHBoxLayout()
        self.lbl_title = QLabel("WORKSPACES")
        self.lbl_title.setStyleSheet("color:#94a3b8; font-weight:700; font-size:10px;")
        self.btn_collapse = WhimsyButton("\u00ab")
        self.btn_collapse.setFixedWidth(26)
        self.btn_collapse.setToolTip("Collapse the rail to a spine")
        self.btn_collapse.clicked.connect(lambda: self.set_collapsed(True))
        head.addWidget(self.lbl_title)
        head.addStretch()
        head.addWidget(self.btn_collapse)
        lay.addLayout(head)

        self.btn_spine = WhimsyButton("\u2630")
        self.btn_spine.setToolTip("Expand the rail")
        self.btn_spine.clicked.connect(lambda: self.set_collapsed(False))
        self.btn_spine.setVisible(False)
        lay.addWidget(self.btn_spine)

        self.workspaces = QListWidget()
        self.workspaces.setMaximumHeight(200)
        self.workspaces.currentItemChanged.connect(self._on_workspace_row)
        lay.addWidget(self.workspaces)

        self.lbl_profiles = QLabel("PROFILES")
        self.lbl_profiles.setStyleSheet("color:#94a3b8; font-weight:700; font-size:10px;")
        lay.addWidget(self.lbl_profiles)
        self.profiles = QListWidget()
        self.profiles.currentItemChanged.connect(self._on_profile_row)
        lay.addWidget(self.profiles, 1)

        foot = QVBoxLayout()
        self.btn_new = WhimsyButton("New workspace")
        self.btn_new.clicked.connect(self.new_workspace.emit)
        self.btn_open = WhimsyButton("Open folder...")
        self.btn_open.clicked.connect(self.open_folder.emit)
        foot.addWidget(self.btn_new)
        foot.addWidget(self.btn_open)
        lay.addLayout(foot)

    # -- state -------------------------------------------------------------
    def set_rows(self, rows: list[tuple[str, str, int]], active: str) -> None:
        self.workspaces.blockSignals(True)
        self.workspaces.clear()
        for key, label, queued in rows:
            text = label if not queued else f"{label}  ({queued})"
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, key)
            item.setToolTip(key)
            self.workspaces.addItem(item)
            if key == active:
                self.workspaces.setCurrentItem(item)
        self.workspaces.blockSignals(False)

    def set_profiles(self, rows: list[tuple[str, str]], active: str) -> None:
        self.profiles.blockSignals(True)
        self.profiles.clear()
        for key, name in rows:
            item = QListWidgetItem(f"\u25cf {name}" if key == active else name)
            item.setData(Qt.UserRole, key)
            self.profiles.addItem(item)
            if key == active:
                self.profiles.setCurrentItem(item)
        self.profiles.blockSignals(False)

    def set_collapsed(self, collapsed: bool) -> None:
        self.setFixedWidth(self.SPINE if collapsed else self.EXPANDED)
        for widget in (
            self.lbl_title,
            self.btn_collapse,
            self.workspaces,
            self.lbl_profiles,
            self.profiles,
            self.btn_new,
            self.btn_open,
        ):
            widget.setVisible(not collapsed)
        self.btn_spine.setVisible(collapsed)
        self.collapsed.emit(bool(collapsed))

    def is_collapsed(self) -> bool:
        return self.width() <= self.SPINE

    # -- clicks ------------------------------------------------------------
    def _on_workspace_row(self, current, _previous) -> None:
        if current is None:
            return
        self.chosen.emit(str(current.data(Qt.UserRole)))

    def _on_profile_row(self, current, _previous) -> None:
        if current is None:
            return
        self.profile.emit(str(current.data(Qt.UserRole)))


class ReviewCard(QFrame):
    """One spec file's slice of a review: the critique above, the proposed rewrite below."""

    try_again = Signal(str)
    send_to_prompts = Signal(str)

    def __init__(self, key: str, label: str, parent=None):
        super().__init__(parent)
        self.key = key
        self.setObjectName("ReviewCard")
        self.setStyleSheet(
            "#ReviewCard { background:#0b1220; border:1px solid #1e293b; border-radius:8px; }"
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 8)
        lay.setSpacing(4)

        top = QHBoxLayout()
        self.lbl_label = QLabel(label)
        self.lbl_label.setStyleSheet("color:#e2e8f0; font-weight:700; font-size:11px;")
        self.lbl_verdict = QLabel("")
        self.lbl_meta = QLabel("")
        self.lbl_meta.setStyleSheet("color:#94a3b8; font-size:10px;")
        top.addWidget(self.lbl_label)
        top.addWidget(self.lbl_verdict)
        top.addStretch()
        top.addWidget(self.lbl_meta)
        lay.addLayout(top)

        self.critique = QPlainTextEdit()
        self.critique.setReadOnly(True)
        self.critique.setFont(QFont("Consolas", 8))
        self.critique.setPlaceholderText("no critique from this lane")
        self.critique.setMinimumHeight(74)
        self.critique.setMaximumHeight(120)
        self.critique.setObjectName("ReviewCritique")
        lay.addWidget(self.critique)

        self.rewrite = QPlainTextEdit()
        self.rewrite.setReadOnly(True)
        self.rewrite.setFont(QFont("Consolas", 8))
        self.rewrite.setPlaceholderText("waiting for a rewrite...")
        self.rewrite.setMinimumHeight(120)
        self.rewrite.setObjectName("ReviewRewrite")
        lay.addWidget(self.rewrite, 1)

        row = QHBoxLayout()
        self.btn_try = WhimsyButton("Try again?")
        self.btn_try.setToolTip("Rewrite only this file from its critique")
        self.btn_try.clicked.connect(lambda: self.try_again.emit(self.key))
        self.btn_send = WhimsyButton("Send to prompts")
        self.btn_send.setToolTip("Fill the matching Prompts pane; nothing is written to disk")
        self.btn_send.clicked.connect(lambda: self.send_to_prompts.emit(self.key))
        row.addWidget(self.btn_try)
        row.addWidget(self.btn_send)
        row.addStretch()
        lay.addLayout(row)

    def set_row(self, row: dict) -> None:
        self.lbl_label.setText(str(row.get("label") or self.key.upper()))
        verdict = str(row.get("verdict") or "unclear")
        colour = {"blocking": "#ef4444", "clear": "#34d399"}.get(verdict, "#94a3b8")
        self.lbl_verdict.setText(verdict)
        self.lbl_verdict.setStyleSheet(
            f"color:{colour}; border:1px solid {colour}55; border-radius:6px;"
            "padding:0px 5px; font-size:9px; font-weight:700;"
        )
        seconds = row.get("seconds") or 0
        error = str(row.get("error") or "")
        self.lbl_meta.setText(f"{float(seconds):.1f}s" + (" - error" if error else ""))
        body = str(row.get("critique") or "")
        if error and not body:
            body = f"(this lane failed: {error})"
        self.critique.setPlainText(body)
        self.set_rewrite(str(row.get("rewrite") or ""))

    def set_rewrite(self, text: str) -> None:
        self.rewrite.setPlaceholderText("waiting for a rewrite...")
        self.rewrite.setPlainText(text)

    def set_pending(self) -> None:
        self.rewrite.setPlainText("")
        self.rewrite.setPlaceholderText("rewriting this file...")


class ReviewDrawer(QWidget):
    """Right-hand review sheet: three stacked cards, one per spec file."""

    try_again = Signal(str)
    send = Signal(str)
    rewrite_all = Signal()
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(460)
        self.setVisible(False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)

        head = QHBoxLayout()
        title = QLabel("ADVERSARIAL REVIEW")
        title.setStyleSheet("color:#e2e8f0; font-weight:700; font-size:11px;")
        self.lbl_stamp = QLabel("")
        self.lbl_stamp.setStyleSheet("color:#94a3b8; font-size:10px;")
        self.btn_all = WhimsyButton("Rewrite all 3")
        self.btn_all.setToolTip("One writer turn for every file, in labelled blocks")
        self.btn_all.clicked.connect(self.rewrite_all.emit)
        btn_close = WhimsyButton("\u2715")
        btn_close.setFixedWidth(30)
        btn_close.clicked.connect(self.closed.emit)
        head.addWidget(title)
        head.addWidget(self.lbl_stamp)
        head.addStretch()
        head.addWidget(self.btn_all)
        head.addWidget(btn_close)
        lay.addLayout(head)

        self.hint = QLabel(
            "Critique on top, HAL's proposed rewrite below. Send to prompts only fills the pane."
        )
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet("color:#94a3b8; font-size:10px;")
        lay.addWidget(self.hint)
        self.lbl_agents = QLabel("")
        self.lbl_agents.setStyleSheet("color:#64748b; font-size:10px;")
        lay.addWidget(self.lbl_agents)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        holder = QWidget()
        self.cards_layout = QVBoxLayout(holder)
        self.cards_layout.setContentsMargins(0, 0, 0, 0)
        self.cards_layout.setSpacing(6)
        self.cards: dict[str, ReviewCard] = {}
        to_review = {spec: review for review, spec in REVIEW_TO_SPEC.items()}
        for key, (label, _cfg_key, _required) in SPEC_BLOCKS.items():
            review_key = to_review.get(key)
            if review_key is None:
                continue
            card = ReviewCard(review_key, label)
            card.try_again.connect(self.try_again.emit)
            card.send_to_prompts.connect(self.send.emit)
            self.cards[review_key] = card
            self.cards_layout.addWidget(card)
        self.cards_layout.addStretch()
        scroll.setWidget(holder)
        lay.addWidget(scroll, 1)

    def load(self, record: dict) -> None:
        self.lbl_stamp.setText(str(record.get("stamp") or ""))
        for row in record.get("rows") or []:
            card = self.cards.get(str(row.get("key") or ""))
            if card is not None:
                card.set_row(row)

    def set_pending(self, keys: list[str]) -> None:
        for key in keys:
            card = self.cards.get(key)
            if card is not None:
                card.set_pending()

    def set_rewrites(self, rewrites: dict[str, str]) -> None:
        for key, text in rewrites.items():
            card = self.cards.get(key)
            if card is not None:
                card.set_rewrite(text)

    def card_rect(self, key: str):
        card = self.cards.get(key)
        if card is None:
            return None
        return QRect(card.mapToGlobal(card.rect().topLeft()), card.size())


class SpecRewriteWorker(QThread):
    """One read-only turn that rewrites the requested spec files from their critiques."""

    done = Signal(dict)

    def __init__(self, cfg, repo, targets, facts, merged="", backend=None):
        super().__init__()
        self.cfg = dict(cfg)
        self.repo = repo
        self.targets = dict(targets)
        self.facts = dict(facts)
        self.merged = merged
        self.backend = backend

    def run(self) -> None:
        session = None
        keys = list(self.targets)
        try:
            prompt = build_rewrite_prompt(self.targets, self.facts, self.merged)
            thread = ChatThread(self.repo, rubric_md="", transcript_dir=None, max_turns=2)
            session = ChatSession(self.cfg, self.repo, thread)
            if self.backend is not None:
                session.backend = self.backend
            reply = session.send(session.plan(prompt, []))
            self.done.emit({"text": reply.text or "", "error": reply.error or "", "targets": keys})
        except Exception:
            self.done.emit({"text": "", "error": traceback.format_exc(), "targets": keys})
        finally:
            if session is not None:
                try:
                    session.close()
                except Exception:
                    pass


class PlanWorker(QThread):
    """One read-only planner turn: findings in, Markdown plan plus a JSON queue out."""

    done = Signal(dict)

    def __init__(self, cfg, repo, intent, findings, facts, backend=None):
        super().__init__()
        self.cfg = dict(cfg)
        self.repo = repo
        self.intent = intent
        self.findings = list(findings)
        self.facts = dict(facts)
        self.backend = backend

    def run(self) -> None:
        session = None
        try:
            prompt = build_plan_prompt(self.intent, self.findings, self.facts)
            thread = ChatThread(self.repo, rubric_md="", transcript_dir=None, max_turns=2)
            session = ChatSession(self.cfg, self.repo, thread)
            if self.backend is not None:
                session.backend = self.backend
            reply = session.send(session.plan(prompt, []))
            self.done.emit({"text": reply.text or "", "error": reply.error or ""})
        except Exception:
            self.done.emit({"text": "", "error": traceback.format_exc()})
        finally:
            if session is not None:
                try:
                    session.close()
                except Exception:
                    pass


class IntentComposer(QPlainTextEdit):
    """A chat-style composer: Enter sends, Shift+Enter breaks the line, nothing else surprises you."""

    submitted = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("IntentBox")
        self.setPlaceholderText(
            "Describe what the audit should find. Enter sends, Shift+Enter starts a new line."
        )
        self.setTabChangesFocus(True)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and not (
            event.modifiers() & Qt.ShiftModifier
        ):
            event.accept()
            self.submitted.emit()
            return
        super().keyPressEvent(event)


class ScopePicker(QDialog):
    """Tick the folders this run may read. Nothing outside the repo, nothing hidden, no free text."""

    def __init__(self, repo: Path, selected: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Audit scope")
        self.repo = Path(repo)
        self._checks: dict[str, QCheckBox] = {}
        layout = QVBoxLayout(self)
        layout.setSpacing(6)
        head = QLabel("The auditor reads only these folders. Nothing else in the repo is sent.")
        head.setWordWrap(True)
        layout.addWidget(head)
        self.list_host = QWidget()
        self.list_layout = QVBoxLayout(self.list_host)
        self.list_layout.setContentsMargins(0, 0, 0, 0)
        self.list_layout.setSpacing(2)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.list_host)
        layout.addWidget(scroll, 1)
        self.empty = QLabel("")
        self.empty.setStyleSheet("color:#64748b; font-size:10px;")
        layout.addWidget(self.empty)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._load(selected)
        self.resize(420, 480)

    def _folders(self) -> list[str]:
        found: list[str] = []
        try:
            for child in sorted(self.repo.iterdir()):
                if not child.is_dir() or child.name.startswith("."):
                    continue
                if child.name in {"node_modules", "__pycache__", "bin", "obj", "target", "runs"}:
                    continue
                found.append(child.name)
                for grand in sorted(child.iterdir()):
                    if grand.is_dir() and not grand.name.startswith(".") and grand.name not in {
                        "node_modules",
                        "__pycache__",
                        "bin",
                        "obj",
                        "target",
                    }:
                        found.append(f"{child.name}/{grand.name}")
        except OSError:
            pass
        return found[:200]

    def _load(self, selected: list[str]) -> None:
        wanted = {item.strip().strip("/") for item in selected if item.strip()}
        folders = self._folders()
        if not self.repo.is_dir():
            self.empty.setText(f"Repo folder not found: {self.repo}")
        elif not folders:
            self.empty.setText("This repo has no subfolders: the audit will read the repo root.")
        for name in folders:
            box = QCheckBox(name)
            box.setChecked(name in wanted)
            self._checks[name] = box
            self.list_layout.addWidget(box)
        self.list_layout.addStretch()

    def chosen(self) -> list[str]:
        """Ticked folders, with children folded into a ticked parent: the auditor walks each one anyway."""
        picked = [name for name, box in self._checks.items() if box.isChecked()]
        return [name for name in picked if not any(name.startswith(other + "/") for other in picked)]


class CompanionApp(QMainWindow):
    def __init__(self, workspace: Workspace | None = None, startup_profile: str = "", handoff_path: str = ""):
        super().__init__()
        self._startup_profile = startup_profile
        self._handoff_path = handoff_path
        self.ctx = WorkspaceContext(ws=(workspace or Workspace.main(APP_DIR)).ensure())
        self._contexts: dict[str, WorkspaceContext] = {self.ctx.key: self.ctx}
        self._warm_order: list[str] = [self.ctx.key]
        self.setWindowTitle(
            "HAL-1000 - Harness for Adversarial Loops"
            if not self.ws.is_sibling
            else f"HAL-1000 - {self.ws.root.name}"
        )
        self.setWindowFlag(Qt.FramelessWindowHint, True)
        self.resize(1080, 680)
        self.setMinimumSize(740, 500)
        self._grips: list[ResizeGrip] = []
        self._chrome_applied = False
        self.worker: PipelineWorker | None = None
        self._worker_tasks: list[dict] | None = None
        self.chat_worker: ChatWorker | None = None
        self.three_step_worker: ThreeStepWorker | None = None
        self.spec_wizard: SpecWizardWorker | None = None
        self.rewrite_worker: SpecRewriteWorker | None = None
        self._review_record: dict | None = None
        self._review_flight = None
        self._audit_run = None
        self.plan_worker: PlanWorker | None = None
        self.pipeline = PipelineState()
        self._tab_ghost: QPixmap | None = None
        self._tab_ghosts: list = []
        self._spec_dialog: SpecDraftsDialog | None = None
        self.probe_worker: ProbeWorker | None = None
        self.chat_session = None
        self.chat_thread = None
        self.chat_attachments: list[Path] = []
        self.chat_frame: Capture | None = None
        self.chat_include_frame = False
        self._chat_stop = False
        self._three_step_stop = False
        self._backend_persisted = False
        self._quitting = False
        self._dither_in_played = False
        self._dither_closed = False
        self._dither: DitherOverlay | None = None
        self._dither_ghost: DitherOverlay | None = None
        self.cfg = self._migrate_config(self.load_config())
        self._prompt_note = self._prepare_prompts()
        self.whimsy_level = str(self.cfg.get("whimsy_level", "full") or "full").lower()
        self.sounds = SoundBank(volume=0.2)
        self.sounds.enabled = bool(self.cfg.get("whimsy_mute", False)) is False
        self.theme_name = str(self.cfg.get("theme", DEFAULT_THEME) or DEFAULT_THEME).lower()
        self.ui_zoom = clamp_zoom(self.cfg.get("ui_zoom", 1.0))
        self.ui_mode = str(self.cfg.get("ui_mode", "simple") or "simple").lower()
        self._power_was_armed = bool(self.cfg.get("sleep_armed", False))
        if self._power_was_armed:
            # Reconfirmation policy: a power action never survives a restart still armed.
            self.cfg["sleep_armed"] = False
        self.tasks = self.load_queue()
        self.profiles_store = ProfileStore(self.ws.profiles_file)
        self.runs_store = RunStore(self.ws.root)
        self.active_profile_id = str(self.cfg.get("active_profile_id", "") or "")
        self.audit_findings: list[dict] = []
        # Before build_ui: the header wires the banner's click and hover handlers to this timer.
        self._banner_severity = "info"
        self._banner_pending = 0
        self._banner_hovered = False
        self._banner_timer = QTimer(self)
        self._banner_timer.setSingleShot(True)
        self._banner_timer.timeout.connect(self._clear_banner)
        self.build_ui()
        if getattr(self, "_prompt_note", ""):
            self.append_log("sys", self._prompt_note)
        self._tab_effects: dict = {}
        self._benchmark_active = False
        self.tabs.currentChanged.connect(self.on_tab_changed)
        self._answer_reveal = RevealText(self.answer_pane.setPlainText, parent=self)
        self._banner_reveal = RevealText(self.lbl_banner.setText, chars_per_tick=3, parent=self)
        self.refresh_queue_ui()
        self.refresh_profiles()
        self.refresh_gate_pin_label()
        self._adopt_startup(self._startup_profile, self._handoff_path)
        self._setup_tray()
        self.apply_theme(self.theme_name, persist=False)
        self._restore_rail()
        self.refresh_rail()
        self.refresh_agent_labels()
        self._wire_whimsy()
        self._install_zoom_shortcuts()
        self.lbl_status.set_state("IDLE", self._motion_enabled())
        self.accent_bar.set_state("IDLE", self._whimsy_on())
        self.step_bar.set_motion(self._motion_enabled())
        self._sync_step_bar()
        try:
            self._capture_store().prune()
        except OSError as exc:
            self.append_log("warn", f"capture retention skipped: {exc}")
        if self._power_was_armed:
            self._show_banner("Power action was armed last launch - re-arm it in Setup & Gate.")
            self.ws.config_file.write_text(json.dumps(self.cfg, indent=2), encoding="utf-8")
        self._spend_last: tuple[float, float] | None = None
        self._spend_rate: float | None = None
        self._history_cache: tuple[float | None, list] = (None, [])
        self._telemetry_timer = QTimer(self)
        self._telemetry_timer.setInterval(250)
        self._telemetry_timer.timeout.connect(self._telemetry_tick)
        self._telemetry_timer.start()
        self._telemetry_tick()

    # -- active workspace context -----------------------------------------
    @property
    def ws(self) -> Workspace:
        return self.ctx.ws

    @ws.setter
    def ws(self, value: Workspace) -> None:
        self.ctx.ws = value

    @property
    def cfg(self) -> dict:
        return self.ctx.cfg

    @cfg.setter
    def cfg(self, value: dict) -> None:
        self.ctx.cfg = value

    def _show_banner(self, text: str, severity: str = "info") -> None:
        """Newest message wins, but it leaves: info 6 s, warning 12 s, errors only on a click."""
        if not text:
            self._clear_banner()
            return
        if not self.lbl_banner.isHidden():
            self._banner_pending += 1
            self.lbl_banner_more.setText(f"+{self._banner_pending}")
            self.lbl_banner_more.setVisible(True)
        self._banner_severity = severity if severity in BANNER_COLORS else "info"
        colour = BANNER_COLORS[self._banner_severity]
        self.lbl_banner.setStyleSheet(
            f"color:{colour}; border:1px solid {colour}66; border-radius:7px;"
            "padding:1px 8px; font-size:11px; font-weight:700;"
        )
        self.lbl_banner.setVisible(True)
        if self._reveal_enabled("banner"):
            self._banner_reveal.start(text)
        else:
            self.lbl_banner.setText(text)
        self._banner_timer.stop()
        duration = self._banner_duration()
        if duration and not self._banner_hovered:
            self._banner_timer.start(duration)

    def _banner_duration(self) -> int:
        if self._banner_severity == "error":
            return 0
        return BANNER_WARN_MS if self._banner_severity == "warn" else BANNER_INFO_MS

    def _clear_banner(self) -> None:
        timer = getattr(self, "_banner_timer", None)
        if timer is not None:
            timer.stop()
        self._banner_pending = 0
        self._banner_hovered = False
        self.lbl_banner.setText("")
        self.lbl_banner.setVisible(False)
        self.lbl_banner_more.setText("")
        self.lbl_banner_more.setVisible(False)

    def _on_banner_hover(self, inside: bool) -> None:
        self._banner_hovered = bool(inside)
        self._banner_timer.stop()
        if not inside and not self.lbl_banner.isHidden():
            duration = self._banner_duration()
            if duration:
                self._banner_timer.start(duration)

    def _open_console_from_banner(self) -> None:
        self._reveal_right_panel(getattr(self, "console_panel", None))

    def _reveal_right_panel(self, panel) -> None:
        """A hidden developer dock cannot become current: Simple steps aside for it."""
        if panel is None:
            return
        index = self.right_tabs.indexOf(panel)
        if index < 0:
            return
        if not self.right_tabs.isTabVisible(index):
            self.set_ui_mode("expert")
        self.right_tabs.setCurrentWidget(panel)

    def on_tab_changed(self, index: int) -> None:
        """Cross-fade: the page you left dissolves over the one you picked, which settles in."""
        if self.tabs.tabText(index) == "Audits":
            self.refresh_trend()
        if not self._reveal_enabled("banner"):
            return
        page = self.tabs.widget(index)
        if page is None:
            return
        ghost, self._tab_ghost = self._tab_ghost, None
        if ghost is not None and not ghost.isNull():
            self._fade_ghost_out(page, ghost)
        effect = self._tab_effects.get(page)
        if effect is None:
            effect = QGraphicsOpacityEffect(page)
            page.setGraphicsEffect(effect)
            self._tab_effects[page] = effect
        fade = QPropertyAnimation(effect, b"opacity", self)
        fade.setDuration(220)
        fade.setStartValue(0.0)
        fade.setEndValue(1.0)
        # A damped spring: it arrives, brushes past, and settles. Anything bouncier reads as a bug.
        spring = QEasingCurve(QEasingCurve.OutBack)
        spring.setOvershoot(1.4)
        fade.setEasingCurve(spring)
        fade.start(QAbstractAnimation.DeleteWhenStopped)
        layout = page.layout()
        if layout is not None:
            float_up = QVariantAnimation(self)
            float_up.setDuration(320)
            for step, offset in ((0.0, 18.0), (0.45, 2.4), (0.7, 0.8), (0.86, 0.2), (1.0, 0.0)):
                float_up.setKeyValueAt(step, offset)
            float_up.valueChanged.connect(
                lambda value, lay=layout: lay.setContentsMargins(0, max(0, int(value)), 0, 0)
            )
            float_up.start(QAbstractAnimation.DeleteWhenStopped)

    def _capture_tab_ghost(self, index: int) -> None:
        """Grab the outgoing page before Qt hides it; a hidden widget cannot be painted again."""
        if not self._reveal_enabled("banner"):
            self._tab_ghost = None
            return
        page = self.tabs.widget(index)
        if page is None or not page.isVisible():
            self._tab_ghost = None
            return
        try:
            self._tab_ghost = page.grab()
        except Exception:
            self._tab_ghost = None

    def _fade_ghost_out(self, page: QWidget, ghost: QPixmap) -> None:
        """The old page as a still image over the new one, dissolving in 150 ms.

        Parented to the tab widget, not to the page: the page already carries its own opacity effect
        and effects do not nest well.
        """
        if page.width() <= 0 or page.height() <= 0:
            return
        label = QLabel(self.tabs)
        label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        label.setScaledContents(True)
        label.setPixmap(ghost)
        label.setGeometry(QRect(page.mapTo(self.tabs, QPoint(0, 0)), page.size()))
        label.show()
        label.raise_()
        effect = QGraphicsOpacityEffect(label)
        label.setGraphicsEffect(effect)
        fade = QPropertyAnimation(effect, b"opacity", label)
        fade.setDuration(150)
        fade.setStartValue(1.0)
        fade.setEndValue(0.0)
        fade.setEasingCurve(QEasingCurve.InCubic)
        def cleanup() -> None:
            if label in self._tab_ghosts:
                self._tab_ghosts.remove(label)
            try:
                label.hide()
                label.deleteLater()
            except RuntimeError:
                pass

        fade.finished.connect(cleanup)
        fade.start(QAbstractAnimation.DeleteWhenStopped)
        self._tab_ghosts.append(label)
        # A ghost outlives its welcome if the event loop never runs (a test, a stalled UI): never keep
        # more than three, and let the oldest go.
        while len(self._tab_ghosts) > 3:
            stale = self._tab_ghosts.pop(0)
            try:
                stale.hide()
                stale.deleteLater()
            except RuntimeError:
                pass

    def _reveal_enabled(self, kind: str) -> bool:
        """Reveal is a whimsy effect: never while a run is active, never at whimsy 'off'."""
        if self.whimsy_level == "off" or self._pipeline_running():
            return False
        if kind == "answer":
            return self.whimsy_level == "full"
        return self.whimsy_level in ("full", "calm")

    def _set_answer_text(self, text: str) -> None:
        if self._reveal_enabled("answer"):
            self._answer_reveal.start(text)
        else:
            self.answer_pane.setPlainText(text)

    def _finish_reveals(self) -> None:
        self._banner_reveal.finish()
        self._answer_reveal.finish()

    def _apply_rain(self) -> None:
        mode = rain_mode(self.theme_name)
        benchmark = bool(getattr(self, "_benchmark_active", False))
        enabled = bool(self.cfg.get("rain_enabled", True)) and self._whimsy_on() and not benchmark
        busy = self._pipeline_running() or any(self._live_counts().values())
        intensity = 0.9 if busy else 0.4
        background = getattr(self, "rain_bg", None)
        console = getattr(self, "rain_console", None)
        style = overlay_style(self.theme_name)
        for widget in (background, console):
            if widget is not None:
                widget.set_style(style)
                widget.set_intensity(intensity)
        if background is not None:
            background.set_active(enabled and mode == "background")
        if console is not None:
            console.set_active(enabled and mode == "console")

    def apply_theme(self, name: str, persist: bool = True) -> None:
        self.theme_name = resolve(name)
        tokens = tokens_for(self.theme_name)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_stylesheet(self.theme_name, getattr(self, "ui_zoom", 1.0)))
        self._resize_chrome()
        for rain in (getattr(self, "rain_bg", None), getattr(self, "rain_console", None)):
            if rain is not None:
                rain.set_glyph_color(tokens["rain_glyph"])
        for button in self.findChildren(WhimsyButton):
            button.set_accent(tokens["accent"])
        for widget in (
            getattr(self, "lbl_status", None),
            getattr(self, "accent_bar", None),
            getattr(self, "step_bar", None),
        ):
            if widget is not None:
                widget.apply_theme(tokens)
        self._apply_rain()
        self._sync_theme_button()
        combo = getattr(self, "cmb_theme", None)
        if combo is not None and combo.currentText() != self.theme_name:
            combo.blockSignals(True)
            combo.setCurrentText(self.theme_name)
            combo.blockSignals(False)
        if persist:
            self.cfg["theme"] = self.theme_name
            self.save_config()

    def _setup_tray(self) -> None:
        self.tray = None
        self._desktop = None  # the toast decision layer, built on first use (see _desktop_notifier)
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        pix = QPixmap(16, 16)
        pix.fill(QColor(tokens_for(self.theme_name)["accent"]))
        self.tray = QSystemTrayIcon(QIcon(pix), self)
        menu = QMenu()
        menu.addAction("Show").triggered.connect(self._show_from_tray)
        menu.addAction("Quit").triggered.connect(self._quit_app)
        self.tray.setContextMenu(menu)
        self.tray.setToolTip("HAL-1000 - IDLE")
        self.tray.show()

    def _show_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    # -- Windows toasts ------------------------------------------------------
    def _hal_is_foreground(self) -> bool:
        """Any HAL window on top: a toast would only repeat what the reader is already looking at."""
        return QApplication.activeWindow() is not None

    def _desktop_notifier(self):
        """One notifier for the window's life, so the dedupe window survives; its settings follow the live cfg."""
        if self._desktop is None:
            self._desktop = desktop_notifier_from_cfg(self.cfg, self._hal_is_foreground)
        notifier = self._desktop
        notifier.enabled = bool(self.cfg.get("desktop_notify", True))
        notifier.events = selected_events(self.cfg)
        notifier.quiet_hours = str(self.cfg.get("ntfy_quiet_hours", "") or "")
        return notifier

    def desktop_toast(self, note: Notification | None, force: bool = False) -> bool:
        """Show one Windows toast through the tray icon. GUI thread only: a tray icon has a thread.

        Whether the toast is due was settled in hal.notify; this only draws the ones that are.
        ``force`` is the Test button.
        """
        if note is None:
            return False
        tray = self.tray
        if tray is None or not tray.supportsMessages() or not tray.isVisible():
            return False
        icon = {
            "error": QSystemTrayIcon.Critical,
            "warning": QSystemTrayIcon.Warning,
        }.get(toast_kind(note.event), QSystemTrayIcon.Information)

        def show(due: Notification) -> None:
            title, body = split_message(due)
            tray.showMessage(title or "HAL-1000", body, icon, DESKTOP_TIMEOUT_MS)
            self.append_log("sys", f"Windows toast: {format_message(due)}")

        return self._desktop_notifier().send(note, show, force=force)

    def _toast_worker_end(self, mode: str, worker) -> None:
        """One toast when a worker ends: what became of the queue, or of the audit."""
        engine = getattr(worker, "engine", None)
        if engine is None:
            return
        if mode == "audit":
            self.desktop_toast(audit_note(getattr(engine, "audit_result", None)))
            return
        if mode == "grind":
            raw = str(getattr(worker, "_last_status", "") or "")
            status = str(getattr(engine, "final_status", "") or raw or "ERROR")
            metrics = dict(getattr(engine, "metrics", None) or {})
            tasks = list(getattr(worker, "tasks", None) or [])
            self.desktop_toast(run_end_note(status, tasks, metrics, raw_status=raw))

    def on_test_desktop(self) -> None:
        """Show one Windows notification right now, whatever the Quiet window or the foreground says."""
        if self.desktop_toast(Notification(event="TEST", detail="desktop notifications wired up"), force=True):
            return
        if not self.cfg.get("desktop_notify", True):
            self.append_log("warn", "toast test: switch Windows toasts on first.")
        else:
            self.append_log("err", "toast test: this desktop has no system tray to toast from.")

    def _on_desktop_notify_toggled(self, checked: bool) -> None:
        self.cfg["desktop_notify"] = bool(checked)
        self.save_config()

    def _stop_all_workers(self, timeout_ms: int = 5000) -> None:
        self._chat_stop = True
        self._three_step_stop = True
        jobs: list = []
        seen: set[int] = set()
        for obj in [self, *self._contexts.values()]:
            for attr in (
                "worker",
                "chat_worker",
                "three_step_worker",
                "probe_worker",
                "plan_worker",
                "spec_wizard",
                "rewrite_worker",
            ):
                job = getattr(obj, attr, None)
                if job is not None and id(job) not in seen:
                    seen.add(id(job))
                    jobs.append(job)
        for job in jobs:
            if getattr(job, "isRunning", lambda: False)():
                stop = getattr(job, "request_stop", None)
                if callable(stop):
                    stop()
        self._close_all_chat_sessions()
        for job in jobs:
            if getattr(job, "isRunning", lambda: False)():
                wait = getattr(job, "wait", None)
                if callable(wait):
                    wait(timeout_ms)

    def _stop_main_worker(self) -> None:
        self._stop_all_workers()

    def _close_all_chat_sessions(self) -> None:
        seen: set[int] = set()
        sessions: list = [self.chat_session] + [ctx.chat_session for ctx in self._contexts.values()]
        for session in sessions:
            if session is None or id(session) in seen:
                continue
            seen.add(id(session))
            try:
                session.close()
            except Exception:
                pass

    def _quit_app(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            confirmed = QMessageBox.question(self, "Run active", "A run is active. Quit anyway?")
            if confirmed != QMessageBox.Yes:
                return
        self._stop_main_worker()
        self._close_all_chat_sessions()
        self._quitting = True
        app = QApplication.instance()
        if app is not None:
            app.quit()

    # --- window chrome ---------------------------------------------------
    def open_overflow(self) -> None:
        """Show the secondary actions under the overflow button."""
        menu = getattr(self, "_overflow_menu", None)
        if menu is None:
            return
        menu.exec(self.btn_more.mapToGlobal(QPoint(0, self.btn_more.height() + 2)))

    def toggle_maximized(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()
        self._position_grips()

    def _install_grips(self) -> None:
        """Seven invisible strips: left, right, bottom and four corners. The top edge stays draggable."""
        plan = (
            (Qt.LeftEdge, Qt.SizeHorCursor),
            (Qt.RightEdge, Qt.SizeHorCursor),
            (Qt.BottomEdge, Qt.SizeVerCursor),
            (Qt.LeftEdge | Qt.TopEdge, Qt.SizeFDiagCursor),
            (Qt.RightEdge | Qt.TopEdge, Qt.SizeBDiagCursor),
            (Qt.LeftEdge | Qt.BottomEdge, Qt.SizeBDiagCursor),
            (Qt.RightEdge | Qt.BottomEdge, Qt.SizeFDiagCursor),
        )
        for edges, cursor in plan:
            grip = ResizeGrip(self, edges, cursor, self)
            grip.show()
            grip.raise_()
            self._grips.append(grip)

    def _position_grips(self) -> None:
        if not self._grips:
            return
        width, height, edge, corner = self.width(), self.height(), 5, 12
        plan = (
            QRect(0, corner, edge, height - 2 * corner),
            QRect(width - edge, corner, edge, height - 2 * corner),
            QRect(corner, height - edge, width - 2 * corner, edge),
            QRect(0, 0, corner, corner),
            QRect(width - corner, 0, corner, corner),
            QRect(0, height - corner, corner, corner),
            QRect(width - corner, height - corner, corner, corner),
        )
        for grip, rect in zip(self._grips, plan):
            grip.setGeometry(rect)
            grip.raise_()

    # -- native chrome ----------------------------------------------------
    def nativeEvent(self, event_type, message):
        """Keep our chrome and clamp maximize now that WS_THICKFRAME is back.

        Windows asks WM_NCCALCSIZE for the non-client area; answering 0 makes the client area cover
        the whole window, so our header stays the title bar. WM_GETMINMAXINFO gets the monitor's work
        area so a maximized window never hides under the taskbar.
        """
        if os.name == "nt" and event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                import ctypes
                from ctypes import wintypes

                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_NCCALCSIZE:
                    return True, 0
                if msg.message == WM_GETMINMAXINFO:
                    structs = _win_structs()
                    user32 = ctypes.windll.user32
                    monitor = user32.MonitorFromWindow(msg.hwnd, 2)  # MONITOR_DEFAULTTONEAREST
                    info = structs["MONITORINFO"]()
                    info.cbSize = ctypes.sizeof(structs["MONITORINFO"])
                    if user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                        work, screen = info.rcWork, info.rcMonitor
                        mmi = ctypes.cast(
                            msg.lParam, ctypes.POINTER(structs["MINMAXINFO"])
                        ).contents
                        mmi.ptMaxPosition.x = work.left - screen.left
                        mmi.ptMaxPosition.y = work.top - screen.top
                        mmi.ptMaxSize.x = work.right - work.left
                        mmi.ptMaxSize.y = work.bottom - work.top
                        mmi.ptMinTrackSize.x = max(1, self.minimumWidth())
                        mmi.ptMinTrackSize.y = max(1, self.minimumHeight())
                        return True, 0
            except Exception:
                pass
        return super().nativeEvent(event_type, message)

    # -- ui zoom -----------------------------------------------------------
    def _px(self, value: float) -> int:
        """A design pixel at the current zoom."""
        return max(1, int(round(float(value) * getattr(self, "ui_zoom", 1.0))))

    def _resize_chrome(self) -> None:
        """Fixed-pixel chrome has to follow the zoom; a stylesheet cannot resize a widget."""
        chrome = getattr(self, "chrome", None)
        if chrome is not None and hasattr(chrome, "set_scale"):
            chrome.set_scale(self.ui_zoom)
        for name in ("btn_min", "btn_max", "btn_close", "btn_more"):
            button = getattr(self, name, None)
            if button is not None and hasattr(button, "set_scale"):
                button.set_scale(self.ui_zoom)
        eye = getattr(self, "eye", None)
        if eye is not None and hasattr(eye, "set_scale"):
            eye.set_scale(self.ui_zoom)
        for name in ("lbl_live", "lbl_status"):
            label = getattr(self, name, None)
            if label is not None:
                label.setFixedHeight(max(18, self._px(22)))
        accent = getattr(self, "accent_bar", None)
        if accent is not None:
            accent.setFixedHeight(max(2, self._px(2)))
        if getattr(self, "step_bar", None) is not None:
            self.step_bar.setFixedHeight(max(44, int(round(54 * getattr(self, "ui_zoom", 1.0)))))
        chat_input = getattr(self, "chat_input", None)
        if chat_input is not None:
            chat_input.setFixedHeight(self._px(62))
        # The window's minimum has to grow with the content, but never past the screen it is on.
        screen = None
        handle = self.windowHandle()
        if handle is not None:
            screen = handle.screen()
        if screen is None:
            app = QApplication.instance()
            screen = app.primaryScreen() if app is not None else None
        width, height = self._px(740), self._px(500)
        if screen is not None:
            available = screen.availableGeometry()
            width = min(width, int(available.width() * 0.9))
            height = min(height, int(available.height() * 0.9))
        self.setMinimumSize(max(480, width), max(360, height))

    def _apply_ui_scale(self) -> None:
        app = QApplication.instance()
        if app is not None:
            font = QFont(app.font())
            font.setPointSizeF(max(6.0, 9.0 * self.ui_zoom))
            app.setFont(font)
        self._resize_chrome()

    def apply_zoom(self, value, persist: bool = True, announce: bool = True) -> None:
        """Scale the whole UI: stylesheet pixels, the app font, and the fixed-size chrome."""
        zoom = clamp_zoom(value, getattr(self, "ui_zoom", 1.0))
        changed = abs(zoom - getattr(self, "ui_zoom", 1.0)) > 0.0001
        self.ui_zoom = zoom
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_stylesheet(self.theme_name, zoom))
        self._apply_ui_scale()
        if persist:
            self.cfg["ui_zoom"] = zoom
            self.save_config()
        if announce and changed:
            self._show_banner(f"UI zoom {zoom * 100:.0f}% — Ctrl +/- and Ctrl+0 to reset")

    def _zoom_with_wheel(self, event) -> bool:
        """Ctrl+wheel zooms from anywhere and never scrolls the control underneath."""
        if event.type() != QEvent.Wheel or not (event.modifiers() & Qt.ControlModifier):
            return False
        delta = event.angleDelta().y()
        if not delta:
            return False
        self.apply_zoom(self.ui_zoom + (ZOOM_STEP if delta > 0 else -ZOOM_STEP))
        return True

    def on_zoom_in(self) -> None:
        self.apply_zoom(self.ui_zoom + ZOOM_STEP)

    def on_zoom_out(self) -> None:
        self.apply_zoom(self.ui_zoom - ZOOM_STEP)

    def on_zoom_reset(self) -> None:
        self.apply_zoom(1.0)

    def _install_zoom_shortcuts(self) -> None:
        """Ctrl +/-/0 plus Ctrl+wheel: both shortcuts people expect from a desktop app."""
        self._zoom_shortcuts = []
        for keys, slot in (
            ("Ctrl++", self.on_zoom_in),
            ("Ctrl+=", self.on_zoom_in),
            ("Ctrl+-", self.on_zoom_out),
            ("Ctrl+0", self.on_zoom_reset),
        ):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.setContext(Qt.ApplicationShortcut)
            shortcut.activated.connect(slot)
            self._zoom_shortcuts.append(shortcut)
        ZoomWheelFilter.install()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._grips:
            self._install_grips()
        self._position_grips()
        if not self._chrome_applied:
            self._chrome_applied = True
            round_window_corners(self)
            # Without these styles Windows refuses to snap a frameless window to a screen edge.
            enable_native_snap(self)
        self.play_dither_in()

    def closeEvent(self, event) -> None:
        if self.tray is not None and not self._quitting:
            event.ignore()
            self.hide()
            return
        if self._dither_on() and not self._dither_closed:
            # Second pass through here accepts: the ghost already played the dissolve.
            self._dither_closed = True
            event.ignore()
            self.play_dither_out()
            return
        self._stop_all_workers()
        event.accept()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._position_grips()
        central = self.centralWidget()
        if central is not None and getattr(self, "rain_bg", None) is not None:
            self.rain_bg.setGeometry(central.rect())
        panel = getattr(self, "console_panel", None)
        if panel is not None and getattr(self, "rain_console", None) is not None:
            self.rain_console.setGeometry(panel.rect())

    def _prepare_prompts(self) -> str:
        """Make prompts/ agree with the active gate, but never overwrite a spec the user edited."""
        spec = gate_spec(str(self.cfg.get("gate_mode", "") or ""))
        configured = str(self.cfg.get("prompt_preset", "") or "").strip()
        desired = (spec.preset if spec else "") or configured or DEFAULT_PRESET
        if desired not in available_presets(PRESETS_DIR):
            desired = DEFAULT_PRESET
        current = matching_preset(PRESETS_DIR, self.ws.prompts_dir)
        if current and current != desired:
            written = apply_preset(PRESETS_DIR, self.ws.prompts_dir, desired)
            self.cfg["prompt_preset"] = desired
            return (
                f"prompts/ was an untouched '{current}' copy; switched it to '{desired}' "
                f"({len(written)} file(s)) to match the gate."
            )
        seeded = ensure_prompts(PRESETS_DIR, self.ws.prompts_dir, desired)
        if seeded:
            self.cfg["prompt_preset"] = desired
            return f"prompts/: filled in {len(seeded)} missing spec(s) from preset '{desired}'."
        return ""

    def _migrate_config(self, cfg: dict) -> dict:
        """Accept state written before the rename: old gate key, old prompt filenames."""
        if str(cfg.get("gate_mode", "")) == "godot_csharp":
            cfg["gate_mode"] = "godot_csharp"
        renamed = {
            "auditor_godot_refuter.md": "auditor_refuter.md",
            "builder_godot_contract.md": "builder_contract.md",
            "invariants_godot.md": "invariants.md",
        }
        for key in ("auditor_md_path", "builder_md_path", "invariants_md_path"):
            value = str(cfg.get(key, "") or "")
            name = Path(value).name
            if name in renamed:
                cfg[key] = str(Path(value).with_name(renamed[name]))
        return cfg

    def load_config(self) -> dict:
        defaults = {
            # Generic on purpose: a clone must not boot pointing at the author's machine.
            "repo_path": "",
            "allowed_folders": "Packages, Game, Tools, Documentation",
            "gate_mode": DEFAULT_GATE,
            "prompt_preset": DEFAULT_PRESET,
            "godot_bin": "godot",
            "csproj": "Game.csproj",
            "seeds": "1001,2002,3003",
            "repeats": 3,
            "tour_seconds": 30,
            "tour_warmup": 3,
            "resolution": "1920x1080",
            "target_phase": "particles",
            "baseline_json": "",
            "bench_path": str(self.ws.shared_root / "heldout_bench.gd"),
            "builder_model": "",
            "escalation_model": "",
            "auditor_model": "",
            "auditor_md_path": str(self.ws.prompts_dir / "auditor_refuter.md"),
            "builder_md_path": str(self.ws.prompts_dir / "builder_contract.md"),
            "invariants_md_path": str(self.ws.prompts_dir / "invariants.md"),
            "auto_commit": True,
            "keep_logs": 20,
            "dither_open_close": True,
            "draft_specs_after_review": True,
            "intent": "",
            "intent_scope": "",
            "max_rounds": 5,
            "ui_mode": "simple",
            "delta_between_tranches": True,
            "audit_batching": True,
            "audit_chunk_bytes": 200000,
            "audit_chunk_files": 40,
            "audit_max_calls": 120,
            "audit_failure_threshold": 7,
            "audit_cache": True,
            "provider_builder": "text",
            "provider_auditor": "text",
            "agent_command_builder": "",
            "agent_command_auditor": "",
            "acp_timeout": 300,
            "provider_retries": 1,
            "ledger_enabled": True,
            "ledger_path": "",
            "notify_enabled": True,
            "ntfy_topic": "",
            "ntfy_server": "https://ntfy.sh",
            "ntfy_title": "HAL-1000",
            "ntfy_priority": "",
            "ntfy_tags": "",
            "ntfy_quiet_hours": "23:00-08:00",
            "ntfy_retries": 2,
            "desktop_notify": True,
            "desktop_notify_events": ["run", "queue", "audit", "review"],
            "cargo_bin": "cargo",
            "cargo_bench_bin": "",
            "cargo_manifest": "Cargo.toml",
            "cargo_timeout": 180,
            "power_action": "none",
            "power_action_command": "",
            "power_dry_run": False,
            "sleep_armed": False,
            "sleep_countdown": 60,
            "theme": DEFAULT_THEME,
            "rain_enabled": True,
            "provider_chat": "acp",
            "agent_command_chat": "",
            "chat_max_turns": 40,
            "chat_stall_seconds": 600,
            "chat_history_digest": True,
            "capture_dir": "",
            "capture_keep": 100,
            "capture_days": 30,
            "game_window_title": "Godot",
            "whimsy_level": "full",
            "whimsy_mute": False,
            "require_clean_tree": True,
            "diff_scoped_audit": True,
            "full_confirm_pass": False,
            "enable_static_pregate": True,
            "enable_crlf_guard": True,
        }
        if self.ws.config_file.is_file():
            try:
                defaults.update(json.loads(self.ws.config_file.read_text(encoding="utf-8")))
            except Exception:
                pass
        return defaults

    def save_config(self):
        self.cfg.update({
            "repo_path": self.ed_repo.text().strip(),
            "allowed_folders": self.ed_folders.text().strip(),
            "gate_mode": self.cmb_gate.currentData(),
            "godot_bin": self.ed_godot.text().strip() or "godot",
            "csproj": self.ed_csproj.text().strip() or "Game.csproj",
            "prompt_preset": self.cmb_preset.currentText().strip(),
            "cargo_bin": self.ed_cargo_bin.text().strip() or "cargo",
            "cargo_bench_bin": self.ed_cargo_bench.text().strip(),
            "cargo_manifest": self.ed_cargo_manifest.text().strip() or "Cargo.toml",
            "cargo_timeout": self.spn_cargo_timeout.value(),
            "ntfy_topic": self.ed_ntfy_topic.text().strip(),
            "ntfy_server": self.ed_ntfy_server.text().strip() or "https://ntfy.sh",
            "ntfy_priority": (
                "" if self.cmb_ntfy_priority.currentText() == "-" else self.cmb_ntfy_priority.currentText()
            ),
            "ntfy_tags": self.ed_ntfy_tags.text().strip(),
            "ntfy_quiet_hours": self.ed_ntfy_quiet.text().strip(),
            "desktop_notify": self.chk_desktop_notify.isChecked(),
            "seeds": self.ed_seeds.text().strip() or "1001,2002,3003",
            "repeats": self.spn_repeats.value(),
            "tour_seconds": self.spn_seconds.value(),
            "tour_warmup": self.spn_warmup.value(),
            "resolution": self.ed_res.text().strip() or "1920x1080",
            "target_phase": self.ed_phase.text().strip(),
            "baseline_json": self.ed_baseline.text().strip(),
            "bench_path": self.ed_bench.text().strip(),
            "intent": self.ed_intent.toPlainText().strip(),
            "max_rounds": self.spn_rounds.value(),
            "ui_mode": getattr(self, "ui_mode", "simple"),
            "builder_model": self.ed_builder_model.text().strip(),
            "escalation_model": self.ed_escalation_model.text().strip(),
            "auditor_model": self.ed_auditor_model.text().strip(),
            "auditor_md_path": self.spec_auditor.path_str(),
            "builder_md_path": self.spec_builder.path_str(),
            "invariants_md_path": self.spec_invariants.path_str(),
            "system_auditor_path": self.spec_sys_auditor.path_str(),
            "system_builder_path": self.spec_sys_builder.path_str(),
            "system_chat_path": self.spec_sys_chat.path_str(),
            "auto_commit": self.chk_commit.isChecked(),
            "require_clean_tree": self.chk_clean_tree.isChecked(),
            "diff_scoped_audit": self.chk_diff_audit.isChecked(),
            "full_confirm_pass": self.chk_full_confirm.isChecked(),
            "enable_static_pregate": self.chk_static_pre.isChecked(),
            "enable_crlf_guard": self.chk_crlf.isChecked(),
            "sandbox_worktree": self.chk_sandbox.isChecked(),
            "pause_between_tasks": self.chk_pause.isChecked(),
            "builder_deny_shell": self.chk_deny_shell.isChecked(),
            "gate_pin_enforce": self.chk_gate_pin.isChecked(),
            "chat_history_digest": self.chk_chat_digest.isChecked(),
            "ui_zoom": float(getattr(self, "ui_zoom", 1.0)),
        })
        self.ws.config_file.write_text(json.dumps(self.cfg, indent=2), encoding="utf-8")

    def load_queue(self) -> list[dict]:
        if self.ws.queue_file.is_file():
            try:
                return json.loads(self.ws.queue_file.read_text(encoding="utf-8"))
            except Exception:
                pass
        return []

    def save_queue(self):
        """Persist in the list's visual order, keeping the live dicts (Qt copies dicts into QVariants)."""
        self._ensure_task_ids()
        ordered = []
        for i in range(self.queue_list.count()):
            task = self._task_for_id(self.queue_list.item(i).data(Qt.UserRole))
            if task is not None and task not in ordered:
                ordered.append(task)
        if len(ordered) == len(self.tasks):
            self.tasks = ordered
        self.ws.queue_file.write_text(json.dumps(self.tasks, indent=2), encoding="utf-8")

    def _ensure_task_ids(self) -> None:
        for task in self.tasks:
            if isinstance(task, dict) and not str(task.get("id") or "").strip():
                task["id"] = "t" + secrets.token_hex(4)

    def _task_for_id(self, task_id) -> dict | None:
        wanted = str(task_id or "")
        for task in self.tasks:
            if isinstance(task, dict) and str(task.get("id") or "") == wanted:
                return task
        return None

    def build_ui(self):
        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        self.rain_bg = RainWidget(root, tokens_for(self.theme_name)["rain_glyph"])
        self.rain_bg.setGeometry(root.rect())
        main_layout = QVBoxLayout(root)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        self.chrome = ChromeBar(self, root)
        header = QHBoxLayout(self.chrome)
        header.setContentsMargins(10, 6, 0, 6)
        header.setSpacing(8)

        self.btn_rail = WhimsyButton("☰")
        self.btn_rail.setFixedWidth(30)
        self.btn_rail.setToolTip("Show or hide the workspace rail")
        self.btn_rail.clicked.connect(self.toggle_rail)
        header.addWidget(self.btn_rail)

        self.eye = HalEye(None, 84)
        self.eye.clicked.connect(self.fold_to_eye)
        self.eye.context_requested.connect(self.on_eye_menu)
        self.eye.setToolTip("HAL eye: click to fold the window into it, right-click for options")
        header.addWidget(self.eye)

        title = QLabel("HAL-1000")
        title.setObjectName("AppTitle")
        header.addWidget(title)

        self.dots = ActivityDots(self)
        header.addWidget(self.dots)

        self.lbl_live = QLabel("0 live")
        self.lbl_live.setObjectName("LiveChip")
        self.lbl_live.setStyleSheet(
            "color:#94a3b8; font-size:10px; font-weight:700;"
            "border:1px solid #243044; border-radius:7px; padding:1px 6px;"
        )
        self.lbl_live.setToolTip("Agents running right now: engine spans plus chat critics")
        header.addWidget(self.lbl_live)

        # Kept alive and updated: every handler still speaks in statuses, the rail narrates stages.
        self.lbl_status = StatusPill("IDLE")
        self.lbl_status.setObjectName("StatusPill")
        self.lbl_status.setVisible(False)
        header.addWidget(self.lbl_status)

        self.lbl_banner = BannerLabel("")
        self.lbl_banner.setObjectName("StatusPill")
        self.lbl_banner.setVisible(False)
        self.lbl_banner.setToolTip("Click to dismiss; hover pauses the countdown")
        self.lbl_banner.clicked.connect(self._clear_banner)
        self.lbl_banner.hovered.connect(self._on_banner_hover)
        header.addWidget(self.lbl_banner)

        self.lbl_banner_more = BannerLabel("")
        self.lbl_banner_more.setVisible(False)
        self.lbl_banner_more.setToolTip("More messages arrived; click for the Console")
        self.lbl_banner_more.setStyleSheet(
            "color:#94a3b8; font-size:10px; font-weight:700;"
            "border:1px solid #243044; border-radius:7px; padding:1px 5px;"
        )
        self.lbl_banner_more.clicked.connect(self._open_console_from_banner)
        header.addWidget(self.lbl_banner_more)

        header.addStretch()

        # One click from any surface to any other: the theme switcher lives in the top bar.
        self.btn_theme = WhimsyButton(self._theme_label(self.theme_name))
        self.btn_theme.setToolTip("Theme: switch the whole surface")
        self._theme_menu = QMenu(self)
        for key in theme_names():
            action = self._theme_menu.addAction(self._theme_label(key))
            action.setCheckable(True)
            action.setChecked(key == self.theme_name)
            action.triggered.connect(lambda _checked=False, name=key: self.apply_theme(name))
        self.btn_theme.setMenu(self._theme_menu)
        header.addWidget(self.btn_theme)
        header.addSpacing(6)

        # Simple hides the developer surfaces; Expert is the same app with the workbenches back.
        self.btn_mode_simple = WhimsyButton("Simple")
        self.btn_mode_expert = WhimsyButton("Expert")
        for chip, mode in ((self.btn_mode_simple, "simple"), (self.btn_mode_expert, "expert")):
            chip.setObjectName("ModeChip")
            chip.setCheckable(True)
            chip.setAutoExclusive(True)
            chip.setCursor(Qt.PointingHandCursor)
            chip.clicked.connect(lambda _checked=False, value=mode: self.set_ui_mode(value))
            header.addWidget(chip)
        header.addSpacing(6)

        self.btn_fold = WhimsyButton("Fold")
        self.btn_fold.setToolTip("Fold HAL into its eye; it stays on top of other windows")
        self.btn_fold.clicked.connect(self.fold_to_eye)
        header.addWidget(self.btn_fold)

        # Secondary actions live behind the overflow so the chrome stays quiet.
        self.btn_split = WhimsyButton("Send to another window")
        self.btn_split.setToolTip("Spawn an independent window on this profile, same toolset.")
        self.btn_split.clicked.connect(lambda: self.send_to_another_window("task", None))
        self.btn_toggle_console = WhimsyButton("Hide Console")
        self.btn_toggle_console.clicked.connect(self.toggle_console)
        self._overflow_menu = QMenu(self)
        self._overflow_menu.addAction("Send to another window", self.btn_split.click)
        self._overflow_menu.addAction("Hide Console", self.btn_toggle_console.click)
        self._overflow_menu.addSeparator()
        self._overflow_menu.addAction("Quit HAL-1000", self._quit_app)

        self.btn_more = WindowButton("\u22ef")
        self.btn_more.setToolTip("More actions")
        self.btn_more.clicked.connect(self.open_overflow)
        header.addWidget(self.btn_more)

        self.btn_min = WindowButton("\u2013")
        self.btn_min.setToolTip("Minimize")
        self.btn_min.clicked.connect(self.showMinimized)
        header.addWidget(self.btn_min)

        self.btn_max = WindowButton("\u25a1")
        self.btn_max.setToolTip("Maximize")
        self.btn_max.clicked.connect(self.toggle_maximized)
        header.addWidget(self.btn_max)

        self.btn_close = WindowButton("\u2715", danger=True)
        self.btn_close.setToolTip("Close to tray")
        self.btn_close.clicked.connect(self.close)
        header.addWidget(self.btn_close)

        main_layout.addWidget(self.chrome)

        # The flow is the second tier of the same bar: same surface, no gap, no box of its own.
        self.step_bar = StepBar()
        self.step_bar.step_clicked.connect(self.on_step_clicked)
        main_layout.addWidget(self.step_bar)

        self.accent_bar = AccentBar()
        main_layout.addWidget(self.accent_bar)


        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(10, 8, 10, 10)
        body_layout.setSpacing(8)
        self.splitter = QSplitter(Qt.Horizontal)
        body_row = QHBoxLayout()
        body_row.setContentsMargins(0, 0, 0, 0)
        body_row.setSpacing(6)
        body_row.addWidget(self.splitter, 1)
        self.workspace_rail = WorkspaceRail(self)
        self.workspace_rail.chosen.connect(self.on_rail_workspace)
        self.workspace_rail.profile.connect(self.on_rail_profile)
        self.workspace_rail.new_workspace.connect(self.on_new_workspace)
        self.workspace_rail.open_folder.connect(self.on_open_workspace_folder)
        self.workspace_rail.collapsed.connect(self.on_rail_collapsed)
        body_row.addWidget(self.workspace_rail)
        self.review_drawer = ReviewDrawer(self)
        self.review_drawer.try_again.connect(self.on_review_try_again)
        self.review_drawer.send.connect(self.on_send_to_prompts)
        self.review_drawer.rewrite_all.connect(self.on_review_rewrite_all)
        self.review_drawer.closed.connect(self.close_review_drawer)
        body_row.addWidget(self.review_drawer)
        body_layout.addLayout(body_row, 1)
        main_layout.addWidget(body, 1)

        self.tabs = QTabWidget()
        self.tabs.tabBar().tabBarClicked.connect(self._capture_tab_ghost)
        self.splitter.addWidget(self.tabs)

        # --- Tab 1: Mission & Telemetry ---
        mission_tab = QWidget()
        m_layout = QVBoxLayout(mission_tab)
        m_layout.setSpacing(8)

        grid = QGridLayout()
        grid.setSpacing(8)
        self.card_found = MetricCard("Bugs Found", "0", "in queue", "#f59e0b")
        self.card_fixed = MetricCard("Bugs Squashed", "0", "verified", "#22c55e")
        self.card_ms = MetricCard("Median Frame", "--", "p99 / bench ms", "#38bdf8")
        self.card_round = MetricCard("Round / Tier", "0 / 5", "fast -> heavy", "#a78bfa")
        self.card_comments = MetricCard("Comments Scrubbed", "0", "anti-whisper", "#2dd4bf")
        self.card_blocks = MetricCard("Tamper / Blocks", "0", "jail, static, err", "#f87171")
        self.card_cost = MetricCard("Spend", "--", "run total", "#facc15")
        self.card_cache = MetricCard("Cache Hits", "0", "files skipped", "#2dd4bf")
        self.card_coverage = MetricCard("Coverage", "--", "audited / total", "#60a5fa")
        self.card_live = MetricCard("Live Agents", "0", "0 adversary / 0 author", "#fb7185")
        self.card_cadence = MetricCard("Gate Cadence", "0.0/h", "last gate never", "#22d3ee")
        self.card_queue = MetricCard("Queue Depth", "0", "pending", "#f472b6")
        self.card_spend_rate = MetricCard("Spend Rate", "--", "no agent cost reported", "#facc15")
        self.phase_bar = PhaseSplitBar()

        grid.addWidget(self.card_found, 0, 0)
        grid.addWidget(self.card_fixed, 0, 1)
        grid.addWidget(self.card_ms, 0, 2)
        grid.addWidget(self.card_round, 1, 0)
        grid.addWidget(self.card_comments, 1, 1)
        grid.addWidget(self.card_blocks, 1, 2)
        grid.addWidget(self.card_cost, 2, 0)
        grid.addWidget(self.card_cache, 2, 1)
        grid.addWidget(self.card_coverage, 2, 2)
        grid.addWidget(self.card_live, 3, 0)
        grid.addWidget(self.card_cadence, 3, 1)
        grid.addWidget(self.card_queue, 3, 2)
        grid.addWidget(self.card_spend_rate, 4, 0)
        grid.addWidget(self.phase_bar, 4, 1, 1, 2)
        m_layout.addLayout(grid)

        self.sparkline = SparklineWidget()
        m_layout.addWidget(self.sparkline)

        q_header = QHBoxLayout()
        q_lbl = QLabel("AUDIT QUEUE (Drag to reorder | Double-click to inspect)")
        q_lbl.setStyleSheet("color: #94a3b8; font-weight: 700; font-size: 11px;")
        btn_add = WhimsyButton("+ Add")
        btn_add.clicked.connect(self.add_manual_task)
        btn_del = WhimsyButton("Remove")
        btn_del.clicked.connect(self.remove_selected_task)
        q_header.addWidget(q_lbl)
        q_header.addStretch()
        q_header.addWidget(btn_add)
        q_header.addWidget(btn_del)
        m_layout.addLayout(q_header)

        self.queue_list = QListWidget()
        self.queue_list.setDragDropMode(QAbstractItemView.InternalMove)
        self.queue_list.model().rowsMoved.connect(lambda *_: self.save_queue())
        self.queue_list.itemDoubleClicked.connect(self.inspect_task)
        self.queue_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.queue_list.customContextMenuRequested.connect(self.on_queue_context_menu)
        m_layout.addWidget(self.queue_list, 1)

        action_bar = QHBoxLayout()
        self.btn_grind = WhimsyButton("2. Grind Queue")
        self.btn_grind.setObjectName("PrimaryBtn")
        self.btn_grind.clicked.connect(lambda: self.start_worker("grind"))
        self.btn_stop = WhimsyButton("Stop")
        self.btn_stop.setObjectName("DangerBtn")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self.stop_worker)

        action_bar.addWidget(self.btn_grind)
        action_bar.addWidget(self.btn_stop)
        m_layout.addLayout(action_bar)
        self.mission_tab = mission_tab
        self.tabs.addTab(mission_tab, "Loop & Telemetry")

        # --- Tab 2: Swappable Prompts (.md Specs) ---
        prompts_tab = QWidget()
        self.prompts_tab = prompts_tab
        p_layout = QVBoxLayout(prompts_tab)
        p_layout.setSpacing(8)

        sub_tabs = QTabWidget()
        self.spec_sub_tabs = sub_tabs
        self.spec_auditor = MarkdownSpecPane("Auditor / Refuter Rubric (.md):", Path(self.cfg["auditor_md_path"]))
        self.spec_builder = MarkdownSpecPane("Builder Contract (.md, Cache Prefix):", Path(self.cfg["builder_md_path"]))
        self.spec_invariants = MarkdownSpecPane("Trusted Invariants (.md, Blind Only):", Path(self.cfg["invariants_md_path"]))
        self.spec_sys_auditor = MarkdownSpecPane(
            "System prompt - auditor (blank = built-in framing):",
            Path(self.cfg.get("system_auditor_path", "") or (self.ws.prompts_dir / "system_auditor.md")),
        )
        self.spec_sys_builder = MarkdownSpecPane(
            "System prompt - builder (blank = built-in framing):",
            Path(self.cfg.get("system_builder_path", "") or (self.ws.prompts_dir / "system_builder.md")),
        )
        self.spec_sys_chat = MarkdownSpecPane(
            "System prompt - chat (blank = built-in framing):",
            Path(self.cfg.get("system_chat_path", "") or (self.ws.prompts_dir / "system_chat.md")),
        )

        sub_tabs.addTab(self.spec_auditor, "1. Auditor Rubric (.md)")
        sub_tabs.addTab(self.spec_builder, "2. Builder Contract (.md)")
        sub_tabs.addTab(self.spec_invariants, "3. Invariants (.md)")
        sub_tabs.addTab(self.spec_sys_auditor, "4. System: Auditor")
        sub_tabs.addTab(self.spec_sys_builder, "5. System: Builder")
        sub_tabs.addTab(self.spec_sys_chat, "6. System: Chat")
        p_layout.addWidget(sub_tabs, 1)

        self.spec_panes = {
            "auditor": self.spec_auditor,
            "builder": self.spec_builder,
            "invariants": self.spec_invariants,
            "system_auditor": self.spec_sys_auditor,
            "system_builder": self.spec_sys_builder,
            "system_chat": self.spec_sys_chat,
        }

        p_btns = QHBoxLayout()
        self.btn_draft_specs = WhimsyButton("Draft the specs (agent)")
        self.btn_draft_specs.setToolTip(
            "One read-only agent turn that follows docs/THE_THREE_SPECS.md and proposes all six files"
        )
        self.btn_draft_specs.clicked.connect(self.on_draft_specs)
        self.btn_review_drafts = WhimsyButton("Review drafts...")
        self.btn_review_drafts.clicked.connect(self.open_spec_drafts)
        p_btns.addWidget(self.btn_draft_specs)
        p_btns.addWidget(self.btn_review_drafts)
        btn_save_all_md = WhimsyButton("Save All .md Files & Sync Auditor TOML")
        btn_save_all_md.setObjectName("PrimaryBtn")
        btn_save_all_md.clicked.connect(self.save_all_md_and_sync)
        p_btns.addStretch()
        p_btns.addWidget(btn_save_all_md)
        p_layout.addLayout(p_btns)
        self.tabs.addTab(prompts_tab, "Prompts (.md Specs)")

        # --- Tab 3: Setup, Gate & Token Routing ---
        setup_tab = QWidget()
        s_layout = QVBoxLayout(setup_tab)
        form = QFormLayout()
        form.setSpacing(6)

        # Bundled stacks ship with the app (assets); a workspace may override one by key.
        self.stack_catalog, stack_problems = load_stacks(
            ASSET_DIR, self.ws.root, {spec.key for spec in gates()}
        )
        self.cmb_stack = QComboBox()
        for key in sorted(self.stack_catalog):
            self.cmb_stack.addItem(f"{key} - {self.stack_catalog[key]['label']}", key)
        self.cmb_stack.setToolTip("A stack describes a toolchain: gate, prompt preset, audit globs, defaults")
        self.lbl_stack_scan = QLabel("")
        self.lbl_stack_scan.setStyleSheet("color:#64748b; font-size:10px;")
        self.lbl_stack_scan.setWordWrap(True)
        self.btn_apply_stack = WhimsyButton("Apply stack")
        self.btn_apply_stack.setToolTip(
            "Set the gate, prompt preset and field defaults this stack declares. Nothing is written to the repo."
        )
        self.btn_apply_stack.clicked.connect(self.on_apply_stack)
        stack_row = QHBoxLayout()
        stack_row.addWidget(self.cmb_stack, 1)
        stack_row.addWidget(self.btn_apply_stack)
        stack_row.addWidget(self.lbl_stack_scan, 2)
        self.cmb_stack.currentIndexChanged.connect(self._show_stack_scan)
        form.addRow("Toolchain stack:", stack_row)
        if stack_problems:
            refused = "; ".join(f"{key}: {rows[0]}" for key, rows in stack_problems.items())
            self.cmb_stack.setToolTip(f"Refused stack manifests: {refused}")

        self.ed_repo = QLineEdit(self.cfg["repo_path"])
        form.addRow("Repo:", self._with_browse(self.ed_repo, folder=True))

        self.ed_folders = QLineEdit(self.cfg["allowed_folders"])
        self.ed_folders.setPlaceholderText("Comma-separated relative folders (e.g. Packages, Game, Tools)")
        form.addRow("Allowed Folders:", self.ed_folders)

        self.cmb_gate = QComboBox()
        for spec in gates():
            self.cmb_gate.addItem(spec.label, spec.key)
        idx_gate = self.cmb_gate.findData(self.cfg.get("gate_mode", "godot_csharp"))
        if idx_gate >= 0:
            self.cmb_gate.setCurrentIndex(idx_gate)
        self.cmb_gate.currentIndexChanged.connect(self._on_gate_mode_changed)
        form.addRow("Gate Mode:", self.cmb_gate)

        self.ed_godot = QLineEdit(self.cfg["godot_bin"])
        form.addRow("Godot Binary:", self._with_browse(self.ed_godot, folder=False))

        self.ed_csproj = QLineEdit(self.cfg["csproj"])
        form.addRow("C# Project (.csproj):", self.ed_csproj)

        cargo_row = QHBoxLayout()
        self.ed_cargo_bin = QLineEdit(str(self.cfg.get("cargo_bin", "cargo") or "cargo"))
        self.ed_cargo_bin.setPlaceholderText("cargo")
        self.ed_cargo_bench = QLineEdit(str(self.cfg.get("cargo_bench_bin", "") or ""))
        self.ed_cargo_bench.setPlaceholderText("bench binary name, e.g. hal_bench")
        self.ed_cargo_manifest = QLineEdit(
            str(self.cfg.get("cargo_manifest", "Cargo.toml") or "Cargo.toml")
        )
        self.spn_cargo_timeout = QSpinBox()
        self.spn_cargo_timeout.setRange(10, 1800)
        self.spn_cargo_timeout.setValue(int(self.cfg.get("cargo_timeout", 180) or 180))
        cargo_row.addWidget(QLabel("Cargo:"))
        cargo_row.addWidget(self.ed_cargo_bin)
        cargo_row.addWidget(QLabel("Bench:"))
        cargo_row.addWidget(self.ed_cargo_bench, 2)
        cargo_row.addWidget(QLabel("Manifest:"))
        cargo_row.addWidget(self.ed_cargo_manifest)
        cargo_row.addWidget(QLabel("Timeout:"))
        cargo_row.addWidget(self.spn_cargo_timeout)
        form.addRow("Rust Gate:", cargo_row)

        tour_row = QHBoxLayout()
        self.ed_seeds = QLineEdit(self.cfg["seeds"])
        self.spn_repeats = QSpinBox()
        self.spn_repeats.setRange(1, 9)
        self.spn_repeats.setValue(int(self.cfg["repeats"]))
        self.spn_seconds = QSpinBox()
        self.spn_seconds.setRange(5, 300)
        self.spn_seconds.setValue(int(self.cfg["tour_seconds"]))
        self.spn_warmup = QSpinBox()
        self.spn_warmup.setRange(0, 30)
        self.spn_warmup.setValue(int(self.cfg["tour_warmup"]))
        tour_row.addWidget(QLabel("Seeds:"))
        tour_row.addWidget(self.ed_seeds, 1)
        tour_row.addWidget(QLabel("Repeats:"))
        tour_row.addWidget(self.spn_repeats)
        tour_row.addWidget(QLabel("Sec:"))
        tour_row.addWidget(self.spn_seconds)
        tour_row.addWidget(QLabel("Warm:"))
        tour_row.addWidget(self.spn_warmup)
        form.addRow("Tour Config:", tour_row)

        phase_row = QHBoxLayout()
        self.ed_phase = QLineEdit(self.cfg["target_phase"])
        self.ed_phase.setPlaceholderText("e.g. particles, water")
        self.ed_res = QLineEdit(self.cfg["resolution"])
        self.ed_res.setFixedWidth(100)
        phase_row.addWidget(self.ed_phase, 1)
        phase_row.addWidget(QLabel("Res:"))
        phase_row.addWidget(self.ed_res)
        form.addRow("Target Phase:", phase_row)

        self.ed_baseline = QLineEdit(self.cfg["baseline_json"])
        self.ed_baseline.setPlaceholderText("Optional baseline gate_summary.json for regression check")
        form.addRow("Baseline JSON:", self._with_browse(self.ed_baseline, folder=False))

        self.ed_bench = QLineEdit(self.cfg["bench_path"])
        form.addRow("Generic Bench (.gd):", self._with_browse(self.ed_bench, folder=False))

        self.ed_builder_model = QLineEdit(self.cfg["builder_model"])
        self.ed_builder_model.setPlaceholderText("Rounds 1-2 fast model alias (blank = default)")
        form.addRow("Fast Builder (R1-2):", self.ed_builder_model)

        self.ed_escalation_model = QLineEdit(self.cfg["escalation_model"])
        self.ed_escalation_model.setPlaceholderText("Rounds 3-5 heavy escalation model alias (optional)")
        form.addRow("Escalation (R3+):", self.ed_escalation_model)

        self.ed_auditor_model = QLineEdit(self.cfg["auditor_model"])
        self.ed_auditor_model.setPlaceholderText("Cross-family blind refuter model alias (optional)")
        form.addRow("Blind Refuter Model:", self.ed_auditor_model)

        s_layout.addLayout(form)

        chk_grid = QGridLayout()
        self.chk_commit = QCheckBox("Auto-commit verified tasks")
        self.chk_commit.setChecked(self.cfg["auto_commit"])
        self.chk_clean_tree = QCheckBox("Require clean Git tree pre-flight")
        self.chk_clean_tree.setChecked(self.cfg["require_clean_tree"])
        self.chk_diff_audit = QCheckBox("Function-scoped diff audit (>200L)")
        self.chk_diff_audit.setChecked(self.cfg["diff_scoped_audit"])
        self.chk_full_confirm = QCheckBox("Full-file confirm pass before commit")
        self.chk_full_confirm.setChecked(self.cfg["full_confirm_pass"])
        self.chk_static_pre = QCheckBox("Zero-token static pre-gate (G1.5)")
        self.chk_static_pre.setChecked(self.cfg["enable_static_pregate"])
        self.chk_crlf = QCheckBox("Auto-preserve per-file CRLF/LF")
        self.chk_crlf.setChecked(self.cfg["enable_crlf_guard"])

        chk_grid.addWidget(self.chk_commit, 0, 0)
        chk_grid.addWidget(self.chk_clean_tree, 0, 1)
        chk_grid.addWidget(self.chk_diff_audit, 1, 0)
        chk_grid.addWidget(self.chk_full_confirm, 1, 1)
        chk_grid.addWidget(self.chk_static_pre, 2, 0)
        chk_grid.addWidget(self.chk_crlf, 2, 1)

        self.chk_sandbox = QCheckBox("Sandbox each task in a git worktree")
        self.chk_sandbox.setToolTip(
            "The builder edits a throwaway checkout; only a green gate merges it back. "
            "A fresh worktree has no .godot import cache, so the first tour pays an import."
        )
        self.chk_sandbox.setChecked(bool(self.cfg.get("sandbox_worktree", False)))
        self.chk_pause = QCheckBox("Pause between tasks")
        self.chk_pause.setToolTip("Stop after each verified task instead of running the whole queue.")
        self.chk_pause.setChecked(bool(self.cfg.get("pause_between_tasks", False)))
        chk_grid.addWidget(self.chk_sandbox, 3, 0)
        chk_grid.addWidget(self.chk_pause, 3, 1)

        self.chk_deny_shell = QCheckBox("Deny shell/network to the builder")
        self.chk_deny_shell.setToolTip(
            "The builder keeps read+write inside the jail but cannot execute commands. "
            "A vendor that cannot edit without a shell will say so in the doctor."
        )
        self.chk_deny_shell.setChecked(bool(self.cfg.get("builder_deny_shell", True)))
        self.chk_gate_pin = QCheckBox("Enforce pin on gate tooling")
        self.chk_gate_pin.setToolTip(
            "Refuse a pass when tools/godot_csharp_gate.py or the bench script differs from the pinned digest."
        )
        self.chk_gate_pin.setChecked(bool(self.cfg.get("gate_pin_enforce", True)))
        chk_grid.addWidget(self.chk_deny_shell, 4, 0)
        chk_grid.addWidget(self.chk_gate_pin, 4, 1)
        s_layout.addLayout(chk_grid)

        preset_row = QHBoxLayout()
        self.cmb_preset = QComboBox()
        self.cmb_preset.addItems(available_presets(PRESETS_DIR) or [DEFAULT_PRESET])
        self.cmb_preset.setCurrentText(
            str(self.cfg.get("prompt_preset", DEFAULT_PRESET) or DEFAULT_PRESET)
        )
        btn_preset = WhimsyButton("Load preset")
        btn_preset.setToolTip("Copy this preset's .md specs into prompts/. Your edits stay until you do.")
        btn_preset.clicked.connect(self.on_apply_preset)
        preset_row.addWidget(QLabel("Prompt preset:"))
        preset_row.addWidget(self.cmb_preset)
        preset_row.addWidget(btn_preset)
        preset_row.addStretch()
        s_layout.addLayout(preset_row)

        theme_row = QHBoxLayout()
        self.cmb_theme = QComboBox()
        self.cmb_theme.addItems(theme_names())
        self.cmb_theme.setCurrentText(self.theme_name)
        self.cmb_theme.currentTextChanged.connect(self.apply_theme)
        self.chk_rain = QCheckBox("Matrix rain while idle (paused during runs)")
        self.chk_rain.setChecked(bool(self.cfg.get("rain_enabled", True)))
        self.chk_rain.toggled.connect(self._on_rain_toggled)
        theme_row.addWidget(QLabel("Theme:"))
        theme_row.addWidget(self.cmb_theme)
        theme_row.addWidget(QLabel("Whimsy:"))
        self.cmb_whimsy = QComboBox()
        self.cmb_whimsy.addItems(["full", "calm", "off"])
        self.cmb_whimsy.setCurrentText(self.whimsy_level)
        self.cmb_whimsy.currentTextChanged.connect(self.on_whimsy_changed)
        self.chk_mute = QCheckBox("Mute")
        self.chk_mute.setChecked(bool(self.cfg.get("whimsy_mute", False)))
        self.chk_mute.toggled.connect(self.on_mute_toggled)
        theme_row.addWidget(self.cmb_whimsy)
        theme_row.addWidget(self.chk_mute)
        theme_row.addWidget(self.chk_rain)
        theme_row.addStretch()
        s_layout.addLayout(theme_row)

        chat_row = QHBoxLayout()
        self.cmb_chat_provider = QComboBox()
        self.cmb_chat_provider.addItems(["acp", "text"])
        self.cmb_chat_provider.setCurrentText(str(self.cfg.get("provider_chat", "acp")))
        self.cmb_chat_provider.currentTextChanged.connect(self._on_chat_provider_changed)
        self.ed_chat_command = QLineEdit(str(self.cfg.get("agent_command_chat", "") or ""))
        self.ed_chat_command.setPlaceholderText("gemini --acp (blank = auto-detect)")
        self.ed_chat_command.editingFinished.connect(self._on_chat_command_changed)
        self.spn_chat_turns = QSpinBox()
        self.spn_chat_turns.setRange(4, 500)
        self.spn_chat_turns.setValue(int(self.cfg.get("chat_max_turns", 40) or 40))
        self.spn_chat_turns.valueChanged.connect(self._on_chat_turns_changed)
        chat_row.addWidget(QLabel("Chat agent:"))
        chat_row.addWidget(self.cmb_chat_provider)
        chat_row.addWidget(self.ed_chat_command, 1)
        chat_row.addWidget(QLabel("Max turns:"))
        chat_row.addWidget(self.spn_chat_turns)
        s_layout.addLayout(chat_row)

        notify_row = QHBoxLayout()
        self.ed_ntfy_topic = QLineEdit(str(self.cfg.get("ntfy_topic", "") or ""))
        self.ed_ntfy_topic.setPlaceholderText("ntfy topic (blank = off)")
        self.ed_ntfy_server = QLineEdit(
            str(self.cfg.get("ntfy_server", "") or "https://ntfy.sh")
        )
        self.ed_ntfy_server.setPlaceholderText("https://ntfy.sh")
        self.cmb_ntfy_priority = QComboBox()
        self.cmb_ntfy_priority.addItems(["-", "low", "default", "high", "urgent"])
        priority = str(self.cfg.get("ntfy_priority", "") or "-")
        self.cmb_ntfy_priority.setCurrentText(
            priority if priority in ("low", "default", "high", "urgent") else "-"
        )
        self.ed_ntfy_tags = QLineEdit(str(self.cfg.get("ntfy_tags", "") or ""))
        self.ed_ntfy_tags.setPlaceholderText("tags, e.g. white_check_mark")
        self.ed_ntfy_quiet = QLineEdit(str(self.cfg.get("ntfy_quiet_hours", "") or ""))
        self.ed_ntfy_quiet.setPlaceholderText("23:00-08:00")
        btn_ntfy = WhimsyButton("Test")
        btn_ntfy.setToolTip("Send one test notification with these fields, right now.")
        btn_ntfy.clicked.connect(self.on_test_ntfy)
        notify_row.addWidget(QLabel("ntfy:"))
        notify_row.addWidget(self.ed_ntfy_topic, 2)
        notify_row.addWidget(QLabel("Server:"))
        notify_row.addWidget(self.ed_ntfy_server, 1)
        notify_row.addWidget(QLabel("Priority:"))
        notify_row.addWidget(self.cmb_ntfy_priority)
        notify_row.addWidget(QLabel("Tags:"))
        notify_row.addWidget(self.ed_ntfy_tags)
        notify_row.addWidget(QLabel("Quiet:"))
        notify_row.addWidget(self.ed_ntfy_quiet)
        notify_row.addWidget(btn_ntfy)
        s_layout.addLayout(notify_row)

        desktop_row = QHBoxLayout()
        self.chk_desktop_notify = QCheckBox("Windows toasts")
        self.chk_desktop_notify.setToolTip(
            "A Windows notification when a run, the whole queue, a blind audit or a 3-step review "
            "ends. The Quiet window above applies, and nothing pops up while a HAL window is active."
        )
        self.chk_desktop_notify.setChecked(bool(self.cfg.get("desktop_notify", True)))
        self.chk_desktop_notify.toggled.connect(self._on_desktop_notify_toggled)
        btn_desktop = WhimsyButton("Test")
        btn_desktop.setToolTip("Show one Windows notification right now.")
        btn_desktop.clicked.connect(self.on_test_desktop)
        desktop_row.addWidget(self.chk_desktop_notify)
        desktop_row.addWidget(btn_desktop)
        desktop_row.addStretch(1)
        s_layout.addLayout(desktop_row)

        power_row = QHBoxLayout()
        self.cmb_power = QComboBox()
        self.cmb_power.addItems(["none", "sleep", "lock", "hibernate", "shutdown"])
        self.cmb_power.setCurrentText(str(self.cfg.get("power_action", "none")))
        self.cmb_power.currentTextChanged.connect(self._on_power_changed)
        self.chk_sleep_arm = QCheckBox("Arm when a run ends (re-arm after restart)")
        self.chk_sleep_arm.setChecked(bool(self.cfg.get("sleep_armed", False)))
        self.chk_sleep_arm.toggled.connect(self._on_sleep_arm_toggled)
        power_row.addWidget(QLabel("Power:"))
        power_row.addWidget(self.cmb_power)
        power_row.addWidget(self.chk_sleep_arm)
        power_row.addStretch()
        s_layout.addLayout(power_row)

        setup_btns = QHBoxLayout()
        trust_row = QHBoxLayout()
        self.lbl_gate_pin = QLabel("")
        self.lbl_gate_pin.setStyleSheet("color: #94a3b8; font-size: 11px;")
        btn_pin = WhimsyButton("Pin gate scripts")
        btn_pin.setToolTip("Record the current gate/bench digests as trusted. Human action only.")
        btn_pin.clicked.connect(self.on_pin_gate_scripts)
        trust_row.addWidget(btn_pin)
        trust_row.addWidget(self.lbl_gate_pin, 1)
        s_layout.addLayout(trust_row)

        btn_save = WhimsyButton("Save Settings")
        btn_save.clicked.connect(self.on_save_settings)
        btn_init = WhimsyButton("Sync Agents & Run Doctor")
        btn_init.setObjectName("PrimaryBtn")
        btn_init.clicked.connect(self.run_setup_and_doctor)
        setup_btns.addWidget(btn_save)
        setup_btns.addWidget(btn_init)
        s_layout.addLayout(setup_btns)
        s_layout.addStretch()
        self.tabs.addTab(setup_tab, "Setup & Gate")
        self.tabs.addTab(self._build_audits_tab(), "Audits")
        self.tabs.addTab(self._build_throughput_tab(), "Throughput")

        # --- Right Pane: Resizable Side Console ---
        self.console_panel = QWidget()
        c_layout = QVBoxLayout(self.console_panel)
        c_layout.setContentsMargins(6, 0, 0, 0)
        c_layout.setSpacing(6)

        c_top = QHBoxLayout()
        c_lbl = QLabel("LIVE SIDE CONSOLE")
        c_lbl.setStyleSheet("color: #94a3b8; font-weight: 700; font-size: 11px;")
        btn_clear = WhimsyButton("Clear")
        btn_clear.clicked.connect(lambda: self.console.clear())
        c_top.addWidget(c_lbl)
        c_top.addStretch()
        c_top.addWidget(btn_clear)
        c_layout.addLayout(c_top)

        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setObjectName("Console")
        self.console.setFont(QFont("Consolas", 9))
        c_layout.addWidget(self.console, 1)
        self.rain_console = RainWidget(self.console_panel, tokens_for(self.theme_name)["rain_glyph"])
        self.rain_console.setGeometry(self.console_panel.rect())

        answer_panel = QWidget()
        a_layout = QVBoxLayout(answer_panel)
        a_label = QLabel("AGENT ANSWER")
        a_label.setObjectName("SectionLabel")
        self.answer_pane = QPlainTextEdit()
        self.answer_pane.setReadOnly(True)
        self.answer_pane.setObjectName("AnswerPane")
        self.answer_pane.setFont(QFont("Consolas", 9))
        self.answer_pane.installEventFilter(self)
        self.answer_pane.viewport().installEventFilter(self)
        a_layout.addWidget(a_label)
        a_layout.addWidget(self.answer_pane, 1)

        self.right_tabs = QTabWidget()
        self.right_tabs.addTab(self.console_panel, "Console")
        self.right_tabs.addTab(answer_panel, "Agent Answer")
        self.right_tabs.addTab(self._build_chat_panel(), "Chat")
        self.right_tabs.addTab(self._build_memory_tab(), "Memory")
        self.right_tabs.currentChanged.connect(self._on_right_tab_changed)
        self.splitter.addWidget(self.right_tabs)
        self.splitter.setSizes([610, 450])

        self._build_flow_pages()

        if getattr(self, "cmb_stack", None) is not None:
            match = stack_for_gate(self.stack_catalog, str(self.cfg.get("gate_mode", DEFAULT_GATE)))
            index = self.cmb_stack.findData(match)
            if index >= 0:
                self.cmb_stack.setCurrentIndex(index)
            self._show_stack_scan()
            for key, rows in stack_problems.items():
                self.append_log("warn", f"stack '{key}' refused: {rows[0]}")

    # -- the linear flow: intent -> audit -> plan -> loop ----------------
    def _build_flow_pages(self) -> None:
        """Four pages in pipeline order; the loop page is the Mission dashboard the app grew up on."""
        intent_page = QWidget()
        self.page_intent = intent_page
        i_layout = QVBoxLayout(intent_page)
        i_layout.setSpacing(8)
        head = QLabel("1. INTENT - what the audit should look for")
        head.setStyleSheet("color:#94a3b8; font-weight:700; font-size:11px;")
        i_layout.addWidget(head)

        scope_row = QHBoxLayout()
        scope_row.setSpacing(6)
        scope_row.addWidget(QLabel("Scope"))
        self.scope_chips = QHBoxLayout()
        self.scope_chips.setSpacing(4)
        scope_host = QWidget()
        scope_host.setLayout(self.scope_chips)
        scope_row.addWidget(scope_host, 1)
        self.btn_scope = WhimsyButton("Change scope")
        self.btn_scope.setToolTip("Tick the folders this run may read. Nothing else leaves the repo.")
        self.btn_scope.clicked.connect(self.on_choose_scope)
        scope_row.addWidget(self.btn_scope)
        i_layout.addLayout(scope_row)

        body_row = QHBoxLayout()
        body_row.setSpacing(8)
        self.intent_history = QListWidget()
        self.intent_history.setObjectName("IntentHistory")
        self.intent_history.setMaximumWidth(340)
        self.intent_history.setToolTip("Every intent HAL has sent, and what came back")
        self.intent_history.itemClicked.connect(self.on_history_run)
        history_host = QWidget()
        history_layout = QVBoxLayout(history_host)
        history_layout.setContentsMargins(0, 0, 0, 0)
        history_layout.setSpacing(4)
        history_head = QLabel("HISTORY - what was sent, and what came back")
        history_head.setStyleSheet("color:#64748b; font-weight:700; font-size:10px;")
        history_layout.addWidget(history_head)
        self.intent_detail = QPlainTextEdit()
        self.intent_detail.setObjectName("IntentDetail")
        self.intent_detail.setReadOnly(True)
        self.intent_detail.setFont(QFont("Consolas", 9))
        self.intent_detail.setPlaceholderText("Click a run: what was sent, what came back.")
        history_layout.addWidget(self.intent_history, 1)
        history_layout.addSpacing(2)
        history_layout.addWidget(self.intent_detail, 1)
        body_row.addWidget(history_host, 1)

        composer_host = QWidget()
        composer_layout = QVBoxLayout(composer_host)
        composer_layout.setContentsMargins(0, 0, 0, 0)
        composer_layout.setSpacing(6)
        self.ed_intent = IntentComposer()
        self.ed_intent.setPlainText(str(self.cfg.get("intent", "") or ""))
        self.ed_intent.submitted.connect(self.on_send_intent)
        composer_layout.addWidget(self.ed_intent, 1)
        intent_row = QHBoxLayout()
        intent_row.setSpacing(6)
        intent_row.addWidget(QLabel("Rounds per tranche"))
        self.spn_rounds = QSpinBox()
        self.spn_rounds.setRange(1, 10)
        self.spn_rounds.setValue(int(self.cfg.get("max_rounds", 5) or 5))
        self.spn_rounds.setToolTip("Builder -> gate -> refuter rounds per tranche")
        intent_row.addWidget(self.spn_rounds)
        intent_row.addStretch()
        self.lbl_intent_hint = QLabel("Enter sends - Shift+Enter for a new line")
        self.lbl_intent_hint.setStyleSheet("color:#64748b; font-size:10px;")
        intent_row.addWidget(self.lbl_intent_hint)
        self.btn_audit = WhimsyButton("Send  ↵")
        self.btn_audit.setObjectName("PrimaryBtn")
        self.btn_audit.setToolTip("Save the intent and start the read-only audit over this scope")
        self.btn_audit.clicked.connect(self.on_send_intent)
        intent_row.addWidget(self.btn_audit)
        composer_layout.addLayout(intent_row)
        self.lbl_intent_receipt = QLabel("")
        self.lbl_intent_receipt.setObjectName("IntentReceipt")
        self.lbl_intent_receipt.setWordWrap(True)
        self.lbl_intent_receipt.setStyleSheet("color:#94a3b8; font-size:10px;")
        composer_layout.addWidget(self.lbl_intent_receipt)
        footprint = QLabel(
            "HAL writes runs/<stamp>/INTENT.md, then the auditor's reply becomes AUDIT_FINDINGS.md "
            "plus findings.json. The auditor reads only the folders in Scope."
        )
        footprint.setWordWrap(True)
        footprint.setStyleSheet("color:#64748b; font-size:10px;")
        composer_layout.addWidget(footprint)
        body_row.addWidget(composer_host, 2)
        i_layout.addLayout(body_row, 1)

        audit_page = QWidget()
        self.page_audit = audit_page
        a_layout = QVBoxLayout(audit_page)
        a_layout.setSpacing(8)
        head = QLabel("2. AUDIT - what a read-only pass found")
        head.setStyleSheet("color:#94a3b8; font-weight:700; font-size:11px;")
        a_layout.addWidget(head)
        self.findings_preview = QPlainTextEdit()
        self.findings_preview.setObjectName("FlowPreview")
        self.findings_preview.setReadOnly(True)
        self.findings_preview.setFont(QFont("Consolas", 9))
        self.findings_preview.setPlaceholderText("No audit artifacts yet: start one on the Intent page.")
        a_layout.addWidget(self.findings_preview, 1)
        audit_row = QHBoxLayout()
        self.btn_delta = WhimsyButton("Re-audit changed files")
        self.btn_delta.setToolTip("Audit again, listing what changed since the last findings run")
        self.btn_delta.clicked.connect(self.on_delta_audit)
        self.btn_stop_audit = WhimsyButton("Stop")
        self.btn_stop_audit.setObjectName("DangerBtn")
        self.btn_stop_audit.setEnabled(False)
        self.btn_stop_audit.clicked.connect(self.stop_worker)
        audit_row.addWidget(self.btn_delta)
        audit_row.addStretch()
        audit_row.addWidget(self.btn_stop_audit)
        a_layout.addLayout(audit_row)

        plan_page = QWidget()
        self.page_plan = plan_page
        p_layout = QVBoxLayout(plan_page)
        p_layout.setSpacing(8)
        head = QLabel("3. PLAN - three core tranches, up to six optional")
        head.setStyleSheet("color:#94a3b8; font-weight:700; font-size:11px;")
        p_layout.addWidget(head)
        plan_row = QHBoxLayout()
        self.btn_plan = WhimsyButton("Draft plan from findings")
        self.btn_plan.setToolTip("One read-only planner turn: AUDIT_PLAN.md + AUDIT_QUEUE.json")
        self.btn_plan.clicked.connect(self.on_draft_plan)
        self.lbl_plan_state = QLabel("")
        self.lbl_plan_state.setStyleSheet("color:#64748b; font-size:10px;")
        plan_row.addWidget(self.btn_plan)
        plan_row.addWidget(self.lbl_plan_state, 1)
        p_layout.addLayout(plan_row)
        self.plan_preview = QPlainTextEdit()
        self.plan_preview.setObjectName("FlowPreview")
        self.plan_preview.setReadOnly(True)
        self.plan_preview.setFont(QFont("Consolas", 9))
        self.plan_preview.setPlaceholderText("No plan yet: draft one once the audit has findings.")
        p_layout.addWidget(self.plan_preview, 2)
        opt_head = QLabel("OPTIONAL TRANCHES - check one to queue it behind the core three")
        opt_head.setStyleSheet("color:#94a3b8; font-weight:700; font-size:11px;")
        p_layout.addWidget(opt_head)
        self.opt_list = QListWidget()
        self.opt_list.setObjectName("OptionalList")
        self.opt_list.itemChanged.connect(self._on_optional_toggled)
        p_layout.addWidget(self.opt_list, 1)

        for offset, (page, name) in enumerate(
            ((intent_page, "Intent"), (audit_page, "Audit"), (plan_page, "Plan"))
        ):
            self.tabs.insertTab(offset, page, name)
        self._flow_pages = {
            "intent": self.tabs.indexOf(intent_page),
            "audit": self.tabs.indexOf(audit_page),
            "plan": self.tabs.indexOf(plan_page),
            "loop": self.tabs.indexOf(getattr(self, "mission_tab", None)),
        }
        self.step_bar.set_motion(self._motion_enabled())
        self.refresh_plan_page()
        self.refresh_intent_history()
        self._refresh_scope_chips()
        self.set_ui_mode(str(self.cfg.get("ui_mode", "simple") or "simple"), persist=False)
        self._sync_step_bar()

    FLOW_TABS = ("Intent", "Audit", "Plan", "Loop & Telemetry")
    EXPERT_TABS = ("Prompts (.md Specs)", "Setup & Gate", "Audits", "Throughput")

    def set_ui_mode(self, mode: str, persist: bool = True) -> None:
        """Simple keeps the flow and the chat dock; Expert adds every workbench the app grew."""
        mode = "expert" if str(mode or "").strip().lower() == "expert" else "simple"
        self.ui_mode = mode
        self.cfg["ui_mode"] = mode
        expert = mode == "expert"
        for index in range(self.tabs.count()):
            name = self.tabs.tabText(index)
            # The flow pages are reached from the top bar and nowhere else: one way, always.
            if name in self.FLOW_TABS:
                self.tabs.setTabVisible(index, False)
            elif name in self.EXPERT_TABS:
                self.tabs.setTabVisible(index, expert)
        visible = any(self.tabs.isTabVisible(i) for i in range(self.tabs.count()))
        self.tabs.tabBar().setVisible(visible)
        for index in range(self.right_tabs.count()):
            keep = expert or self.right_tabs.tabText(index) == "Chat"
            self.right_tabs.setTabVisible(index, keep)
        for chip, value in (
            (getattr(self, "btn_mode_simple", None), "simple"),
            (getattr(self, "btn_mode_expert", None), "expert"),
        ):
            if chip is not None:
                chip.setChecked(value == mode)
        self._style_mode_chips()
        current = self.tabs.currentIndex()
        if not expert and current >= 0 and not self.tabs.isTabVisible(current):
            self.tabs.setCurrentIndex(0)
        if persist:
            self.save_config()

    THEME_LABELS = {
        "aero": "Aero",
        "matrix": "Matrix",
        "adastra": "Ad Astra · galaxy",
        "hybrid": "Hybrid",
    }

    def _theme_label(self, key: str) -> str:
        return self.THEME_LABELS.get(str(key or ""), str(key or "theme"))

    def _sync_theme_button(self) -> None:
        button = getattr(self, "btn_theme", None)
        if button is not None:
            button.setText(self._theme_label(self.theme_name))
        menu = getattr(self, "_theme_menu", None)
        if menu is not None:
            for action in menu.actions():
                action.setChecked(action.text() == self._theme_label(self.theme_name))

    def _style_mode_chips(self) -> None:
        tokens = tokens_for(self.theme_name)
        for chip in (getattr(self, "btn_mode_simple", None), getattr(self, "btn_mode_expert", None)):
            if chip is None:
                continue
            chip.setStyleSheet(
                "QPushButton {"
                f" color:{tokens['text_dim']}; border:1px solid {tokens['border']};"
                " border-radius:8px; padding:2px 8px; font-size:10px; font-weight:700;"
                " background:transparent; }"
                "QPushButton:checked {"
                f" color:{tokens['bg']}; background:{tokens['accent']};"
                f" border:1px solid {tokens['accent']}; }}"
            )

    def on_step_clicked(self, index: int) -> None:
        page = {
            0: getattr(self, "page_intent", None),
            1: getattr(self, "page_audit", None),
            2: getattr(self, "page_plan", None),
            3: getattr(self, "mission_tab", None),
        }.get(int(index))
        if page is None or page is self.tabs.currentWidget():
            return
        # The tab bar no longer exists for these pages, so the bar does the grab the bar always did.
        current = self.tabs.currentWidget()
        if current is not None:
            self._capture_tab_ghost(self.tabs.indexOf(current))
        self.tabs.setCurrentWidget(page)

    def _enter_stage(self, stage: str) -> None:
        """The buttons are the authority; the state machine narrates and says why a jump is odd."""
        ok, why = self.pipeline.can(stage)
        if not ok:
            self.append_log("warn", f"pipeline: {why}; going anyway")
        self.pipeline.stage = stage
        self.pipeline.error = ""

    def _artifact_step(self) -> int:
        run = latest_run(self.ws.root)
        has_findings = bool(run is not None and run.findings_json.is_file())
        has_plan = bool(run is not None and run.plan_md.is_file())
        has_enabled = any(
            is_enabled(task) and str(task.get("tranche") or "core") == "core" for task in self.tasks
        )
        return step_for_artifacts(has_findings, has_plan, has_enabled)

    def _sync_step_bar(self, index: int | None = None, error: str = "") -> None:
        if index is None:
            stage = str(getattr(self.pipeline, "stage", "IDLE") or "IDLE").upper()
            index = self._artifact_step() if stage == "IDLE" else step_for_stage(stage)
        message = str(error or getattr(self.pipeline, "error", "") or "")
        self.step_bar.set_step(int(index), message)

    @staticmethod
    def _read_text(path: Path) -> str:
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            return ""

    def refresh_plan_page(self) -> None:
        run = latest_run(self.ws.root)
        if run is not None:
            self.findings_preview.setPlainText(self._read_text(run.findings_md))
            self.plan_preview.setPlainText(self._read_text(run.plan_md))
        self._fill_optional_list()

    def _fill_optional_list(self) -> None:
        self.opt_list.blockSignals(True)
        self.opt_list.clear()
        for task in optional_tasks(self.tasks):
            item = QListWidgetItem(f"{task.get('id', '')} - {task.get('title', '')}")
            item.setData(Qt.UserRole, str(task.get("id") or ""))
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if task.get("enabled") else Qt.Unchecked)
            self.opt_list.addItem(item)
        self.opt_list.blockSignals(False)

    def _on_optional_toggled(self, item) -> None:
        task = self._task_for_id(item.data(Qt.UserRole))
        if task is None:
            return
        task["enabled"] = item.checkState() == Qt.Checked
        self.save_queue()
        self.refresh_queue_ui()
        self._show_banner(
            f"{task.get('id', '')}: {'queued behind the core three' if task['enabled'] else 'parked'}"
        )


    # -- chat ------------------------------------------------------------
    def _build_chat_panel(self) -> QWidget:
        panel = QWidget()
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(4)

        head = QHBoxLayout()
        label = QLabel("ADVERSARIAL REVIEWER (read-only agent)")
        label.setObjectName("SectionLabel")
        self.lbl_chat_meta = QLabel("not connected")
        self.lbl_chat_meta.setStyleSheet("color:#94a3b8; font-size:11px;")
        self.chk_chat_digest = QCheckBox("HAL digest")
        self.chk_chat_digest.setToolTip(
            "Prepend a trusted HISTORY block built from HAL's gate trend, queue and run summaries"
        )
        self.chk_chat_digest.setChecked(bool(self.cfg.get("chat_history_digest", True)))
        self.chk_chat_digest.toggled.connect(self._on_chat_digest_toggled)
        head.addWidget(label)
        head.addStretch()
        head.addWidget(self.chk_chat_digest)
        head.addWidget(self.lbl_chat_meta)

        lay.addLayout(head)

        # The roster is too long to share the header row: on a line of its own it is never cut
        # off, and it never widens the pane however long a model name gets.
        self.lbl_agents = QLabel("")
        self.lbl_agents.setStyleSheet("color:#64748b; font-size:10px;")
        self.lbl_agents.setToolTip("Which agent uses which backend")
        self.lbl_agents.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        lay.addWidget(self.lbl_agents)

        self.chat_pane = ChatTranscript()
        self.chat_pane.set_handlers(self.on_card_review, self.on_card_promote, self.on_card_to_queue)
        lay.addWidget(self.chat_pane, 1)

        self.chat_input = QPlainTextEdit()
        self.chat_input.setObjectName("ChatInput")
        self.chat_input.setFont(QFont("Consolas", 9))
        self.chat_input.setFixedHeight(62)
        self.chat_input.installEventFilter(self)
        self.chat_input.setPlaceholderText(
            "Argue with the reviewer. It reads the repo and cannot write it; fixes leave as tasks."
        )
        lay.addWidget(self.chat_input)

        self.lbl_chat_estimate = QLabel("")
        self.lbl_chat_estimate.setStyleSheet("color:#94a3b8; font-size:11px;")
        lay.addWidget(self.lbl_chat_estimate)

        dock = QGridLayout()
        dock.setHorizontalSpacing(6)
        dock.setVerticalSpacing(6)
        self.btn_chat_attach = WhimsyButton("Attach files")
        self.btn_chat_clear = WhimsyButton("Clear context")
        self.btn_chat_capture = WhimsyButton("Capture frame")
        self.btn_chat_send = WhimsyButton("Send  (Ctrl+Enter)")
        self.btn_chat_critique = WhimsyButton("Critique frame")
        self.btn_chat_probe = WhimsyButton("Probe backends")
        self.btn_chat_promote = WhimsyButton("Promote to rubric")
        self.btn_chat_stop = WhimsyButton("Stop")
        self.btn_chat_clear.clicked.connect(self.on_chat_clear_context)
        self.btn_chat_attach.clicked.connect(self.on_chat_attach)
        self.btn_chat_capture.clicked.connect(self.on_capture_frame)
        self.btn_chat_critique.clicked.connect(self.on_critique_frame)
        self.btn_chat_critique.setEnabled(False)
        self.btn_chat_promote.clicked.connect(self.on_promote_to_rubric)
        self.btn_chat_stop.clicked.connect(self.on_chat_stop)
        self.btn_chat_send.clicked.connect(self.on_chat_send)
        self.btn_chat_probe.clicked.connect(self.on_chat_probe)
        self.btn_chat_attach.setObjectName("ChatAttach")
        self.btn_chat_capture.setObjectName("ChatCapture")
        self.btn_chat_critique.setObjectName("ChatCritique")
        self.btn_chat_probe.setObjectName("ChatProbe")
        self.btn_chat_send.setObjectName("PrimaryBtn")
        for column, button in enumerate(
            (
                self.btn_chat_attach,
                self.btn_chat_clear,
                self.btn_chat_capture,
                self.btn_chat_send,
            )
        ):
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            dock.addWidget(button, 0, column)
        for column, button in enumerate(
            (self.btn_chat_critique, self.btn_chat_probe, self.btn_chat_promote, self.btn_chat_stop)
        ):
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            dock.addWidget(button, 1, column)
        self.btn_chat_queue = WhimsyButton("Send to Queue")
        self.btn_chat_queue.setObjectName("ChatQueue")
        self.btn_chat_queue.clicked.connect(self.on_chat_send_to_queue)
        self.btn_chat_three = WhimsyButton("3-step review")
        self.btn_chat_three.setObjectName("ChatThree")
        self.btn_chat_three.setToolTip(
            "Ask the three specs in parallel (rubric, contract, invariants); HAL merges verbatim"
        )
        self.btn_chat_three.clicked.connect(self.on_chat_three_step)
        self.btn_chat_review = WhimsyButton("Review panel")
        self.btn_chat_review.setToolTip("Show the three critiques and their proposed rewrites")
        self.btn_chat_review.clicked.connect(self.toggle_review_drawer)
        self.cmb_promote_target = QComboBox()
        self.cmb_promote_target.addItems(
            ["Auditor rubric", "Builder contract", "Invariants", "Plan (this task)"]
        )
        dock.addWidget(self.btn_chat_queue, 2, 0)
        dock.addWidget(self.btn_chat_three, 2, 1)
        dock.addWidget(self.btn_chat_review, 3, 0, 1, 2)
        dock.addWidget(QLabel("Promote into:"), 2, 2)
        dock.addWidget(self.cmb_promote_target, 2, 3)
        for column in range(4):
            dock.setColumnStretch(column, 1)
        lay.addLayout(dock)
        return panel

    # -- memory ------------------------------------------------------------
    def _build_memory_tab(self) -> QWidget:
        """Read-only window on what HAL already wrote: transcripts, ledger, no restore magic."""
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)

        head = QHBoxLayout()
        title = QLabel("MEMORY (files on disk)")
        title.setObjectName("SectionLabel")
        self.lbl_memory_meta = QLabel("")
        self.lbl_memory_meta.setStyleSheet("color:#94a3b8; font-size:11px;")
        head.addWidget(title)
        head.addStretch()
        head.addWidget(self.lbl_memory_meta)
        lay.addLayout(head)

        body = QHBoxLayout()
        body.setSpacing(6)

        left = QWidget()
        left.setMaximumWidth(320)
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.setSpacing(4)
        left_lay.addWidget(QLabel("TRANSCRIPTS (newest first)"))
        self.memory_list = QListWidget()
        self.memory_list.currentRowChanged.connect(self.on_memory_selected)
        self.memory_list.itemDoubleClicked.connect(lambda *_: self.on_memory_resume())
        left_lay.addWidget(self.memory_list, 1)
        row = QHBoxLayout()
        btn_resume = WhimsyButton("Resume in composer")
        btn_resume.setToolTip("Attach the selected transcript as context for a fresh agent session")
        btn_resume.clicked.connect(self.on_memory_resume)
        btn_refresh = WhimsyButton("Refresh")
        btn_refresh.clicked.connect(self.refresh_memory)
        btn_folder = WhimsyButton("Open folder")
        btn_folder.clicked.connect(self.on_memory_reveal)
        for button in (btn_resume, btn_refresh, btn_folder):
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            row.addWidget(button)
        left_lay.addLayout(row)
        body.addWidget(left)

        right = QWidget()
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.setSpacing(4)
        right_lay.addWidget(QLabel("LEDGER (what HAL measured)"))
        self.memory_ledger = QPlainTextEdit()
        self.memory_ledger.setReadOnly(True)
        self.memory_ledger.setFont(QFont("Consolas", 9))
        self.memory_ledger.setMaximumHeight(150)
        right_lay.addWidget(self.memory_ledger)
        right_lay.addWidget(QLabel("TRANSCRIPT PREVIEW"))
        self.memory_preview = QPlainTextEdit()
        self.memory_preview.setReadOnly(True)
        self.memory_preview.setFont(QFont("Consolas", 9))
        right_lay.addWidget(self.memory_preview, 1)
        btn_copy = WhimsyButton("Copy ledger")
        btn_copy.clicked.connect(self.on_memory_copy_ledger)
        right_lay.addWidget(btn_copy, 0, Qt.AlignRight)
        body.addWidget(right, 1)
        lay.addLayout(body, 1)

        self.refresh_memory()
        return tab

    def _on_right_tab_changed(self, index: int) -> None:
        if index == 3:
            self.refresh_memory()

    def refresh_memory(self) -> None:
        if getattr(self, "memory_list", None) is None:
            return
        rows = transcripts(self.ws.chats_dir)
        current = self.memory_list.currentRow()
        self.memory_list.blockSignals(True)
        self.memory_list.clear()
        for row in rows:
            item = QListWidgetItem(row.label())
            item.setData(Qt.UserRole, str(row.path))
            item.setToolTip(str(row.path))
            self.memory_list.addItem(item)
        self.memory_list.blockSignals(False)
        if rows:
            self.memory_list.setCurrentRow(min(max(current, 0), len(rows) - 1))
        else:
            self.memory_preview.setPlainText(
                "No transcript yet. A saved turn lands in "
                f"{self.ws.chats_dir} as chat-<stamp>.md."
            )
        ledger = self._history_digest()
        self.memory_ledger.setPlainText(
            ledger or "Nothing recorded yet: run a gate or queue a task and HAL will book it."
        )
        self.lbl_memory_meta.setText(f"{len(rows)} transcript(s) · {self.ws.chats_dir}")

    def on_memory_selected(self, _row: int = -1) -> None:
        item = self.memory_list.currentItem()
        if item is None:
            return
        path = Path(str(item.data(Qt.UserRole) or ""))
        try:
            self.memory_preview.setPlainText(read_transcript(path)[:60000])
        except OSError as exc:
            self.memory_preview.setPlainText(f"unreadable: {exc}")

    def on_memory_resume(self) -> None:
        item = self.memory_list.currentItem()
        path = Path(str(item.data(Qt.UserRole) or "")) if item is not None else None
        if path is None or not path.is_file():
            path = latest_transcript(self.ws.chats_dir)
        if path is None or not path.is_file():
            self._show_banner("No transcript on disk yet: send one chat turn first.")
            return
        self.chat_attachments = [path]
        self.right_tabs.setCurrentIndex(2)
        self.chat_input.setPlainText(f"Resuming {path.name} as attached context. ")
        self.chat_input.moveCursor(QTextCursor.End)
        self.chat_input.setFocus()
        session = self._ensure_chat()
        plan = session.plan("", self.chat_attachments)
        self.lbl_chat_estimate.setText(f"resumed: {path.name} · {plan.summary()}")
        self._show_banner(
            f"Attached {path.name}. The next turn starts a fresh agent session; check the answer against it."
        )

    def on_memory_reveal(self) -> None:
        self.ws.chats_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.ws.chats_dir)))

    def on_memory_copy_ledger(self) -> None:
        QApplication.clipboard().setText(self.memory_ledger.toPlainText())
        self._show_banner("Ledger copied to the clipboard.")

    def eventFilter(self, obj, event):
        """Ctrl+Enter sends a chat turn; plain Enter keeps a newline in the composer."""
        if self._zoom_with_wheel(event):
            return True
        if getattr(self, "chat_input", None) is obj and event.type() == QEvent.KeyPress:
            if event.key() in (Qt.Key_Return, Qt.Key_Enter) and event.modifiers() & Qt.ControlModifier:
                self.on_chat_send()
                return True
        if event.type() in (QEvent.MouseButtonPress, QEvent.KeyPress) and hasattr(self, "_answer_reveal"):
            if obj in (self.answer_pane, self.answer_pane.viewport()):
                self._answer_reveal.finish()
        return super().eventFilter(obj, event)

    def _chat_append(self, text: str) -> None:
        self.chat_pane.append_stream(text)

    def _ensure_chat(self):
        repo = Path(str(self.cfg.get("repo_path", "") or "."))
        rubric_path = Path(str(self.cfg.get("auditor_md_path", "") or ""))
        rubric = ""
        if rubric_path.is_file():
            rubric = rubric_path.read_text(encoding="utf-8", errors="replace")
        if self.chat_session is None or self.chat_thread is None or self.chat_thread.repo != repo:
            if self.chat_session is not None:
                self.chat_session.close()  # repo switched: don't orphan the old ACP process
            self.chat_thread = ChatThread(
                repo,
                rubric_md=rubric,
                transcript_dir=self.ws.chats_dir,
                max_turns=int(self.cfg.get("chat_max_turns", 40) or 40),
                log=lambda level, text: self.append_log(level, text),
            )
            self.chat_session = ChatSession(
                self.cfg,
                repo,
                self.chat_thread,
                log=lambda level, text: self.append_log(level, text),
                should_stop=lambda: self._chat_stop,
            )
        self.lbl_chat_meta.setText(self.chat_session.describe())
        self.btn_chat_critique.setEnabled(bool(self.chat_session.supports_images))
        self.refresh_agent_labels()
        return self.chat_session

    def agent_backend_line(self) -> str:
        """One line that says who runs where: ACP side versus the engine's text providers."""
        session = self.chat_session
        if session is not None and session.backend is not None:
            acp = session.backend.label()
        elif str(self.cfg.get("provider_chat", "acp")).strip().lower() != "acp":
            command = str(self.cfg.get("agent_command_chat", "") or "").strip()
            acp = "text · " + ("configured CLI" if command else "vibe CLI")
        else:
            acp = "backend not probed yet"
        provider = str(self.cfg.get("provider_auditor", "text") or "text")
        model = str(self.cfg.get("auditor_model", "") or "").strip() or "default model"
        return f"chat · critics · writer: {acp}   |   audit · builder: {provider} · {model}"

    def refresh_agent_labels(self) -> None:
        line = self.agent_backend_line()
        for name in ("lbl_agents",):
            label = getattr(self, name, None)
            if label is not None:
                label.setText(line)
        drawer = getattr(self, "review_drawer", None)
        if drawer is not None:
            drawer.lbl_agents.setText(line)

    def _chat_state_busy(self) -> bool:
        return bool(
            self.chat_worker is not None
            or self.three_step_worker is not None
            or self.rewrite_worker is not None
            or self._chat_stop
            or self._three_step_stop
        )

    def on_chat_probe(self) -> None:
        if self.probe_worker is not None:
            return
        session = self._ensure_chat()
        self.lbl_chat_meta.setText("probing backends…")
        self.lbl_chat_estimate.setText(
            "a probe answers one tiny prompt per candidate; the first that replies is kept"
        )
        worker = ProbeWorker(session)
        worker.probe_done.connect(self._on_probe_done)
        self.probe_worker = worker
        worker.start()

    def _on_probe_done(self, label: str, error: str) -> None:
        self.probe_worker = None
        if error:
            self.lbl_chat_meta.setText("no backend answered")
            self.lbl_chat_estimate.setText(error)
            self.append_log("err", f"chat probe: {error}")
            self._show_banner("No chat backend answered the probe - see the log for each reason.")
        else:
            self.lbl_chat_meta.setText(label)
            self.lbl_chat_estimate.setText("")
            self.append_log("ok", f"chat backend ready: {label}")
            self.refresh_agent_labels()
            self._show_banner("")
            # Remember the winner so the next launch does not spend a probe before the first turn.
            self._backend_persisted = True
            self.save_config()
        if self.chat_session is not None:
            self.btn_chat_critique.setEnabled(bool(self.chat_session.supports_images))

    def on_chat_attach(self) -> None:
        chosen, _ = QFileDialog.getOpenFileNames(
            self, "Attach context", str(Path(str(self.cfg.get("repo_path", "") or ".")))
        )
        if not chosen:
            folder = QFileDialog.getExistingDirectory(self, "Attach a whole folder instead")
            chosen = [folder] if folder else []
        if chosen:
            self.chat_attachments = [Path(item) for item in chosen]
            session = self._ensure_chat()
            plan = session.plan("", self.chat_attachments)
            self.lbl_chat_estimate.setText(
                f"attached: {plan.summary()} · files: "
                + ", ".join(path.name for path in self.chat_attachments[:4])
            )

    def on_chat_clear_context(self) -> None:
        self.chat_pane.clear_log()
        self.chat_attachments = []
        self.chat_frame = None
        self.chat_include_frame = False
        self.lbl_chat_estimate.setText("")

    def on_chat_stop(self) -> None:
        self._chat_stop = True
        self._three_step_stop = True
        self.append_log("warn", "Chat turn stop requested.")

    def on_chat_send(self) -> None:
        text = self.chat_input.toPlainText().strip()
        if not text:
            return
        if self.chat_worker is not None:
            self._show_banner("A chat turn is already running.")
            return
        session = self._ensure_chat()
        frame = self.chat_frame.path if (self.chat_include_frame and self.chat_frame) else None
        plan = session.plan(
            text,
            self.chat_attachments,
            frame=frame,
            history_md=self._history_digest() if self._digest_enabled() else "",
        )
        self.chat_thread.record("you", text)
        self.chat_pane.add_message("you", text)
        self.chat_pane.begin_stream("reviewer")
        self.chat_input.clear()
        self.chat_include_frame = False
        self._chat_stop = False
        worker = ChatWorker(session, plan, active_run=self._pipeline_running)
        worker.chunk.connect(self._chat_append)
        worker.turn_done.connect(self._on_chat_done)
        self.chat_worker = worker
        self.btn_chat_send.setEnabled(False)
        self.lbl_chat_estimate.setText(f"sending {plan.summary()}…")
        worker.start()

    def _on_chat_done(self, info: dict) -> None:
        self.chat_worker = None
        self.btn_chat_send.setEnabled(True)
        text = str(info.get("text") or "")
        error = str(info.get("error") or "")
        if text:
            self.chat_thread.record("reviewer", text)
            self.chat_thread.save_transcript()
        if error:
            self._chat_append(f"\n[error] {error}\n")
            self.append_log("err", f"chat: {error}")
        else:
            self._chat_append(
                f"\n[stop={info.get('stop_reason', 'end_turn')} · "
                f"{info.get('duration_s', 0.0):.1f}s · {info.get('turns', 0)} turn(s)]\n"
            )
        self._chat_stop = False
        self.lbl_chat_estimate.setText("")
        self.refresh_memory()
        if self.chat_session is not None:
            self.lbl_chat_meta.setText(self.chat_session.describe())
            self.btn_chat_critique.setEnabled(bool(self.chat_session.supports_images))
            if self.chat_session.backend is not None and not self._backend_persisted:
                self._backend_persisted = True
                self.save_config()

    # -- star-granular dither (open and close only) -------------------------
    def _dither_on(self) -> bool:
        if not bool(self.cfg.get("dither_open_close", True)):
            return False
        if getattr(self, "_benchmark_active", False):
            return False
        return bool(getattr(self, "whimsy_level", "full") != "off")

    def play_dither_in(self) -> None:
        if self._dither_in_played:
            return
        self._dither_in_played = True
        if not self._dither_on():
            return
        accent = tokens_for(self.theme_name)["accent"]
        overlay = DitherOverlay(self, mode="in", accent=accent)
        overlay.setGeometry(self.rect())
        overlay.finished.connect(overlay.deleteLater)
        overlay.finished.connect(self._dither_in_finished)
        self._dither = overlay
        overlay.start()

    def _dither_in_finished(self) -> None:
        self._dither = None
        central = self.centralWidget()
        if central is not None:
            central.update()

    def play_dither_out(self) -> None:
        """A child widget cannot reveal the desktop, so the close dissolve is a frameless ghost."""
        if not self._dither_on():
            self.hide()
            self._quit_after_dither()
            return
        snapshot = self.grab()
        accent = tokens_for(self.theme_name)["accent"]
        geometry = self.geometry()
        self.hide()
        ghost = DitherOverlay(None, mode="out", snapshot=snapshot, accent=accent)
        ghost.setGeometry(geometry)
        ghost.finished.connect(ghost.deleteLater)
        ghost.finished.connect(self._quit_after_dither)
        self._dither_ghost = ghost
        ghost.start()

    def _quit_after_dither(self) -> None:
        self._dither_ghost = None
        self._stop_main_worker()
        self._close_all_chat_sessions()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    # -- spec drafts -------------------------------------------------------
    def _spec_contract_text(self) -> str:
        for base in (APP_DIR, ASSET_DIR):
            path = Path(base) / "docs" / "THE_THREE_SPECS.md"
            try:
                if path.is_file():
                    return path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
        return ""

    def _spec_facts(self) -> dict:
        """What an agent cannot infer from the repo. Empty values are named, not dropped."""
        spec = gate_spec(str(self.cfg.get("gate_mode", "") or ""))
        profile = {}
        try:
            profile = self.active_profile_snapshot() or {}
        except Exception:
            profile = {}
        invariants = ""
        if getattr(self, "spec_invariants", None) is not None:
            invariants = self.spec_invariants.text().strip()[:400]
        return {
            "repository": str(self.cfg.get("repo_path", "") or ""),
            "allowed folders (the builder may write only here)": str(
                self.cfg.get("allowed_folders", "") or ""
            ),
            "gate mode": spec.label if spec is not None else str(self.cfg.get("gate_mode", "")),
            "gate summary": spec.summary if spec is not None else "",
            "seeds / repeats / seconds": "{} / {} / {}".format(
                self.cfg.get("seeds", ""),
                self.cfg.get("repeats", ""),
                self.cfg.get("tour_seconds", ""),
            ),
            "artifact path": str(self.cfg.get("bench_path", "") or "Artifacts/audit/"),
            "models (author / refuter panel / chat)": "{} / {} / {}".format(
                self.cfg.get("builder_model", "") or "default",
                self.cfg.get("refuter_models", "") or self.cfg.get("auditor_model", "") or "default",
                self.cfg.get("agent_command_chat", "") or self.cfg.get("provider_chat", "acp"),
            ),
            "profile": str(profile.get("name", "") or self.active_profile_id or "default"),
            "noise baseline already recorded in the invariants": invariants,
        }

    def on_draft_specs(self) -> None:
        if self.spec_wizard is not None:
            self._show_banner("A specs draft is already running.")
            return
        contract = self._spec_contract_text()
        if not contract.strip():
            self._show_banner(
                "docs/THE_THREE_SPECS.md not found: an agent cannot follow a missing contract.",
                severity="error",
            )
            return
        session = self._ensure_chat()
        backend = None
        if str(self.cfg.get("provider_chat", "acp")).strip().lower() == "acp":
            try:
                backend = session.ensure_backend()
            except Exception as exc:
                self._show_banner(f"No chat backend answered: {exc}", severity="error")
                return
        worker = SpecWizardWorker(
            self.cfg,
            Path(str(self.cfg.get("repo_path", "") or ".")),
            contract,
            self._spec_facts(),
            backend,
        )
        worker.done.connect(self._on_specs_drafted)
        self.spec_wizard = worker
        self.btn_draft_specs.setEnabled(False)
        self._show_banner("Drafting the six spec files from the contract...")
        self.append_log("sys", "spec wizard: one read-only turn; drafts land in prompts/drafts/")
        worker.start()

    def _on_specs_drafted(self, info: dict) -> None:
        self.spec_wizard = None
        self.btn_draft_specs.setEnabled(True)
        error = str(info.get("error") or "")
        if error:
            tail = error.strip().splitlines()[-1] if error.strip() else "unknown"
            self.append_log("err", f"spec wizard: {tail}")
            self._show_banner("Spec wizard failed - see the log for the reason.", severity="error")
            return
        blocks, errors = parse_blocks(str(info.get("text") or ""))
        if errors:
            for issue in errors[:4]:
                self.append_log("err", f"spec reply: {issue}")
            self._show_banner(f"Reply did not parse: {errors[0][:90]}", severity="error")
            return
        missing = missing_required(blocks)
        if missing:
            self.append_log("err", "spec reply is missing: " + ", ".join(missing))
            self._show_banner("Draft refused: " + ", ".join(missing) + " missing.", severity="error")
            return
        written = write_drafts(blocks, self.ws.prompts_dir.parent)
        self.append_log("ok", f"spec drafts: {len(written)} file(s) in prompts/drafts/")
        self.open_spec_drafts()

    def open_spec_drafts(self) -> None:
        dialog = SpecDraftsDialog(
            self.ws.prompts_dir.parent, self.cfg, self.on_spec_applied, self
        )
        dialog.setModal(False)
        dialog.show()
        dialog.raise_()
        self._spec_dialog = dialog

    def on_spec_applied(self, kind: str, target: Path, backup: Path | None) -> None:
        pane = getattr(self, "spec_panes", {}).get(kind)
        if pane is not None:
            pane.load_from_current_path()
        note = f" (backup {backup.name})" if backup is not None else ""
        self.append_log("ok", f"spec applied: {kind} -> {target}{note}")
        self.refresh_spec_check()

    def refresh_spec_check(self) -> None:
        rows = spec_report(self.cfg)
        broken = [row for row in rows if not row["ok"]]
        if broken:
            self.append_log(
                "warn",
                "check-specs: " + "; ".join(f"{row['label']}: {row['issues'][0]}" for row in broken),
            )
        else:
            self.append_log("ok", "check-specs: rubric, contract and invariants all pass")

    # -- memory digest -----------------------------------------------------
    def _digest_enabled(self) -> bool:
        box = getattr(self, "chk_chat_digest", None)
        return bool(box.isChecked()) if box is not None else True

    def _history_digest(self) -> str:
        """Numbers HAL wrote, never a previous answer. A failure here must not block a turn."""
        try:
            return history_digest(self.ws.root, profile=self.active_profile_id)
        except Exception:
            return ""

    def _on_chat_digest_toggled(self, checked: bool) -> None:
        self.cfg["chat_history_digest"] = bool(checked)
        self.save_config()

    # -- three-step review -------------------------------------------------
    def on_card_review(self, text: str) -> None:
        """A card's own text seeds a 3-step review, so an answer can be cross-examined in place."""
        payload = (text or "").strip()
        if not payload:
            self._show_banner("That card is empty.")
            return
        self.on_chat_three_step(question=payload)

    def on_chat_three_step(self, question: str = "") -> None:
        if self.three_step_worker is not None:
            self._show_banner("A 3-step review is already running.")
            return
        if self.chat_worker is not None:
            self._show_banner("A chat turn is already running; let it finish first.")
            return
        text = (
            (question or "").strip()
            or self.chat_input.toPlainText().strip()
            or self._last_reviewer_message()
        )
        if not text:
            self._show_banner("Write a question (or send one turn) before asking for a review.")
            return
        specs = critic_specs(self.cfg)
        if not specs:
            self._show_banner("No spec files found: fill in rubric, contract and invariants first.")
            return
        problem = first_problem(self.cfg)
        if problem is not None:
            # A review against a rubric with no CLEAN rule cannot be judged, so it is not started.
            issue = problem["issues"][0]
            self.append_log("err", f"3-step review blocked: {problem['label']} - {issue}")
            self._show_banner(f"{problem['label']}: {issue} — see docs/THE_THREE_SPECS.md", severity="warn")
            return
        session = self._ensure_chat()
        backend = None
        if str(self.cfg.get("provider_chat", "acp")).strip().lower() == "acp":
            try:
                backend = session.ensure_backend()
            except Exception as exc:
                self._show_banner(f"No chat backend answered: {exc}", severity="error")
                return
        self._three_step_stop = False
        frame = self.chat_frame.path if (self.chat_include_frame and self.chat_frame) else None
        self.chat_thread.record("you", text)
        self.chat_pane.add_message("you", text)
        self.chat_pane.clear_named()
        for key, label, _source in specs:
            self.chat_pane.begin_named_stream(key, label)
        self.chat_input.clear()
        self.lbl_chat_estimate.setText("3-step review: " + " + ".join(label for _k, label, _s in specs))
        worker = ThreeStepWorker(
            self.cfg,
            Path(str(self.cfg.get("repo_path", "") or ".")),
            text,
            list(self.chat_attachments),
            frame,
            backend,
            self._history_digest() if self._digest_enabled() else "",
            lambda: self._three_step_stop,
        )
        worker.chunk.connect(self._on_three_step_chunk)
        worker.done.connect(self._on_three_step_done)
        self.three_step_worker = worker
        self.btn_chat_three.setEnabled(False)
        self.btn_chat_send.setEnabled(False)
        self.chat_include_frame = False
        worker.start()

    def _on_three_step_chunk(self, key: str, text: str) -> None:
        self.chat_pane.append_named(str(key), text)

    def _on_three_step_done(self, info: dict) -> None:
        self.three_step_worker = None
        self._three_step_stop = False
        self.btn_chat_three.setEnabled(True)
        self.btn_chat_send.setEnabled(True)
        self.lbl_chat_estimate.setText("")
        self.desktop_toast(review_note(info))
        error = str(info.get("error") or "")
        if error:
            tail = error.strip().splitlines()[-1] if error.strip() else "unknown"
            self.append_log("err", f"3-step review: {tail}")
            self._show_banner("3-step review failed - see the log for the reason.", severity="error")
            return
        merged = str(info.get("text") or "")
        critics = info.get("critics") or []
        if merged:
            self.chat_thread.record("reviewer", merged)
            self.chat_thread.save_transcript()
            self.chat_pane.add_message("reviewer", merged)
            self.refresh_memory()
        blocked = [str(item.get("label", "?")) for item in critics if item.get("verdict") == "blocking"]
        if blocked:
            self._show_banner(f"3-step review: BLOCKED by {', '.join(blocked)}.")
        elif critics:
            self._show_banner("3-step review: no blocking marker matched; read the three sections.")
        self.append_log("ok", f"3-step review: {len(critics)} critique(s) merged by HAL.")
        if critics:
            record = build_record(critics, {}, merged)
            save_review(self.ws.root, record)
            self.show_review(record)
            if bool(self.cfg.get("draft_specs_after_review", True)):
                self._start_rewrites(list(REVIEW_TO_SPEC))

    # -- workspace rail -----------------------------------------------------
    def _write_config(self) -> None:
        try:
            self.ws.config_file.write_text(json.dumps(self.cfg, indent=2), encoding="utf-8")
        except OSError:
            pass

    def _restore_rail(self) -> None:
        rail = getattr(self, "workspace_rail", None)
        if rail is None:
            return
        rail.setVisible(bool(self.cfg.get("sidebar_open", True)))
        rail.set_collapsed(bool(self.cfg.get("sidebar_collapsed", False)))

    def toggle_rail(self) -> None:
        rail = self.workspace_rail
        visible = rail.isHidden()
        rail.setVisible(visible)
        self.cfg["sidebar_open"] = visible
        self._write_config()

    def on_rail_collapsed(self, collapsed: bool) -> None:
        self.cfg["sidebar_collapsed"] = bool(collapsed)
        self._write_config()

    def known_workspace_roots(self) -> list[Path]:
        roots = [APP_DIR]
        folder = APP_DIR / "workspaces"
        if folder.is_dir():
            for child in sorted(folder.iterdir()):
                if child.is_dir():
                    roots.append(child)
        return roots

    def _queue_depth(self, root: Path) -> int:
        path = Path(root) / "HAL_QUEUE.json"
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return 0
        if isinstance(payload, list):
            return len(payload)
        if isinstance(payload, dict):
            tasks = payload.get("tasks") or []
            return len(tasks) if isinstance(tasks, list) else 0
        return 0

    def refresh_rail(self) -> None:
        rail = getattr(self, "workspace_rail", None)
        if rail is None:
            return
        rows = [
            (str(root), "HAL-1000" if root == APP_DIR else root.name, self._queue_depth(root))
            for root in self.known_workspace_roots()
        ]
        rail.set_rows(rows, str(self.ws.root))
        profiles = []
        try:
            profiles = [(profile.id, profile.name) for profile in self.profiles_store.load()]
        except Exception:
            profiles = []
        rail.set_profiles(profiles, self.active_profile_id)

    def on_rail_workspace(self, key: str) -> None:
        root = Path(key)
        if root == self.ws.root:
            return
        busy = [name for name in self.ctx.busy() if name != "audit"]
        if busy:
            self._show_banner(
                f"Finish the {busy[0]} in this workspace before switching.", severity="warn"
            )
            self.refresh_rail()
            return
        self.save_config()
        self.ctx.cfg = self.cfg
        self.ctx.chat_session = self.chat_session
        self.ctx.chat_thread = self.chat_thread
        self.ctx.worker = self.worker
        self.ctx.chat_worker = self.chat_worker
        self.ctx.rewrite_worker = self.rewrite_worker
        target = self._contexts.get(str(root))
        if target is None:
            workspace = Workspace(root=root, shared_root=APP_DIR, is_sibling=root != APP_DIR).ensure()
            target = WorkspaceContext(ws=workspace)
            self._contexts[target.key] = target
        self.ctx = target
        self.cfg = self._migrate_config(self.load_config())
        self._adopt_context()

    def _adopt_context(self) -> None:
        """Repaint the window around the new context; workers keep their own cfg and paths."""
        self.setWindowTitle(
            "HAL-1000 - Harness for Adversarial Loops"
            if not self.ws.is_sibling
            else f"HAL-1000 - {self.ws.root.name}"
        )
        self.chat_session = self.ctx.chat_session
        self.chat_thread = self.ctx.chat_thread
        self.worker = self.ctx.worker
        self.chat_worker = self.ctx.chat_worker
        self.three_step_worker = self.ctx.three_step_worker
        self.spec_wizard = self.ctx.spec_wizard
        self.rewrite_worker = getattr(self.ctx, "rewrite_worker", None)
        self._review_record = self.ctx.review
        self.profiles_store = ProfileStore(self.ws.profiles_file)
        self.runs_store = RunStore(self.ws.root)
        self.tasks = self.load_queue()
        self.active_profile_id = str(self.cfg.get("active_profile_id", "") or "")
        self.theme_name = str(self.cfg.get("theme", DEFAULT_THEME) or DEFAULT_THEME).lower()
        self.ui_zoom = clamp_zoom(self.cfg.get("ui_zoom", 1.0))
        self._push_config_to_setup()
        self.refresh_gate_pin_label()
        self.refresh_profiles()
        self.refresh_queue_ui()
        self.apply_theme(self.theme_name, persist=False)
        self.apply_zoom(self.ui_zoom, persist=False, announce=False)
        if self._review_record is not None:
            self.show_review(self._review_record)
        else:
            self.close_review_drawer()
        self._restore_rail()
        self.refresh_rail()
        self.refresh_agent_labels()
        self._warm_backends()
        self.play_switch_wipe()
        self.append_log("sys", f"workspace: {self.ws.root}")

    def on_rail_profile(self, profile_id: str) -> None:
        profile = self.profiles_store.get(profile_id)
        if profile is None:
            return
        self.active_profile_id = profile_id
        self._apply_profile(profile)
        self.refresh_profiles(select_id=profile_id)
        self.refresh_rail()
        self._show_banner(f"profile: {profile.name}")

    def on_new_workspace(self) -> None:
        name, ok = QInputDialog.getText(self, "New workspace", "Folder name for the new workspace:")
        if not ok or not name.strip():
            return
        slug = slugify(name) or "workspace"
        workspace = Workspace.sibling(APP_DIR, slug).ensure()
        if not workspace.config_file.exists():
            workspace.config_file.write_text("{}", encoding="utf-8")
        self.refresh_rail()
        self.on_rail_workspace(str(workspace.root))

    def on_open_workspace_folder(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self, "Open a folder as a workspace", str(APP_DIR)
        )
        if chosen:
            self.on_rail_workspace(chosen)

    def _warm_backends(self) -> None:
        """Keep the three most recent contexts' chat backends; close the rest untouched ones."""
        key = self.ctx.key
        if key in self._warm_order:
            self._warm_order.remove(key)
        self._warm_order.append(key)
        while len(self._warm_order) > 3:
            victim = None
            for key in self._warm_order:
                if key == self.ctx.key:
                    continue
                cand = self._contexts.get(key)
                if cand is not None and not cand.busy():
                    victim = cand
                    break
            if victim is None:
                break  # every warm context is busy; eviction retries on the next switch
            self._warm_order.remove(victim.key)
            session = victim.chat_session
            if session is not None:
                try:
                    session.close()
                except Exception:
                    pass
            victim.chat_session = None
            victim.chat_thread = None

    def _pause_hidden_workspaces(self) -> None:
        for key, ctx in self._contexts.items():
            if key == self.ctx.key:
                continue
            job = ctx.worker
            if job is None or not getattr(job, "isRunning", lambda: False)():
                continue
            stop = getattr(job, "request_stop", None)
            if callable(stop):
                stop()
                self.append_log(
                    "warn", f"paused hidden workspace '{ctx.label}': a benchmark is live"
                )

    def play_switch_wipe(self) -> None:
        if not self._whimsy_on() or getattr(self, "_benchmark_active", False):
            return
        overlay = DitherOverlay(self, mode="in", accent=tokens_for(self.theme_name)["accent"])
        overlay.setGeometry(self.rect())
        overlay.finished.connect(overlay.deleteLater)
        self._switch_overlay = overlay
        overlay.start()

    # -- review drawer -----------------------------------------------------
    def toggle_review_drawer(self) -> None:
        if not self.review_drawer.isHidden():
            self.close_review_drawer()
            return
        record = self._review_record or load_latest(self.ws.root)
        if record is None:
            self._show_banner("No review saved for this workspace yet; run a 3-step review.")
            return
        self.show_review(record)

    def show_review(self, record: dict) -> None:
        self._review_record = record
        self.review_drawer.load(record)
        self.review_drawer.setVisible(True)
        self.ctx.drawer_open = True
        self.ctx.review = record

    def close_review_drawer(self) -> None:
        self.review_drawer.setVisible(False)
        self.ctx.drawer_open = False

    def _review_targets(self, keys: list[str]) -> dict:
        rows = {row.get("key"): row for row in (self._review_record or {}).get("rows", [])}
        targets: dict[str, dict] = {}
        for key in keys:
            row = rows.get(key) or {}
            pane = self.spec_panes.get(REVIEW_TO_SPEC.get(key, ""))
            targets[key] = {
                "spec": pane.text() if pane is not None else "",
                "critique": row.get("critique", ""),
            }
        return targets

    def on_review_try_again(self, key: str) -> None:
        self._start_rewrites([key])

    def on_review_rewrite_all(self) -> None:
        self._start_rewrites([key for key in REVIEW_TO_SPEC if key in self.review_drawer.cards])

    def _start_rewrites(self, keys: list[str]) -> None:
        if self.rewrite_worker is not None:
            self._show_banner("A rewrite is already running.")
            return
        keys = [key for key in keys if key]
        if not keys:
            return
        session = self._ensure_chat()
        backend = None
        if str(self.cfg.get("provider_chat", "acp")).strip().lower() == "acp":
            try:
                backend = session.ensure_backend()
            except Exception as exc:
                self._show_banner(f"No chat backend answered: {exc}", severity="error")
                return
        worker = SpecRewriteWorker(
            self.cfg,
            Path(str(self.cfg.get("repo_path", "") or ".")),
            self._review_targets(keys),
            self._spec_facts(),
            (self._review_record or {}).get("merged", ""),
            backend,
        )
        worker.done.connect(self._on_rewrites_done)
        self.rewrite_worker = worker
        self.review_drawer.set_pending(keys)
        self.append_log("sys", "review rewrite: " + ", ".join(keys))
        worker.start()

    def _on_rewrites_done(self, info: dict) -> None:
        self.rewrite_worker = None
        keys = list(info.get("targets") or [])
        error = str(info.get("error") or "")
        if error:
            tail = error.strip().splitlines()[-1] if error.strip() else "unknown"
            self.append_log("err", f"review rewrite: {tail}")
            self._show_banner("Rewrite failed - see the log for the reason.", severity="error")
            return
        rewrites, errors = parse_rewrites(str(info.get("text") or ""), keys)
        for issue in errors[:3]:
            self.append_log("warn", f"rewrite reply: {issue}")
        if not rewrites:
            self._show_banner("Rewrite reply had no usable blocks; press Try again.", severity="error")
            return
        record = self._review_record or {"rows": []}
        rows = {row.get("key"): row for row in record.get("rows", [])}
        for key, text in rewrites.items():
            if key in rows:
                rows[key]["rewrite"] = text
        self._review_record = record
        save_review(self.ws.root, record)
        self.ctx.review = record
        self.review_drawer.set_rewrites(rewrites)
        self.append_log("ok", f"rewrite: {len(rewrites)} file(s) proposed")

    def on_send_to_prompts(self, key: str) -> None:
        spec_kind = REVIEW_TO_SPEC.get(key)
        pane = self.spec_panes.get(spec_kind or "")
        rows = {row.get("key"): row for row in (self._review_record or {}).get("rows", [])}
        text = str((rows.get(key) or {}).get("rewrite") or "")
        if pane is None or not text.strip():
            self._show_banner("Nothing to send yet: rewrite this file first.")
            return
        pane.editor.setPlainText(text)
        if not self.tabs.isTabVisible(self.tabs.indexOf(self.prompts_tab)):
            self.set_ui_mode("expert")
        self.tabs.setCurrentWidget(self.prompts_tab)
        self.spec_sub_tabs.setCurrentIndex({"auditor": 0, "builder": 1, "invariants": 2}.get(spec_kind, 0))
        self._flash_pane(pane)
        self._fly_card(key)
        self._show_banner(f"{spec_kind}: filled the Prompts pane. Press Save .md to write it.")

    def _flash_pane(self, pane) -> None:
        accent = tokens_for(self.theme_name)["accent"]
        pane.editor.setStyleSheet(f"border:2px solid {accent};")
        QTimer.singleShot(900, lambda: pane.editor.setStyleSheet(""))

    def _fly_card(self, key: str) -> None:
        """The card folds into a spark that lands on the Prompts tab: the tab switch is instant."""
        if not self._whimsy_on():
            return
        source = self.review_drawer.card_rect(key)
        index = self.tabs.indexOf(getattr(self, "prompts_tab", None))
        if source is None or index < 0:
            return
        bar = self.tabs.tabBar()
        target = QRect(QPoint(0, 0), QSize(28, 28))
        target.moveCenter(bar.mapTo(self, bar.tabRect(index).center()))
        ghost = QLabel("✧", self)
        ghost.setAlignment(Qt.AlignCenter)
        ghost.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        ghost.setStyleSheet(
            f"color:{tokens_for(self.theme_name)['accent']}; font-size:22px; background:transparent;"
        )
        start = QRect(self.mapFromGlobal(source.topLeft()), QSize(70, 44))
        ghost.setGeometry(start)
        ghost.show()
        ghost.raise_()
        anim = QPropertyAnimation(ghost, b"geometry", self)
        anim.setDuration(380)
        anim.setStartValue(start)
        anim.setEndValue(target)
        anim.setEasingCurve(QEasingCurve.InOutCubic)
        anim.finished.connect(ghost.deleteLater)
        self._review_flight = ghost
        anim.start(QAbstractAnimation.DeleteWhenStopped)

    def _pipeline_running(self) -> bool:
        return bool(self.worker is not None and self.worker.isRunning())

    # -- capture ---------------------------------------------------------
    def _capture_store(self) -> CaptureStore:
        configured = str(self.cfg.get("capture_dir", "") or "").strip()
        base = Path(configured) if configured else self.ws.captures_dir
        return CaptureStore(
            base,
            keep=int(self.cfg.get("capture_keep", 100) or 100),
            days=int(self.cfg.get("capture_days", 30) or 30),
        )

    def _find_game_window(self) -> int:
        if os.name != "nt":
            return 0
        needle = str(self.cfg.get("game_window_title", "Godot") or "Godot").lower()
        try:
            import ctypes
            from ctypes import wintypes
        except ImportError:
            return 0
        user32 = ctypes.windll.user32
        found: list[int] = []

        def callback(hwnd, _lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buffer, length + 1)
            if needle in buffer.value.lower():
                found.append(int(hwnd))
                return False
            return True

        prototype = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows(prototype(callback), 0)
        return found[0] if found else 0

    def _grab_game_frame(self) -> bytes | None:
        handle = self._find_game_window()
        screen = QApplication.primaryScreen()
        if screen is None:
            return None
        pixmap = screen.grabWindow(handle) if handle else QPixmap()
        if pixmap.isNull():
            return None
        buffer = QBuffer()
        buffer.open(QBuffer.WriteOnly)
        if not pixmap.save(buffer, "PNG"):
            return None
        return bytes(buffer.data())

    def on_capture_frame(self) -> None:
        png = self._grab_game_frame()
        if not png:
            self._show_banner(
                "No game window matched '"
                + str(self.cfg.get("game_window_title", "Godot"))
                + "'. Start the game, or set game_window_title."
            )
            return
        repo = Path(str(self.cfg.get("repo_path", "") or "."))
        meta = repo_meta(repo)
        if self.tasks:
            meta["task"] = str(self.tasks[0].get("title", ""))[:60]
        try:
            capture = self._capture_store().save(png, meta)
        except (OSError, ValueError) as exc:
            self.append_log("err", f"capture failed: {exc}")
            return
        self.chat_frame = capture
        self.chat_include_frame = False
        self._show_banner(f"Captured {capture.path.name}")
        self.append_log("ok", f"capture saved: {capture.path}")
        self.lbl_chat_estimate.setText(f"frame ready: {capture.path.name} (use Critique frame)")

    def on_critique_frame(self) -> None:
        session = self._ensure_chat()
        if not session.supports_images:
            backend = session.backend.label() if session.backend else "no probed backend"
            self._show_banner(
                f"Vision unavailable ({backend}): the frame stays archived. "
                "Probe backends, or set an agent_command_chat that accepts image blocks."
            )
            return
        if self.chat_frame is None:
            png = self._grab_game_frame()
            if not png:
                self._show_banner("Capture a frame first (no matching game window).")
                return
            repo = Path(str(self.cfg.get("repo_path", "") or "."))
            self.chat_frame = self._capture_store().save(png, repo_meta(repo))
        self.chat_include_frame = True
        self.chat_input.setPlainText(
            "Critique this frame for rendering defects, flicker sources and anything that would "
            "cost frame time. Be specific about what is visible."
        )
        self.on_chat_send()

    def on_card_to_queue(self, text: str) -> None:
        tasks = tasks_from_text(text)
        if not tasks:
            self._show_banner("That card had nothing to queue.")
            return
        existing = {finding_key(task) for task in self.tasks}
        added = 0
        for task in tasks:
            if finding_key(task) in existing:
                continue
            task["status"] = "pending"
            task["source"] = "chat card"
            self.tasks.append(task)
            existing.add(finding_key(task))
            added += 1
        self.refresh_queue_ui()
        self.save_queue()
        if added:
            self.queue_list.setCurrentRow(len(self.tasks) - 1)
        self._show_banner(f"Queued {added} task(s) from that answer.")

    def on_card_promote(self, text: str) -> None:
        self.on_promote_to_rubric(payload=text)

    def _last_reviewer_message(self) -> str:
        for message in reversed(list(getattr(self.chat_thread, "messages", []) or [])):
            if message.role == "reviewer" and message.text.strip():
                return message.text.strip()
        return ""

    def selected_queue_task(self) -> dict | None:
        """The live task dict, not the widget's copy: Qt copies dicts into QVariants."""
        item = self.queue_list.currentItem()
        return self._task_for_id(item.data(Qt.UserRole)) if item is not None else None

    def _task_at(self, pos) -> dict | None:
        item = self.queue_list.itemAt(pos)
        return self._task_for_id(item.data(Qt.UserRole)) if item is not None else None

    def on_promote_to_rubric(self, payload: str = "") -> None:
        payload = payload.strip() or self._last_reviewer_message()
        if not payload:
            self._show_banner("Nothing to promote yet: send a turn first.")
            return
        if self.cmb_promote_target.currentIndex() == 3:
            task = self.selected_queue_task()
            if task is None:
                self._show_banner("Select the queue task this plan belongs to first.")
                return
            PlanStore(self.ws.root).attach(task, payload)
            self.save_queue()
            self.refresh_queue_ui()
            self._set_answer_text(f"# Plan for {task.get('title', 'task')}\n\n{payload}\n")
            self._show_banner(f"Plan attached to '{task.get('title', 'task')}' -> {task.get('plan_path', '')}")
            self.append_log("ok", f"plan attached to {task.get('plan_path', '')}")
            return
        targets = [
            (Path(str(self.cfg.get("auditor_md_path", "") or "")), self.spec_auditor),
            (Path(str(self.cfg.get("builder_md_path", "") or "")), self.spec_builder),
            (Path(str(self.cfg.get("invariants_md_path", "") or "")), self.spec_invariants),
        ]
        target, pane = targets[max(0, self.cmb_promote_target.currentIndex())]
        if not str(target):
            self._show_banner("Set the prompt path in Prompts (.md Specs) first.")
            return
        old, new = promote_to_rubric(target, payload, self.ws.prompts_dir / "history")
        pane.ed_path.setText(str(target))
        pane.load_from_current_path()
        self._set_answer_text(unified_diff(old, new, target.name))
        self.append_log("ok", f"promoted chat message into {target}")
        self._show_banner(
            "Promoted. The audit cache for this rubric is now stale and will re-run."
        )

    def _on_chat_provider_changed(self, value: str) -> None:
        self.cfg["provider_chat"] = value
        self.chat_session = None
        self.save_config()

    def _on_chat_command_changed(self) -> None:
        self.cfg["agent_command_chat"] = self.ed_chat_command.text().strip()
        self.chat_session = None
        self.save_config()

    def _on_chat_turns_changed(self, value: int) -> None:
        self.cfg["chat_max_turns"] = int(value)
        if self.chat_thread is not None:
            self.chat_thread.max_turns = int(value)
        self.save_config()

    def on_whimsy_changed(self, value: str) -> None:
        self.whimsy_level = str(value or "full").lower()
        self.cfg["whimsy_level"] = self.whimsy_level
        self.sounds.enabled = self._whimsy_on() and not bool(self.cfg.get("whimsy_mute", False))
        self.lbl_status.set_state(self.lbl_status.text(), self._motion_enabled())
        self.accent_bar.set_state(self.lbl_status.text(), self._whimsy_on())
        self.step_bar.set_motion(self._motion_enabled())
        self._apply_rain()
        self.save_config()

    def on_mute_toggled(self, checked: bool) -> None:
        self.cfg["whimsy_mute"] = bool(checked)
        self.sounds.enabled = self._whimsy_on() and not bool(checked)
        self.save_config()

    def _wire_whimsy(self) -> None:
        """Click blips, grouped so the pitch tells you which cluster you hit."""
        groups = {
            "ChatAttach": "context",
            "ChatCapture": "vision",
            "ChatCritique": "vision",
            "ChatProbe": "vision",
            "PrimaryBtn": "send",
        }
        for button in self.findChildren(WhimsyButton):
            group = groups.get(button.objectName(), "context")
            button.clicked.connect(lambda _checked=False, kind=group: self.sounds.play(kind))

    def _on_rain_toggled(self, checked: bool) -> None:
        self.cfg["rain_enabled"] = bool(checked)
        self.save_config()
        self._apply_rain()

    def _on_power_changed(self, value: str) -> None:
        self.cfg["power_action"] = value
        self.save_config()

    def _on_sleep_arm_toggled(self, checked: bool) -> None:
        self.cfg["sleep_armed"] = bool(checked)
        self.save_config()
        if checked and str(self.cfg.get("power_action", "none")) == "none":
            self._show_banner("Arm needs a power action other than none.")
        else:
            self._show_banner("")

    def _with_browse(self, edit: QLineEdit, folder: bool) -> QWidget:
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        btn = WhimsyButton("Browse")
        btn.setFixedWidth(72)

        def pick():
            if folder:
                chosen = QFileDialog.getExistingDirectory(self, "Select Folder")
            else:
                chosen, _ = QFileDialog.getOpenFileName(self, "Select File")
            if chosen:
                edit.setText(chosen)

        btn.clicked.connect(pick)
        lay.addWidget(edit)
        lay.addWidget(btn)
        return box

    def toggle_console(self):
        visible = self.console_panel.isVisible()
        self.console_panel.setVisible(not visible)
        self.btn_toggle_console.setText("Show Console" if visible else "Hide Console")

    def append_log(self, level: str, text: str):
        if level == "answer":
            self.answer_pane.appendPlainText(text.rstrip())
            self.answer_pane.moveCursor(QTextCursor.End)
            return
        colors = {
            "sys": "#38bdf8",
            "audit": "#c084fc",
            "bench": "#fbbf24",
            "ok": "#4ade80",
            "warn": "#fb923c",
            "err": "#f87171",
            "raw": "#cbd5e1",
            "refuse": "#fbbf24",
        }
        color = colors.get(level, "#cbd5e1")
        safe = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        prefix = f"[{level.upper()}] " if level != "raw" else ""
        if level == "refuse":
            self._show_banner(text)
            self.sounds.play("error")
            if hasattr(self, "eye"):
                self.eye.set_state("warn")
            if getattr(self, "_eye_window", None) is not None:
                self._eye_window.set_state("warn")
            prefix = "HAL  "
        self.console.appendHtml(f'<span style="color:{color};">{prefix}{safe}</span>')
        self.console.moveCursor(QTextCursor.End)

    def refresh_queue_ui(self):
        self._ensure_task_ids()
        self.queue_list.clear()
        icons = {"pending": "[ ]", "running": "[>]", "done": "[OK]", "failed": "[X]", "blocked": "[!]"}
        for task in self.tasks:
            st = icons.get(task.get("status", "pending"), "[ ]")
            sev = task.get("severity", "MED")
            loc = f"  ({task['location']})" if task.get("location") else ""
            item = QListWidgetItem(f"{st} [{sev}] {task['title']}{loc}")
            item.setData(Qt.UserRole, str(task.get("id") or ""))
            self.queue_list.addItem(item)
        self.card_found.set_metric(str(len(self.tasks)), "in queue")
        done = sum(1 for t in self.tasks if t.get("status") == "done")
        self.card_fixed.set_metric(str(done), "verified")

    def inspect_task(self, item: QListWidgetItem):
        task = self._task_for_id(item.data(Qt.UserRole))
        if task is None:
            return
        dlg = TaskDetailDialog(task, self)
        if dlg.exec() == QDialog.Accepted:
            task["title"] = dlg.ed_title.text().strip() or task["title"]
            task["details"] = dlg.ed_details.toPlainText().strip()
            plan_path = dlg.ed_plan.text().strip()
            if plan_path:
                task["plan_path"] = plan_path
            else:
                task.pop("plan_path", None)
                task.pop("plan_slug", None)
            self.save_queue()
            self.refresh_queue_ui()

    def add_manual_task(self):
        text, ok = QInputDialog.getMultiLineText(self, "Add Audit Task", "Describe the optimization or fix:")
        if ok and text.strip():
            first_line = text.strip().splitlines()[0][:70]
            self.tasks.append(
                {
                    "severity": "HIGH",
                    "title": first_line,
                    "location": "manual",
                    "details": text.strip(),
                    "status": "pending",
                }
            )
            self.refresh_queue_ui()
            self.save_queue()

    def remove_selected_task(self):
        row = self.queue_list.currentRow()
        if row < 0:
            return
        item = self.queue_list.item(row)
        task = self._task_for_id(item.data(Qt.UserRole)) if item is not None else None
        if task is not None and task in self.tasks:
            self.tasks.remove(task)
        self.queue_list.takeItem(row)
        self.save_queue()
        self.refresh_queue_ui()

    def _pin_store(self) -> PinStore:
        return PinStore.load(pin_store_path(str(self.cfg.get("gate_pin_file", "") or "")))

    def _gate_targets(self) -> list[Path]:
        return gate_targets(APP_DIR, str(self.cfg.get("bench_path", "") or ""))

    def on_pin_gate_scripts(self) -> None:
        targets = [path for path in self._gate_targets() if path.is_file()]
        if not targets:
            self._show_banner("Nothing to pin: the gate tooling was not found.")
            return
        self._pin_store().pin(targets)
        self.refresh_gate_pin_label()
        self.append_log("ok", f"pinned {len(targets)} gate file(s); a later change will refuse a pass.")

    def refresh_gate_pin_label(self) -> None:
        if not hasattr(self, "lbl_gate_pin"):
            return
        store = self._pin_store()
        findings = store.verify(self._gate_targets())
        blocking = [item for item in findings if item["status"] != "ok"]
        if not store.pins:
            self.lbl_gate_pin.setText("Gate tooling is unpinned; press Pin gate scripts.")
            return
        if not blocking:
            self.lbl_gate_pin.setText(f"Gate tooling pinned and unchanged ({len(store.pins)} file(s)).")
            return
        names = ", ".join(f"{Path(item['path']).name}:{item['status']}" for item in blocking)
        self.lbl_gate_pin.setText(f"Gate tooling drifted - {names}")

    def _show_stack_scan(self, _index: int = -1) -> None:
        stack = self.stack_catalog.get(str(self.cmb_stack.currentData() or ""))
        if stack is None:
            self.lbl_stack_scan.setText("")
            return
        scan = stack["scanner"]
        reads = ", ".join(scan["include"][:4]) + (" ..." if len(scan["include"]) > 4 else "")
        skips = ", ".join(scan["exclude"][:3]) + (" ..." if len(scan["exclude"]) > 3 else "")
        self.lbl_stack_scan.setText(f"reads {reads}" + (f" | skips {skips}" if skips else ""))

    def on_apply_stack(self) -> None:
        key = str(self.cmb_stack.currentData() or "")
        stack = self.stack_catalog.get(key)
        if stack is None:
            self._show_banner("No stack selected: check stacks/ for a stack.json.", severity="warn")
            return
        defaults = stack_defaults(stack)
        self.cfg.update(defaults)
        self._sync_stack_widgets(defaults)
        self.refresh_gate_combo()
        self.save_config()
        preset = stack["preset"] or "-"
        self._show_banner(
            f"{stack['label']}: gate '{stack['gate']}', preset '{preset}' "
            "(press Load preset to copy its .md files)."
        )
        self.append_log("sys", f"stack {key}: {stack['summary'] or stack['gate']}")
        self._sync_step_bar()

    def _sync_stack_widgets(self, defaults: dict) -> None:
        """Only the widgets a stack actually declares are touched, so nothing is blanked by accident."""
        texts = {
            "godot_bin": getattr(self, "ed_godot", None),
            "csproj": getattr(self, "ed_csproj", None),
            "seeds": getattr(self, "ed_seeds", None),
            "allowed_folders": getattr(self, "ed_folders", None),
            "cargo_bin": getattr(self, "ed_cargo_bin", None),
            "cargo_bench_bin": getattr(self, "ed_cargo_bench", None),
            "cargo_manifest": getattr(self, "ed_cargo_manifest", None),
            "bench_path": getattr(self, "ed_bench", None),
        }
        for key, widget in texts.items():
            if widget is not None and key in defaults:
                widget.setText(str(defaults[key]))
        if "cargo_timeout" in defaults and getattr(self, "spn_cargo_timeout", None) is not None:
            try:
                self.spn_cargo_timeout.setValue(int(defaults["cargo_timeout"]))
            except (TypeError, ValueError):
                pass
        if defaults.get("prompt_preset") and getattr(self, "cmb_preset", None) is not None:
            index = self.cmb_preset.findText(str(defaults["prompt_preset"]))
            if index >= 0:
                self.cmb_preset.setCurrentIndex(index)

    def refresh_gate_combo(self) -> None:
        index = self.cmb_gate.findData(str(self.cfg.get("gate_mode", DEFAULT_GATE)))
        if index >= 0 and index != self.cmb_gate.currentIndex():
            self.cmb_gate.blockSignals(True)
            self.cmb_gate.setCurrentIndex(index)
            self.cmb_gate.blockSignals(False)

    def on_save_settings(self):
        self.save_config()
        self.append_log("ok", f"Saved settings to {self.ws.config_file}")

    def save_all_md_and_sync(self):
        self.spec_auditor.save_to_file()
        self.spec_builder.save_to_file()
        self.spec_invariants.save_to_file()
        self.spec_sys_auditor.save_to_file()
        self.spec_sys_builder.save_to_file()
        self.spec_sys_chat.save_to_file()
        self.save_config()
        repo = Path(self.cfg["repo_path"])
        if repo.is_dir():
            agents_dir = repo / ".vibe" / "agents"
            agents_dir.mkdir(parents=True, exist_ok=True)
            auditor_file = agents_dir / "hal-adversarial-auditor.toml"
            auditor_file.write_text(
                build_auditor_toml(self.spec_auditor.text(), self.spec_sys_auditor.text()),
                encoding="utf-8",
            )
            self.append_log("ok", f"Saved all 6 .md specs and synced {auditor_file}")
        else:
            self.append_log("ok", "Saved all 6 .md specs (set a valid Repo to sync TOML).")

    def run_setup_and_doctor(self):
        self.save_all_md_and_sync()
        repo = Path(self.cfg["repo_path"])
        if not repo.is_dir():
            QMessageBox.warning(self, "Repo Needed", "Select your Godot project repo folder first.")
            return

        spec = gate_spec(str(self.cfg.get("gate_mode", "") or ""))
        checks = [("git", "git"), ("vibe", "vibe")]
        for tool in (spec.tools if spec else ("godot",)):
            binary = tool
            if tool == "godot":
                binary = self.cfg["godot_bin"] or "godot"
            elif tool == "cargo":
                binary = str(self.cfg.get("cargo_bin", "cargo") or "cargo")
            checks.append((tool, binary))

        for tool_name, binary in checks:
            found = shutil.which(binary) or (binary if Path(binary).is_file() else None)
            if found:
                self.append_log("ok", f"Doctor: {tool_name} found at {found}")
            else:
                self.append_log("err", f"Doctor: {tool_name} NOT found ({binary})")

        for folder in [f.strip() for f in self.cfg["allowed_folders"].split(",") if f.strip()]:
            exists = (repo / folder).is_dir()
            lvl = "ok" if exists else "warn"
            self.append_log(lvl, f"Doctor: allowed folder '{folder}' {'OK' if exists else 'MISSING'}")

    def start_worker(
        self,
        mode: str,
        tasks_override: list | None = None,
        folders_override: str | None = None,
    ):
        self.save_config()
        self.save_queue()
        if mode == "audit":
            self._audit_run = new_run(self.ws.root)
            write_intent(self._audit_run, str(self.cfg.get("intent", "") or ""))
            self.append_log("sys", f"audit run: {self._audit_run.root}")
        run_tasks = list(tasks_override) if tasks_override is not None else list(self.tasks)
        if mode == "grind" and not run_tasks:
            QMessageBox.information(self, "Empty Queue", "Run 1. Blind Audit or add a task first.")
            return
        if mode == "grind" and not self._confirm_grind_preview(run_tasks):
            self.append_log("warn", "grind cancelled at the pre-flight preview")
            return

        self._enter_stage("AUDITING" if mode == "audit" else "LOOPING")
        self._sync_step_bar()
        self.btn_audit.setEnabled(False)
        self.btn_grind.setEnabled(False)
        self.btn_stop.setEnabled(True)
        if getattr(self, "btn_stop_audit", None) is not None:
            self.btn_stop_audit.setEnabled(True)

        md_specs = {
            "auditor_md": self.spec_auditor.text(),
            "builder_md": self.spec_builder.text(),
            "invariants_md": self.spec_invariants.text(),
            "system_auditor": self.spec_sys_auditor.text(),
            "system_builder": self.spec_sys_builder.text(),
        }
        self._worker_tasks = list(tasks_override) if tasks_override is not None else None
        # A run may audit a narrower scope than the saved settings; the engine gets a copy, never
        # the dict save_config() writes back.
        run_cfg = dict(self.cfg)
        if folders_override is not None:
            run_cfg["allowed_folders"] = folders_override
        self.worker = PipelineWorker(
            mode,
            run_cfg,
            run_tasks,
            md_specs,
            chat_busy=self._chat_state_busy,
            profile=self.active_profile_snapshot(),
            base_dir=self.ws.root,
        )
        self.worker.log_line.connect(self.append_log)
        self.worker.status_changed.connect(self.on_status_changed)
        self.worker.telemetry_update.connect(self.on_telemetry)
        self.worker.audit_tasks_ready.connect(self.on_audit_tasks_ready)
        self.worker.task_status.connect(self.on_task_status)
        self.worker.frame_sample.connect(self.sparkline.add_point)
        self.worker.finished.connect(self.on_worker_finished)
        self.worker.start()

    # -- intent composer ---------------------------------------------------
    def _scope_list(self) -> list[str]:
        raw = str(self.cfg.get("intent_scope", "") or "")
        return [part.strip().strip("/") for part in raw.split(",") if part.strip()]

    def _refresh_scope_chips(self) -> None:
        layout = getattr(self, "scope_chips", None)
        if layout is None:
            return
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        scope = self._scope_list()
        if not scope:
            label = QLabel("whole repo")
            label.setStyleSheet("color:#64748b; font-size:10px;")
            layout.addWidget(label)
        tokens = tokens_for(self.theme_name)
        for name in scope:
            chip = QLabel(name)
            chip.setStyleSheet(
                f"color:{tokens['text']}; border:1px solid {tokens['border']};"
                " border-radius:7px; padding:1px 6px; font-size:10px;"
            )
            layout.addWidget(chip)
        layout.addStretch()

    def on_choose_scope(self) -> None:
        repo = Path(str(self.cfg.get("repo_path", "") or "."))
        dialog = ScopePicker(repo, self._scope_list(), self)
        if dialog.exec() != QDialog.Accepted:
            return
        chosen = dialog.chosen()
        self.cfg["intent_scope"] = ",".join(chosen)
        self._refresh_scope_chips()
        self.save_config()
        self._show_banner("Scope: " + (", ".join(chosen) if chosen else "whole repo"))

    def on_send_intent(self) -> None:
        """One action: save the intent, start the audit on the chosen scope, move to Audit."""
        text = self.ed_intent.toPlainText().strip()
        if not text:
            self._show_banner("Write the intent first: one line is enough.", severity="warn")
            return
        worker = getattr(self, "worker", None)
        if worker is not None and worker.isRunning():
            self._show_banner("A run is already going: stop it before sending a new intent.", severity="warn")
            return
        self.cfg["intent"] = text
        self.save_config()
        self.append_log("sys", f"intent: {text.splitlines()[0][:80]}")
        self.on_step_clicked(1)
        # No folder ticked means the repo root is the single pointer: nothing outside it, ever.
        scope = ",".join(self._scope_list()) or "."
        self.start_worker("audit", folders_override=scope)
        self.refresh_intent_history()
        run = self._audit_run
        if run is not None:
            self._intent_receipt(run, running=True)

    def _intent_receipt(self, run: RunPaths, running: bool = False) -> None:
        """One line under the composer: where the message went and what came back."""
        label = getattr(self, "lbl_intent_receipt", None)
        if label is None:
            return
        bits = [f"sent -> audit {run.stamp}"]
        if running:
            bits.append("running")
        else:
            if run.findings_json.is_file():
                bits.append(f"{len(read_findings(run))} finding(s)")
            else:
                bits.append("no findings yet")
            if run.plan_md.is_file():
                bits.append("plan ready")
        scope = str(self.cfg.get("intent_scope", "") or "").strip() or "repo root"
        bits.append(f"scope: {scope}")
        label.setText(" · ".join(bits))
        label.setStyleSheet(
            "color:#94a3b8; font-size:10px;" if not running else "color:#fbbf24; font-size:10px;"
        )

    def _fill_intent_detail(self, run: RunPaths) -> None:
        """A run read back: the intent, its findings, its plan - one pane, no page hopping."""
        box = getattr(self, "intent_detail", None)
        if box is None:
            return
        lines = [f"RUN {run.stamp}", "", "INTENT", read_intent(run) or "(no intent recorded)", ""]
        findings = read_findings(run)
        lines.append(f"FINDINGS · {len(findings)}")
        for row in findings[:12]:
            severity = str(row.get("severity") or "?")
            title = str(row.get("title") or row.get("summary") or "").strip()
            where = str(row.get("location") or row.get("file") or "")
            lines.append(f"  [{severity}] {title}  {where}".rstrip())
        if len(findings) > 12:
            lines.append(f"  ... {len(findings) - 12} more in {run.findings_md.name}")
        lines.append("")
        plan = ""
        try:
            plan = run.plan_md.read_text(encoding="utf-8").strip()
        except OSError:
            plan = ""
        lines.append("PLAN" if plan else "PLAN · not drafted yet")
        if plan:
            lines.extend(plan.splitlines()[:16])
        box.setPlainText(chr(10).join(lines))

    def refresh_intent_history(self) -> None:
        box = getattr(self, "intent_history", None)
        if box is None:
            return
        box.blockSignals(True)
        box.clear()
        folder = runs_dir(self.ws.root)
        paths = sorted((p for p in folder.iterdir() if p.is_dir()), reverse=True)[:40] if folder.is_dir() else []
        for path in paths:
            run = RunPaths(path)
            first = (read_intent(run).splitlines() or ["(no intent recorded)"])[0]
            bits = []
            if run.findings_json.is_file():
                bits.append(f"{len(read_findings(run))} findings")
            else:
                bits.append("no findings yet")
            if run.plan_md.is_file():
                bits.append("plan")
            dot = " · "
            head = f"{path.name}  ·  " + dot.join(bits)
            item = QListWidgetItem(head + chr(10) + first[:64])
            item.setData(Qt.UserRole, str(path))
            box.addItem(item)
        box.blockSignals(False)

    def on_history_run(self, item) -> None:
        path = str(item.data(Qt.UserRole) or "")
        if not path:
            return
        run = RunPaths(Path(path))
        self._audit_run = run
        self.ed_intent.setPlainText(read_intent(run))
        self._fill_intent_detail(run)
        self._intent_receipt(run)
        self.refresh_plan_page()
        self._sync_step_bar()
        self._show_banner(f"Loaded {run.stamp}: its findings and plan are on the next two pages.")

    def on_draft_plan(self) -> None:
        if self.plan_worker is not None:
            self._show_banner("A plan is already being drafted.")
            return
        run = latest_run(self.ws.root) or new_run(self.ws.root)
        self._audit_run = self._audit_run or run
        findings = read_findings(run)
        if not findings:
            self._show_banner("No findings yet: run 1. Blind Audit first.", severity="warn")
            return
        write_intent(run, self.ed_intent.toPlainText())
        self.cfg["intent"] = self.ed_intent.toPlainText().strip()
        session = self._ensure_chat()
        backend = None
        if str(self.cfg.get("provider_chat", "acp")).strip().lower() == "acp":
            try:
                backend = session.ensure_backend()
            except Exception as exc:
                self._show_banner(f"No chat backend answered: {exc}", severity="error")
                return
        worker = PlanWorker(
            self.cfg,
            Path(str(self.cfg.get("repo_path", "") or ".")),
            self.ed_intent.toPlainText(),
            findings,
            self._spec_facts(),
            backend,
        )
        worker.done.connect(self._on_plan_done)
        self.plan_worker = worker
        self.btn_plan.setEnabled(False)
        self.btn_audit.setEnabled(False)
        self.lbl_plan_state.setText(f"planning from {len(findings)} finding(s)...")
        self.append_log("sys", f"planner: {len(findings)} finding(s) from {run.stamp}")
        self._enter_stage("PLANNING")
        self._sync_step_bar()
        worker.start()

    def _on_plan_done(self, info: dict) -> None:
        self.plan_worker = None
        self.btn_plan.setEnabled(True)
        self.btn_audit.setEnabled(True)
        error = str(info.get("error") or "")
        if error:
            tail = error.strip().splitlines()[-1] if error.strip() else "unknown"
            self.lbl_plan_state.setText("planning failed")
            self.pipeline.fail(tail)
            self._sync_step_bar(index=2, error=tail)
            self.append_log("err", f"planner: {tail}")
            self._show_banner("Planner failed - see the log for the reason.", severity="error")
            return
        run = latest_run(self.ws.root) or new_run(self.ws.root)
        try:
            plan_md, queue_json, tasks = write_plan(run, str(info.get("text") or ""))
        except ValueError as exc:
            self.lbl_plan_state.setText("plan rejected")
            self.pipeline.fail(str(exc))
            self._sync_step_bar(index=2, error=str(exc))
            self.append_log("err", f"plan rejected: {exc}")
            self._show_banner(f"Plan rejected: {exc}", severity="error")
            return
        core = sum(1 for task in tasks if task.get("tranche") == "core")
        optional = len(tasks) - core
        self.tasks, added = merge_queue(self.tasks, tasks)
        self.save_queue()
        self.refresh_queue_ui()
        self.lbl_plan_state.setText(f"{core} core + {optional} optional ({added} queued)")
        self.pipeline.stage = "PLANNING"
        self._sync_step_bar()
        self.refresh_plan_page()
        self.append_log("ok", f"plan: {plan_md.name} + {queue_json.name} ({added} queued)")
        self._show_banner(f"Plan: {core} core + {optional} optional tranche(s).")

    def on_delta_audit(self) -> None:
        run = latest_run(self.ws.root)
        if run is None or not run.findings_json.is_file():
            self._show_banner("Run 1. Blind Audit before a delta re-audit.", severity="warn")
            return
        try:
            since = run.findings_json.stat().st_mtime
        except OSError:
            since = 0.0
        changed = changed_files(Path(str(self.cfg.get("repo_path", "") or ".")), since, limit=200)
        if not changed:
            self._show_banner(f"Nothing changed since run {run.stamp}.")
            return
        sample = ", ".join(str(path.name) for path in changed[:5])
        self.append_log(
            "sys",
            f"delta re-audit: {len(changed)} file(s) changed since {run.stamp} (e.g. {sample})",
        )
        self.start_worker("audit")

    def stop_worker(self):
        if self.worker:
            self.append_log("warn", "Stop requested — terminating active process...")
            self.worker.request_stop()

    def _motion_enabled(self) -> bool:
        return self.whimsy_level == "full"

    def _whimsy_on(self) -> bool:
        return self.whimsy_level != "off"

    def on_status_changed(self, status: str):
        previous = self.lbl_status.text()
        self.lbl_status.setText(status)
        self.lbl_status.set_state(status, self._motion_enabled())
        if hasattr(self, "dots"):
            self.dots.set_state(DOT_STATE_FOR_STATUS.get(status.strip().upper(), "idle"))
        if hasattr(self, "eye"):
            self.update_eye()
        if hasattr(self, "accent_bar"):
            self.accent_bar.set_state(status, self._whimsy_on())
        upper = status.strip().upper()
        if upper == "AUDITING":
            self._enter_stage("AUDITING")
            self._sync_step_bar()
        elif upper == "GRINDING":
            self._enter_stage("LOOPING")
            self._sync_step_bar()
        finished = status.strip().upper() == "IDLE" and previous.strip().upper() in (
            "GRINDING",
            "AUDITING",
        )
        if finished:
            self.sounds.play("chime")
        elif status.strip().upper() == "ERROR" and previous.strip().upper() != "ERROR":
            self.sounds.play("error")
        self._apply_rain()
        if self.tray is not None:
            self.tray.setToolTip(f"HAL-1000 - {status}")

    # -- live telemetry ----------------------------------------------------
    def _engine_ref(self):
        worker = self.worker
        return getattr(worker, "engine", None) if worker is not None else None

    def _live_counts(self) -> dict:
        """Engine spans plus the window's own workers: the only honest live number in HAL."""
        live: dict[str, int] = {}
        engine = self._engine_ref()
        if engine is not None:
            try:
                live.update(engine.live_snapshot())
            except Exception:
                pass
        if self.chat_worker is not None:
            live["chat"] = live.get("chat", 0) + 1
        if self.three_step_worker is not None:
            for key, _label, _path in critic_specs(self.cfg):
                role = f"critic-{key}"
                live[role] = live.get(role, 0) + 1
        if self.probe_worker is not None:
            live["probe"] = live.get("probe", 0) + 1
        return live

    def _gate_points(self) -> list[dict]:
        """Re-read the trend book only when its mtime moves: this runs four times a second."""
        path = history_path(self.ws.root)
        try:
            mtime = path.stat().st_mtime
        except OSError:
            self._history_cache = (None, [])
            return []
        if self._history_cache[0] == mtime:
            return self._history_cache[1]
        points = load_points(path)
        self._history_cache = (mtime, points)
        return points

    def _update_spend_rate(self, total: float | None) -> None:
        now = time.time()
        if total is None:
            self._spend_last = None
            self.card_spend_rate.set_metric("--", "no agent cost reported")
            return
        last = self._spend_last
        if last is None or total < last[1]:
            # First sample, or a new run reset the counter: no rate until a delta exists.
            self._spend_last = (now, total)
            self._spend_rate = None
        elif now - last[0] >= 5.0:
            self._spend_rate = spend_rate(total, last[1], now - last[0])
            self._spend_last = (now, total)
        rate = self._spend_rate
        self.card_spend_rate.set_metric(
            f"${rate:.2f}/h" if rate else "--", f"total ${total:.2f}"
        )

    def _telemetry_tick(self) -> None:
        """One poll for everything the header chip and the extra cards show."""
        if getattr(self, "lbl_live", None) is None:
            return
        raw_live = self._live_counts()
        live = split_live(raw_live)
        if bool(live["total"]) != bool(getattr(self, "_live_was", False)):
            self._live_was = bool(live["total"])
            self._apply_rain()
        head = f"{live['total']} live"
        if live["adversaries"]:
            head += f" · {live['adversaries']} adv"
        if self.lbl_live.text() != head:
            self.lbl_live.setText(head)
        tip = role_breakdown(live["roles"])
        if self.lbl_live.toolTip() != tip:
            self.lbl_live.setToolTip(tip)
        self.card_live.set_metric(
            str(live["total"]), f"{live['adversaries']} adversary / {live['authors']} author"
        )

        engine = self._engine_ref()
        timings = dict(getattr(engine, "timings", {}) or {}) if engine is not None else {}
        self.phase_bar.set_data(timings)

        cadence = gate_cadence(self._gate_points())
        self.card_cadence.set_metric(
            f"{cadence['per_hour']:.1f}/h", f"last gate {format_age(cadence['last_age_s'])}"
        )

        counts: dict[str, int] = {}
        for task in getattr(self, "tasks", []) or []:
            status = str(task.get("status") or "pending").strip().lower() or "pending"
            counts[status] = counts.get(status, 0) + 1
        refusals = 0
        if engine is not None:
            try:
                refusals = int(engine.metrics.get("refusals", 0) or 0)
            except (TypeError, ValueError):
                refusals = 0
        sub = " · ".join(f"{count} {status}" for status, count in list(counts.items())[:2]) or "empty"
        if refusals:
            sub += f" · {refusals} refusal(s)"
        self.card_queue.set_metric(str(counts.get("pending", 0)), sub)

        total_spend = None
        if engine is not None:
            try:
                total_spend = float(engine.metrics.get("spend_usd", 0.0) or 0.0)
            except (TypeError, ValueError):
                total_spend = None
        self._update_spend_rate(total_spend)

    def on_telemetry(self, m: dict):
        benchmark = bool(m.get("benchmark", False))
        if benchmark != bool(getattr(self, "_benchmark_active", False)):
            was = bool(getattr(self, "_benchmark_active", False))
            self._benchmark_active = benchmark
            if benchmark and not was:
                self._pause_hidden_workspaces()
            self._apply_rain()
            if not benchmark:
                self.refresh_trend()
        self.card_found.set_metric(str(m["bugs_found"]), "in queue")
        self.card_fixed.set_metric(str(m["bugs_fixed"]), "verified")
        self.card_round.set_metric(m["round"], m.get("model_tier", "max cap"))
        self.card_comments.set_metric(str(m["comments_stripped"]), "anti-whisper")
        self.card_blocks.set_metric(str(m["blocks"]), "jail, static, err")
        cost = m.get("cost_usd")
        self.card_cost.set_metric(
            f"${cost:.2f}" if isinstance(cost, (int, float)) else "--", "run total"
        )
        self.card_cache.set_metric(str(m.get("cache_hits", 0)), "files skipped")
        self.card_coverage.set_metric(str(m.get("coverage") or "--"), "audited / total")
        if hasattr(self, "card_t_builder"):
            self.refresh_throughput(m)
        if m["latest_ms"] is not None:
            base = m["baseline_ms"] or m["latest_ms"]
            delta = ((m["latest_ms"] - base) / max(base, 0.001)) * 100.0
            self.card_ms.set_metric(f"{m['latest_ms']:.2f}", f"{delta:+.1f}% vs base")

    # --- Throughput ----------------------------------------------------------

    def _build_throughput_tab(self) -> QWidget:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setSpacing(8)
        lay.addWidget(self._audit_label("WALL-CLOCK BY PHASE (accumulated across the run)"))
        grid = QGridLayout()
        grid.setSpacing(8)
        self.card_t_builder = MetricCard("Builder", "--", "model rounds", "#38bdf8")
        self.card_t_gate = MetricCard("Gate", "--", "build + tours", "#fbbf24")
        self.card_t_refuter = MetricCard("Refuter", "--", "panel calls", "#c084fc")
        self.card_t_audit = MetricCard("Audit", "--", "map passes", "#2dd4bf")
        self.card_t_calls = MetricCard("Model calls", "0", "audit chunks", "#60a5fa")
        self.card_t_refuse = MetricCard("Refusals", "0", "HAL said no", "#f87171")
        cards = (
            (self.card_t_builder, 0, 0),
            (self.card_t_gate, 0, 1),
            (self.card_t_refuter, 0, 2),
            (self.card_t_audit, 1, 0),
            (self.card_t_calls, 1, 1),
            (self.card_t_refuse, 1, 2),
        )
        for card, row, column in cards:
            grid.addWidget(card, row, column)
        lay.addLayout(grid)
        self.lbl_throughput = QLabel("No phase timings yet. Run an audit or a grind.")
        self.lbl_throughput.setStyleSheet("color: #94a3b8; font-size: 11px;")
        lay.addWidget(self.lbl_throughput)
        lay.addStretch()
        return tab

    def refresh_throughput(self, m: dict) -> None:
        timings = dict(m.get("timings") or {})
        builder = float(timings.get("builder", 0.0))
        gate = float(timings.get("gate", 0.0))
        refuter = float(timings.get("refuter", 0.0))
        audit = float(timings.get("audit", 0.0))
        total = builder + gate + refuter + audit
        self.card_t_builder.set_metric(f"{builder:.1f}s", f"{(builder / total * 100) if total else 0:.0f}% of timed")
        self.card_t_gate.set_metric(f"{gate:.1f}s", f"{(gate / total * 100) if total else 0:.0f}% of timed")
        self.card_t_refuter.set_metric(f"{refuter:.1f}s", f"{(refuter / total * 100) if total else 0:.0f}% of timed")
        self.card_t_audit.set_metric(f"{audit:.1f}s", f"{(audit / total * 100) if total else 0:.0f}% of timed")
        self.card_t_calls.set_metric(str(m.get("audit_calls", 0)), "audit chunks")
        self.card_t_refuse.set_metric(str(m.get("refusals", 0)), "HAL said no")
        if total:
            slowest = max(
                (("builder", builder), ("gate", gate), ("refuter", refuter), ("audit", audit)),
                key=lambda item: item[1],
            )
            self.lbl_throughput.setText(
                f"Timed total {total:.1f}s; slowest phase: {slowest[0]} ({slowest[1]:.1f}s)."
            )

    # --- Audits: named profiles + run history --------------------------------

    def _audit_label(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setStyleSheet("color: #94a3b8; font-weight: 700; font-size: 11px;")
        return label

    def _build_audits_tab(self) -> QWidget:
        tab = QWidget()
        layout = QHBoxLayout(tab)
        layout.setSpacing(8)

        left = QWidget()
        left.setMaximumWidth(220)
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.addWidget(self._audit_label("AUDIT PROFILES"))
        self.profile_list = QListWidget()
        self.profile_list.currentRowChanged.connect(self.on_profile_selected)
        left_lay.addWidget(self.profile_list, 1)
        profile_btns = QHBoxLayout()
        for text, slot in (
            ("New", self.new_profile),
            ("Copy", self.duplicate_profile),
            ("Delete", self.delete_profile),
        ):
            btn = WhimsyButton(text)
            btn.clicked.connect(slot)
            profile_btns.addWidget(btn)
        left_lay.addLayout(profile_btns)
        layout.addWidget(left)

        right = QWidget()
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.setSpacing(6)

        form = QFormLayout()
        form.setSpacing(4)
        self.pf_name = QLineEdit()
        form.addRow("Profile Name:", self.pf_name)
        self.pf_repo = QLineEdit()
        form.addRow("Repo:", self._with_browse(self.pf_repo, folder=True))
        self.pf_folders = QLineEdit()
        self.pf_folders.setPlaceholderText("Comma-separated relative folders (Packages, Game, ...)")
        form.addRow("Allowed Folders:", self.pf_folders)
        self.pf_gate = QComboBox()
        for spec in gates():
            self.pf_gate.addItem(spec.label, spec.key)
        form.addRow("Gate Mode:", self.pf_gate)
        self.pf_seeds = QLineEdit()
        self.pf_seeds.setPlaceholderText("1001,2002,3003")
        form.addRow("Seeds:", self.pf_seeds)
        self.pf_rubric = QLineEdit()
        form.addRow("Rubric (.md):", self._with_browse(self.pf_rubric, folder=False))
        self.pf_model = QLineEdit()
        self.pf_model.setPlaceholderText("Blind refuter model alias (blank = default)")
        form.addRow("Refuter Model:", self.pf_model)
        right_lay.addLayout(form)

        act_row = QHBoxLayout()
        btn_save = WhimsyButton("Save & Activate")
        btn_save.setObjectName("PrimaryBtn")
        btn_save.clicked.connect(self.save_active_profile)
        btn_capture = WhimsyButton("Capture From Setup")
        btn_capture.clicked.connect(self.capture_profile_from_setup)
        btn_cost = WhimsyButton("Estimate Resume")
        btn_cost.clicked.connect(self.update_resume_cost)
        self.lbl_resume = QLabel("Resume cost: press Estimate")
        self.lbl_resume.setStyleSheet("color: #94a3b8; font-size: 11px;")
        act_row.addWidget(btn_save)
        act_row.addWidget(btn_capture)
        act_row.addWidget(btn_cost)
        act_row.addWidget(self.lbl_resume, 1)
        right_lay.addLayout(act_row)

        run_row = QHBoxLayout()
        self.btn_run_audit = WhimsyButton("Resume Audit")
        self.btn_run_audit.setObjectName("PrimaryBtn")
        self.btn_run_audit.clicked.connect(lambda: self.start_profile_audit(fresh=False))
        self.btn_fresh_audit = WhimsyButton("Fresh Audit")
        self.btn_fresh_audit.clicked.connect(lambda: self.start_profile_audit(fresh=True))
        run_row.addWidget(self.btn_run_audit)
        run_row.addWidget(self.btn_fresh_audit)
        self.btn_frames = WhimsyButton("Inspect Frames")
        self.btn_frames.clicked.connect(self.open_frame_inspector)
        run_row.addWidget(self.btn_frames)
        run_row.addStretch()
        right_lay.addLayout(run_row)

        split = QSplitter(Qt.Vertical)

        runs_box = QWidget()
        runs_lay = QVBoxLayout(runs_box)
        runs_lay.setContentsMargins(0, 0, 0, 0)
        runs_lay.addWidget(self._audit_label("GATE TREND (p50 / p99 PER ATTEMPT, HAL-SIDE)"))
        self.trend_chart = GateTrendChart()
        runs_lay.addWidget(self.trend_chart)
        runs_lay.addWidget(self._audit_label("RUN HISTORY (findings live in the run artifact)"))
        self.run_list = QListWidget()
        self.run_list.currentRowChanged.connect(self.on_run_selected)
        runs_lay.addWidget(self.run_list, 1)
        split.addWidget(runs_box)

        find_box = QWidget()
        find_lay = QVBoxLayout(find_box)
        find_lay.setContentsMargins(0, 0, 0, 0)
        find_head = QHBoxLayout()
        find_head.addWidget(self._audit_label("FINDINGS"))
        find_head.addStretch()
        btn_enq_sel = WhimsyButton("Enqueue Selected")
        btn_enq_sel.clicked.connect(self.enqueue_selected_findings)
        btn_enq_high = WhimsyButton("Enqueue All HIGH+")
        btn_enq_high.clicked.connect(self.enqueue_high_findings)
        find_head.addWidget(btn_enq_sel)
        find_head.addWidget(btn_enq_high)
        find_lay.addLayout(find_head)

        self.findings_table = QTableWidget(0, 5)
        self.findings_table.setHorizontalHeaderLabels(["Status", "Severity", "File", "Line", "Finding"])
        self.findings_table.verticalHeader().setVisible(False)
        self.findings_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.findings_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.findings_table.horizontalHeader().setStretchLastSection(True)
        for column, width in enumerate((70, 70, 190, 60)):
            self.findings_table.setColumnWidth(column, width)
        self.findings_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.findings_table.customContextMenuRequested.connect(self.on_findings_context_menu)
        find_lay.addWidget(self.findings_table, 1)
        split.addWidget(find_box)
        split.setSizes([120, 240])
        right_lay.addWidget(split, 1)

        layout.addWidget(right, 1)
        return tab

    def refresh_profiles(self, select_id: str = "") -> None:
        profiles = self.profiles_store.ensure_default(self.cfg)
        if not profiles:
            return
        known = {profile.id for profile in profiles}
        target = select_id or self.active_profile_id
        if target not in known:
            target = profiles[0].id
        self.active_profile_id = target
        self.profile_list.blockSignals(True)
        self.profile_list.clear()
        row = 0
        for index, profile in enumerate(profiles):
            label = f"● {profile.name}" if profile.id == target else profile.name
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, profile.id)
            self.profile_list.addItem(item)
            if profile.id == target:
                row = index
        self.profile_list.setCurrentRow(row)
        self.profile_list.blockSignals(False)
        self._load_profile_into_fields(profiles[row])
        self.refresh_runs()

    def selected_profile(self) -> Profile | None:
        item = self.profile_list.currentItem()
        if item is None:
            return None
        return self.profiles_store.get(str(item.data(Qt.UserRole)))

    def _load_profile_into_fields(self, profile: Profile) -> None:
        fields = profile.fields
        self.pf_name.setText(profile.name)
        self.pf_repo.setText(str(fields.get("repo_path", "")))
        self.pf_folders.setText(str(fields.get("allowed_folders", "")))
        index = self.pf_gate.findData(str(fields.get("gate_mode", "godot_csharp")))
        self.pf_gate.setCurrentIndex(index if index >= 0 else 0)
        self.pf_seeds.setText(str(fields.get("seeds", "")))
        self.pf_rubric.setText(str(fields.get("auditor_md_path", "")))
        self.pf_model.setText(str(fields.get("auditor_model", "")))
        self.lbl_resume.setText("Resume cost: press Estimate")

    def _profile_from_fields(self, profile_id: str = "") -> Profile:
        name = self.pf_name.text().strip() or "Profile"
        return Profile(
            id=profile_id or self.active_profile_id or slugify(name),
            name=name,
            fields={
                "repo_path": self.pf_repo.text().strip(),
                "allowed_folders": self.pf_folders.text().strip(),
                "gate_mode": self.pf_gate.currentData(),
                "seeds": self.pf_seeds.text().strip(),
                "auditor_md_path": self.pf_rubric.text().strip(),
                "auditor_model": self.pf_model.text().strip(),
            },
        )

    def _push_config_to_setup(self) -> None:
        self.ed_repo.setText(str(self.cfg.get("repo_path", "")))
        self.ed_folders.setText(str(self.cfg.get("allowed_folders", "")))
        gate_index = self.cmb_gate.findData(str(self.cfg.get("gate_mode", "godot_csharp")))
        self.cmb_gate.setCurrentIndex(gate_index if gate_index >= 0 else 0)
        self.ed_seeds.setText(str(self.cfg.get("seeds", "")))
        if getattr(self, "ed_intent", None) is not None:
            self.ed_intent.setPlainText(str(self.cfg.get("intent", "") or ""))
        if getattr(self, "spn_rounds", None) is not None:
            self.spn_rounds.setValue(int(self.cfg.get("max_rounds", 5) or 5))
        if getattr(self, "btn_mode_simple", None) is not None:
            self.set_ui_mode(str(self.cfg.get("ui_mode", self.ui_mode) or "simple"), persist=False)
        self.ed_auditor_model.setText(str(self.cfg.get("auditor_model", "")))
        rubric = str(self.cfg.get("auditor_md_path", "") or "")
        if rubric:
            self.spec_auditor.ed_path.setText(rubric)
            self.spec_auditor.load_from_current_path()

    def _apply_profile(self, profile: Profile, persist: bool = True) -> None:
        self.cfg.update(apply_to_config(profile, self.cfg))
        self.active_profile_id = profile.id
        self._push_config_to_setup()
        if persist:
            self.save_config()

    def active_profile_snapshot(self) -> dict:
        profile = self.profiles_store.get(self.active_profile_id) if self.active_profile_id else None
        if profile is None:
            return {"id": "ad-hoc", "name": "ad-hoc", "slug": "profile"}
        return profile.snapshot()

    def on_profile_selected(self, row: int) -> None:
        if row < 0:
            return
        item = self.profile_list.item(row)
        if item is None:
            return
        self.active_profile_id = str(item.data(Qt.UserRole))
        profile = self.profiles_store.get(self.active_profile_id)
        if profile is None:
            return
        self._load_profile_into_fields(profile)
        self.refresh_runs()

    def save_active_profile(self) -> None:
        profile = self._profile_from_fields()
        self.profiles_store.upsert(profile)
        self._apply_profile(profile, persist=True)
        self.refresh_profiles(profile.id)
        self.append_log("ok", f"Profile '{profile.name}' saved and applied to Setup & Gate.")

    def capture_profile_from_setup(self) -> None:
        profile = self._profile_from_fields(profile_id=self.active_profile_id)
        profile.fields.update({
            "repo_path": self.ed_repo.text().strip(),
            "allowed_folders": self.ed_folders.text().strip(),
            "gate_mode": self.cmb_gate.currentData(),
            "seeds": self.ed_seeds.text().strip(),
            "prompt_preset": self.cmb_preset.currentText().strip(),
            "auditor_md_path": self.spec_auditor.path_str(),
            "auditor_model": self.ed_auditor_model.text().strip(),
        })
        self.profiles_store.upsert(profile)
        self.refresh_profiles(profile.id)
        self._load_profile_into_fields(profile)
        self.append_log("ok", f"Profile '{profile.name}' captured the current Setup & Gate values.")

    def new_profile(self) -> None:
        profiles = self.profiles_store.ensure_default(self.cfg)
        name = f"Profile {len(profiles) + 1}"
        profile = Profile(
            id=slugify(name) + f"-{len(profiles) + 1}",
            name=name,
            fields=dict(profiles[0].fields) if profiles else {},
        )
        profile.fields["repo_path"] = self.ed_repo.text().strip()
        self.profiles_store.upsert(profile)
        self.refresh_profiles(profile.id)
        self.append_log("ok", f"Profile '{profile.name}' created — edit its fields, then Save & Activate.")

    def duplicate_profile(self) -> None:
        source = self.selected_profile()
        if source is None:
            return
        name = f"{source.name} copy"
        copy = Profile(id=slugify(name) + f"-{int(time.time()) % 10000}", name=name, fields=dict(source.fields))
        self.profiles_store.upsert(copy)
        self.refresh_profiles(copy.id)

    def delete_profile(self) -> None:
        profile = self.selected_profile()
        if profile is None:
            return
        if QMessageBox.question(self, "Delete Profile", f"Delete profile '{profile.name}'? Run history stays on disk.") != QMessageBox.Yes:
            return
        self.profiles_store.delete(profile.id)
        self.active_profile_id = ""
        self.refresh_profiles()
        self.append_log("warn", f"Profile '{profile.name}' deleted; its run artifacts were kept.")

    def on_test_ntfy(self) -> None:
        """Send one real notification as typed. Nothing is saved or scheduled."""
        topic = self.ed_ntfy_topic.text().strip()
        if not topic:
            self.append_log("warn", "ntfy test: set a topic first.")
            return
        priority = self.cmb_ntfy_priority.currentText()
        notifier = Notifier(
            topic,
            quiet_hours="",
            enabled=True,
            base_url=self.ed_ntfy_server.text().strip(),
            title="HAL-1000",
            priority="" if priority == "-" else priority,
            tags=self.ed_ntfy_tags.text().strip(),
        )
        sent = notifier.send(Notification(event="TEST", detail="notifications wired up"))
        self.append_log(
            "ok" if sent else "err",
            f"ntfy test to {topic}: {'sent' if sent else 'failed (check topic and server)'}",
        )

    def _on_gate_mode_changed(self, *_args) -> None:
        """Offer the preset that belongs to the chosen gate."""
        spec = gate_spec(self.cmb_gate.currentData())
        if spec is None:
            return
        if spec.preset in available_presets(PRESETS_DIR):
            self.cmb_preset.setCurrentText(spec.preset)

    def on_apply_preset(self) -> None:
        """Copy a preset into prompts/ and point the spec panes at the copies."""
        name = self.cmb_preset.currentText().strip() or DEFAULT_PRESET
        written = apply_preset(PRESETS_DIR, self.ws.prompts_dir, name)
        if not written:
            self.append_log("warn", f"preset '{name}' has no .md files to copy.")
            return
        self.cfg["prompt_preset"] = name
        for pane, filename in (
            (self.spec_auditor, "auditor_refuter.md"),
            (self.spec_builder, "builder_contract.md"),
            (self.spec_invariants, "invariants.md"),
        ):
            target = self.ws.prompts_dir / filename
            if target.is_file():
                pane.ed_path.setText(str(target))
                pane.load_from_current_path()
        self.append_log("ok", f"preset '{name}': copied {len(written)} spec(s) into prompts/.")

    def open_frame_inspector(self) -> None:
        """Read the per-frame series the gate already wrote; display-only, never sent to an agent."""
        raw = str(self.cfg.get("repo_path", "") or "").strip()
        repo = Path(raw).expanduser()
        if not raw or not repo.is_dir():
            self.append_log("warn", "Inspect Frames: set the Godot repo path in Setup & Gate first.")
            return
        dialog = FrameSeriesDialog(repo, load_points(history_path(self.ws.root)), self)
        dialog.exec()

    def refresh_trend(self) -> None:
        """Redraw the gate trend from this window's trend book, filtered to the active profile."""
        chart = getattr(self, "trend_chart", None)
        if chart is None:
            return
        points = load_points(history_path(self.ws.root))
        profile = self.selected_profile()
        if profile is not None:
            points = [
                row for row in points if not row.get("profile") or row.get("profile") == profile.name
            ]
        chart.set_points(points)

    def refresh_runs(self) -> None:
        self.refresh_trend()
        self.run_list.blockSignals(True)
        self.run_list.clear()
        profile = self.selected_profile()
        runs = self.runs_store.list(profile.slug) if profile else []
        for run in runs:
            counts = run.get("counts") or {}
            item = QListWidgetItem(
                f"{run.get('id', '')} · {counts.get('total', 0)} finding(s) · "
                f"new {counts.get('new', 0)} · resolved {counts.get('resolved', 0)}"
            )
            item.setData(Qt.UserRole, run)
            self.run_list.addItem(item)
        self.run_list.blockSignals(False)
        if runs:
            self.run_list.setCurrentRow(0)
        else:
            self._show_findings([])

    def on_run_selected(self, row: int) -> None:
        if row < 0:
            self._show_findings([])
            return
        item = self.run_list.item(row)
        run = item.data(Qt.UserRole) if item else None
        self._show_findings(list((run or {}).get("findings") or []))

    def _show_findings(self, findings: list[dict]) -> None:
        self.findings_table.setRowCount(0)
        for finding in findings:
            row = self.findings_table.rowCount()
            self.findings_table.insertRow(row)
            status = str(finding.get("status", "") or "new")
            severity = str(finding.get("severity", "") or "")
            line = finding.get("line") or finding.get("line_start") or ""
            cells = [status, severity, str(finding.get("file", "")), str(line), str(finding.get("title", ""))]
            for column, value in enumerate(cells):
                cell = QTableWidgetItem(value)
                if column == 0:
                    cell.setData(Qt.UserRole, dict(finding))
                self.findings_table.setItem(row, column, cell)

    def _enqueue_findings(self, findings: list[dict]) -> None:
        existing = {finding_key(task) for task in self.tasks}
        added = 0
        for finding in findings:
            if finding_key(finding) in existing:
                continue
            task = dict(finding)
            task["status"] = "pending"
            task["source"] = "audit"
            self.tasks.append(task)
            existing.add(finding_key(task))
            added += 1
        self.refresh_queue_ui()
        self.save_queue()
        self.append_log("ok", f"Queued {added} finding(s) from the audit run (duplicates skipped).")

    def enqueue_selected_findings(self) -> None:
        rows = sorted({index.row() for index in self.findings_table.selectedIndexes()})
        findings = []
        for row in rows:
            cell = self.findings_table.item(row, 0)
            data = cell.data(Qt.UserRole) if cell else None
            if isinstance(data, dict):
                findings.append(data)
        if not findings:
            self.append_log("warn", "Select one or more findings first.")
            return
        self._enqueue_findings(findings)

    def enqueue_high_findings(self) -> None:
        findings = []
        for row in range(self.findings_table.rowCount()):
            cell = self.findings_table.item(row, 0)
            data = cell.data(Qt.UserRole) if cell else None
            if isinstance(data, dict) and str(data.get("severity", "")).upper() in ("CRITICAL", "HIGH"):
                findings.append(data)
        if not findings:
            self.append_log("warn", "This run has no HIGH or CRITICAL findings.")
            return
        self._enqueue_findings(findings)

    def update_resume_cost(self) -> None:
        profile = self._profile_from_fields()
        repo = Path(profile.fields.get("repo_path", "") or "")
        if not repo.is_dir():
            self.lbl_resume.setText("Resume cost: select a valid repo first")
            return
        cfg = apply_to_config(profile, dict(self.cfg))
        try:
            probe = Engine("audit", cfg, [], {"auditor_md": "", "invariants_md": ""}, EngineCallbacks())
            files = probe.collect_folder_files(repo)
            cached, todo = resume_cost(
                repo, self.ws.root, self.spec_auditor.text(), profile.fields.get("auditor_model", ""), files
            )
        except Exception as exc:
            self.lbl_resume.setText(f"Resume cost: failed ({exc})")
            return
        self.lbl_resume.setText(f"Resume: {cached} cached, {todo} to audit ({len(files)} files)")

    def start_profile_audit(self, fresh: bool) -> None:
        if self.worker is not None:
            self.append_log("warn", "A run is already active.")
            return
        profile = self._profile_from_fields()
        self.profiles_store.upsert(profile)
        self._apply_profile(profile, persist=True)
        self.cfg["audit_cache"] = not fresh
        self.append_log(
            "audit",
            f"{'Fresh' if fresh else 'Resume'} audit of profile '{profile.name}' "
            f"({'cache ignored' if fresh else 'cache reused'}).",
        )
        self.start_worker("audit")

    # -- brother windows -----------------------------------------------------

    def _adopt_startup(self, profile_hint: str, handoff_path: str) -> None:
        if profile_hint:
            profile = self.profiles_store.get(profile_hint)
            if profile is not None:
                self._apply_profile(profile, persist=True)
                self.refresh_profiles(profile.id)
        handoff = read_handoff(handoff_path)
        if handoff is not None:
            self._adopt_handoff(handoff)

    def _adopt_handoff(self, handoff: Handoff) -> None:
        task = handoff_task(handoff)
        source = Path(handoff.source_workspace).name or "another window"
        if task is not None:
            if finding_key(task) not in {finding_key(item) for item in self.tasks}:
                self.tasks.append(task)
                self.refresh_queue_ui()
                self.save_queue()
                self.queue_list.setCurrentRow(len(self.tasks) - 1)
            self.append_log("ok", f"handoff accepted from {source}: {task.get('title', '')}")
            self._show_banner(f"Handed off from {source}. Parked - nothing runs until you press Grind.")
            return
        text = handoff_message(handoff)
        if text:
            self.right_tabs.setCurrentIndex(2)
            self.chat_input.setPlainText(text)
            self.append_log("ok", f"chat turn handed off from {source}")
            self._show_banner("Chat turn handed over. Press Send when you are ready.")

    def eye_state(self) -> str:
        return EYE_STATE_FOR_STATUS.get(self.lbl_status.text().strip().upper(), "warn")

    def update_eye(self) -> None:
        state = self.eye_state()
        self.eye.set_state(state)
        self.eye.set_activity(1.0 if state == "working" else 0.35)
        folded = getattr(self, "_eye_window", None)
        if folded is not None:
            folded.set_state(state)

    def on_eye_menu(self, pos) -> None:
        """Right-click on the eye: fold, or leave. Deliberately short."""
        menu = QMenu(self)
        act_fold = menu.addAction("Fold into the eye")
        menu.addSeparator()
        act_quit = menu.addAction("Quit HAL")
        chosen = menu.exec(pos)
        if chosen is act_fold:
            self.fold_to_eye()
        elif chosen is act_quit:
            self._quit_app()

    def _clamped_to_screen(self, rect: QRect) -> QRect:
        """Unfold where you left it, unless that monitor is gone: then pull it back on screen."""
        app = QApplication.instance()
        screen = None
        if app is not None:
            screen = app.screenAt(rect.center()) or self.screen() or app.primaryScreen()
        if screen is None:
            return QRect(rect)
        area = screen.availableGeometry()
        width = min(rect.width(), area.width())
        height = min(rect.height(), area.height())
        x = min(max(rect.x(), area.left()), area.right() - width + 1)
        y = min(max(rect.y(), area.top()), area.bottom() - height + 1)
        return QRect(x, y, width, height)

    def fold_to_eye(self) -> None:
        """Collapse toward the eye, then leave only the eye on top of other windows."""
        if getattr(self, "_eye_window", None) is not None:
            return
        drawer = getattr(self, "review_drawer", None)
        if drawer is not None and not drawer.isHidden():
            self.close_review_drawer()
        self._saved_geometry = self.geometry()
        self._saved_minimum = self.minimumSize()
        # The collapse target is below the layout minimum (which exists so the panels never clip),
        # so the minimum is dropped for the duration of the animation and restored on unfold.
        self.setMinimumSize(1, 1)
        centre = self._saved_geometry.center()
        if getattr(self, "eye", None) is not None:
            centre = self.eye.mapToGlobal(self.eye.rect().center())
        target = QRect(centre.x() - 60, centre.y() - 40, 120, 80)
        self._fold_target = target
        if self._whimsy_on():
            tokens = tokens_for(self.theme_name)
            overlay = FoldOverlay(self, tokens.get("accent", "#38bdf8"))
            overlay.setGeometry(self.rect())
            overlay.raise_()
        self._fold_anim = QPropertyAnimation(self, b"geometry", self)
        self._fold_anim.setDuration(380)
        self._fold_anim.setStartValue(self._saved_geometry)
        self._fold_anim.setEndValue(target)
        self._fold_anim.setEasingCurve(QEasingCurve.InCubic)
        self._fold_anim.finished.connect(self._complete_fold)
        self._fold_anim.start(QAbstractAnimation.DeleteWhenStopped)

    def _complete_fold(self) -> None:
        self.hide()
        window = HalEyeWindow(None, 96)
        window.set_state(self.eye_state())
        target = getattr(self, "_fold_target", self.geometry())
        window.move(target.center().x() - 60, target.center().y() - 40)
        window.eye.clicked.connect(self.unfold_from_eye)
        window.show()
        self._eye_window = window
        self.append_log("sys", "folded into the HAL eye (always on top); click it to unfold")

    def unfold_from_eye(self) -> None:
        window = getattr(self, "_eye_window", None)
        self._eye_window = None
        if window is not None:
            window.hide()
            window.deleteLater()
        saved = getattr(self, "_saved_geometry", None)
        minimum = getattr(self, "_saved_minimum", None)
        if minimum is not None:
            self.setMinimumSize(minimum)
        self.show()
        target = self._clamped_to_screen(saved) if saved is not None else None
        if target is not None:
            self.setGeometry(target)
        self.raise_()
        self.activateWindow()
        if self._whimsy_on() and target is not None:
            self.play_reveal(target)

    def sibling_workspace(self) -> Workspace:
        """A fresh workspace per spawn: two brothers on one profile must not share a queue."""
        profile = self.selected_profile()
        base = profile.slug if profile is not None else "sibling"
        counter = 1
        while True:
            slug = base if counter == 1 else f"{base}-{counter}"
            workspace = Workspace.sibling(APP_DIR, slug)
            if not workspace.config_file.exists():
                return workspace.ensure()
            counter += 1

    def child_command(self, workspace: Workspace, profile_id: str, handoff_path: Path | str) -> list[str]:
        command = [
            sys.executable,
            str(APP_DIR / "hal_app.py"),
            "--workspace",
            str(workspace.root),
        ]
        if profile_id:
            command += ["--profile", profile_id]
        if handoff_path:
            command += ["--handoff", str(handoff_path)]
        return command

    def send_to_another_window(self, kind: str = "task", item: dict | None = None) -> None:
        profile = self.selected_profile()
        child = self.sibling_workspace()
        handoff_path = ""
        if item is not None and kind in ("task", "finding", "message"):
            handoff = Handoff(
                kind=kind,
                payload=dict(item),
                profile=profile.snapshot() if profile is not None else {},
                source_workspace=str(self.ws.root),
            )
            handoff_path = str(write_handoff(child.handoff_dir, handoff))
        if profile is not None:
            child.seed_profile(profile.to_dict())
        command = self.child_command(child, profile.id if profile is not None else "", handoff_path)
        try:
            subprocess.Popen(
                command,
                cwd=str(APP_DIR),
                creationflags=no_window_flags(),
                close_fds=True,
            )
        except OSError as exc:
            self.append_log("err", f"could not open a brother window: {exc}")
            return
        if self._whimsy_on() and not self._pipeline_running():
            self.burst_at(self.btn_split)
        self.append_log("ok", f"brother window spawned: {child.root}")
        self._show_banner(
            f"Brother window on profile '{profile.name if profile else 'fresh'}'. It is independent."
        )

    def burst_at(self, widget) -> None:
        try:
            center = widget.mapTo(self, widget.rect().center())
        except RuntimeError:
            return
        tokens = tokens_for(self.theme_name)
        overlay = BurstOverlay(self, center, tokens.get("accent", "#38bdf8"))
        overlay.setGeometry(self.rect())
        overlay.raise_()

    def play_reveal(self, final: QRect | None = None) -> None:
        """Grow and fade this window in, so a spawned sibling reads as a cell splitting off.

        `final` is passed in when the caller already knows the target, because the geometry read back
        straight after `show()` can be a frame recalc away from the size that was asked for.
        """
        final = QRect(final) if final is not None else self.geometry()
        start = final.adjusted(
            final.width() // 4,
            final.height() // 4,
            -final.width() // 4,
            -final.height() // 4,
        )
        self.setGeometry(start)
        self.setWindowOpacity(0.0)
        group = QParallelAnimationGroup(self)
        grow = QPropertyAnimation(self, b"geometry", self)
        grow.setDuration(360)
        grow.setStartValue(start)
        grow.setEndValue(final)
        grow.setEasingCurve(QEasingCurve.OutBack)
        fade = QPropertyAnimation(self, b"windowOpacity", self)
        fade.setDuration(280)
        fade.setStartValue(0.0)
        fade.setEndValue(1.0)
        group.addAnimation(grow)
        group.addAnimation(fade)

        def land() -> None:
            # A starved animation must still end on the size the caller asked for.
            self.resize(final.size())
            self.setWindowOpacity(1.0)

        group.finished.connect(land)
        group.start(QAbstractAnimation.DeleteWhenStopped)
        self._reveal_group = group

    def on_chat_send_to_queue(self) -> None:
        payload = self._last_reviewer_message()
        if not payload:
            self._show_banner("Nothing to queue yet: send a chat turn first.")
            return
        tasks = tasks_from_text(payload)
        if not tasks:
            self._show_banner("The last answer had nothing to queue.")
            return
        existing = {finding_key(task) for task in self.tasks}
        added = 0
        for task in tasks:
            if finding_key(task) in existing:
                continue
            task["status"] = "pending"
            task["source"] = "chat"
            self.tasks.append(task)
            existing.add(finding_key(task))
            added += 1
        self.refresh_queue_ui()
        self.save_queue()
        if added:
            self.queue_list.setCurrentRow(len(self.tasks) - 1)
        self.append_log("ok", f"queued {added} chat task(s); {len(tasks) - added} already present")
        self._show_banner(
            f"Queued {added} task(s). Promote into 'Plan' to attach the how-to to this task."
        )

    def explain_in_chat(self, item: dict) -> None:
        title = str(item.get("title") or "this finding")
        location = str(item.get("location") or "")
        if not location and item.get("file"):
            line = item.get("line") or item.get("line_start") or ""
            location = f"{item.get('file')}:L{line}" if line else str(item.get("file"))
        details = str(item.get("details") or "").strip()
        prompt = (
            f"Pressure-test this finding against the real code, then give me a 3-step plan.\n\n"
            f"TITLE: {title}\n"
            f"LOCATION: {location}\n"
        )
        if details:
            prompt += f"\n{details}\n"
        self.right_tabs.setCurrentIndex(2)
        self.chat_input.setPlainText(prompt)
        self.chat_input.setFocus()
        self._show_banner("Finding loaded into the chat composer.")

    def attach_plan_dialog(self, task: dict) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self, "Attach Plan", str(self.ws.plans_dir), "Markdown (*.md);;All (*.*)"
        )
        if not chosen:
            return
        task["plan_path"] = chosen
        self.save_queue()
        self.refresh_queue_ui()
        self._show_banner(f"Plan attached to '{task.get('title', 'task')}'.")

    def on_queue_context_menu(self, pos) -> None:
        task = self._task_at(pos)
        if task is None:
            return
        menu = QMenu(self)
        act_run = menu.addAction("Run this task only")
        act_explain = menu.addAction("Explain in chat")
        act_plan = menu.addAction("Attach plan...")
        act_split = menu.addAction("Send to another window")
        chosen = menu.exec(self.queue_list.mapToGlobal(pos))
        if chosen is act_run:
            self.run_single_task(task)
        elif chosen is act_explain:
            self.explain_in_chat(task)
        elif chosen is act_plan:
            self.attach_plan_dialog(task)
        elif chosen is act_split:
            self.send_to_another_window("task", task)

    def on_findings_context_menu(self, pos) -> None:
        index = self.findings_table.indexAt(pos)
        if not index.isValid():
            return
        cell = self.findings_table.item(index.row(), 0)
        data = cell.data(Qt.UserRole) if cell else None
        if not isinstance(data, dict):
            return
        menu = QMenu(self)
        act_explain = menu.addAction("Explain in chat")
        act_enqueue = menu.addAction("Enqueue this finding")
        act_split = menu.addAction("Send to another window")
        chosen = menu.exec(self.findings_table.viewport().mapToGlobal(pos))
        if chosen is act_explain:
            self.explain_in_chat(data)
        elif chosen is act_enqueue:
            self._enqueue_findings([data])
        elif chosen is act_split:
            self.send_to_another_window("finding", data)

    def run_single_task(self, task: dict) -> None:
        if self._pipeline_running():
            self._show_banner("A run is already active.")
            return
        self.start_worker("grind", tasks_override=[task])

    def _dirty_files(self) -> list[str]:
        from hal.gitutil import changed_files

        repo = Path(str(self.cfg.get("repo_path", "") or ""))
        if not repo.is_dir():
            return []
        return changed_files(repo)

    def _grind_preview_text(self, tasks: list[dict]) -> str:
        files: list[str] = []
        for task in tasks:
            path = str(task.get("file") or "").strip()
            if path and path not in files:
                files.append(path)
            for match in re.finditer(r"LOCATION:\s*([^\s:]+):L\d+", str(task.get("details") or "")):
                if match.group(1) not in files:
                    files.append(match.group(1))
        dirty = self._dirty_files()
        lines = [f"{len(tasks)} task(s) will run through the builder, gate and refuter."]
        if files:
            shown = ", ".join(files[:10]) + (" ..." if len(files) > 10 else "")
            lines.append(f"Files they name: {shown}")
        else:
            lines.append("No task names a file; the builder chooses the target itself.")
        if dirty:
            shown = ", ".join(dirty[:8]) + (" ..." if len(dirty) > 8 else "")
            lines.append(f"{len(dirty)} file(s) already dirty: {shown}")
        else:
            lines.append("Working tree is clean.")
        return "\n".join(lines)

    def _confirm_grind_preview(self, tasks: list[dict]) -> bool:
        answer = QMessageBox.question(
            self,
            "Before the grind",
            self._grind_preview_text(tasks) + "\n\nStart the grind?",
        )
        return answer == QMessageBox.Yes

    def on_audit_tasks_ready(self, new_findings: list):
        """Merge a mid-grind re-audit into the queue; never replace work already tracked."""
        new_findings = [item for item in (new_findings or []) if isinstance(item, dict)]
        if not new_findings:
            return
        merged = list(self.tasks)
        seen = {finding_key(task) for task in merged}
        added = 0
        for task in new_findings:
            if finding_key(task) in seen:
                continue
            merged.append(task)
            seen.add(finding_key(task))
            added += 1
        self.tasks = merged
        self.refresh_queue_ui()
        self.save_queue()
        self._write_audit_artifacts(new_findings)
        if added:
            self.append_log("audit", f"Re-audit surfaced {added} new finding(s) — appended to the queue.")

    def _write_audit_artifacts(self, findings: list) -> None:
        """HAL writes what the read-only auditor cannot: findings.json plus the rendered .md."""
        rows = [item for item in findings if isinstance(item, dict)]
        if not rows:
            return
        run = self._audit_run or latest_run(self.ws.root) or new_run(self.ws.root)
        write_intent(run, str(self.cfg.get("intent", "") or ""))
        merged: dict[str, dict] = {str(item.get("id")): item for item in read_findings(run)}
        for row in with_ids([dict(item) for item in rows]):
            merged[str(row.get("id"))] = row
        write_findings(run, list(merged.values()), {"source": "audit", "run": run.stamp})
        self.append_log("ok", f"audit artifacts: {run.findings_md.name} + {run.findings_json.name}")

    def on_task_status(self, idx: int, status: str):
        targets = self._worker_tasks if self._worker_tasks is not None else self.tasks
        if 0 <= idx < len(targets):
            targets[idx]["status"] = status
        self.refresh_queue_ui()
        self.save_queue()

    def on_worker_finished(self):
        worker = self.worker
        mode = str(getattr(self.worker, "mode", "") or "")
        self._worker_tasks = None
        self.btn_audit.setEnabled(True)
        self.btn_grind.setEnabled(True)
        self.btn_stop.setEnabled(False)
        if getattr(self, "btn_stop_audit", None) is not None:
            self.btn_stop_audit.setEnabled(False)
        self.pipeline.reset()
        self._sync_step_bar()
        self.refresh_plan_page()
        self.refresh_intent_history()
        if mode == "audit":
            run = latest_run(self.ws.root)
            if run is not None:
                self._intent_receipt(run)
                self._fill_intent_detail(run)
            if run is not None and run.findings_json.is_file() and not run.plan_md.is_file():
                self.on_step_clicked(2)
        if mode == "grind":
            self._delta_after_grind()
        self._toast_worker_end(mode, worker)

    def _delta_after_grind(self) -> bool:
        """Commits move the tree; the next tranche must not plan from stale findings."""
        if not bool(self.cfg.get("delta_between_tranches", True)):
            return False
        run = latest_run(self.ws.root)
        if run is None or not run.findings_json.is_file():
            return False
        try:
            since = run.findings_json.stat().st_mtime
        except OSError:
            return False
        repo = Path(str(self.cfg.get("repo_path", "") or "."))
        if not changed_files(repo, since, limit=3):
            return False
        self.append_log("sys", "delta re-audit: the grind moved files since the last findings run")
        QTimer.singleShot(0, lambda: self.start_worker("audit"))
        return True


def ensure_console(enabled: bool = True) -> bool:
    """Windowed builds (pythonw.exe, or a --windowed exe) have nowhere to print.

    `--console` allocates one and points stdout/stderr at it, so a traceback is readable instead of
    invisible. Returns True when a console is attached.
    """
    if not enabled or os.name != "nt":
        return False
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        if kernel32.GetConsoleWindow():
            return True
        if not kernel32.AllocConsole():
            return False
        sys.stdout = open("CONOUT$", "w", encoding="utf-8", buffering=1)
        sys.stderr = open("CONOUT$", "w", encoding="utf-8", buffering=1)
        return True
    except Exception:
        return False


def _log_crash() -> Path | None:
    """A windowed build dies silently; leave the traceback next to it instead."""
    try:
        path = APP_DIR / "logs" / "crash.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        path.write_text(f"{stamp}\n{traceback.format_exc()}", encoding="utf-8")
        return path
    except Exception:
        return None


def _parse_args(argv: list[str] | None = None):
    import argparse

    parser = argparse.ArgumentParser(prog="hal", description="HAL-1000 - Harness for Adversarial Loops")
    parser.add_argument("--workspace", default="", help="own state folder for this window")
    parser.add_argument("--profile", default="", help="profile id or name to adopt on boot")
    parser.add_argument("--handoff", default="", help="handoff JSON handed over by another window")
    parser.add_argument(
        "--console", dest="console", action="store_true", help="attach a console window for logs"
    )
    parser.add_argument(
        "--no-console", dest="console", action="store_false", help="keep a windowed build silent"
    )
    parser.set_defaults(console=False)
    return parser.parse_args(argv)


def main():
    args = _parse_args(sys.argv[1:])
    ensure_console(args.console)
    workspace = Workspace(Path(args.workspace), APP_DIR, True) if args.workspace else None
    app = QApplication(sys.argv)
    win = CompanionApp(workspace, startup_profile=args.profile, handoff_path=args.handoff)
    win.show()
    if workspace is not None:
        win.play_reveal()
    sys.exit(app.exec())


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        _log_crash()
        raise
