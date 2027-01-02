#!/usr/bin/env python3
"""JSON 데이터 <-> 구글시트. 사용법은 ../CLAUDE.md 참고."""
import argparse
import collections
import difflib
import hashlib
import io
import json
import re
import sys
import urllib.request
import zlib
from pathlib import Path

SPREADSHEET_ID = "1Aanp6vJVENohMtj_uQh1DwSO0jWsTSZsnwuLAO1_Z-Y"
DATA = Path(__file__).resolve().parent.parent / "data"
LOCAL_PATH = DATA / "GameData" / "LocalizationColumn.json"
ID_MAP_PATH = DATA / "_meta" / "id_map.json"
META_TAB = "_meta"
COLUMN_TAB = "LocalizationColumn"
COLUMN_TYPES = {"key": "string;key", "ko": "string", "en": "string", "ja": "string"}
HEADER_ROWS = 2
TAG_RE = re.compile(r"\[([^\[\]]+)\]")
NUMBER_RE = re.compile(r"\d+")
KEY_PART_RE = re.compile(r"\[(\w+)\]|\.(\w+)")
TEXT_BASES = ("string", "list<string>", "list<int>", "list<float>", "vector2", "local_string")


class DataError(Exception):
    pass


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def norm(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).replace("\r\n", "\n")


def base_type(type_str):
    return (type_str or "").split(";")[0].strip().lower()


def markers(type_str):
    return [p.strip().lower() for p in (type_str or "").split(";")[1:]]


def enum_name(type_str):
    match = re.match(r"enum<(\w+)>", type_str or "")
    return match.group(1) if match else None


