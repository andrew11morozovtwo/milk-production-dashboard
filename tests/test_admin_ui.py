from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
from PySide6.QtWidgets import QDialog

from milk_dashboard.admin_service import AdminInspection
from milk_dashboard.auth import AuthService, InvalidSessionError, PasswordStore
from milk_dashboard.ui.admin_window import AdminWindow, PasswordDialog
from milk_dashboard.ui.main_window import configure_application


def _auth(tmp_path):
    store = PasswordStore(tmp_path / "password.json", iterations=1000)
    store.set_password("admin-secret")
    return AuthService(store)


def test_password_dialog_rejects_wrong_and_accepts_correct(qapp, tmp_path):
    configure_application(qapp)
    auth = _auth(tmp_path)
    dialog = PasswordDialog(auth)

    dialog.password_edit.setText("wrong")
    dialog._attempt_login()
    assert dialog.session_token is None
    assert not dialog.error_label.isHidden()

    dialog.password_edit.setText("admin-secret")
    dialog._attempt_login()
    assert dialog.session_token
    assert dialog.result() == QDialog.Accepted
    dialog.close()


def test_admin_logout_invalidates_session(qapp, tmp_path):
    configure_application(qapp)
    auth = _auth(tmp_path)
    token = auth.login("admin-secret")

    class FakeService:
        working_path = "disk:/file.xlsx"
        auth_service = auth

    window = AdminWindow(FakeService(), token)
    window._logout()
    with pytest.raises(InvalidSessionError):
        auth.require_session(token)
    window.close()


def test_cancel_does_not_start_publication(qapp, tmp_path):
    configure_application(qapp)
    auth = _auth(tmp_path)
    token = auth.login("admin-secret")

    class FakeService:
        working_path = "disk:/file.xlsx"
        auth_service = auth

        def __init__(self):
            self.publish_calls = 0

        def publish(self, *args, **kwargs):
            self.publish_calls += 1

    service = FakeService()
    window = AdminWindow(service, token)
    window._select_file(str(tmp_path / "new.xlsx"))
    window._cancel_selection()

    assert service.publish_calls == 0
    assert window.inspection is None
    assert window.selected_path is None
    window.close()


def test_warning_confirmation_controls_confirm_button(qapp, tmp_path, sample_dataset):
    configure_application(qapp)
    auth = _auth(tmp_path)
    token = auth.login("admin-secret")

    class FakeService:
        working_path = "disk:/file.xlsx"
        auth_service = auth

    window = AdminWindow(FakeService(), token)
    window.inspection = AdminInspection(
        local_path=Path("new.xlsx"),
        source_name="new.xlsx",
        dataset=sample_dataset,
        file_sha256="hash",
        file_size=100,
        warnings=("Предупреждение",),
        current_resource=None,
        inspected_at=datetime(2026, 11, 27),
    )
    window.warning_check.setVisible(True)
    window._update_confirm_state()
    assert not window.confirm_button.isEnabled()
    window.warning_check.setChecked(True)
    assert window.confirm_button.isEnabled()
    window.close()
