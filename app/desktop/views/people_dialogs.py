"""人际关系表弹窗组件（新增/编辑人物档案与互动记录弹窗）。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QSpinBox,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.core.models import Project
from app.memory.people_manager import (
    RELATIONSHIP_TYPE_LABELS,
    PersonRecord,
    RelationshipType,
)

INTERACTION_CHANNELS: tuple[str, ...] = (
    "线下见面",
    "一起吃饭 / 咖啡",
    "微信 / 聊天",
    "电话 / 语音",
    "开会 / 协作",
    "课程 / 实验",
    "邮件 / 其他",
)


class PersonEditorDialog(QDialog):
    """新增或编辑人物档案弹窗（3 个紧凑 Tab，仅姓名必填）。"""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        existing: PersonRecord | None = None,
        projects: list[Project] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"编辑人物档案 — {existing.name}" if existing else "记录新朋友 / 联系人")
        self.setMinimumWidth(560)
        self.setMinimumHeight(490)

        root = QVBoxLayout(self)
        tabs = QTabWidget()

        # Tab 1: 基本信息
        tab_basic = QWidget()
        f1 = QFormLayout(tab_basic)
        f1.setSpacing(10)

        self.inp_name = QLineEdit(existing.name if existing else "")
        self.inp_name.setPlaceholderText("必填，例如：张明")

        self.inp_nickname = QLineEdit(existing.nickname if existing else "")
        self.inp_nickname.setPlaceholderText("选填，称呼/外号，例如：明哥、老张")

        self.cmb_rel_type = QComboBox()
        for rt in RelationshipType:
            self.cmb_rel_type.addItem(RELATIONSHIP_TYPE_LABELS[rt.value], rt.value)
        if existing:
            idx = self.cmb_rel_type.findData(existing.relationship_type.value)
            if idx >= 0:
                self.cmb_rel_type.setCurrentIndex(idx)

        self.inp_relationship = QLineEdit(existing.relationship if existing else "")
        self.inp_relationship.setPlaceholderText("选填，具体关系，例如：项目搭档、指导老师")

        self.spin_closeness = QSpinBox()
        self.spin_closeness.setRange(1, 5)
        self.spin_closeness.setValue(existing.closeness if existing else 3)
        self.spin_closeness.setSuffix(" 级（1 泛泛之交 · 5 非常亲近）")

        self.inp_org = QLineEdit(existing.organization if existing else "")
        self.inp_org.setPlaceholderText("选填，学校/学院/公司/社团")

        self.inp_role = QLineEdit(existing.role if existing else "")
        self.inp_role.setPlaceholderText("选填，职位/身份/专业")

        self.inp_how_met = QLineEdit(existing.how_met if existing else "")
        self.inp_how_met.setPlaceholderText("选填，如何认识/初识场景")

        self.inp_first_met = QLineEdit(existing.first_met_date if existing else "")
        self.inp_first_met.setPlaceholderText("选填，YYYY-MM-DD")

        self.inp_birthday = QLineEdit(existing.birthday if existing else "")
        self.inp_birthday.setPlaceholderText("选填，例如：05-12 或 2004-05-12")

        self.inp_contact = QLineEdit(existing.contact_info if existing else "")
        self.inp_contact.setPlaceholderText("选填，微信备注 / 常驻城市（请勿填入密码或密钥）")

        f1.addRow("姓名*：", self.inp_name)
        f1.addRow("称呼 / 昵称：", self.inp_nickname)
        f1.addRow("关系圈子：", self.cmb_rel_type)
        f1.addRow("具体关系：", self.inp_relationship)
        f1.addRow("亲密度：", self.spin_closeness)
        f1.addRow("单位 / 学校：", self.inp_org)
        f1.addRow("角色 / 专业：", self.inp_role)
        f1.addRow("初识场景：", self.inp_how_met)
        f1.addRow("初识日期：", self.inp_first_met)
        f1.addRow("生日：", self.inp_birthday)
        f1.addRow("联系备注：", self.inp_contact)
        tabs.addTab(tab_basic, "基本信息")

        # Tab 2: 喜好与特点
        tab_traits = QWidget()
        f2 = QFormLayout(tab_traits)
        f2.setSpacing(10)

        self.inp_likes = QTextEdit(existing.likes if existing else "")
        self.inp_likes.setPlaceholderText("喜欢什么、兴趣爱好、饮品食物等。例如：喝无糖乌龙、摄影、科幻电影")
        self.inp_likes.setMinimumHeight(90)

        self.inp_dislikes = QTextEdit(existing.dislikes if existing else "")
        self.inp_dislikes.setPlaceholderText("雷区、忌讳、忌口等。例如：不吃香菜、讨厌临时改约")
        self.inp_dislikes.setMinimumHeight(80)

        self.inp_traits = QTextEdit(existing.traits if existing else "")
        self.inp_traits.setPlaceholderText("性格与个人特点。例如：慢热但靠谱、细节控、执行力强")
        self.inp_traits.setMinimumHeight(90)

        self.inp_tags = QLineEdit(", ".join(existing.tags) if existing else "")
        self.inp_tags.setPlaceholderText("标签（中英文逗号分隔），例如：靠谱, 摄影, 搭档")

        f2.addRow("喜欢什么：", self.inp_likes)
        f2.addRow("雷区 / 忌讳：", self.inp_dislikes)
        f2.addRow("性格与特点：", self.inp_traits)
        f2.addRow("标签：", self.inp_tags)
        tabs.addTab(tab_traits, "喜好与特点")

        # Tab 3: 工作偏好与关联
        tab_work = QWidget()
        f3 = QFormLayout(tab_work)
        f3.setSpacing(10)

        self.inp_work_pref = QTextEdit(existing.work_preferences if existing else "")
        self.inp_work_pref.setPlaceholderText("工作/合作偏好。例如：先说结论再展开、偏爱异步文字沟通")
        self.inp_work_pref.setMinimumHeight(90)

        self.inp_comm = QTextEdit(existing.communication_style if existing else "")
        self.inp_comm.setPlaceholderText("沟通风格与相处建议。例如：直来直去、晚上 10 点后不发工作消息")
        self.inp_comm.setMinimumHeight(80)

        self.inp_notes = QTextEdit(existing.notes if existing else "")
        self.inp_notes.setPlaceholderText("其他补充备注（重要约定、背景信息等）")
        self.inp_notes.setMinimumHeight(75)

        self.lst_projects = QListWidget()
        self.lst_projects.setMaximumHeight(120)
        selected_pids = set(existing.related_project_ids) if existing else set()
        for proj in projects or []:
            item = QListWidgetItem(proj.name)
            item.setData(Qt.ItemDataRole.UserRole, proj.id)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked if proj.id in selected_pids else Qt.CheckState.Unchecked
            )
            self.lst_projects.addItem(item)

        f3.addRow("工作 / 协作偏好：", self.inp_work_pref)
        f3.addRow("沟通与相处建议：", self.inp_comm)
        f3.addRow("补充备注：", self.inp_notes)
        f3.addRow("关联项目：", self.lst_projects)
        tabs.addTab(tab_work, "工作偏好与关联")

        root.addWidget(tabs, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("保存")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _on_accept(self) -> None:
        if not self.inp_name.text().strip():
            QMessageBox.warning(self, "缺少必填项", "请填写「姓名」。")
            return
        self.accept()

    def get_payload(self) -> dict[str, Any]:
        raw_tags = self.inp_tags.text().replace("，", ",")
        tags = [t.strip() for t in raw_tags.split(",") if t.strip()]
        project_ids: list[str] = []
        for i in range(self.lst_projects.count()):
            item = self.lst_projects.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                pid = item.data(Qt.ItemDataRole.UserRole)
                if pid:
                    project_ids.append(str(pid))
        return {
            "name": self.inp_name.text().strip(),
            "nickname": self.inp_nickname.text().strip(),
            "relationship_type": str(self.cmb_rel_type.currentData() or "other"),
            "relationship": self.inp_relationship.text().strip(),
            "closeness": int(self.spin_closeness.value()),
            "organization": self.inp_org.text().strip(),
            "role": self.inp_role.text().strip(),
            "how_met": self.inp_how_met.text().strip(),
            "first_met_date": self.inp_first_met.text().strip(),
            "birthday": self.inp_birthday.text().strip(),
            "contact_info": self.inp_contact.text().strip(),
            "likes": self.inp_likes.toPlainText().strip(),
            "dislikes": self.inp_dislikes.toPlainText().strip(),
            "traits": self.inp_traits.toPlainText().strip(),
            "work_preferences": self.inp_work_pref.toPlainText().strip(),
            "communication_style": self.inp_comm.toPlainText().strip(),
            "notes": self.inp_notes.toPlainText().strip(),
            "tags": tags,
            "related_project_ids": project_ids,
        }


class InteractionDialog(QDialog):
    """快速新增一条互动 / 见面记录弹窗。"""

    def __init__(self, person_name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"记一笔互动 — {person_name}")
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(10)

        self.inp_date = QLineEdit(datetime.now().strftime("%Y-%m-%d"))
        self.inp_date.setPlaceholderText("YYYY-MM-DD")

        self.cmb_channel = QComboBox()
        self.cmb_channel.setEditable(True)
        for ch in INTERACTION_CHANNELS:
            self.cmb_channel.addItem(ch)

        self.inp_summary = QTextEdit()
        self.inp_summary.setPlaceholderText("聊了什么、一起做了什么、新发现了哪些喜好或特点？")
        self.inp_summary.setMinimumHeight(100)

        self.inp_follow_up = QLineEdit()
        self.inp_follow_up.setPlaceholderText("选填，后续待办，例如：下周发模板 / 记得带咖啡")

        self.inp_mood = QLineEdit()
        self.inp_mood.setPlaceholderText("选填，例如：愉快、高效、有启发")

        form.addRow("日期：", self.inp_date)
        form.addRow("方式 / 场景：", self.cmb_channel)
        form.addRow("互动内容*：", self.inp_summary)
        form.addRow("后续待办：", self.inp_follow_up)
        form.addRow("氛围 / 感受：", self.inp_mood)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("记录")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _on_accept(self) -> None:
        if not self.inp_summary.toPlainText().strip():
            QMessageBox.warning(self, "缺少必填项", "请填写「互动内容」。")
            return
        self.accept()

    def get_payload(self) -> dict[str, str]:
        return {
            "interaction_date": self.inp_date.text().strip(),
            "channel": self.cmb_channel.currentText().strip() or "线下见面",
            "summary": self.inp_summary.toPlainText().strip(),
            "follow_up": self.inp_follow_up.text().strip(),
            "mood": self.inp_mood.text().strip(),
        }