class Store:
    def __init__(self):
        self.tables = {}
        self.paths = {}
        for path in sorted(DATA.glob("*/*.json"), key=lambda p: (p.parent.name, p.stem)):
            if path in (LOCAL_PATH, ID_MAP_PATH):
                continue
            if path.stem in self.tables:
                raise DataError(f"시트 이름 중복: {path.stem}")
            self.tables[path.stem] = read_json(path)
            self.paths[path.stem] = path
        self.local = read_json(LOCAL_PATH)
        self.tags = {t["string"]: t["int"] for t in read_json(ID_MAP_PATH)["tags"]}
        self.names = {v: k for k, v in self.tags.items()}
        self.new_tags = []

    def table(self, name):
        if name not in self.tables:
            raise DataError(f"없는 시트: {name}\n가능: {', '.join(self.tab_names())}")
        return self.tables[name]

    def tab_names(self):
        return [*self.tables, COLUMN_TAB]

    def meta_row(self, name):
        return self.tab_names().index(name) + 1

    def enum_values(self, name):
        return [norm(r[2]) for r in self.tables["Enum"]["rows"] if r[0] == name]

    def tag_id(self, tag):
        tag = tag.strip()
        if tag not in self.tags:
            self.tags[tag] = max(self.tags.values()) + 1
            self.names[self.tags[tag]] = tag
            self.new_tags.append(tag)
        return self.tags[tag]

    def display(self, type_str, raw):
        if base_type(type_str) == "local_string":
            return self.local[raw]["ko"] if raw in self.local else raw
        if "id" in markers(type_str):
            return NUMBER_RE.sub(lambda m: f"[{self.names[int(m[0])]}]" if int(m[0]) in self.names else m[0], norm(raw))
        return raw

    def grid(self, name):
        if name == COLUMN_TAB:
            rows = [[key, text["ko"], text["en"], text["ja"]] for key, text in self.local.items()]
            return [list(COLUMN_TYPES.values()), list(COLUMN_TYPES)] + rows
        table = self.table(name)
        types = table["types"]
        rows = [[self.display(t, v) for t, v in zip(types.values(), row)] for row in table["rows"]]
        return [[t or "" for t in types.values()], list(types)] + rows

    def grid_hash(self, name):
        cells = [[norm(v) for v in row] for row in self.grid(name)]
        return "h" + hashlib.sha1(json.dumps(cells, ensure_ascii=False).encode()).hexdigest()[:12]

    def convert(self, type_str, value, column_raws):
        text = norm(value)
        base = base_type(type_str)
        if base == "local_string":
            return text
        if base not in ("design",):
            text = TAG_RE.sub(lambda m: str(self.tag_id(m[1])), text)
        numeric_raws = [v for v in column_raws if isinstance(v, (int, float))]
        float_column = bool(numeric_raws) and all(isinstance(v, float) for v in numeric_raws)
        if base in ("int", "long"):
            number = float(text or 0)
            if not number.is_integer():
                raise ValueError("정수가 아님")
            return number if float_column else int(number)
        if base == "float":
            return float(text) if text else ""
        if base == "bool" and text.upper() not in ("", "TRUE", "FALSE", "0", "1"):
            raise ValueError("bool이 아님")
        if base in ("", "bool") and numeric_raws:
            try:
                number = float(text)
            except ValueError:
                return text
            return number if float_column or not number.is_integer() else int(number)
        return text

    def replace_column_texts(self, sheet_rows):
        errors, seen = [], set()
        for key, ko, en, ja in normalize(sheet_rows):
            if key not in self.local:
                errors.append(f"{COLUMN_TAB} {key!r}: 데이터에 없는 키. 키는 데이터 탭에서만 생김")
                continue
            if key in seen:
                errors.append(f"{COLUMN_TAB} {key}: 키 중복")
            if not ko:
                errors.append(f"{COLUMN_TAB} {key}: ko가 비어 있음. 삭제는 데이터 탭에서 하기")
            seen.add(key)
            self.local[key] = {"ko": ko, "en": en, "ja": ja}
        errors += [f"{COLUMN_TAB} {key}: 행이 없음. 삭제는 데이터 탭에서 하기" for key in self.local if key not in seen]
        if errors:
            raise DataError("\n".join(errors))

    def replace_rows(self, name, sheet_rows):
        if name == COLUMN_TAB:
            self.replace_column_texts(sheet_rows)
            return
        table = self.table(name)
        types = table["types"]
        columns = list(types)
        known = []
        for i, type_str in enumerate(types.values()):
            known.append({norm(self.display(type_str, r[i])): r[i] for r in reversed(table["rows"])
                          if base_type(type_str) != "local_string"})
        errors, rows = [], []
        for number, sheet_row in enumerate(sheet_rows, HEADER_ROWS + 1):
            row = []
            for i, (column, type_str) in enumerate(types.items()):
                value = sheet_row[i]
                try:
                    if value is not None and not isinstance(value, (str, int, float, bool)):
                        raise ValueError("날짜로 바뀐 셀")
                    if norm(value) in known[i]:
                        row.append(known[i][norm(value)])
                    else:
                        row.append(self.convert(type_str, value, [r[i] for r in table["rows"]]))
                        has_tag = base_type(type_str) not in ("local_string", "design") and TAG_RE.search(norm(value))
                        if has_tag and "id" not in markers(type_str):
                            types[column] = f"{type_str or ''};id"
                            type_str = types[column]
                except ValueError as e:
                    errors.append(f"{name} {number}행 {column}: {norm(value)!r} ({e})")
                    row.append("")
            rows.append(row)
        for i, type_str in enumerate(types.values()):
            if base_type(type_str) != "local_string":
                continue
            key_parts = KEY_PART_RE.findall(type_str)
            texts = {}
            for number, row in enumerate(rows, 1):
                if not row[i]:
                    continue
                parts = [str(row[columns.index(c)]) if c else suffix for c, suffix in key_parts] or [str(number)]
                key = ".".join([self.paths[name].parent.name, name] + parts)
                if texts.setdefault(key, row[i]) != row[i]:
                    errors.append(f"{name} {number + HEADER_ROWS}행 {columns[i]}: 로컬 키 {key}가 겹치는데 텍스트가 다름")
                row[i] = key
            self.merge_local(name, texts)
        table["rows"] = rows
        if errors:
            raise DataError("\n".join(errors))
        self.rebuild_local()

    def merge_local(self, name, texts):
        # Order가 들어간 키는 행을 끼워 넣으면 다른 문구의 키가 되므로 키보다 ko가 같은 번역을 우선한다
        prefix = f"{self.paths[name].parent.name}.{name}."
        before = {k: v for k, v in self.local.items() if k.startswith(prefix)}
        by_ko = {}
        for text in before.values():
            if text["ko"] not in by_ko or text["en"] or text["ja"]:
                by_ko[text["ko"]] = text
        kept = set(texts.values())
        for key, ko in texts.items():
            same_key = before.get(key)
            if same_key and same_key["ko"] == ko:
                continue
            edited_in_place = same_key if same_key and same_key["ko"] not in kept else None
            old = by_ko.get(ko) or edited_in_place or {"en": "", "ja": ""}
            self.local[key] = {"ko": ko, "en": old["en"], "ja": old["ja"]}

    def rebuild_local(self):
        result = {}
        for table in self.tables.values():
            indexes = [i for i, t in enumerate(table["types"].values()) if base_type(t) == "local_string"]
            for row in table["rows"]:
                for i in indexes:
                    if row[i]:
                        result[row[i]] = self.local[row[i]]
        self.local = result

    def validate(self):
        errors = []
        if len(self.names) != len(self.tags):
            errors.append("id_map: 숫자 ID 중복")
        for name, table in self.tables.items():
            types = table["types"]
            for i, (column, type_str) in enumerate(types.items()):
                base = base_type(type_str)
                allowed = self.enum_values(enum_name(type_str)) if enum_name(type_str) else None
                seen = set()
                for number, row in enumerate(table["rows"], HEADER_ROWS + 1):
                    if len(row) != len(types):
                        raise DataError(f"{name} {number}행: 셀 개수가 컬럼 수와 다름")
                    text = norm(row[i])
                    where = f"{name} {number}행 {column}: {text!r}"
                    if "key" in markers(type_str):
                        if text in seen:
                            errors.append(f"{where} 키 중복")
                        seen.add(text)
                    if allowed is not None and text and text not in allowed:
                        errors.append(f"{where} enum에 없음")
                    if base in ("int", "long", "float") and text:
                        try:
                            number_value = float(text)
                        except ValueError:
                            errors.append(f"{where} 숫자가 아님")
                            continue
                        if base != "float" and not number_value.is_integer():
                            errors.append(f"{where} 정수가 아님")
                    if base in ("list<int>", "list<float>"):
                        for item in filter(None, (p.strip() for p in text.split(","))):
                            try:
                                int(item) if base == "list<int>" else float(item)
                            except ValueError:
                                errors.append(f"{where} 리스트 형식 오류")
                                break
                    if base == "local_string" and text and text not in self.local:
                        errors.append(f"{where} {COLUMN_TAB}에 없음")
                    if "id" in markers(type_str) and base in ("int", "long") and text not in ("", "0"):
                        if text.isdigit() and int(text) not in self.names:
                            errors.append(f"{where} id_map에 없음")
        return errors

    def save(self):
        for name, table in self.tables.items():
            write_json(self.paths[name], table)
        write_json(LOCAL_PATH, self.local)
        tags = sorted(self.tags.items(), key=lambda item: item[1])
        write_json(ID_MAP_PATH, {"tags": [{"string": k, "int": v} for k, v in tags]})


