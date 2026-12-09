# -*- coding: utf-8 -*-
"""阵容卡片、攻略摘记和本地评分。"""
from __future__ import annotations

from collections import Counter

from PySide6.QtCore import Qt, QUrl, QUrlQuery
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QPushButton,
                               QInputDialog, QMessageBox, QScrollArea,
                               QVBoxLayout, QWidget)

from ..application.recommendations import Recommendation, recommend
from ..domain.models import GameData
from ..infrastructure.lineup_store import guide_sources, rate_lineup
from .style import TIER_COLOR
from .widgets.drawing import circle_pixmap


class RecommendPage(QWidget):
    def __init__(self, game: GameData, analysis_page=None, parent=None) -> None:
        super().__init__(parent)
        self.game = game
        self.analysis_page = analysis_page
        self.by_name = {op.name: op for op in game.operators.values()}
        self.avatars: dict[str, QPixmap] = {}

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 14)
        outer.setSpacing(10)
        head = QHBoxLayout()
        head.addWidget(self._text("阵容推荐", "#edf7ff", 20), 1)
        refresh = QPushButton("根据本局禁用刷新")
        refresh.clicked.connect(self.refresh)
        self.bond_filter = QComboBox()
        self.bond_filter.addItem("全部盟约", "")
        for bond in sorted((b for b in game.bonds if b.kind == "主盟约"),
                           key=lambda b: b.name):
            self.bond_filter.addItem(bond.name, bond.name)
        self.bond_filter.currentIndexChanged.connect(self.refresh)
        head.addWidget(self.bond_filter)
        head.addWidget(refresh)
        outer.addLayout(head)
        self.summary = self._text("")
        outer.addWidget(self.summary)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget(objectName="RecommendContent")
        content.setStyleSheet("#RecommendContent{background:#0b0f14;}")
        self.results = QVBoxLayout(content)
        self.results.setContentsMargins(2, 2, 8, 4)
        self.results.setSpacing(12)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)
        self.refresh()

    @staticmethod
    def _text(value: str, color: str = "#aebfcc", size: int = 12) -> QLabel:
        label = QLabel(value)
        label.setTextFormat(Qt.PlainText)
        label.setWordWrap(True)
        label.setStyleSheet(f"color:{color};font-size:{size}px;")
        return label

    def refresh(self) -> None:
        banned = self.analysis_page.banned_bonds() if self.analysis_page else set()
        self.summary.setText("本局禁用：" + ("、".join(sorted(banned)) if banned
                                            else "尚未选择，当前浏览阵容库"))
        while self.results.count():
            item = self.results.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        try:
            suggestions = recommend(self.game, banned)
            guides = guide_sources()
        except Exception as exc:
            self.results.addWidget(self._text(f"读取本地阵容库失败：{exc}"))
            self.results.addStretch(1)
            return
        want = self.bond_filter.currentData() or ""
        if want:
            suggestions = [plan for plan in suggestions
                           if want in (plan.required_bonds or []) + (plan.stacking_bonds or [])
                           + (plan.target_bonds or [])]
        title_text = "适用阵容" if banned else "完整阵容"
        self.results.addWidget(self._text(
            f"{title_text} · {want}" if want else title_text, "#c7e6ed", 15))
        if not suggestions:
            self.results.addWidget(self._text(
                f"阵容库里还没有以【{want}】为核心且通过校验的阵容。" if want
                else "暂无符合条件的完整阵容。"))
        for plan in suggestions:
            self._lineup_card(plan)
        if guides:
            self.results.addWidget(self._text("攻略参考 · 名单未完整", "#c7e6ed", 15))
            for guide in guides:
                self._guide_card(guide)
        self.results.addStretch(1)

    def _card(self, title: str, version: str, author: str, published: str,
              image: bytes | None) -> QVBoxLayout:
        card = QFrame(objectName="Card")
        shell = QVBoxLayout(card)
        shell.setContentsMargins(16, 13, 16, 14)
        shell.setSpacing(9)
        header = QHBoxLayout()
        header.addWidget(self._text(title, "#eef8ff", 17), 1)
        if version:
            badge = self._text(version, "#ffd795")
            badge.setStyleSheet("color:#ffd795;background:#392b1d;border-radius:5px;padding:4px 8px;")
            header.addWidget(badge, 0, Qt.AlignTop)
        shell.addLayout(header)
        if author or published:
            shell.addWidget(self._text(" · ".join(part for part in (author, (published or "")[:10]) if part)))
        body = QHBoxLayout()
        body.setSpacing(16)
        details = QVBoxLayout()
        details.setSpacing(7)
        body.addLayout(details, 1)
        if image:
            pixmap = QPixmap()
            if pixmap.loadFromData(image):
                media = QVBoxLayout()
                photo = QLabel()
                photo.setPixmap(pixmap.scaled(340, 194, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                media.addWidget(photo)
                enlarge = QPushButton("查看大图")
                enlarge.clicked.connect(lambda: self._open_preview(title, pixmap))
                media.addWidget(enlarge, 0, Qt.AlignRight)
                media.addStretch(1)
                body.addLayout(media)
        shell.addLayout(body)
        self.results.addWidget(card)
        return details

    def _open_preview(self, title: str, pixmap: QPixmap) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        layout = QVBoxLayout(dialog)
        label = QLabel()
        size = self.screen().availableGeometry().size()
        label.setPixmap(pixmap.scaled(int(size.width() * .85), int(size.height() * .8),
                                      Qt.KeepAspectRatio, Qt.SmoothTransformation))
        layout.addWidget(label)
        dialog.exec()

    def _operators(self, layout: QVBoxLayout, title: str, names: list[str]) -> None:
        if not names:
            return
        layout.addWidget(self._text(title, "#81dcca", 13))
        grid = QGridLayout()
        grid.setAlignment(Qt.AlignLeft)
        grid.setHorizontalSpacing(8)
        for i, name in enumerate(names):
            op = self.by_name.get(name)
            tile = QWidget()
            tile.setFixedWidth(70)
            col = QVBoxLayout(tile)
            col.setContentsMargins(0, 2, 0, 2)
            col.setSpacing(3)
            if op and op.avatar:
                if name not in self.avatars:
                    self.avatars[name] = circle_pixmap(op.avatar, 46, TIER_COLOR[op.tier])
                portrait = QLabel()
                portrait.setPixmap(self.avatars[name])
                col.addWidget(portrait, 0, Qt.AlignHCenter)
            name_label = self._text(name, "#e4edf5")
            name_label.setAlignment(Qt.AlignCenter)
            col.addWidget(name_label)
            grid.addWidget(tile, i // 6, i % 6, Qt.AlignTop)
        layout.addLayout(grid)

    @staticmethod
    def _link(text: str, url: str, stamp: float | None = None) -> QPushButton:
        link = QPushButton(text)
        target = QUrl(url)
        if stamp is not None:
            query = QUrlQuery(target)
            query.removeAllQueryItems("t")
            query.addQueryItem("t", str(max(0, int(stamp))))
            target.setQuery(query)
        link.setEnabled(target.isValid() and target.scheme() in ("http", "https"))
        link.clicked.connect(lambda _=False: QDesktopServices.openUrl(target))
        return link

    def _evidence(self, box: QVBoxLayout, url: str, entries: list[dict]) -> None:
        for evidence in entries:
            stamp = evidence.get("time")
            caption = evidence.get("text") or evidence.get("description")
            if not caption:
                continue
            label = {"frame": "画面", "speech": "口述", "comment": "评论", "description": "简介",
                     "title": "标题"}.get(evidence.get("source"), "来源")
            if isinstance(stamp, (int, float)):
                minutes, seconds = divmod(int(stamp), 60)
                label += f" {minutes}:{seconds:02d}"
            else:
                stamp = None
            row = QHBoxLayout()
            row.addWidget(self._link(label, evidence.get("url") or url, stamp), 0, Qt.AlignTop)
            row.addWidget(self._text(caption), 1)
            box.addLayout(row)

    def _lineup_card(self, plan: Recommendation) -> None:
        box = self._card(plan.lineup_name or plan.title, plan.version_label,
                         plan.source_author,
                         plan.source_published, plan.preview_jpeg)
        conditions = "前置 " + (" / ".join(plan.required_bonds or []) or "未注明")
        stacking = "主要叠层 " + (" / ".join(plan.stacking_bonds or []) or "未注明")
        box.addWidget(self._text(f"{conditions}    ·    {stacking}", "#facf89", 13))
        if plan.opening_strategy:
            box.addWidget(self._text("开局：" + plan.opening_strategy, "#9fdcb8", 12))
        stackers, finishers, supporters = plan.stackers or [], plan.finishers or [], plan.supporters or []
        core = [name for name in plan.core or [] if name not in stackers + finishers + supporters]
        if stackers or finishers or supporters:
            roles = QHBoxLayout()
            for label, names in (("叠层手段", stackers), ("输出候选", finishers), ("增益/辅助", supporters)):
                if names:
                    group = QVBoxLayout()
                    self._operators(group, label, names)
                    roles.addLayout(group)
            roles.addStretch(1)
            box.addLayout(roles)
        self._operators(box, "核心干员", core)
        featured = Counter(dict.fromkeys(stackers + finishers + supporters + core, 1))
        others = []
        for name in plan.operators:
            if featured[name]:
                featured[name] -= 1
            else:
                others.append(name)
        self._operators(box, "其余上场干员" if featured else "上场名单", others)
        for value in (("目标盟约：" + " / ".join(plan.target_bonds)) if plan.target_bonds else "",
                      ("装备：" + " / ".join(plan.equipment)) if plan.equipment else "",
                      ("替换：" + "，".join(plan.replacements)) if plan.replacements else "",
                      plan.notes):
            if value:
                box.addWidget(self._text(value))
        comments = [entry for entry in plan.source_notes or [] if entry.get("source") == "comment"]
        preferred = next((item for item in plan.evidence if item.get("source") == "frame"),
                         plan.evidence[0] if plan.evidence else None)
        if preferred:
            self._evidence(box, plan.video_url, [preferred])
        extra = [item for item in plan.evidence if item is not preferred] + comments[:2]
        if extra:
            detail = QPushButton("更多视频证据与评论")
            detail.setCheckable(True)
            entries = QWidget()
            entries.setVisible(False)
            lines = QVBoxLayout(entries)
            lines.setContentsMargins(0, 0, 0, 0)
            self._evidence(lines, plan.video_url, extra)
            detail.toggled.connect(entries.setVisible)
            detail.toggled.connect(lambda expanded: detail.setText(
                "收起视频证据与评论" if expanded else "更多视频证据与评论"))
            box.addWidget(detail, 0, Qt.AlignLeft)
            box.addWidget(entries)
        actions = QHBoxLayout()
        actions.addWidget(self._link("打开原视频", plan.video_url))
        rate = QPushButton("试用后评分")
        rate.clicked.connect(lambda: self._rate(plan.lineup_id))
        actions.addWidget(rate)
        actions.addWidget(self._text(f"{plan.rating_average:.1f}/5 · {plan.rating_count} 人"
                                     if plan.rating_count else "暂无评分"))
        actions.addStretch(1)
        box.addLayout(actions)

    def _guide_card(self, guide: dict) -> None:
        box = self._card(guide["title"], guide["version_label"], guide["uploader"],
                         guide["published_at"], guide["cover_jpeg"])
        for item in guide["research_notes"]:
            if item.get("operators"):
                self._operators(box, item.get("kind") or "涉及干员", item["operators"])
        self._evidence(box, guide["url"], guide["research_notes"][:4])
        if not guide["research_notes"] and guide["description"]:
            self._evidence(box, guide["url"], [
                {"source": "description", "text": guide["description"][:240]}
            ])
        box.addWidget(self._link("打开原视频", guide["url"]), 0, Qt.AlignLeft)

    def _rate(self, lineup_id: int) -> None:
        reviewer, ok = QInputDialog.getText(self, "阵容评分", "玩家标识（同一玩家再次评分会更新）：")
        if not ok or not reviewer.strip():
            return
        score, ok = QInputDialog.getInt(self, "阵容评分", "试用体验（1～5 分）：", 3, 1, 5)
        if not ok:
            return
        comment, _ = QInputDialog.getText(self, "阵容评分", "附加备注（可选）：")
        try:
            rate_lineup(lineup_id, reviewer, score, comment)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "评分失败", str(exc))
            return
        self.refresh()

