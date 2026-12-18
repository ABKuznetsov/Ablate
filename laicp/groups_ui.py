"""Navigation preferences. No view action writes into the scientific history."""
from hashlib import sha256
import json

from PySide6.QtCore import QSettings, QSignalBlocker, Qt
from PySide6.QtWidgets import QInputDialog, QLineEdit, QMenu, QSizePolicy

from . import groups, review, standards_workflow
from .appearance import layout_file
from .controls import button, combo, row
from .language import tr
from .style import isotope


def _read(key):
    try:
        value = json.loads(_store().value(key, "{}"))
        return value if type(value) is dict else {}
    except (ValueError, TypeError, RecursionError):
        return {}


def _store():
    return QSettings(str(layout_file("navigation.ini")), QSettings.IniFormat)


def _write(key, document):
    _store().setValue(key, json.dumps(document, ensure_ascii=False))


def _names(values):
    return [s for s in values if isinstance(s, str) and s] if isinstance(values, list) else []


def _ask(parent, title, prompt, initial=""):
    text, ok = QInputDialog.getText(parent, tr(title), tr(prompt), text=initial)
    if not ok:
        return None
    text = text.strip()
    if len(text) > 160 or not text.isprintable():
        parent.message(tr("Укажите название до 160 символов."))
        return None
    return text


def _caption(text):
    return text.replace("&", "&&")


