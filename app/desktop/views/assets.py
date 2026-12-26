"""3. 资产库视图（Asset Library，方案 B1 · 精简分级分类 + 真分页 + AI 引用）。

第一要义（先 AI，再我）：
- 顶部作用域分舱：默认聚焦「核心精选（curated）」，将低级大宗 PPT 模板库隔离至独立「PPT 索引库 · AI 复用」分舱，不淹没核心自建资产。
- 左侧 9 大中文业务分类树（带实时计数，含独立的「科研与论文图例」与 `.svg` 错标纠偏）。
- 动态二级细分标签条、智能快捷集合、真分页（每页 60 条，彻底解决 400 条硬截断）。
- 右侧 16:10 高 DPI 预览、版本历史、版本级验证证据、关联资产与「复制给 AI 引用」按钮。
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize, QStringListModel, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLayoutItem,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.classification.validation_manager import ValidationEvidenceType, ValidationOutcome
from app.core.facets import (
    FACET_LABELS,
    FACET_ORDER,
    TAG_CATEGORY_HINTS,
    TAG_CATEGORY_LABELS,
    TAG_CATEGORY_ORDER,
    TAG_QUICK_PRESETS,
    USER_RATING_DESCRIPTIONS,
    USER_RATING_LABELS,
    AssetScope,
    TagCategory,
    classify_asset_facet,
    format_categorized_tag,
    format_user_rating_badge,
    format_user_rating_stars,
    normalize_tag_category,
    user_rating_label,
)
from app.core.models import AssetTag, AssetType, ImportMode, ValidationStatus
from app.desktop.night_dialog import NightMessageBox as QMessageBox
from app.desktop.service_bridge import DesktopServiceBridge
from app.desktop.widgets import (
    ASSET_TYPE_LABELS,
    VALIDATION_STATUS_LABELS,
    AssetPreviewWidget,
    Badge,
    configure_table,
    format_size,
    notify,
    short_ts,
)

_VAL_TONES: dict[str, str] = {
    "verified": "success",
    "partially_verified": "info",
    "unverified": "warn",
    "candidate": "warn",
    "deprecated": "neutral",
    "rejected": "danger",
}

_RATING_TONES: dict[int, str] = {
    5: "success",
    4: "info",
    3: "neutral",
    2: "warn",
    1: "danger",
}

_RATING_TEXT_COLORS: dict[int, str] = {
    5: "#1E5E3E",
    4: "#2F4A8A",
    3: "#4A4640",
    2: "#9A6217",
    1: "#A4332C",
}

# 标签分类淡彩纸感配色（背景, 边框, 文字）
_TAG_CATEGORY_STYLES: dict[str, tuple[str, str, str]] = {
    TagCategory.PROJECT.value: ("#EAF0FA", "#C5D5EE", "#244270"),
    TagCategory.TYPE.value: ("#FAF2E4", "#E6D2AF", "#7F5113"),
    TagCategory.ISSUE.value: ("#FBECEB", "#EAC5C2", "#9A2F28"),
    TagCategory.SOLUTION.value: ("#E8F5EE", "#BDE0CC", "#1B5A3B"),
    TagCategory.TOPIC.value: ("#F2EEFA", "#D7CCE8", "#4F3978"),
    TagCategory.GENERAL.value: ("#F2F0EC", "#DDD8CE", "#4A4640"),
}

_PAGE_SIZE = 60


class _FlowLayout(QLayout):
    """轻量自动折行流式布局，用于自然排布资产分类标签芯片。"""

    def __init__(self, parent: QWidget | None = None, margin: int = 0, h_spacing: int = 6, v_spacing: int = 5) -> None:
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self._h_spacing = h_spacing
        self._v_spacing = v_spacing
        self.setContentsMargins(margin, margin, margin, margin)

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int) -> QLayoutItem | None:
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect: QRect, *, test_only: bool) -> int:
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x = eff.x()
        y = eff.y()
        line_h = 0
        for item in self._items:
            hint = item.sizeHint()
            next_x = x + hint.width() + self._h_spacing
            if next_x - self._h_spacing > eff.right() and line_h > 0:
                x = eff.x()
                y = y + line_h + self._v_spacing
                next_x = x + hint.width() + self._h_spacing
                line_h = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x = next_x
            line_h = max(line_h, hint.height())
        return y + line_h - rect.y() + m.bottom()


class _RecordValidationDialog(QDialog):
    def __init__(self, asset_name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"录入版本验证证据 — {asset_name}")
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.cmb_type = QComboBox()
        for vt in ValidationEvidenceType:
            self.cmb_type.addItem(vt.value, vt)

        self.cmb_result = QComboBox()
        self.cmb_result.addItem("通过 (passed)", ValidationOutcome.PASSED)
        self.cmb_result.addItem("部分通过 (partial)", ValidationOutcome.PARTIAL)
        self.cmb_result.addItem("失败 (failed)", ValidationOutcome.FAILED)

        self.inp_env = QLineEdit("Windows 11 / Python 3.12")
        self.inp_uri = QLineEdit()
        self.inp_uri.setPlaceholderText("可选：测试日志或输出截图路径")
        self.inp_details = QTextEdit()
        self.inp_details.setMaximumHeight(90)
        self.inp_details.setPlaceholderText("简述验证方法、结论与环境观察...")

        form.addRow("证据类型：", self.cmb_type)
        form.addRow("验证结论：", self.cmb_result)
        form.addRow("运行环境：", self.inp_env)
        form.addRow("证据链接：", self.inp_uri)
        form.addRow("详细说明：", self.inp_details)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class AssetsView(QWidget):
    def __init__(self, bridge: DesktopServiceBridge) -> None:
        super().__init__()
        self._bridge = bridge
        self._asset_ids: list[str] = []
        self._current_asset_id: str | None = None
        self._current_ai_ref: str = ""

        # 分级浏览状态：默认聚焦核心精选，每页 60 条
        self._current_scope: str = AssetScope.CURATED.value
        self._current_facet: str | None = None
        self._current_sub_tag: str | None = None
        self._min_reusability: float | None = None
        self._min_user_rating: int | None = None
        self._only_rated: bool = False
        self._unassigned_only: bool = False
        self._offset: int = 0
        self._total_count: int = 0
        self._selected_rating_value: int | None = None

        self._syncing_filters: bool = False
        self._sub_tag_buttons: list[QPushButton] = []
        self._setup_ui()

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 14)
        root.setSpacing(8)

        # 1. 作用域分舱（核心精选 / PPT 索引库 / 全部） + 常用智能集合
        scope_row = QHBoxLayout()
        scope_row.setSpacing(6)

        self._scope_group = QButtonGroup(self)
        self._scope_group.setExclusive(True)

        self.btn_scope_curated = QPushButton("核心精选")
        self.btn_scope_ppt = QPushButton("PPT 索引库 · AI 复用")
        self.btn_scope_all = QPushButton("全部")
        for idx, (btn, scope_val) in enumerate(
            [
                (self.btn_scope_curated, AssetScope.CURATED.value),
                (self.btn_scope_ppt, AssetScope.PPT_LIBRARY.value),
                (self.btn_scope_all, AssetScope.ALL.value),
            ]
        ):
            btn.setCheckable(True)
            btn.setProperty("chip", True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setProperty("scope_value", scope_val)
            if idx == 0:
                btn.setChecked(True)
            self._scope_group.addButton(btn, idx)
            scope_row.addWidget(btn)
        self._scope_group.idClicked.connect(self._on_scope_clicked)

        scope_row.addSpacing(12)

        self.btn_smart_preferred = QPushButton("4★+ 优选")
        self.btn_smart_rated = QPushButton("已评分")
        self.btn_smart_verified = QPushButton("高复用已验证")
        self.btn_smart_skills = QPushButton("自建 Skill")
        self.btn_smart_paper = QPushButton("科研图例")
        self.btn_smart_unassigned = QPushButton("待归属")
        self.btn_reset_filters = QPushButton("重置")
        for btn in (
            self.btn_smart_preferred,
            self.btn_smart_rated,
            self.btn_smart_verified,
            self.btn_smart_skills,
            self.btn_smart_paper,
            self.btn_smart_unassigned,
            self.btn_reset_filters,
        ):
            btn.setProperty("chip", True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            scope_row.addWidget(btn)

        self.btn_smart_preferred.clicked.connect(self._apply_smart_preferred)
        self.btn_smart_rated.clicked.connect(self._apply_smart_rated)
        self.btn_smart_verified.clicked.connect(self._apply_smart_verified)
        self.btn_smart_skills.clicked.connect(self._apply_smart_skills)
        self.btn_smart_paper.clicked.connect(self._apply_smart_paper)
        self.btn_smart_unassigned.clicked.connect(self._apply_smart_unassigned)
        self.btn_reset_filters.clicked.connect(self._reset_all_filters)

        scope_row.addStretch()
        self.lbl_count = QLabel("共 0 条资产")
        self.lbl_count.setObjectName("MutedText")
        scope_row.addWidget(self.lbl_count)
        root.addLayout(scope_row)

        # 2. 检索与下拉筛选栏（保留 cmb_type / cmb_status 向后兼容）
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("输入中文或英文关键词（如：海报、论文图例、SVG、3D，回车筛选）…")
        self.search_input.returnPressed.connect(self._reset_page_and_refresh)

        self.cmb_type = QComboBox()
        self.cmb_type.addItem("全部底层类型", None)
        for at in AssetType:
            self.cmb_type.addItem(ASSET_TYPE_LABELS.get(at.value, at.value), at)
        self.cmb_type.currentIndexChanged.connect(self._on_cmb_type_changed)

        self.cmb_status = QComboBox()
        self.cmb_status.addItem("全部状态", None)
        for st in ValidationStatus:
            self.cmb_status.addItem(VALIDATION_STATUS_LABELS.get(st.value, st.value), st)
        self.cmb_status.currentIndexChanged.connect(self._reset_page_and_refresh)

        self.cmb_sort = QComboBox()
        self.cmb_sort.addItem("最近更新", "updated")
        self.cmb_sort.addItem("我的评分优先", "rating")
        self.cmb_sort.addItem("复用分优先", "reusability")
        self.cmb_sort.addItem("已验证优先", "verified")
        self.cmb_sort.addItem("按名称", "name")
        self.cmb_sort.currentIndexChanged.connect(self._reset_page_and_refresh)

        btn_import = QPushButton("+ 导入本地资产")
        btn_import.setProperty("primary", True)
        btn_import.clicked.connect(self.open_import_dialog)

        bar.addWidget(self.search_input, 2)
        bar.addWidget(self.cmb_type)
        bar.addWidget(self.cmb_status)
        bar.addWidget(self.cmb_sort)
        bar.addWidget(btn_import)
        root.addLayout(bar)

        # 3. 动态二级细分标签条（随当前作用域与大类联动）
        sub_bar = QWidget()
        self._sub_tag_layout = QHBoxLayout(sub_bar)
        self._sub_tag_layout.setContentsMargins(0, 0, 0, 0)
        self._sub_tag_layout.setSpacing(6)
        self._lbl_sub_prefix = QLabel("细分标签：")
        self._lbl_sub_prefix.setObjectName("MutedText")
        self._sub_tag_layout.addWidget(self._lbl_sub_prefix)
        self._sub_tag_layout.addStretch()
        root.addWidget(sub_bar)

        # 4. 三栏主体：左（9 大业务分类） | 中（资产表 + 真分页） | 右（预览与详情）
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # 4a. 左侧 9 大中文业务分类栏
        facet_card = QFrame()
        facet_card.setObjectName("Card")
        facet_card.setMinimumWidth(168)
        facet_card.setMaximumWidth(220)
        f_layout = QVBoxLayout(facet_card)
        f_layout.setContentsMargins(8, 10, 8, 10)
        f_layout.setSpacing(6)

        lbl_facet_title = QLabel("业务大类")
        lbl_facet_title.setObjectName("SectionTitle")
        f_layout.addWidget(lbl_facet_title)

        self.facet_list = QListWidget()
        self.facet_list.setObjectName("FacetList")
        self.facet_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.facet_list.itemClicked.connect(self._on_facet_item_clicked)
        f_layout.addWidget(self.facet_list, 1)
        splitter.addWidget(facet_card)

        # 4b. 中栏表格 + 真分页条
        table_container = QWidget()
        t_layout = QVBoxLayout(table_container)
        t_layout.setContentsMargins(0, 0, 0, 0)
        t_layout.setSpacing(6)

        self.assets_table = QTableWidget()
        configure_table(self.assets_table, ["资产名称", "业务分类", "权重评分", "验证状态", "版本", "复用分"])
        self.assets_table.setColumnWidth(0, 172)
        self.assets_table.setColumnWidth(1, 108)
        self.assets_table.setColumnWidth(2, 82)
        self.assets_table.setColumnWidth(3, 72)
        self.assets_table.setColumnWidth(4, 42)
        self.assets_table.itemSelectionChanged.connect(self._on_select_asset)
        t_layout.addWidget(self.assets_table, 1)

        pager = QHBoxLayout()
        pager.setSpacing(8)
        self.btn_prev_page = QPushButton("上一页")
        self.btn_prev_page.clicked.connect(self._prev_page)
        self.lbl_page_info = QLabel("第 1 / 1 页 · 共 0 条")
        self.lbl_page_info.setObjectName("MutedText")
        self.btn_next_page = QPushButton("下一页")
        self.btn_next_page.clicked.connect(self._next_page)

        pager.addWidget(self.btn_prev_page)
        pager.addStretch()
        pager.addWidget(self.lbl_page_info)
        pager.addStretch()
        pager.addWidget(self.btn_next_page)
        t_layout.addLayout(pager)
        splitter.addWidget(table_container)

        # 4c. 右侧预览与详情面板
        right_card = QFrame()
        right_card.setObjectName("Card")
        r_layout = QVBoxLayout(right_card)
        r_layout.setContentsMargins(16, 14, 16, 14)
        r_layout.setSpacing(10)

        self.preview = AssetPreviewWidget()
        r_layout.addWidget(self.preview)

        header_row = QHBoxLayout()
        header_row.setSpacing(8)
        name_col = QVBoxLayout()
        name_col.setContentsMargins(0, 0, 0, 0)
        name_col.setSpacing(2)
        self.lbl_asset_name = QLabel("请选择左侧资产查看详情")
        self.lbl_asset_name.setObjectName("DetailTitle")
        self.lbl_asset_name.setWordWrap(True)
        self.lbl_asset_meta = QLabel("")
        self.lbl_asset_meta.setObjectName("MutedText")
        name_col.addWidget(self.lbl_asset_name)
        name_col.addWidget(self.lbl_asset_meta)

        self.badge_rating = Badge("", "neutral", right_card)
        self.badge_rating.setVisible(False)

        self.badge_status = Badge("", "neutral", right_card)
        self.badge_status.setVisible(False)

        self.btn_copy_ai_ref = QPushButton("复制给 AI")
        self.btn_copy_ai_ref.setEnabled(False)
        self.btn_copy_ai_ref.setToolTip("复制精简引用标签，粘贴给 AI 即可精准定位该资产")
        self.btn_copy_ai_ref.clicked.connect(self._copy_ai_reference)

        self.btn_validate = QPushButton("录入验证")
        self.btn_validate.setEnabled(False)
        self.btn_validate.clicked.connect(self._record_validation_action)

        header_row.addLayout(name_col, 1)
        header_row.addWidget(self.badge_rating, 0, Qt.AlignmentFlag.AlignVCenter)
        header_row.addWidget(self.badge_status, 0, Qt.AlignmentFlag.AlignVCenter)
        header_row.addWidget(self.btn_copy_ai_ref)
        header_row.addWidget(self.btn_validate)
        r_layout.addLayout(header_row)

        self.detail_tabs = QTabWidget()

        overview_tab = QWidget()
        ov_layout = QVBoxLayout(overview_tab)
        ov_layout.setContentsMargins(0, 6, 0, 0)
        ov_layout.setSpacing(8)

        # 内联「我的权重评分与态度评语」面板（选中资产即可直接打分与表态）
        rating_box = QFrame()
        rating_box.setObjectName("SubCard")
        rb_layout = QVBoxLayout(rating_box)
        rb_layout.setContentsMargins(10, 8, 10, 8)
        rb_layout.setSpacing(6)

        rb_top = QHBoxLayout()
        rb_top.setSpacing(5)
        lbl_rb = QLabel("我的态度权重：")
        lbl_rb.setObjectName("StrongText")
        rb_top.addWidget(lbl_rb)

        self._rating_group = QButtonGroup(self)
        self._rating_group.setExclusive(True)
        self._rating_buttons: dict[int | None, QPushButton] = {}
        rating_choices: list[tuple[int | None, str, str]] = [
            (None, "未评", "清除权重评分，回归中性"),
            (1, "1★ 避雷", f"1★ {USER_RATING_LABELS[1]}：{USER_RATING_DESCRIPTIONS[1]}"),
            (2, "2★ 慎用", f"2★ {USER_RATING_LABELS[2]}：{USER_RATING_DESCRIPTIONS[2]}"),
            (3, "3★ 可用", f"3★ {USER_RATING_LABELS[3]}：{USER_RATING_DESCRIPTIONS[3]}"),
            (4, "4★ 推荐", f"4★ {USER_RATING_LABELS[4]}：{USER_RATING_DESCRIPTIONS[4]}"),
            (5, "5★ 主力", f"5★ {USER_RATING_LABELS[5]}：{USER_RATING_DESCRIPTIONS[5]}"),
        ]
        for idx, (val, label, tip) in enumerate(rating_choices):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setProperty("chip", True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(tip)
            btn.setEnabled(False)
            if val is None:
                btn.setChecked(True)
            self._rating_group.addButton(btn, idx)
            self._rating_buttons[val] = btn
            rb_top.addWidget(btn)
        self._rating_group.idClicked.connect(self._on_rating_button_clicked)
        rb_top.addStretch()
        rb_layout.addLayout(rb_top)

        rb_note_row = QHBoxLayout()
        rb_note_row.setSpacing(6)
        self.inp_attitude_note = QLineEdit()
        self.inp_attitude_note.setPlaceholderText(
            "写一句你对这个文件的态度（如：主力首选直接复用 / 配色太土仅参考布局 / 已过时避雷）…"
        )
        self.inp_attitude_note.setEnabled(False)
        self.inp_attitude_note.returnPressed.connect(self._save_rating_action)

        self.btn_save_rating = QPushButton("保存态度")
        self.btn_save_rating.setProperty("primary", True)
        self.btn_save_rating.setEnabled(False)
        self.btn_save_rating.clicked.connect(self._save_rating_action)

        self.btn_clear_rating = QPushButton("清空")
        self.btn_clear_rating.setEnabled(False)
        self.btn_clear_rating.clicked.connect(self._clear_rating_action)

        rb_note_row.addWidget(self.inp_attitude_note, 1)
        rb_note_row.addWidget(self.btn_save_rating)
        rb_note_row.addWidget(self.btn_clear_rating)
        rb_layout.addLayout(rb_note_row)

        ov_layout.addWidget(rating_box)

        # 内联「标签分类」编辑卡（支持按项目/类型/问题/解法/主题/通用手动贴标、点×删除与一键筛选）
        tag_box = QFrame()
        tag_box.setObjectName("SubCard")
        tb_layout = QVBoxLayout(tag_box)
        tb_layout.setContentsMargins(10, 8, 10, 8)
        tb_layout.setSpacing(6)

        tb_head = QHBoxLayout()
        tb_head.setSpacing(6)
        lbl_tb = QLabel("标签分类：")
        lbl_tb.setObjectName("StrongText")
        self.lbl_tag_summary = QLabel("（未贴标签）")
        self.lbl_tag_summary.setObjectName("MutedText")
        tb_head.addWidget(lbl_tb)
        tb_head.addWidget(self.lbl_tag_summary, 1)
        tb_layout.addLayout(tb_head)

        self._tag_chips_host = QWidget()
        self._tag_chips_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self._tag_chips_layout = _FlowLayout(self._tag_chips_host, margin=0, h_spacing=6, v_spacing=5)
        tb_layout.addWidget(self._tag_chips_host)

        tb_add_row = QHBoxLayout()
        tb_add_row.setSpacing(6)
        self.cmb_tag_category = QComboBox()
        for cat in TAG_CATEGORY_ORDER:
            self.cmb_tag_category.addItem(TAG_CATEGORY_LABELS[cat.value], cat.value)
        self.cmb_tag_category.setToolTip(
            "选择标签所属分类维度（也可直接在输入框打 `项目:xxx`、`问题:xxx`、`解法:xxx` 自动识别）"
        )
        self.cmb_tag_category.setEnabled(False)

        self.inp_new_tag = QLineEdit()
        self.inp_new_tag.setPlaceholderText(
            "输入标签（逗号分隔可多贴，支持 `项目:名, 类型:bug, 问题:名, 解法:名`，回车贴上）…"
        )
        self.inp_new_tag.setEnabled(False)
        self.inp_new_tag.returnPressed.connect(self._add_tags_action)

        self._tag_completer_model = QStringListModel(self)
        self._tag_completer = QCompleter(self._tag_completer_model, self)
        self._tag_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._tag_completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.inp_new_tag.setCompleter(self._tag_completer)

        self.btn_add_tag = QPushButton("+ 贴标签")
        self.btn_add_tag.setProperty("primary", True)
        self.btn_add_tag.setEnabled(False)
        self.btn_add_tag.clicked.connect(self._add_tags_action)

        tb_add_row.addWidget(self.cmb_tag_category)
        tb_add_row.addWidget(self.inp_new_tag, 1)
        tb_add_row.addWidget(self.btn_add_tag)
        tb_layout.addLayout(tb_add_row)

        quick_row = QHBoxLayout()
        quick_row.setSpacing(5)
        lbl_q = QLabel("快捷贴标：")
        lbl_q.setObjectName("MutedText")
        quick_row.addWidget(lbl_q)
        self._quick_tag_buttons: list[QPushButton] = []
        for preset_tag, preset_cat in TAG_QUICK_PRESETS:
            qbtn = QPushButton(f"+ {preset_tag}")
            qbtn.setProperty("chip", True)
            qbtn.setCursor(Qt.CursorShape.PointingHandCursor)
            qbtn.setToolTip(f"一键贴上「{TAG_CATEGORY_LABELS.get(preset_cat, preset_cat)}:{preset_tag}」")
            qbtn.setEnabled(False)
            qbtn.clicked.connect(
                lambda _checked=False, t=preset_tag, c=preset_cat: self._quick_add_tag(t, c)
            )
            self._quick_tag_buttons.append(qbtn)
            quick_row.addWidget(qbtn)
        quick_row.addStretch()
        tb_layout.addLayout(quick_row)

        ov_layout.addWidget(tag_box)

        self.txt_overview = QTextEdit()
        self.txt_overview.setReadOnly(True)
        ov_layout.addWidget(self.txt_overview, 1)
        self.detail_tabs.addTab(overview_tab, "概览与说明")

        self.versions_table = QTableWidget()
        configure_table(self.versions_table, ["版本", "文件大小", "SHA-256 摘要", "变更说明", "创建时间"])
        self.versions_table.setColumnWidth(0, 55)
        self.versions_table.setColumnWidth(1, 80)
        self.versions_table.setColumnWidth(2, 140)
        self.detail_tabs.addTab(self.versions_table, "版本历史")

        self.validations_table = QTableWidget()
        configure_table(self.validations_table, ["证据类型", "结论", "运行环境", "说明", "时间"])
        self.validations_table.setColumnWidth(0, 120)
        self.validations_table.setColumnWidth(1, 70)
        self.detail_tabs.addTab(self.validations_table, "验证记录")

        self.related_table = QTableWidget()
        configure_table(self.related_table, ["关联资产名称", "类型", "关系", "方向"])
        self.related_table.setColumnWidth(0, 210)
        self.detail_tabs.addTab(self.related_table, "关联资产")

        r_layout.addWidget(self.detail_tabs, 1)
        splitter.addWidget(right_card)
        splitter.setSizes([188, 490, 520])
        root.addWidget(splitter, 1)

    # ------------------------------------------------------------------
    # 筛选与分页事件
    # ------------------------------------------------------------------
    def _reset_page_and_refresh(self) -> None:
        if self._syncing_filters:
            return
        self._offset = 0
        self.refresh_data()

    def _on_scope_clicked(self, idx: int) -> None:
        if self._syncing_filters:
            return
        btn = self._scope_group.button(idx)
        if btn is None:
            return
        self._current_scope = str(btn.property("scope_value") or AssetScope.CURATED.value)
        self._current_sub_tag = None
        self._offset = 0
        self.refresh_data()

    def _on_cmb_type_changed(self) -> None:
        if self._syncing_filters:
            return
        # 底层 AssetType 筛选变化时自动解除冲突大类
        self._current_facet = None
        self._current_sub_tag = None
        self._offset = 0
        self.refresh_data()

    def _on_facet_item_clicked(self, item: QListWidgetItem) -> None:
        if self._syncing_filters:
            return
        selected_facet = item.data(Qt.ItemDataRole.UserRole)
        self._current_facet = selected_facet if selected_facet else None
        self._current_sub_tag = None
        self._offset = 0
        self.refresh_data()

    def _on_sub_tag_clicked(self, tag_name: str) -> None:
        if self._current_sub_tag == tag_name:
            self._current_sub_tag = None
        else:
            self._current_sub_tag = tag_name
        self._offset = 0
        self.refresh_data()

    def _apply_smart_preferred(self) -> None:
        self._reset_all_filters(refresh=False)
        self._syncing_filters = True
        try:
            self._min_user_rating = 4
            self._only_rated = True
            for i in range(self.cmb_sort.count()):
                if self.cmb_sort.itemData(i) == "rating":
                    self.cmb_sort.setCurrentIndex(i)
                    break
        finally:
            self._syncing_filters = False
        self.refresh_data()

    def _apply_smart_rated(self) -> None:
        self._reset_all_filters(refresh=False)
        self._syncing_filters = True
        try:
            self._only_rated = True
            for i in range(self.cmb_sort.count()):
                if self.cmb_sort.itemData(i) == "rating":
                    self.cmb_sort.setCurrentIndex(i)
                    break
        finally:
            self._syncing_filters = False
        self.refresh_data()

    def _apply_smart_verified(self) -> None:
        self._syncing_filters = True
        try:
            self._current_scope = AssetScope.CURATED.value
            self.btn_scope_curated.setChecked(True)
            self._current_facet = None
            self._current_sub_tag = None
            self._unassigned_only = False
            self._min_user_rating = None
            self._only_rated = False
            self._min_reusability = 80.0
            for i in range(self.cmb_status.count()):
                if self.cmb_status.itemData(i) == ValidationStatus.VERIFIED:
                    self.cmb_status.setCurrentIndex(i)
                    break
            for i in range(self.cmb_sort.count()):
                if self.cmb_sort.itemData(i) == "reusability":
                    self.cmb_sort.setCurrentIndex(i)
                    break
        finally:
            self._syncing_filters = False
        self._offset = 0
        self.refresh_data()

    def _apply_smart_skills(self) -> None:
        self._reset_all_filters(refresh=False)
        self._current_facet = "skill_code"
        self.refresh_data()

    def _apply_smart_paper(self) -> None:
        self._reset_all_filters(refresh=False)
        self._current_facet = "paper_chart"
        self.refresh_data()

    def _apply_smart_unassigned(self) -> None:
        self._reset_all_filters(refresh=False)
        self._unassigned_only = True
        self.refresh_data()

    def _reset_all_filters(self, *, refresh: bool = True) -> None:
        self._syncing_filters = True
        try:
            self._current_scope = AssetScope.CURATED.value
            self.btn_scope_curated.setChecked(True)
            self._current_facet = None
            self._current_sub_tag = None
            self._min_reusability = None
            self._min_user_rating = None
            self._only_rated = False
            self._unassigned_only = False
            self._offset = 0
            self.search_input.clear()
            self.cmb_type.setCurrentIndex(0)
            self.cmb_status.setCurrentIndex(0)
            self.cmb_sort.setCurrentIndex(0)
        finally:
            self._syncing_filters = False
        if refresh:
            self.refresh_data()

    def _prev_page(self) -> None:
        if self._offset <= 0:
            return
        self._offset = max(0, self._offset - _PAGE_SIZE)
        self.refresh_data()

    def _next_page(self) -> None:
        if self._offset + _PAGE_SIZE >= self._total_count:
            return
        self._offset += _PAGE_SIZE
        self.refresh_data()

    def open_import_dialog(self) -> None:
        self._import_file_action()

    def filter_unverified(self) -> None:
        """一键切换至未验证资产视图（供仪表盘覆盖率条跳转）。"""
        for i in range(self.cmb_status.count()):
            if self.cmb_status.itemData(i) == ValidationStatus.UNVERIFIED:
                self.cmb_status.setCurrentIndex(i)
                return
        self.refresh_data()

    def select_asset_by_id(self, asset_id: str, *, force_reload: bool = False) -> None:
        if asset_id in self._asset_ids:
            idx = self._asset_ids.index(asset_id)
            self.assets_table.selectRow(idx)
            if force_reload:
                self._load_asset_detail(asset_id)
            return
        self._load_asset_detail(asset_id)

    # ------------------------------------------------------------------
    # 数据刷新与渲染
    # ------------------------------------------------------------------
    def _rebuild_facet_list(self, facet_counts: dict[str, int]) -> None:
        self._syncing_filters = True
        try:
            self.facet_list.clear()
            total_in_scope = sum(facet_counts.values())
            all_item = QListWidgetItem(f"全部大类 ({total_in_scope})")
            all_item.setData(Qt.ItemDataRole.UserRole, None)
            self.facet_list.addItem(all_item)
            selected_row = 0

            row_idx = 1
            for f in FACET_ORDER:
                cnt = facet_counts.get(f.value, 0)
                label = FACET_LABELS.get(f.value, f.value)
                item = QListWidgetItem(f"{label} ({cnt})")
                item.setData(Qt.ItemDataRole.UserRole, f.value)
                self.facet_list.addItem(item)
                if self._current_facet == f.value:
                    selected_row = row_idx
                row_idx += 1

            self.facet_list.setCurrentRow(selected_row)
        finally:
            self._syncing_filters = False

    def _rebuild_sub_tags(self, sub_tags: list[dict]) -> None:
        for btn in self._sub_tag_buttons:
            self._sub_tag_layout.removeWidget(btn)
            btn.deleteLater()
        self._sub_tag_buttons.clear()

        # 移除末尾 stretch 再重建
        while self._sub_tag_layout.count() > 1:
            it = self._sub_tag_layout.takeAt(1)
            if it and it.widget():
                it.widget().deleteLater()

        if not sub_tags:
            empty_lbl = QLabel("当前分类暂无细分标签")
            empty_lbl.setObjectName("MutedText")
            self._sub_tag_layout.addWidget(empty_lbl)
            self._sub_tag_layout.addStretch()
            return

        for entry in sub_tags[:10]:
            tag_name = str(entry.get("tag", ""))
            cnt = int(entry.get("count", 0))
            if not tag_name:
                continue
            btn = QPushButton(f"{tag_name} ({cnt})")
            btn.setCheckable(True)
            btn.setProperty("chip", True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setChecked(self._current_sub_tag == tag_name)
            btn.clicked.connect(lambda _checked=False, t=tag_name: self._on_sub_tag_clicked(t))
            self._sub_tag_buttons.append(btn)
            self._sub_tag_layout.addWidget(btn)

        self._sub_tag_layout.addStretch()

    def refresh_data(self) -> None:
        page = self._bridge.browse_assets(
            query=self.search_input.text(),
            scope=self._current_scope,
            facet=self._current_facet,
            asset_type=self.cmb_type.currentData(),
            validation_status=self.cmb_status.currentData(),
            tag=self._current_sub_tag,
            min_reusability_score=self._min_reusability,
            min_user_rating=self._min_user_rating,
            only_rated=self._only_rated,
            unassigned_only=self._unassigned_only,
            sort_by=str(self.cmb_sort.currentData() or "updated"),
            limit=_PAGE_SIZE,
            offset=self._offset,
        )

        # 更新顶部作用域计数
        sc = page.scope_counts
        self.btn_scope_curated.setText(f"核心精选 ({sc.get('curated', 0)})")
        self.btn_scope_ppt.setText(f"PPT 索引库 · AI 复用 ({sc.get('ppt_library', 0)})")
        self.btn_scope_all.setText(f"全部 ({sc.get('all', 0)})")

        self._rebuild_facet_list(page.facet_counts)
        self._rebuild_sub_tags(page.sub_tags)
        self._refresh_tag_completer()

        self._total_count = page.total_count
        self._asset_ids = [a.id for a in page.items]

        total_pages = max(1, (self._total_count + _PAGE_SIZE - 1) // _PAGE_SIZE)
        cur_page = min(total_pages, (self._offset // _PAGE_SIZE) + 1)
        self.lbl_count.setText(f"命中 {self._total_count} 条")
        self.lbl_page_info.setText(f"第 {cur_page} / {total_pages} 页 · 共 {self._total_count} 条")
        self.btn_prev_page.setEnabled(self._offset > 0)
        self.btn_next_page.setEnabled((self._offset + len(page.items)) < self._total_count)

        self.assets_table.setRowCount(len(page.items))
        for r, a in enumerate(page.items):
            tag_names = [t.tag for t in a.tags]
            facet = classify_asset_facet(a.asset_type, a.name, a.source_location, tag_names)
            facet_lbl = FACET_LABELS.get(facet.value, facet.value)

            self.assets_table.setItem(r, 0, QTableWidgetItem(a.name))
            self.assets_table.setItem(r, 1, QTableWidgetItem(facet_lbl))

            rating_item = QTableWidgetItem(format_user_rating_badge(a.user_rating))
            if a.user_rating is not None and a.user_rating in _RATING_TEXT_COLORS:
                rating_item.setForeground(QColor(_RATING_TEXT_COLORS[a.user_rating]))
            if a.user_attitude_note:
                rating_item.setToolTip(f"态度评语：{a.user_attitude_note}")
            self.assets_table.setItem(r, 2, rating_item)

            self.assets_table.setItem(
                r,
                3,
                QTableWidgetItem(
                    VALIDATION_STATUS_LABELS.get(a.validation_status.value, a.validation_status.value)
                ),
            )
            self.assets_table.setItem(r, 4, QTableWidgetItem(f"v{a.current_version}"))
            self.assets_table.setItem(r, 5, QTableWidgetItem(f"{a.reusability_score:.0f}"))

        if page.items:
            self.assets_table.selectRow(0)
            if self._current_asset_id != self._asset_ids[0]:
                self._load_asset_detail(self._asset_ids[0])
        else:
            self._current_asset_id = None
            self._current_ai_ref = ""
            self.btn_validate.setEnabled(False)
            self.btn_copy_ai_ref.setEnabled(False)
            self.badge_rating.setVisible(False)
            self.badge_status.setVisible(False)
            self._set_rating_controls_enabled(False)
            self._sync_rating_controls(None, "")
            self._set_tag_controls_enabled(False)
            self._render_asset_tag_chips([])
            self.lbl_asset_name.setText("未匹配到符合条件的资产")
            self.lbl_asset_meta.setText("")
            self.preview.clear_preview()
            self.txt_overview.clear()
            self.versions_table.setRowCount(0)
            self.validations_table.setRowCount(0)
            self.related_table.setRowCount(0)

    def _on_select_asset(self) -> None:
        row = self.assets_table.currentRow()
        if row < 0 or row >= len(self._asset_ids):
            return
        self._load_asset_detail(self._asset_ids[row])

    def _load_asset_detail(self, asset_id: str) -> None:
        try:
            bundle = self._bridge.get_asset_detail(asset_id)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "读取资产详情失败", str(exc))
            return

        a = bundle.asset
        self._current_asset_id = a.id
        self.btn_validate.setEnabled(True)
        self.btn_copy_ai_ref.setEnabled(True)
        self.lbl_asset_name.setText(a.name)

        tag_names = [t.tag for t in a.tags]
        facet = classify_asset_facet(a.asset_type, a.name, a.source_location, tag_names)
        facet_lbl = FACET_LABELS.get(facet.value, facet.value)

        proj_name = bundle.project.name if bundle.project else "未归属项目"
        type_lbl = ASSET_TYPE_LABELS.get(a.asset_type.value, a.asset_type.value)
        val_lbl = VALIDATION_STATUS_LABELS.get(a.validation_status.value, a.validation_status.value)
        rating_summary = (
            f"{format_user_rating_stars(a.user_rating)} {user_rating_label(a.user_rating)}"
            if a.user_rating is not None
            else "未评分"
        )
        self.lbl_asset_meta.setText(
            f"{facet_lbl} ({type_lbl}) · v{a.current_version} · 复用分 {a.reusability_score:.0f} · 权重 {rating_summary} · 所属：{proj_name}"
        )
        rating_ref_part = (
            f" | {a.user_rating}★{user_rating_label(a.user_rating)}"
            if a.user_rating is not None
            else ""
        )
        self._current_ai_ref = (
            f"[PMOS资产: {a.id} | {a.name} | {facet_lbl} | v{a.current_version} | {a.validation_status.value}{rating_ref_part}]"
        )
        if a.user_rating is not None:
            self.badge_rating.setText(format_user_rating_badge(a.user_rating))
            self.badge_rating.set_tone(_RATING_TONES.get(a.user_rating, "neutral"))
            self.badge_rating.setVisible(True)
        else:
            self.badge_rating.setVisible(False)

        self.badge_status.setText(val_lbl)
        self.badge_status.set_tone(_VAL_TONES.get(a.validation_status.value, "neutral"))
        self.badge_status.setVisible(True)

        self._set_rating_controls_enabled(True)
        self._sync_rating_controls(a.user_rating, a.user_attitude_note)
        self._set_tag_controls_enabled(True)
        self._render_asset_tag_chips(a.tags)

        text_excerpt = self._bridge.read_safe_text_preview(a)
        self.preview.show_asset(a.source_location, a.name, text_excerpt=text_excerpt)

        formatted_tags = [format_categorized_tag(t.tag, t.category) for t in a.tags]
        tags_str = "、".join(formatted_tags) if formatted_tags else "无"
        path_state = "文件在线可访问" if bundle.source_file_exists else "仅托管记录或原路径不可访问"
        rated_time_str = f"（{short_ts(a.rated_at)}）" if a.rated_at else ""
        overview_lines = [
            f"所属项目：{proj_name}",
            f"业务大类：{facet_lbl}（底层：{type_lbl}）  |  当前版本：v{a.current_version}",
            f"验证状态：{val_lbl}  |  复用评分：{a.reusability_score:.1f}",
            f"权重评分：{rating_summary}{rated_time_str}",
            f"态度评语：{a.user_attitude_note or '（尚未填写态度评语）'}",
            f"安全分级：{a.security_classification.value}  |  标签：{tags_str}",
            f"原始路径：{a.source_location or '—'}（{path_state}）",
            f"托管存储：{a.storage_location or '引用模式（原文件只读不动）'}",
            f"SHA-256：{a.content_hash}",
            "",
            "【资产说明】",
            a.description or "（暂无说明）",
            "",
            "【使用指南】",
            a.usage_instructions or "（暂无使用说明）",
        ]
        self.txt_overview.setPlainText("\n".join(overview_lines))

        self.versions_table.setRowCount(len(bundle.versions))
        self.detail_tabs.setTabText(1, f"版本 ({len(bundle.versions)})")
        for i, v in enumerate(bundle.versions):
            self.versions_table.setItem(i, 0, QTableWidgetItem(f"v{v.version_number}"))
            self.versions_table.setItem(i, 1, QTableWidgetItem(format_size(v.file_size)))
            self.versions_table.setItem(i, 2, QTableWidgetItem(v.content_hash[:16] + "..."))
            self.versions_table.setItem(i, 3, QTableWidgetItem(v.change_description or "—"))
            self.versions_table.setItem(i, 4, QTableWidgetItem(short_ts(v.created_at)))

        self.validations_table.setRowCount(len(bundle.validations))
        self.detail_tabs.setTabText(2, f"验证 ({len(bundle.validations)})")
        for i, rec in enumerate(bundle.validations):
            self.validations_table.setItem(i, 0, QTableWidgetItem(rec.validation_type.value))
            self.validations_table.setItem(i, 1, QTableWidgetItem(rec.result.value))
            self.validations_table.setItem(i, 2, QTableWidgetItem(rec.environment or "—"))
            self.validations_table.setItem(i, 3, QTableWidgetItem(rec.details or "—"))
            self.validations_table.setItem(i, 4, QTableWidgetItem(short_ts(rec.created_at)))

        self.related_table.setRowCount(len(bundle.related_assets))
        self.detail_tabs.setTabText(3, f"关联 ({len(bundle.related_assets)})")
        for i, rel in enumerate(bundle.related_assets):
            self.related_table.setItem(i, 0, QTableWidgetItem(rel.asset_name))
            self.related_table.setItem(
                i, 1, QTableWidgetItem(ASSET_TYPE_LABELS.get(rel.asset_type.value, rel.asset_type.value))
            )
            self.related_table.setItem(i, 2, QTableWidgetItem(rel.relation_type.value))
            self.related_table.setItem(i, 3, QTableWidgetItem("出向" if rel.direction == "outgoing" else "入向"))

    def _set_rating_controls_enabled(self, enabled: bool) -> None:
        for btn in self._rating_buttons.values():
            btn.setEnabled(enabled)
        self.inp_attitude_note.setEnabled(enabled)
        self.btn_save_rating.setEnabled(enabled)
        self.btn_clear_rating.setEnabled(enabled)

    def _set_tag_controls_enabled(self, enabled: bool) -> None:
        self.cmb_tag_category.setEnabled(enabled)
        self.inp_new_tag.setEnabled(enabled)
        self.btn_add_tag.setEnabled(enabled)
        for btn in self._quick_tag_buttons:
            btn.setEnabled(enabled)

    def _refresh_tag_completer(self) -> None:
        try:
            catalog = self._bridge.list_tag_catalog(limit=120)
        except Exception:  # noqa: BLE001
            return
        suggestions: list[str] = []
        seen: set[str] = set()
        for item in catalog:
            formatted = format_categorized_tag(item["tag"], item["category"])
            for cand in (formatted, item["tag"]):
                if cand and cand.lower() not in seen:
                    seen.add(cand.lower())
                    suggestions.append(cand)
        self._tag_completer_model.setStringList(suggestions)

    def _clear_tag_chips(self) -> None:
        while self._tag_chips_layout.count() > 0:
            item = self._tag_chips_layout.takeAt(0)
            if item is not None:
                w = item.widget()
                if w is not None:
                    w.deleteLater()

    def _render_asset_tag_chips(self, tags: list[AssetTag]) -> None:
        self._clear_tag_chips()
        if not tags:
            self.lbl_tag_summary.setText("尚未贴标签（可在下方按项目 / 类型 / 问题 / 解法快速添加）")
            self._tag_chips_host.setVisible(False)
            return

        self.lbl_tag_summary.setText(f"共 {len(tags)} 个标签（点击标签可筛选同类，点击 × 移除）")
        self._tag_chips_host.setVisible(True)
        for t in tags:
            cat = normalize_tag_category(t.category)
            bg, border, fg = _TAG_CATEGORY_STYLES.get(
                cat, _TAG_CATEGORY_STYLES[TagCategory.GENERAL.value]
            )
            cat_label = TAG_CATEGORY_LABELS.get(cat, cat)
            chip_text = f"[{cat_label}] {t.tag}" if cat != TagCategory.GENERAL.value else t.tag

            chip = QFrame()
            chip.setStyleSheet(
                f"QFrame {{ background: {bg}; border: 1px solid {border}; border-radius: 10px; }}"
            )
            cl = QHBoxLayout(chip)
            cl.setContentsMargins(7, 2, 4, 2)
            cl.setSpacing(3)

            btn_filter = QPushButton(chip_text)
            btn_filter.setFlat(True)
            btn_filter.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_filter.setStyleSheet(
                f"QPushButton {{ border: none; background: transparent; color: {fg}; "
                "font-size: 12px; padding: 0px 2px; }}"
            )
            btn_filter.setToolTip(f"点击按标签「{chip_text}」筛选左侧资产列表")
            btn_filter.clicked.connect(
                lambda _checked=False, tag_val=t.tag: self._filter_by_tag_chip(tag_val)
            )

            btn_del = QPushButton("×")
            btn_del.setFlat(True)
            btn_del.setFixedSize(16, 16)
            btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_del.setStyleSheet(
                f"QPushButton {{ border: none; background: transparent; color: {fg}; "
                "font-size: 13px; font-weight: 700; padding: 0px; }}"
                "QPushButton:hover { color: #A4332C; }"
            )
            btn_del.setToolTip(f"移除标签「{chip_text}」")
            btn_del.clicked.connect(
                lambda _checked=False, tag_val=t.tag, cat_val=t.category: self._remove_tag_action(
                    tag_val, cat_val
                )
            )

            cl.addWidget(btn_filter)
            cl.addWidget(btn_del)
            self._tag_chips_layout.addWidget(chip)

        self._tag_chips_host.adjustSize()

    def _filter_by_tag_chip(self, tag_name: str) -> None:
        self._current_sub_tag = tag_name
        self._offset = 0
        self.refresh_data()
        notify(self, f"已按标签「{tag_name}」筛选资产（点击顶部「重置」恢复）")

    def _parse_tag_input_tokens(self, raw_text: str) -> list[str]:
        normalized = raw_text.replace("，", ",").replace("；", ",").replace(";", ",")
        return [tok.strip() for tok in normalized.split(",") if tok.strip()]

    def _add_tags_action(self) -> None:
        if not self._current_asset_id:
            return
        tokens = self._parse_tag_input_tokens(self.inp_new_tag.text())
        if not tokens:
            return
        cur_id = self._current_asset_id
        default_cat = str(self.cmb_tag_category.currentData() or TagCategory.GENERAL.value)
        try:
            self._bridge.add_asset_tags(
                asset_id=cur_id,
                tags=tokens,
                default_category=default_cat,
            )
            self.inp_new_tag.clear()
            self.refresh_data()
            self.select_asset_by_id(cur_id, force_reload=True)
            notify(self, f"已贴上 {len(tokens)} 个标签")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "贴标签失败", str(exc))

    def _quick_add_tag(self, tag: str, category: str) -> None:
        if not self._current_asset_id:
            return
        cur_id = self._current_asset_id
        try:
            self._bridge.add_asset_tags(
                asset_id=cur_id,
                tags=[tag],
                default_category=category,
            )
            self.refresh_data()
            self.select_asset_by_id(cur_id, force_reload=True)
            notify(self, f"已一键贴标「{format_categorized_tag(tag, category)}」")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "快捷贴标失败", str(exc))

    def _remove_tag_action(self, tag: str, category: str) -> None:
        if not self._current_asset_id:
            return
        cur_id = self._current_asset_id
        try:
            self._bridge.remove_asset_tags(
                asset_id=cur_id,
                tags=[(tag, category)],
            )
            self.refresh_data()
            self.select_asset_by_id(cur_id, force_reload=True)
            notify(self, f"已移除标签「{format_categorized_tag(tag, category)}」")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "移除标签失败", str(exc))

    def _sync_rating_controls(self, rating: int | None, note: str) -> None:
        self._selected_rating_value = rating
        target_btn = self._rating_buttons.get(rating, self._rating_buttons.get(None))
        if target_btn is not None:
            target_btn.setChecked(True)
        self.inp_attitude_note.setText(note or "")

    def _on_rating_button_clicked(self, idx: int) -> None:
        mapping: list[int | None] = [None, 1, 2, 3, 4, 5]
        if 0 <= idx < len(mapping):
            self._selected_rating_value = mapping[idx]

    def _save_rating_action(self) -> None:
        if not self._current_asset_id:
            return
        cur_id = self._current_asset_id
        rating_val = self._selected_rating_value
        note_text = self.inp_attitude_note.text().strip()
        try:
            updated = self._bridge.rate_asset(
                asset_id=cur_id,
                user_rating=rating_val,
                user_attitude_note=note_text,
                clear_rating=(rating_val is None),
            )
            self.refresh_data()
            self.select_asset_by_id(cur_id, force_reload=True)
            if updated.user_rating is not None:
                notify(
                    self,
                    f"已保存态度：{format_user_rating_badge(updated.user_rating)}",
                )
            elif updated.user_attitude_note:
                notify(self, "已保存态度评语（未设星级）")
            else:
                notify(self, "已清空该资产的评分与态度评语")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "保存评分失败", str(exc))

    def _clear_rating_action(self) -> None:
        if not self._current_asset_id:
            return
        cur_id = self._current_asset_id
        try:
            self._bridge.rate_asset(
                asset_id=cur_id,
                user_attitude_note="",
                clear_rating=True,
            )
            self.refresh_data()
            self.select_asset_by_id(cur_id, force_reload=True)
            notify(self, "已清空评分与态度评语")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "清空评分失败", str(exc))

    def _copy_ai_reference(self) -> None:
        if not self._current_ai_ref:
            return
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self._current_ai_ref)
        notify(self, "已复制 AI 引用标识，可直接粘贴到对话中定位")

    def _import_file_action(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(self, "选择要只读索引导入的本地资产文件")
        if not file_path:
            return
        try:
            asset = self._bridge.import_asset_file(
                file_path,
                import_mode=ImportMode.REFERENCE,
                description="通过桌面端手动只读导入",
            )
            self.refresh_data()
            self.select_asset_by_id(asset.id)
            notify(self, f"已只读索引导入资产「{asset.name}」")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "导入资产失败", str(exc))

    def _record_validation_action(self) -> None:
        if not self._current_asset_id:
            return
        dlg = _RecordValidationDialog(self.lbl_asset_name.text(), self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            _rec, new_status = self._bridge.record_validation(
                asset_id=self._current_asset_id,
                validation_type=dlg.cmb_type.currentData(),
                result=dlg.cmb_result.currentData(),
                evidence_uri=dlg.inp_uri.text().strip(),
                environment=dlg.inp_env.text().strip(),
                details=dlg.inp_details.toPlainText().strip(),
            )
            cur_id = self._current_asset_id
            self.refresh_data()
            self.select_asset_by_id(cur_id)
            notify(
                self,
                f"验证记录已保存（最新状态：{VALIDATION_STATUS_LABELS.get(new_status.value, new_status.value)}）",
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "保存验证记录失败", str(exc))