def download():
    import openpyxl
    url = f"https://docs.google.com/spreadsheets/d/{SPREADSHEET_ID}/export?format=xlsx"
    with urllib.request.urlopen(url, timeout=60) as response:
        if "spreadsheetml" not in response.headers.get("Content-Type", ""):
            raise DataError("시트를 내려받을 수 없음. 링크 공유(뷰어)가 켜져 있는지 확인")
        return openpyxl.load_workbook(io.BytesIO(response.read()), data_only=True)


def read_tab(book, name, width):
    if name not in book.sheetnames:
        raise DataError(f"시트에 {name} 탭이 없음. 먼저 show로 띄우기")
    grid = []
    for number, row in enumerate(book[name].iter_rows(values_only=True), 1):
        cells = list(row) + [None] * max(0, width - len(row))
        if any(norm(v) for v in cells[width:]):
            raise DataError(f"{name} {number}행: 표 오른쪽 바깥에 값이 있음")
        grid.append(cells[:width])
    return grid[:HEADER_ROWS] + [r for r in grid[HEADER_ROWS:] if any(norm(v) for v in r)]


def normalize(grid):
    return [[norm(v) for v in row] for row in grid]


def meta_hash(book, name):
    if META_TAB not in book.sheetnames:
        return None
    return {r[0]: r[1] for r in book[META_TAB].iter_rows(values_only=True, max_col=2)}.get(name)


