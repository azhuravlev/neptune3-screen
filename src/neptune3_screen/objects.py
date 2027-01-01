"""Страница objects: список exclude_object и исключение детали с подтверждением."""

from .core import RED, Handler
from .dialog import Button, Dialog

OBJECTS_PAGE = 68  # кнопки — общий адрес 0x5008
ROWS = 6
HINT = "No objects.\\r Enable Label objects in slicer"  # экран переносит по буквам


class Objects(Dialog):
    objects_top = 0  # первая строка на экране

    def page_keys(self) -> dict[int, Handler]:
        return {OBJECTS_PAGE: self.on_objects}

    def pages(self) -> dict:
        return {OBJECTS_PAGE: self.show_objects}

    def object_names(self) -> list[str]:
        return [o["name"] for o in self.get("exclude_object", "objects", []) or []]

    def excluded(self) -> list[str]:
        return self.get("exclude_object", "excluded_objects", []) or []

    def show_objects(self) -> None:
        names = self.object_names()
        self.objects_top = min(self.objects_top, max(len(names) - 1, 0) // ROWS * ROWS)
        excluded = self.excluded()
        current = self.get("exclude_object", "current_object", None)
        rows = [
            ("× " if name in excluded else "» " if name == current else "  ") + name
            for name in names[self.objects_top : self.objects_top + ROWS]
        ] or [HINT]  # без объектов подсказка в первой строке, нажатие ничего не делает
        for i in range(ROWS):
            text = f" {rows[i]}" if i < len(rows) else ""  # отступ от края строки
            self.send(f'objects.b{i + 1}.txt="{text}"')
        pages = (len(names) + ROWS - 1) // ROWS
        page = f"{self.objects_top // ROWS + 1}/{pages}" if pages else ""
        self.send(f'objects.tpage.txt="{page}"')

    def exclude(self, name: str) -> None:
        self.gcode(f"EXCLUDE_OBJECT NAME={name}")
        excluded = self.excluded()
        if name not in excluded:  # отметка сразу, не дожидаясь подписки
            self.status.setdefault("exclude_object", {})["excluded_objects"] = [
                *excluded,
                name,
            ]

    def on_objects(self, value: int) -> bool:
        names = self.object_names()
        if value == 0:
            self.send("page printpause")
            return True
        if 1 <= value <= ROWS:
            n = self.objects_top + value - 1
            if n < len(names) and names[n] not in self.excluded():
                name = names[n]
                self.ask(
                    "Exclude object?",
                    f"{name} will not be printed anymore.",
                    [
                        Button("Exclude", RED, lambda: self.exclude(name)),
                        Button("Cancel"),
                    ],
                )
                return True
        elif value == 7:
            self.objects_top = max(self.objects_top - ROWS, 0)
        elif value == 8:
            if self.objects_top + ROWS < len(names):
                self.objects_top += ROWS
        else:
            return False
        self.show_objects()
        return True
