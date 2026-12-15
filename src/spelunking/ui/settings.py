"""The settings window."""

from __future__ import annotations

import dataclasses

from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QPlainTextEdit, QRadioButton, QVBoxLayout, QWidget,
)

from ..config import Config, hotkey_error

SPEEDS = (("slow", "Slow"), ("normal", "Normal"), ("fast", "Fast"), ("instant", "Instant"))


def _hint(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setStyleSheet("color: gray; font-size: 11px;")
    return label


class SettingsDialog(QDialog):
    def __init__(self, config: Config, parent: QWidget | None = None) -> None:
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

    def result_config(self) -> Config:
        """The settings as edited. The config passed in is left untouched."""
        hotkey = self.hotkey.text().strip().lower().replace(" ", "")
        if hotkey_error(hotkey):
            hotkey = self._config.hotkey
        return dataclasses.replace(
            self._config,
            custom_instructions=self.instructions.toPlainText().strip(),
            model_tier="smart" if self.tier_smart.isChecked() else "fast",
            mouse_speed=self.speed.currentData(),
            hotkey=hotkey,
            voice_on_start=self.voice.isChecked(),
            show_usage=self.usage.isChecked(),
        )