class GroupActions:
    def grouping_controls(self):
        self._series_raw = self._method = self._solo = None
        self._marks, self._pins, self._channel_groups, self._filters = {}, [], {}, {}
        self._check_options = {}
        self.grouping = combo(groups.GROUPS, "kind")
        self.grouping.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.grouping.setAccessibleName(tr("Группировка измерений"))
        self.grouping.setToolTip(tr("Щелчок по заголовку выделяет видимые измерения группы. "
                                    "Время отсчитывается от начала серии. Если оно неизвестно, показан порядок записей."))
        self.grouping.currentIndexChanged.connect(self.regroup)
        self.filters_button = button("", self.filter_menu, "tiny", "cal", "Метки и сохранённые фильтры")
        self.favorites_button = button("♥", self.filter, "tiny", hint="Только избранные измерения")
        self.favorites_button.setCheckable(True)
        bar = row(self.grouping, self.favorites_button, self.filters_button, spacing=3)
        bar.layout().setStretch(0, 1)
        return bar

    def channel_controls(self):
        self.channels_button = button("Каналы…", self.channel_menu, "flat",
                                      hint="Группы и закрепление каналов")
        self.channel_search = QLineEdit(placeholderText=tr("Элемент, масса"))
        self.channel_search.setClearButtonEnabled(True)
        self.channel_search.setMaximumWidth(125)
        self.channel_search.setMinimumWidth(55)
        self.channel_search.textChanged.connect(self.search_channels)
        self.channel_bar = row(self.channels_button, self.channel_search, self.legend, spacing=4)
        self.channel_bar.layout().setStretch(2, 1)
        return self.channel_bar

    def bind_groups(self):
        if self._series_raw is not self.a.raw:
            self._series_raw = self.a.raw
            self._digest = sha256(self.session.history.raw_bytes).hexdigest()
            from .guide_decisions import Decisions
            self.guide_decisions = Decisions(_read("guide/v1/" + self._digest))
            self._method = self._solo = self._tree_groups = None
            self._legend_keys = None
            self._check_options = {}
            self._marks = {}
            for key, record in _read("marks/" + self._digest).items():
                if isinstance(record, dict):
                    self._marks[key] = dict(favorite=bool(record.get("favorite")), tags=_names(record.get("tags")),
                                            sample=record["sample"] if isinstance(record.get("sample"), str) else "")
            self._channel_groups = {k: _names(v) for k, v in _read("channels/groups").items()}
            self._pins = _names(_read("channels/pins").get("keys"))
            self._filters = {k: v for k, v in _read("filters").items() if isinstance(v, dict)}
            with QSignalBlocker(self.grouping):
                self.grouping.setCurrentIndex(0)
            self.favorites_button.setChecked(False)
            self.channel_search.clear()
        key = groups.method_key(self.a.settings, self._digest)
        if key != self._method:
            self._method, self._solo = key, None
            state = _read("visibility/" + key)
            visible = set(_names(state.get("visible"))) & self.colors.keys()
            if visible:
                self.hidden = set(self.colors) - visible
                if state.get("active") in visible and state["active"] in self.trace["channels"]:
                    self.channel = state["active"]
            elif self.a.settings.get("protocol"):
                self.save_visibility()

    def save_visibility(self):
        _write("visibility/" + self._method,
               dict(visible=[c for c in self.colors if c not in self.hidden], active=self.channel))

    def search_channels(self):
        query = self.channel_search.text().strip()
        for c, chip in getattr(self, "legend_buttons", {}).items():
            chip.setVisible(groups.channel_matches(c, query))
        if hasattr(self, "legend_all"):
            self.legend_all.setVisible(not query)
        self.legend.horizontalScrollBar().setValue(0)

    def toggle_pin(self, key):
        if key in self._pins:
            self._pins.remove(key)
        else:
            self._pins.append(key)
        _write("channels/pins", dict(keys=self._pins))
        self._legend_keys = None
        self.view_change()

    def save_channel_group(self, name):
        if name:
            self._channel_groups[name] = [c for c in self.chart_keys if c not in self.hidden]
            _write("channels/groups", self._channel_groups)

    def show_channel_group(self, name):
        keys = set(self.chart_keys)
        visible = keys.intersection(self._channel_groups[name])
        if not visible:
            self.message(tr("В текущем измерении нет каналов этой группы."))
            return
        self._solo = None
        self.channel_search.clear()
        self.hidden = (self.hidden | keys) - visible
        self.finish_toggle()

    def channel_hint(self, key, chip):
        from .notation import isotope_hint
        chip.setToolTip(isotope_hint(key, self.ui_language) + "\n" +
                        tr("Shift / Alt — один канал, повторно — вернуть набор. Правой кнопкой — закрепить."))

    def show_notation(self):
        from PySide6.QtWidgets import QMessageBox
        from .notation import notation_guide
        QMessageBox.information(self, tr("Как читать обозначения"), notation_guide(self.ui_language))

    def channel_menu(self, key=None):
        if not self.a.items:
            return
        menu = QMenu(self)
        active = key or self.channel
        caption = "Открепить канал" if active in self._pins else "Закрепить канал"
        menu.addAction(tr(caption) + " · " + isotope(active), lambda: self.toggle_pin(active))
        menu.addAction(tr("Только этот канал / вернуть набор"), lambda: self.toggle(active, solo=True))
        menu.addSeparator()
        for name, keys in self._channel_groups.items():
            n = len(set(keys).intersection(self.chart_keys))
            menu.addAction(f"{_caption(name)}  ·  {n}", lambda checked=False, k=name: self.show_channel_group(k)).setEnabled(n > 0)
        menu.addAction(tr("Сохранить видимые как группу…"),
                       lambda: self.save_channel_group(_ask(self, "Группа каналов", "Название группы")))
        if self._channel_groups:
            remove = menu.addMenu(tr("Удалить группу"))
            def delete(name):
                self._channel_groups.pop(name)
                _write("channels/groups", self._channel_groups)
            for name in self._channel_groups:
                remove.addAction(_caption(name), lambda checked=False, k=name: delete(k))
        menu.addSeparator()
        menu.addAction(tr("Как читать обозначения"), self.show_notation)
        origin = self.legend_buttons.get(key, self.channels_button) if key else self.channels_button
        menu.exec(origin.mapToGlobal(origin.rect().bottomLeft()))
        menu.deleteLater()

    def group_indices(self, group=None):
        if group is None:
            current = self._nodes.get(self.index)
            if current is None:
                return []
            group = current.parent()
        return [group.child(n).data(0, Qt.UserRole) for n in range(group.childCount())
                if not group.child(n).isHidden()]

    def click_group(self, node, column=0):
        if node.parent() is not None:
            return
        ids = self.group_indices(node)
        if not ids:
            return
        node.setExpanded(True)
        with QSignalBlocker(self.tree):
            self.tree.clearSelection()
            self.tree.setCurrentItem(self._nodes[ids[0]])
            for i in ids:
                self._nodes[i].setSelected(True)
        self.switch(self._nodes[ids[0]])
        self.sync_selection()

    def regroup(self):
        if self.a.items and self._nodes:
            self._tree_groups = None
            self.fill_tree()

    def mark(self, ids, field, value):
        for i in ids:
            k = str(self.a.items[i]["trace"])
            record = self._marks.setdefault(k, {})
            if value:
                record[field] = value
            else:
                record.pop(field, None)
            if not any(record.values()):
                self._marks.pop(k)
        _write("marks/" + self._digest, self._marks)
        self.regroup()

    def tags_for(self, i):
        if not isinstance(i, int) or not 0 <= i < len(self.a.items):
            return {}
        return self._marks.get(str(self.a.items[i]["trace"]), {})

    def tag_selection(self, ids=None):
        if not self.a.items:
            return
        ids = ids or self.selected_indices() or [self.index]
        tags = [self.tags_for(i).get("tags", []) for i in ids]
        same = all(row == tags[0] for row in tags)
        value = _ask(self, "Метки измерений", "Новые метки через запятую для всех участков записи. Пусто — снять метки.",
                     ", ".join(tags[0]) if same else "")
        if value is not None:
            self.mark(ids, "tags", sorted(set(s.strip() for s in value.split(",") if s.strip()), key=str.casefold))

    def move_group(self, ids, dest):
        try:
            standards_workflow.move(self.session, ids, dest)
            self.refresh()
            if dest in ("reference", "comparison"):
                self.message(tr("Откройте «Стандарты» и назначьте материал."))
        except ValueError as exc:
            self.error(exc)

    def group_actions(self, menu, ids):
        move = menu.addMenu(tr("Переместить в"))
        for key, (title, _) in standards_workflow.DESTINATIONS.items():
            action = move.addAction(tr(title))
            action.setEnabled(any(standards_workflow.group(self.a, i) != key for i in ids))
            action.triggered.connect(lambda checked=False, target=key: self.move_group(ids, target))
        all_fav = all(self.tags_for(i).get("favorite") for i in ids)
        title = "Убрать из избранного" if all_fav else "В избранное"
        menu.addAction(tr(title), lambda: self.mark(ids, "favorite", not all_fav))
        menu.addAction(tr("Метки измерений…"), lambda: self.tag_selection(ids))
        samples = [i for i in ids if review.sample(self.a, i)]
        def assign():
            name = _ask(self, "Образец", "Название образца для выбранных записей. Пусто — по имени измерения.")
            if name is not None:
                self.mark(samples, "sample", name)
                self.grouping.setCurrentIndex(self.grouping.findData("sample"))
        menu.addAction(tr("Объединить по образцу…"), assign).setEnabled(bool(samples))
        included = [i for i in samples if self.a.items[i].get("included", True)]
        if len(included) > 1:
            menu.addAction(tr("Сводка и повторяемость…"), lambda: self.group_summary(included))

    def group_summary(self, ids):
        panel = self.results_panel
        if panel.a is not self.a:
            panel.refresh()
        panel.group = list(ids)
        panel.set_view("summary")
        self.show_results()

    def remember_inspection(self, **options):
        self._check_options = options
        self.favorites_button.setChecked(False)

    def save_filter(self, name):
        if not name:
            return
        state = self.state_filter.currentData()
        if state == "warnings" and not self._check_options:
            self.message(tr("Сначала выполните проверку серии."))
            return
        self._filters[name] = dict(query=self.search.text(), state=state,
                                   favorite=self.favorites_button.isChecked(), group=self.grouping.currentData(),
                                   check=self._check_options if state == "warnings" else {})
        _write("filters", self._filters)

    def apply_filter(self, name=None):
        config = self._filters.get(name, {})
        state = config.get("state", "all")
        if state == "warnings":
            from .inspection import inspect_series
            options = config.get("check")
            if not options:
                self.message(tr("Сначала выполните проверку серии."))
                return
            try:
                self.inspection_indices = {i for i, _, _ in inspect_series(self.a, self.review_status(), **options)}
            except (TypeError, ValueError):
                self.message(tr("Сначала выполните проверку серии."))
                return
            self._check_options = options
        with QSignalBlocker(self.search), QSignalBlocker(self.state_filter):
            self.search.setText(str(config.get("query", "")))
            self.favorites_button.setChecked(bool(config.get("favorite")))
            self.state_filter.setCurrentIndex(max(0, self.state_filter.findData(state)))
        if name:
            self.grouping.setCurrentIndex(max(0, self.grouping.findData(config.get("group"))))
        self.filter()

    def filter_menu(self):
        if not self.a.items:
            return
        menu = QMenu(self)
        menu.addAction(tr("Сбросить фильтры"), self.apply_filter)
        menu.addAction(tr("Сохранить фильтр…"),
                       lambda: self.save_filter(_ask(self, "Фильтр измерений", "Название фильтра")))
        for name in self._filters:
            menu.addAction(_caption(name), lambda checked=False, k=name: self.apply_filter(k))
        if self._filters:
            remove = menu.addMenu(tr("Удалить фильтр"))
            def delete(name):
                self._filters.pop(name)
                _write("filters", self._filters)
            for name in self._filters:
                remove.addAction(_caption(name), lambda checked=False, k=name: delete(k))
        tags = sorted({v for record in self._marks.values() for v in record.get("tags", [])})
        if tags:
            choose = menu.addMenu(tr("Найти по метке"))
            for tag in tags:
                choose.addAction(_caption(tag), lambda checked=False, k=tag: self.search.setText("#" + k))
        menu.addSeparator()
        self.group_actions(menu, self.selected_indices() or [self.index])
        menu.exec(self.filters_button.mapToGlobal(self.filters_button.rect().bottomLeft()))
        menu.deleteLater()
