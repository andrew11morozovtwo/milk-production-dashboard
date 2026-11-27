from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from ..admin_service import AdminInspection, AdminService, PublishResult
from ..auth import AuthService
from ..formatting import format_date_range, format_datetime
from .admin_worker import AdminWorker


class DropArea(QLabel):
    file_dropped = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("DropArea")
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumHeight(90)
        self.setAcceptDrops(True)
        self.setText("Перетащите .xlsx сюда\nили выберите файл кнопкой")

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self._first_excel_path(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        path = self._first_excel_path(event)
        if path is not None:
            event.acceptProposedAction()
            self.file_dropped.emit(str(path))
        else:
            event.ignore()

    @staticmethod
    def _first_excel_path(event) -> Path | None:
        mime_data = event.mimeData()
        if not mime_data.hasUrls():
            return None
        for url in mime_data.urls():
            if url.isLocalFile():
                path = Path(url.toLocalFile())
                if path.suffix.lower() == ".xlsx" and path.is_file():
                    return path
        return None


class PasswordDialog(QDialog):
    def __init__(self, auth_service: AuthService, parent=None) -> None:
        super().__init__(parent)
        self.auth_service = auth_service
        self.session_token: str | None = None
        self.setWindowTitle("Вход в админку")
        self.setModal(True)
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(12)
        title = QLabel("Введите пароль администратора", self)
        title.setObjectName("SectionTitle")
        layout.addWidget(title)

        self.password_edit = QLineEdit(self)
        self.password_edit.setEchoMode(QLineEdit.Password)
        self.password_edit.setPlaceholderText("Пароль")
        self.password_edit.returnPressed.connect(self._attempt_login)
        layout.addWidget(self.password_edit)

        self.error_label = QLabel(self)
        self.error_label.setObjectName("ErrorText")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        layout.addWidget(self.error_label)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.login_button = QPushButton("Войти", self)
        self.login_button.setObjectName("PrimaryButton")
        self.login_button.clicked.connect(self._attempt_login)
        cancel_button = QPushButton("Отмена", self)
        cancel_button.clicked.connect(self.reject)
        buttons.addWidget(self.login_button)
        buttons.addWidget(cancel_button)
        layout.addLayout(buttons)

    def _attempt_login(self) -> None:
        from ..auth import (
            AuthLockedError,
            InvalidPasswordError,
            PasswordNotConfiguredError,
        )

        password = self.password_edit.text()
        if not password:
            self._show_error("Введите пароль.")
            return
        self.login_button.setEnabled(False)
        try:
            self.session_token = self.auth_service.login(password)
        except AuthLockedError as exc:
            self._show_error(str(exc))
            from PySide6.QtCore import QTimer

            QTimer.singleShot(int(exc.retry_after * 1000) + 50, self._unlock_login)
            return
        except InvalidPasswordError as exc:
            self.password_edit.clear()
            self._show_error(str(exc))
            self.login_button.setEnabled(True)
            return
        except PasswordNotConfiguredError as exc:
            self._show_error(
                f"{exc}\nВыполните: python -m milk_dashboard.admin_cli set"
            )
            self.login_button.setEnabled(True)
            return
        self.password_edit.clear()
        self.accept()

    def _unlock_login(self) -> None:
        self.login_button.setEnabled(True)
        self.password_edit.setFocus()

    def _show_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.show()


class AdminWindow(QDialog):
    busy_changed = Signal(bool)
    published = Signal()

    def __init__(
        self,
        service: AdminService,
        session_token: str,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.session_token = session_token
        self.inspection: AdminInspection | None = None
        self.selected_path: Path | None = None
        self._worker: AdminWorker | None = None
        self._busy = False
        self.setWindowTitle("Админка · Молочное производство")
        self.setModal(False)
        self.resize(820, 650)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        title = QLabel("Администрирование Excel", self)
        title.setObjectName("SectionTitle")
        layout.addWidget(title)
        self.source_label = QLabel(self)
        self.source_label.setObjectName("Subtitle")
        self.source_label.setWordWrap(True)
        self.source_label.setText(f"Рабочий файл: {service.working_path}")
        layout.addWidget(self.source_label)

        actions = QHBoxLayout()
        self.download_button = QPushButton("Скачать текущий Excel", self)
        self.download_button.clicked.connect(self._download_current)
        self.choose_button = QPushButton("Выбрать новый .xlsx", self)
        self.choose_button.clicked.connect(self._choose_file)
        self.logout_button = QPushButton("Выйти", self)
        self.logout_button.setObjectName("AdminButton")
        self.logout_button.clicked.connect(self._logout)
        actions.addWidget(self.download_button)
        actions.addWidget(self.choose_button)
        actions.addStretch(1)
        actions.addWidget(self.logout_button)
        layout.addLayout(actions)

        self.drop_area = DropArea(self)
        self.drop_area.file_dropped.connect(self._select_file)
        layout.addWidget(self.drop_area)

        self.file_label = QLabel("Файл не выбран", self)
        self.file_label.setObjectName("Subtitle")
        self.file_label.setWordWrap(True)
        layout.addWidget(self.file_label)

        self.preview = QPlainTextEdit(self)
        self.preview.setReadOnly(True)
        self.preview.setMinimumHeight(220)
        layout.addWidget(self.preview, 1)

        self.warning_check = QCheckBox(
            "Я подтверждаю предупреждения и разрешаю публикацию", self
        )
        self.warning_check.setVisible(False)
        self.warning_check.toggled.connect(self._update_confirm_state)
        layout.addWidget(self.warning_check)

        self.status_label = QLabel(self)
        self.status_label.setObjectName("Subtitle")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        bottom = QHBoxLayout()
        self.check_button = QPushButton("Проверить файл", self)
        self.check_button.clicked.connect(self._check_file)
        self.confirm_button = QPushButton("Подтвердить замену", self)
        self.confirm_button.setObjectName("PrimaryButton")
        self.confirm_button.clicked.connect(self._confirm_publish)
        self.cancel_button = QPushButton("Отмена", self)
        self.cancel_button.clicked.connect(self._cancel_selection)
        bottom.addWidget(self.check_button)
        bottom.addWidget(self.confirm_button)
        bottom.addStretch(1)
        bottom.addWidget(self.cancel_button)
        layout.addLayout(bottom)
        self._update_confirm_state()

    def _choose_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Выберите Excel",
            "",
            "Excel (*.xlsx)",
        )
        if path:
            self._select_file(path)

    def _select_file(self, path: str) -> None:
        self.selected_path = Path(path)
        self.inspection = None
        self.file_label.setText(f"Выбран файл: {self.selected_path.name}")
        self.preview.setPlainText("Нажмите «Проверить файл».")
        self.warning_check.setVisible(False)
        self.warning_check.setChecked(False)
        self.status_label.clear()
        self._update_confirm_state()

    def _check_file(self) -> None:
        if self.selected_path is None:
            self.status_label.setText("Сначала выберите .xlsx.")
            return
        self.inspection = None
        self._set_busy(True)
        self.status_label.setText("Проверяем файл…")
        self._start_worker("inspect", self.selected_path, self.session_token)

    def _on_inspect_success(self, inspection: AdminInspection) -> None:
        self.inspection = inspection
        dataset = inspection.dataset
        lines = [
            f"Исходное имя: {inspection.source_name}",
            f"Период: {format_date_range(dataset.period_start, dataset.period_end)}",
            f"Фермы: {', '.join(dataset.farms)}",
            f"Количество строк: {len(dataset.records)}",
            f"Размер: {inspection.file_size} байт",
        ]
        current = self.service.current_dataset_provider()
        if current is not None:
            lines.extend(
                [
                    "Текущий набор: "
                    + format_date_range(current.period_start, current.period_end),
                    f"Текущие фермы: {', '.join(current.farms)}",
                    f"Текущее количество строк: {len(current.records)}",
                ]
            )
        lines.append(
            "Текущий рабочий файл: не найден — будет первая публикация."
            if inspection.first_publication
            else "Текущий рабочий файл: "
            + format_datetime(inspection.current_resource.modified)
        )
        if inspection.warnings:
            lines.extend(["", "Предупреждения:"])
            lines.extend(f"• {warning}" for warning in inspection.warnings)
        else:
            lines.extend(["", "Предупреждений нет."])
        self.preview.setPlainText("\n".join(lines))
        self.warning_check.setVisible(bool(inspection.warnings))
        self.warning_check.setChecked(False)
        self.status_label.setText("Проверка завершена. Файл на Диск не загружался.")
        self._update_confirm_state()

    def _confirm_publish(self) -> None:
        inspection = self.inspection
        if inspection is None:
            self.status_label.setText("Сначала проверьте файл.")
            return
        if inspection.warnings and not self.warning_check.isChecked():
            self.status_label.setText("Подтвердите предупреждения перед публикацией.")
            return
        details = (
            "Будет выполнена первая публикация без архивирования."
            if inspection.first_publication
            else "Старый рабочий файл будет сохранён в архиве перед заменой."
        )
        answer = QMessageBox.question(
            self,
            "Подтверждение замены",
            f"{details}\n\nЗаменить рабочий Excel на Яндекс Диске?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            self.status_label.setText("Публикация отменена. На Диск ничего не загружено.")
            return
        self._set_busy(True)
        self.status_label.setText("Публикуем файл на Яндекс Диске…")
        self._start_worker(
            "publish",
            inspection,
            self.session_token,
            self.warning_check.isChecked(),
        )

    def _on_publish_success(self, result: PublishResult) -> None:
        archive = result.archive_path or "архивирование не требовалось"
        self.status_label.setText(
            f"Опубликовано. Архив: {archive}. Строк: {result.row_count}."
        )
        self.preview.appendPlainText(
            "\nНовый файл размещён на Яндекс Диске.\n"
            "Нажмите “Обновить данные”, чтобы загрузить его в дашборд."
        )
        self.inspection = None
        self._update_confirm_state()
        self.published.emit()
        QMessageBox.information(
            self,
            "Публикация завершена",
            "Новый файл размещён на Яндекс Диске.\n"
            "Нажмите “Обновить данные”, чтобы загрузить его в дашборд.",
        )

    def _download_current(self) -> None:
        destination, _ = QFileDialog.getSaveFileName(
            self,
            "Сохранить текущий Excel",
            "Молочное_производство.xlsx",
            "Excel (*.xlsx)",
        )
        if not destination:
            return
        self._set_busy(True)
        self.status_label.setText("Скачиваем текущий Excel…")
        self._start_worker("download", Path(destination), self.session_token)

    def _on_download_success(self, _resource) -> None:
        self.status_label.setText("Текущий Excel сохранён.")

    def _cancel_selection(self) -> None:
        self.selected_path = None
        self.inspection = None
        self.drop_area.setText("Перетащите .xlsx сюда\nили выберите файл кнопкой")
        self.file_label.setText("Файл не выбран")
        self.preview.clear()
        self.warning_check.setVisible(False)
        self.warning_check.setChecked(False)
        self.status_label.setText("Отменено. На Диск ничего не загружено.")
        self._update_confirm_state()

    def _logout(self) -> None:
        self.service.auth_service.logout()
        self.reject()

    def _start_worker(self, operation: str, *args) -> None:
        worker = AdminWorker(self.service, operation, *args, parent=self)
        worker.succeeded.connect(self._on_worker_success)
        worker.failed.connect(self._on_worker_failure)
        worker.finished.connect(self._on_worker_finished)
        self._worker = worker
        worker.start()

    def _on_worker_success(self, result) -> None:
        if isinstance(result, AdminInspection):
            self._on_inspect_success(result)
        elif isinstance(result, PublishResult):
            self._on_publish_success(result)
        else:
            self._on_download_success(result)

    def _on_worker_failure(self, message: str) -> None:
        self.status_label.setText("Операция не выполнена.")
        QMessageBox.critical(self, "Ошибка административной операции", message)

    def _on_worker_finished(self) -> None:
        self._set_busy(False)
        if self._worker is not None:
            self._worker.deleteLater()
            self._worker = None

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        for button in (
            self.download_button,
            self.choose_button,
            self.check_button,
            self.confirm_button,
            self.cancel_button,
            self.logout_button,
        ):
            button.setEnabled(not busy)
        self.drop_area.setEnabled(not busy)
        self.busy_changed.emit(busy)
        self._update_confirm_state()

    def _update_confirm_state(self) -> None:
        ready = self.inspection is not None and (
            not self.inspection.warnings or self.warning_check.isChecked()
        )
        self.confirm_button.setEnabled(ready and not self._busy)

    def closeEvent(self, event: QEvent) -> None:
        if self._worker is not None and self._worker.isRunning():
            event.ignore()
            return
        self.service.auth_service.logout()
        super().closeEvent(event)
