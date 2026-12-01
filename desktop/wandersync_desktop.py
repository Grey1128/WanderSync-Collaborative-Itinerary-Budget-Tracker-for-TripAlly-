"""WanderSync desktop client (PyQt6).

A deliberately lean second front end. It talks to the same REST API as the
PWA, which is the point: a new driving adapter needed zero backend changes.
Features: sign in, list trips, view live balances, record an expense
(equal split or personal), coach CSV export.

Run:  WANDERSYNC_API=http://localhost:8000 python wandersync_desktop.py
"""
from __future__ import annotations

import os
import sys
from typing import Any

import requests
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFileDialog,
                             QFormLayout, QHBoxLayout, QHeaderView, QLabel,
                             QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
                             QMessageBox, QPushButton, QSplitter, QTableWidget,
                             QTableWidgetItem, QVBoxLayout, QWidget)

API = os.getenv("WANDERSYNC_API", "http://localhost:8000")


class Client:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/") + "/api"
        self.s = requests.Session()
        self.user: dict[str, Any] = {}

    def _req(self, method: str, path: str, **kw: Any) -> Any:
        r = self.s.request(method, self.base + path, timeout=10, **kw)
        if not r.ok:
            try:
                msg = r.json().get("error", r.text)
            except ValueError:
                msg = r.text
            raise RuntimeError(msg)
        return r.json() if r.headers.get("Content-Type", "").startswith("application/json") \
            else r.content

    def login(self, email: str, password: str) -> None:
        d = self._req("POST", "/auth/login", json={"email": email, "password": password})
        self.s.headers["Authorization"] = f"Bearer {d['token']}"
        self.user = d["user"]

    def trips(self) -> list[dict[str, Any]]:
        if self.user.get("role") == "coach":
            return list(self._req("GET", "/coach/trips"))
        return list(self._req("GET", "/trips"))

    def trip(self, tid: str) -> dict[str, Any]:
        return dict(self._req("GET", f"/trips/{tid}"))

    def balance(self, tid: str) -> dict[str, Any]:
        return dict(self._req("GET", f"/trips/{tid}/balance"))

    def currencies(self) -> list[str]:
        return list(self._req("GET", "/currencies"))

    def add_expense(self, payload: dict[str, Any]) -> None:
        self._req("POST", "/expenses", json=payload)

    def report(self, tid: str, ccy: str) -> bytes:
        return bytes(self._req("GET", f"/coach/trips/{tid}/report",
                               params={"format": "csv", "currency": ccy}))


class LoginPage(QWidget):
    def __init__(self, on_login: Any) -> None:
        super().__init__()
        self.on_login = on_login
        self.email, self.pw = QLineEdit(), QLineEdit()
        self.pw.setEchoMode(QLineEdit.EchoMode.Password)
        self.server = QLineEdit(API)
        btn = QPushButton("Sign in")
        btn.clicked.connect(self.submit)
        self.pw.returnPressed.connect(self.submit)
        form = QFormLayout()
        form.addRow("Server", self.server)
        form.addRow("Email", self.email)
        form.addRow("Password", self.pw)
        form.addRow(btn)
        box = QVBoxLayout(self)
        title = QLabel("<h1>WanderSync</h1><p>Sign in to see your trips.</p>")
        box.addStretch()
        box.addWidget(title, alignment=Qt.AlignmentFlag.AlignHCenter)
        box.addLayout(form)
        box.addStretch()

    def submit(self) -> None:
        self.on_login(self.server.text(), self.email.text(), self.pw.text())