def describe_diff(old, new):
    columns = old[1]
    old_rows, new_rows = [tuple(r) for r in old[HEADER_ROWS:]], [tuple(r) for r in new[HEADER_ROWS:]]
    key = next((i for i, t in enumerate(old[0]) if "key" in markers(t)), None)
    lines = []

    def changed(label, before, after):
        for column, a, b in zip(columns, before, after):
            if a != b:
                lines.append(f"  수정 {label} {column}: {a!r} -> {b!r}")

    unique = key is not None and all(len({r[key] for r in rows}) == len(rows) for rows in (old_rows, new_rows))
    if unique:
        before, after = {r[key]: r for r in old_rows}, {r[key]: r for r in new_rows}
        for k, row in after.items():
            if k in before:
                changed(k, before[k], row)
            else:
                lines.append(f"  추가 {list(row)}")
        lines += [f"  삭제 {list(r)}" for k, r in before.items() if k not in after]
        if [k for k in before if k in after] != [k for k in after if k in before]:
            lines.append("  행 순서 변경")
        return lines
    for op, a1, a2, b1, b2 in difflib.SequenceMatcher(None, old_rows, new_rows, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        pairs = min(a2 - a1, b2 - b1)
        for n in range(pairs):
            changed(f"{b1 + n + HEADER_ROWS + 1}행", old_rows[a1 + n], new_rows[b1 + n])
        lines += [f"  삭제 {list(r)}" for r in old_rows[a1 + pairs:a2]]
        lines += [f"  추가 {list(r)}" for r in new_rows[b1 + pairs:b2]]
    return lines


def tab_id(name):
    return zlib.crc32(name.encode()) & 0x7FFFFFFF


def column_letter(index):
    letters = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def tab_requests(store, name, grid, exists):
    sheet_id, width = tab_id(name), len(grid[1])
    requests = []
    if exists:
        requests.append({"updateCells": {"range": {"sheetId": sheet_id}, "fields": "userEnteredValue,dataValidation"}})
    else:
        requests.append({"addSheet": {"properties": {"sheetId": sheet_id, "title": name, "gridProperties": {
            "rowCount": max(200, len(grid) + 100), "columnCount": width, "frozenRowCount": HEADER_ROWS}}}})
    requests.append({"repeatCell": {
        "range": {"sheetId": sheet_id, "startRowIndex": 0, "endRowIndex": HEADER_ROWS},
        "cell": {"userEnteredFormat": {"textFormat": {"bold": True}, "numberFormat": {"type": "TEXT"},
                                       "backgroundColorStyle": {"rgbColor": {"red": 0.9, "green": 0.9, "blue": 0.9}}}},
        "fields": "userEnteredFormat.textFormat.bold,userEnteredFormat.numberFormat,userEnteredFormat.backgroundColorStyle"}})
    for i, type_str in enumerate(grid[0]):
        area = {"sheetId": sheet_id, "startRowIndex": HEADER_ROWS, "startColumnIndex": i, "endColumnIndex": i + 1}
        if base_type(type_str) in TEXT_BASES:
            requests.append({"repeatCell": {"range": area, "fields": "userEnteredFormat.numberFormat", "cell": {
                "userEnteredFormat": {"numberFormat": {"type": "TEXT"}}}}})
        if enum_name(type_str):
            values = [{"userEnteredValue": v} for v in store.enum_values(enum_name(type_str))]
            requests.append({"setDataValidation": {"range": area, "rule": {
                "condition": {"type": "ONE_OF_LIST", "values": values}, "strict": True, "showCustomUi": True}}})
    return requests


def command_list(store, _):
    for name, table in store.tables.items():
        print(f"{store.paths[name].parent.name}/{name}: {len(table['rows'])}행")
    print(f"{LOCAL_PATH.parent.name}/{COLUMN_TAB}: {len(store.local)}행")


def command_show(store, args):
    book = download()
    requests, ranges = [], []
    if META_TAB not in book.sheetnames:
        requests.append({"addSheet": {"properties": {"sheetId": tab_id(META_TAB), "title": META_TAB, "hidden": True}}})
    for name in args.tables:
        grid = store.grid(name)
        exists = name in book.sheetnames
        if exists and not args.discard:
            current = normalize(read_tab(book, name, len(grid[1])))
            if store.grid_hash(name) == meta_hash(book, name) and current != normalize(grid):
                raise DataError(f"{name} 탭에 아직 반영하지 않은 수정이 있음. 먼저 pull, 버리려면 --discard")
            if store.grid_hash(name) != meta_hash(book, name) and current != normalize(grid):
                raise DataError(f"{name} 탭이 현재 JSON과 다름(JSON이 바뀌었거나 미반영 수정). pull로 확인 후 --discard")
        requests += tab_requests(store, name, grid, exists)
        ranges.append({"range": f"{name}!A1:{column_letter(len(grid[1]) - 1)}{len(grid)}", "values": grid})
        row = store.meta_row(name)
        ranges.append({"range": f"{META_TAB}!A{row}:B{row}", "values": [[name, store.grid_hash(name)]]})
    print("# 1) update_spreadsheet requests")
    print(json.dumps(requests, ensure_ascii=False))
    print("# 2) update_values (range마다 한 번)")
    for item in ranges:
        print(json.dumps(item, ensure_ascii=False))
    print(f"# 3) python3 tools/sheet.py check {' '.join(args.tables)}")


def command_check(store, args):
    book = download()
    failed = False
    for name in args.tables:
        grid = normalize(store.grid(name))
        lines = describe_diff(grid, normalize(read_tab(book, name, len(grid[1]))))
        header_ok = normalize(read_tab(book, name, len(grid[1])))[:HEADER_ROWS] == grid[:HEADER_ROWS]
        hash_ok = meta_hash(book, name) == store.grid_hash(name)
        ok = not lines and header_ok and hash_ok
        failed |= not ok
        print(f"{name}: {'일치' if ok else '불일치'} (헤더 {header_ok}, 해시 {hash_ok})")
        print("\n".join(lines))
    if failed:
        raise DataError("시트와 JSON이 다름")


def translation_warnings(before, after):
    kept = {text["ko"] for text in after.values()}
    lines = []
    for key, old in before.items():
        if not (old["en"] or old["ja"]) or old["ko"] in kept:
            continue
        new = after.get(key)
        if new and (new["en"], new["ja"]) == (old["en"], old["ja"]):
            lines.append(f"  번역 확인 필요 {key}: {old['ko']!r} -> {new['ko']!r} (en/ja는 이전 문구 기준)")
        elif not new or not (new["en"] or new["ja"]):
            lines.append(f"  번역 삭제됨 {key}: {old}")
    return lines


def stale_tabs(store, book, before_grids, pulled):
    stale, dirty = [], []
    for name, before in before_grids.items():
        if name in pulled or name not in book.sheetnames or normalize(store.grid(name)) == before:
            continue
        stale.append(name)
        if normalize(read_tab(book, name, len(before[1]))) != before:
            dirty.append(name)
    return stale, dirty


def command_pull(store, args):
    if COLUMN_TAB in args.tables and len(args.tables) > 1:
        raise DataError(f"{COLUMN_TAB}은 데이터 탭과 같은 텍스트를 다루므로 따로 pull")
    book = download()
    before_local = dict(store.local)
    before_grids = {name: normalize(store.grid(name)) for name in store.tab_names()}
    before_errors = set(store.validate())
    conflicts = []
    for name in args.tables:
        old = normalize(store.grid(name))
        if meta_hash(book, name) != store.grid_hash(name):
            conflicts.append(name)
        sheet = read_tab(book, name, len(old[1]))
        if normalize(sheet)[:HEADER_ROWS] != old[:HEADER_ROWS]:
            raise DataError(f"{name}: 타입/컬럼 행이 바뀜. 구조 변경은 JSON에서 직접 하기")
        lines = describe_diff(old, normalize(sheet))
        print(f"{name}: {'변경 없음' if not lines else ''}")
        print("\n".join(lines))
        if lines:
            store.replace_rows(name, sheet[HEADER_ROWS:])
    print("\n".join(translation_warnings(before_local, store.local)))
    if store.new_tags:
        print(f"새 태그: {store.new_tags}")
    errors = [e for e in store.validate() if e not in before_errors]
    if errors:
        raise DataError("\n".join(errors))
    if conflicts:
        raise DataError(f"시트에 띄운 뒤 JSON이 바뀜: {conflicts}. 위 차이에는 JSON 쪽 변경도 섞여 있어 자동 반영하지 않음")
    stale, dirty = stale_tabs(store, book, before_grids, args.tables)
    if dirty:
        raise DataError(f"같은 텍스트를 쓰는 탭에 미반영 수정이 있음: {dirty}. 그 탭을 먼저 pull")
    if not args.apply:
        print("미리보기만 함. 반영하려면 --apply")
        return
    if store.new_tags and not args.allow_new_tags:
        raise DataError("새 태그가 있음. 오타가 아닌지 확인 후 --allow-new-tags")
    store.save()
    print("JSON 저장 완료. _meta 해시 갱신:")
    for name in args.tables:
        row = store.meta_row(name)
        print(json.dumps({"range": f"{META_TAB}!A{row}:B{row}", "values": [[name, store.grid_hash(name)]]}, ensure_ascii=False))
    if stale:
        print(f"함께 바뀐 탭 다시 띄우기(미반영 수정 없음 확인됨): show --discard {' '.join(stale)}")


def command_validate(store, _):
    errors = store.validate()
    if errors:
        raise DataError("\n".join(errors))
    print("검증 통과")


def command_selftest(store, _):
    original = {p: p.read_text(encoding="utf-8") for p in [*store.paths.values(), LOCAL_PATH, ID_MAP_PATH]}
    for name in store.tab_names():
        store.replace_rows(name, normalize(store.grid(name))[HEADER_ROWS:])
    tags = [{"string": k, "int": v} for k, v in sorted(store.tags.items(), key=lambda item: item[1])]
    result = {store.paths[n]: t for n, t in store.tables.items()}
    result.update({LOCAL_PATH: store.local, ID_MAP_PATH: {"tags": tags}})
    failed = [p.name for p, obj in result.items() if json.dumps(obj, ensure_ascii=False, indent=2) != original[p]]
    if failed:
        raise DataError(f"왕복 변환 불일치: {failed}")
    print(f"왕복 변환 일치: {len(store.tables)}개 시트 + {COLUMN_TAB} + id_map")


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("list", "validate", "selftest"):
        commands.add_parser(name)
    for name in ("show", "check", "pull"):
        commands.add_parser(name).add_argument("tables", nargs="+")
    commands.choices["show"].add_argument("--discard", action="store_true")
    commands.choices["pull"].add_argument("--apply", action="store_true")
    commands.choices["pull"].add_argument("--allow-new-tags", action="store_true")
    args = parser.parse_args()
    try:
        globals()[f"command_{args.command}"](Store(), args)
    except DataError as e:
        sys.exit(f"[중단]\n{e}")


if __name__ == "__main__":
    main()
