"""A Qt window with every role the matrix compares; renders itself to PNG.

Run as `fixture_qt.py 5|6 OUTPUT`.
"""

import json
import sys

if sys.argv[1] == "5":
    from PyQt5.QtCore import Qt, QTimer
    from PyQt5.QtGui import QPalette
    from PyQt5.QtWidgets import (
        QApplication,
        QFrame,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QListWidget,
        QMainWindow,
        QPushButton,
        QTextEdit,
        QToolBar,
        QVBoxLayout,
        QWidget,
    )
else:
    from PyQt6.QtCore import Qt, QTimer
    from PyQt6.QtGui import QPalette
    from PyQt6.QtWidgets import (
        QApplication,
        QFrame,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QListWidget,
        QMainWindow,
        QPushButton,
        QTextEdit,
        QToolBar,
        QVBoxLayout,
        QWidget,
    )

output = sys.argv[2]
application = QApplication([])
window = QMainWindow()
window.resize(640, 420)
toolbar = QToolBar("Main")
toolbar.addAction("Open")
toolbar.addAction("Save")
window.addToolBar(toolbar)
central = QWidget()
layout = QHBoxLayout(central)
sidebar = QListWidget()
sidebar.addItems(["Selected", "Places", "Recent"])
# KDE apps mark their navigation lists this way; the Qt style reads it as GTK reads
# `.navigation-sidebar`.
sidebar.setProperty("_kde_side_panel_view", True)
sidebar.setCurrentRow(0)
sidebar.setFixedWidth(170)
content = QVBoxLayout()
view = QTextEdit("Body text in a view")
view.setFixedHeight(90)
card = QFrame()
card.setFrameShape(QFrame.Shape.StyledPanel)
card.setFixedHeight(60)
QLabel("Card text", card).move(12, 20)
buttons = QHBoxLayout()
button = QPushButton("Button")
suggested = QPushButton("Suggested")
suggested.setDefault(True)
destructive = QPushButton("Delete")
for item in (button, suggested, destructive):
    buttons.addWidget(item)
buttons.addStretch()
entry = QLineEdit("Entry text")
link = QLabel('<a href="https://example.org">A link</a>')
dim = QLabel("Dim secondary text")
# Secondary text, as GTK's dim-label: KColorScheme hands ForegroundInactive to
# PlaceholderText. A disabled label has no contrast floor to measure.
dim.setForegroundRole(QPalette.ColorRole.PlaceholderText)
content.addWidget(view)
content.addWidget(card)
content.addLayout(buttons)
content.addWidget(entry)
content.addWidget(link)
content.addWidget(dim)
layout.addWidget(sidebar)
layout.addLayout(content)
window.setCentralWidget(central)
window.show()
button.setFocus(Qt.FocusReason.TabFocusReason)
roles = {
    "window": central,
    "headerbar": toolbar,
    "sidebar": sidebar.viewport(),
    "view": view.viewport(),
    "card": card,
    "button": button,
    "suggested": suggested,
    "destructive": destructive,
    "entry": entry,
    "link": link,
    "dim": dim,
}


def capture() -> None:
    window.grab().save(output)
    boxes = {}
    for name, widget in roles.items():
        top_left = widget.mapTo(window, widget.rect().topLeft())
        boxes[name] = [top_left.x(), top_left.y(), widget.width(), widget.height()]
    selected = sidebar.visualItemRect(sidebar.item(0))
    origin = sidebar.viewport().mapTo(window, selected.topLeft())
    boxes["selection"] = [origin.x(), origin.y(), selected.width(), selected.height()]
    with open(output + ".json", "w", encoding="utf-8") as stream:
        json.dump(boxes, stream)
    application.quit()


QTimer.singleShot(1200, capture)
application.exec()