class TripPage(QWidget):
    def __init__(self, client: Client) -> None:
        super().__init__()
        self.c = client
        self.trip: dict[str, Any] | None = None
        self.list = QListWidget()
        self.list.currentItemChanged.connect(self.open_trip)
        self.header = QLabel("Select a trip")
        self.header.setWordWrap(True)
        self.bal = QTableWidget(0, 2)
        self.bal.setHorizontalHeaderLabels(["Traveller", "Balance"])
        self.bal.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.exp = QTableWidget(0, 3)
        self.exp.setHorizontalHeaderLabels(["Expense", "Amount", "In home currency"])
        self.exp.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)

        self.desc, self.amount, self.ccy = QLineEdit(), QLineEdit(), QComboBox()
        self.desc.setPlaceholderText("What was it?")
        self.amount.setPlaceholderText("Amount")
        self.personal = QCheckBox("Personal")
        add = QPushButton("Add (split equally)")
        add.clicked.connect(self.add_expense)
        self.export_ccy = QLineEdit("GBP")
        self.export_ccy.setMaxLength(3)
        self.export_ccy.setFixedWidth(60)
        export = QPushButton("Export CSV")
        export.clicked.connect(self.export)

        right = QVBoxLayout()
        right.addWidget(self.header)
        right.addWidget(QLabel("<b>Balances</b>"))
        right.addWidget(self.bal)
        right.addWidget(QLabel("<b>Expenses</b>"))
        right.addWidget(self.exp)
        self.add_row = QWidget()
        row = QHBoxLayout(self.add_row)
        for w in (self.desc, self.amount, self.ccy, self.personal, add):
            row.addWidget(w)
        self.export_row = QWidget()
        erow = QHBoxLayout(self.export_row)
        erow.addWidget(QLabel("Report currency"))
        erow.addWidget(self.export_ccy)
        erow.addWidget(export)
        erow.addStretch()
        right.addWidget(self.add_row)
        right.addWidget(self.export_row)
        rw = QWidget()
        rw.setLayout(right)
        split = QSplitter()
        split.addWidget(self.list)
        split.addWidget(rw)
        split.setSizes([220, 640])
        QVBoxLayout(self).addWidget(split)

    def load(self) -> None:
        coach = self.c.user.get("role") == "coach"
        self.add_row.setVisible(not coach)
        self.export_row.setVisible(coach)
        self.ccy.clear()
        self.ccy.addItems(self.c.currencies())
        self.list.clear()
        for t in self.c.trips():
            item = QListWidgetItem(t["name"])
            item.setData(Qt.ItemDataRole.UserRole, t["id"])
            self.list.addItem(item)

    def open_trip(self, item: QListWidgetItem | None) -> None:
        if item is None:
            return
        self.trip = self.c.trip(item.data(Qt.ItemDataRole.UserRole))
        self.refresh()

    def refresh(self) -> None:
        t = self.trip
        assert t is not None
        self.trip = t = self.c.trip(t["id"])
        names = {m["id"]: m["display_name"] for m in t["members"]}
        b = self.c.balance(t["id"])
        self.header.setText(f"<h2>{t['name']}</h2>{t['start_date']} to {t['end_date']} &nbsp; "
                            f"Spent {t['total_spent']} of {t['budget']} {t['base_currency']}")
        self.bal.setRowCount(0)
        for uid, v in b["balances"].items():
            r = self.bal.rowCount()
            self.bal.insertRow(r)
            self.bal.setItem(r, 0, QTableWidgetItem(names.get(uid, "?")))
            self.bal.setItem(r, 1, QTableWidgetItem(f"{v} {b['base_currency']}"))
        self.exp.setRowCount(0)
        for e in reversed(t["expenses"]):
            r = self.exp.rowCount()
            self.exp.insertRow(r)
            self.exp.setItem(r, 0, QTableWidgetItem(f"{e['description']} ({names.get(e['payer_id'], '?')})"))
            self.exp.setItem(r, 1, QTableWidgetItem(f"{e['amount']} {e['currency']}"))
            self.exp.setItem(r, 2, QTableWidgetItem(f"{e['amount_base']} {t['base_currency']}"))
        idx = self.ccy.findText(t["base_currency"])
        if idx >= 0 and not self.amount.text():
            self.ccy.setCurrentIndex(idx)

    def add_expense(self) -> None:
        if not self.trip:
            return
        try:
            self.c.add_expense({"trip_id": self.trip["id"], "description": self.desc.text(),
                                "amount": self.amount.text(), "currency": self.ccy.currentText(),
                                "personal": self.personal.isChecked()})
        except (RuntimeError, requests.RequestException) as exc:
            QMessageBox.warning(self, "Expense not saved", str(exc))
            return
        self.desc.clear()
        self.amount.clear()
        self.refresh()

    def export(self) -> None:
        if not self.trip:
            return
        ccy = self.export_ccy.text().upper()
        path, _ = QFileDialog.getSaveFileName(self, "Save report", f"{self.trip['name']}-{ccy}.csv",
                                              "CSV (*.csv)")
        if path:
            with open(path, "wb") as fh:
                fh.write(self.c.report(self.trip["id"], ccy))


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("WanderSync")
        self.resize(900, 600)
        self.setCentralWidget(LoginPage(self.login))

    def login(self, server: str, email: str, pw: str) -> None:
        client = Client(server)
        try:
            client.login(email, pw)
        except (RuntimeError, requests.RequestException) as exc:
            QMessageBox.warning(self, "Sign-in failed", str(exc))
            return
        page = TripPage(client)
        page.load()
        self.setCentralWidget(page)
        if page.list.count():
            page.list.setCurrentRow(0)


def main() -> int:
    app = QApplication(sys.argv)
    w = MainWindow()
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
