"""无头验证盟约快捷筛选和偏好干员联动。"""
from __future__ import annotations

import os
from pathlib import Path
from uuid import uuid4

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from weishu_app.domain.ban_rules import NON_BANNABLE_SUB
from weishu_app.infrastructure.game_catalog import Game
from weishu_app.infrastructure.paths import APP_DIR
from weishu_app.presentation.analysis_page import AnalysisPage
from weishu_app.presentation.preferences import OperatorPreferences, PreferenceDialog
from weishu_app.presentation.simulator_page import SimulatorPage


def test_bond_filters(game: Game, preferences: OperatorPreferences) -> None:
    page = SimulatorPage(game, preferences=preferences)
    page.resize(1100, 700)
    page.show()
    operator = next(op for op in game.operators.values() if op.main and op.sub)
    main, sub = operator.main[0], operator.sub[0]
    page.bonds.update_counts({main: 1, sub: 1})
    QApplication.processEvents()

    def double_click(name: str) -> None:
        row = page.bonds.rows[name]
        QTest.mouseDClick(row, Qt.LeftButton, pos=row.name.geometry().center())

    double_click(main)
    double_click(sub)
    assert page.cb_main.currentData() == main
    assert page.cb_sub.currentData() == sub
    visible = {card.op.charId for card in page.pool.cards.values() if not card.isHidden()}
    assert visible == {op.charId for op in game.operators.values()
                       if main in op.main and sub in op.sub}
    double_click(main)
    assert page.cb_main.currentData() is None and page.cb_sub.currentData() == sub
    page.bonds.update_counts({})
    reset = page.bonds.reset_buttons["副盟约"]
    assert reset.isVisible()
    QTest.mouseClick(reset, Qt.LeftButton)
    assert page.cb_sub.currentData() is None
    page.close()


def test_preferences(game: Game, preferences: OperatorPreferences) -> None:
    dual = next(op for op in game.operators.values() if len(op.main) == 2)
    single = next(op for op in game.operators.values() if op.main == [dual.main[0]])
    sub_only = next(op for op in game.operators.values()
                    if not op.main and op.sub and not set(op.sub) & NON_BANNABLE_SUB)
    # The current season's table must not drop a preference from an older roster.
    previous_season_id = "not-in-current-season"
    preferences.save({previous_season_id})
    page = AnalysisPage(game, preferences=preferences)
    page.bond_checks[dual.main[0]].setChecked(True)
    for sub in sub_only.sub:
        page.bond_checks[sub].setChecked(True)

    dialog = PreferenceDialog(game, preferences)
    for op in (dual, single, sub_only):
        row = dialog.operators.index(op)
        dialog.search.setText(op.name)
        assert not dialog.table.isRowHidden(row)
        dialog.table.item(row, 0).setCheckState(Qt.Checked)
    assert page.preferred_bans.count() == 0
    dialog.accept()
    assert OperatorPreferences(preferences.path).preferred_ids == {
        previous_season_id, dual.charId, single.charId, sub_only.charId,
    }

    def banned_preferences() -> set[str]:
        return {page.preferred_bans.item(i).text() for i in range(page.preferred_bans.count())}

    assert banned_preferences() == {single.name, sub_only.name}
    page.bond_checks[dual.main[1]].setChecked(True)
    assert banned_preferences() == {dual.name, single.name, sub_only.name}

    cancel = PreferenceDialog(game, preferences)
    cancel.only_preferred.setChecked(True)
    cancel.table.item(cancel.operators.index(single), 0).setCheckState(Qt.Unchecked)
    assert cancel.table.isRowHidden(cancel.operators.index(single))
    cancel.reject()
    assert single.charId in preferences.preferred_ids
    page.clear_bonds()
    assert page.preferred_bans.count() == 0


def main() -> None:
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    path = Path(APP_DIR) / "debug" / f"test-preferences-{uuid4().hex}.json"
    try:
        game = Game()
        preferences = OperatorPreferences(path)
        test_bond_filters(game, preferences)
        test_preferences(game, preferences)
    finally:
        path.unlink(missing_ok=True)
    print("盟约独立筛选和重置、偏好持久化及禁用联动通过")


if __name__ == "__main__":
    main()
