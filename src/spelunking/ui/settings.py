"""The settings window."""

from __future__ import annotations

import dataclasses

from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QPlainTextEdit, QRadioButton, QVBoxLayout, QWidget,
)

from ..config import Config, hotkey_error, name_error
from ..voice.phrases import normalize

SPEEDS = (("slow", "Slow"), ("normal", "Normal"), ("fast", "Fast"), ("instant", "Instant"))


MOTIONS = (("full", "Full"), ("calm", "Calm"), ("still", "Still"))
ANSWER_TO = (("smart", "Smart"), ("name", "Name only"), ("all", "Everything"))


def _hint(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setStyleSheet("color: gray; font-size: 11px;")
    return label


class SettingsDialog(QDialog):
    def __init__(self, config: Config, judge: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._config = config
        self.setWindowTitle("Spelunking Settings")
        self.setMinimumWidth(460)

        self.instructions = QPlainTextEdit(config.custom_instructions)
        self.instructions.setPlaceholderText("For example: use Safari, and keep captions short.")
        self.instructions.setFixedHeight(96)

        self.tier_fast = QRadioButton("Fast")
        self.tier_smart = QRadioButton("Smart")
        group = QButtonGroup(self)
        group.addButton(self.tier_fast)
        group.addButton(self.tier_smart)
        tiers = QHBoxLayout()
        tiers.addWidget(self.tier_fast)
        tiers.addWidget(self.tier_smart)
        tiers.addStretch(1)
        self.set_tier(config.model_tier)

        self.speed = QComboBox()
        for key, name in SPEEDS:
            self.speed.addItem(name, key)
        self.set_speed(config.mouse_speed)

        self.hotkey = QLineEdit(config.hotkey)
        self.hotkey_problem = QLabel("")
        self.hotkey_problem.setWordWrap(True)
        self.hotkey_problem.setStyleSheet("color: #D0342C; font-size: 11px;")
        self.hotkey.textChanged.connect(self._check_hotkey)

        self.voice = QCheckBox("Turn the microphone on when Spelunking starts")
        self.voice.setChecked(config.voice_on_start)

        self.usage = QCheckBox("Show usage on the bar")
        self.usage.setChecked(config.show_usage)

        self.orb = QCheckBox("Show the orb when idle")
        self.orb.setChecked(config.orb)
        self.orb_small = QCheckBox("Small while it waits, full size in use")
        self.orb_small.setChecked(config.orb_small_when_idle)
        self.motion = QComboBox()
        for key, name in MOTIONS:
            self.motion.addItem(name, key)
        self.motion.setCurrentIndex(max(0, self.motion.findData(config.orb_motion)))

        self.answer_to = QComboBox()
        for key, name in ANSWER_TO:
            self.answer_to.addItem(name, key)
        self.answer_to.setCurrentIndex(max(0, self.answer_to.findData(config.voice_addressing)))
        self.keep_listening = QComboBox()
        for seconds, label in ((0, "Off"), (10, "10 seconds"), (20, "20 seconds"), (60, "60 seconds")):
            self.keep_listening.addItem(label, seconds)
        self.keep_listening.setCurrentIndex(max(0, self.keep_listening.findData(config.keep_listening_s)))
        self.talk_key = QComboBox()
        for key, name in (("right_option", "Right Option"), ("left_option", "Left Option"),
                          ("right_command", "Right Command"), ("right_control", "Right Control"),
                          ("off", "Off")):
            self.talk_key.addItem(name, key)
        self.talk_key.setCurrentIndex(max(0, self.talk_key.findData(config.talk_key)))
        self.name = QLineEdit(config.voice_name)
        self.name_problem = QLabel("")
        self.name_problem.setWordWrap(True)
        self.name_problem.setStyleSheet("color: #D0342C; font-size: 11px;")
        self.name.textChanged.connect(self._check_name)
        self.spellings = QLineEdit(config.voice_name_spellings)
        self.spellings_problem = QLabel("")
        self.spellings_problem.setWordWrap(True)
        self.spellings_problem.setStyleSheet("color: #D0342C; font-size: 11px;")
        self.spellings.textChanged.connect(self._check_spellings)
        self._check_spellings(config.voice_name_spellings)
        self.quiet_on_calls = QCheckBox("Only the name while another app has the microphone")
        self.quiet_on_calls.setChecked(config.voice_quiet_on_calls)

        form = QFormLayout()
        form.addRow("Standing instructions", self.instructions)
        form.addRow("", _hint("Standing guidance Spelunking follows on every task."))
        form.addRow("Model", tiers)
        form.addRow("", _hint("Fast takes quicker steps. Smart copes better with busy screens, "
                              "is slower and costs more."))
        form.addRow("Pointer speed", self.speed)
        form.addRow("Hotkey", self.hotkey)
        form.addRow("", self.hotkey_problem)
        form.addRow("", _hint("Opens the bar from anywhere, for example ctrl+alt+space. "
                              "Takes effect straight away."))
        form.addRow("Voice", self.voice)
        form.addRow("Usage", self.usage)
        form.addRow("Orb", self.orb)
        form.addRow("", _hint("Uses the picture at ~/.spelunking/orb.png. Takes effect the next time "
                              "Spelunking starts."))
        form.addRow("", self.orb_small)
        form.addRow("Motion", self.motion)
        form.addRow("Answer to", self.answer_to)
        uses = {"rules": " Smart uses: built-in rules."}.get(judge, f" Smart uses: {judge}." if judge else "")
        form.addRow("", _hint("Smart also acts on speech that sounds like a request for this Mac. "
                              "Name only acts on speech that starts or ends with the name. "
                              "Everything acts on all speech." + uses))
        form.addRow("Name", self.name)
        form.addRow("", self.name_problem)
        form.addRow("Extra spellings", self.spellings)
        form.addRow("", self.spellings_problem)
        form.addRow("", _hint("Other ways the speech model writes the name, separated by commas."))
        form.addRow("", self.quiet_on_calls)
        form.addRow("Keep listening", self.keep_listening)
        form.addRow("", _hint("After a command, the next one needs no name for this long. It still has to "
                              "sound like one: other talk is dropped. \"That's all\" ends it."))
        form.addRow("Hold to talk", self.talk_key)
        form.addRow("", _hint("Hold the key, talk, let go. It listens even with the microphone off, "
                              "and needs no name."))

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.quit_requested = False
        self.quit_button = buttons.addButton("Quit Spelunking", QDialogButtonBox.ButtonRole.DestructiveRole)
        self.quit_button.clicked.connect(self._quit)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def _quit(self) -> None:
        self.quit_requested = True
        self.reject()

    def set_tier(self, tier: str) -> None:
        (self.tier_smart if tier == "smart" else self.tier_fast).setChecked(True)

    def set_speed(self, speed: str) -> None:
        index = self.speed.findData(speed)
        self.speed.setCurrentIndex(index if index >= 0 else 1)

    def _check_hotkey(self, text: str) -> None:
        self.hotkey_problem.setText(hotkey_error(text.strip()) or "")

    def _check_name(self, text: str) -> None:
        self.name_problem.setText(name_error(text) or "")

    def _check_spellings(self, text: str) -> None:
        """Name the spellings that will not count, so none is ignored without a word."""
        parts = [part.strip() for part in text.split(",") if part.strip()]
        refused = [part for part in parts if name_error(part)]
        self.spellings_problem.setText(
            f"Left out: {', '.join(refused)}. A spelling follows the same rules as the name." if refused else "")

    def result_config(self) -> Config:
        """The settings as edited. The config passed in is left untouched."""
        hotkey = self.hotkey.text().strip().lower().replace(" ", "")
        if hotkey_error(hotkey):
            hotkey = self._config.hotkey
        name = self._config.voice_name if name_error(self.name.text()) else normalize(self.name.text())
        return dataclasses.replace(
            self._config,
            custom_instructions=self.instructions.toPlainText().strip(),
            model_tier="smart" if self.tier_smart.isChecked() else "fast",
            mouse_speed=self.speed.currentData(),
            hotkey=hotkey,
            voice_on_start=self.voice.isChecked(),
            show_usage=self.usage.isChecked(),
            orb=self.orb.isChecked(),
            orb_motion=self.motion.currentData(),
            orb_small_when_idle=self.orb_small.isChecked(),
            voice_addressing=self.answer_to.currentData(),
            talk_key=self.talk_key.currentData(),
            keep_listening_s=self.keep_listening.currentData(),
            voice_name=name,
            voice_name_spellings=self.spellings.text().strip(),
            voice_quiet_on_calls=self.quiet_on_calls.isChecked(),
        )
