# lunaria-data-json

`data/`의 JSON이 게임 데이터의 유일한 원본이다. 구글시트는 보고 고치는 작업대이며, 시트 수정은 `pull`로 반영하기 전까지 JSON에 영향이 없다.

시트: https://docs.google.com/spreadsheets/d/1Aanp6vJVENohMtj_uQh1DwSO0jWsTSZsnwuLAO1_Z-Y/edit

아래 명령은 이 폴더에서 실행한다. `openpyxl`이 필요하다.

## "○○ 데이터 보여줘"
1. `python3 tools/sheet.py show <시트이름>` (이름은 `list`로 확인)
2. 출력된 requests를 Google Sheets 커넥터의 `update_spreadsheet`로, 각 range를 `update_values`로 그대로 보낸다.
3. `python3 tools/sheet.py check <시트이름>`이 "일치"인지 확인한 뒤 시트 링크를 전달한다.

`show`가 미반영 수정 때문에 중단되면 `--discard`를 쓰기 전에 유저에게 확인받는다.

## "시트 수정한 거 반영해줘"
1. `python3 tools/sheet.py pull <시트이름>`으로 변경 목록을 유저에게 보여주고 확인받는다.
2. 확인받은 뒤 `--apply`로 저장한다. 새 태그는 오타가 아닌지 확인받고 `--allow-new-tags`를 붙인다.
3. 출력된 `_meta` 값을 `update_values`로 보내고 `check`를 실행한다.

"시트에 띄운 뒤 JSON이 바뀜"으로 중단되면 차이를 보고 시트 쪽 수정만 JSON에 직접 옮긴다.

## JSON 직접 수정
- 새 ID는 `data/_meta/id_map.json`에 최댓값+1로 추가한다. 기존 ID는 바꾸지 않는다.
- `local_string` 컬럼에는 키가 들어가고 실제 텍스트는 `data/LocalData/LocalData.json`에 있다. 키는 `폴더.시트.참조컬럼값` 형식이라 참조 컬럼(Order 등)이 바뀌면 키도 함께 바꾼다.
- 컬럼 추가/삭제/타입 변경은 시트가 아니라 JSON에서 한다.
- 수정 후 `python3 tools/sheet.py validate`와 `selftest`를 통과해야 한다.
- enum이나 컬럼이 바뀌면 Unity 에디터에서 코드 재생성이 필요하다고 알린다. `Generated/*.cs`는 직접 편집하지 않는다.
