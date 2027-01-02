# lunaria-data-json

`data/`의 JSON이 게임 데이터의 유일한 원본이다. 구글시트는 보고 고치는 작업대이며, 시트 수정은 `pull`로 반영하기 전까지 JSON에 영향이 없다.

시트: https://docs.google.com/spreadsheets/d/1Aanp6vJVENohMtj_uQh1DwSO0jWsTSZsnwuLAO1_Z-Y/edit

## 준비
- 구글시트 편집 권한, Claude Code의 Google Sheets 커넥터, `python3`와 `openpyxl`(`pip3 install openpyxl`)
- 아래 명령은 이 폴더에서 실행한다.

시트는 모두가 같이 쓰므로 고친 뒤 바로 반영하고 커밋한다. 시작하기 전에 이 저장소가 원격 최신인지 확인한다. 뒤처져 있으면 유저에게 알린다.

## "○○ 데이터 보여줘"
1. `python3 tools/sheet.py show <시트이름>` (이름은 `list`로 확인)
2. 출력된 requests를 Google Sheets 커넥터의 `update_spreadsheet`로, 각 range를 `update_values`로 그대로 보낸다.
3. `python3 tools/sheet.py check <시트이름>`이 "일치"인지 확인한 뒤 시트 링크를 전달한다.

`show`가 미반영 수정 때문에 중단되면 `--discard`를 쓰기 전에 유저에게 확인받는다.

## "시트 수정한 거 반영해줘"
1. `python3 tools/sheet.py pull <시트이름>`으로 변경 목록을 유저에게 보여주고 확인받는다.
2. 확인받은 뒤 `--apply`로 저장한다. 새 태그는 오타가 아닌지 확인받고 `--allow-new-tags`를 붙인다.
3. 출력된 `_meta` 값을 `update_values`로 보내고 `check`를 실행한다.
4. "함께 바뀐 탭 다시 띄우기"가 나오면 그 탭을 `show --discard`로 다시 띄운다.

"시트에 띄운 뒤 JSON이 바뀜"으로 중단되면 차이를 보고 시트 쪽 수정만 JSON에 직접 옮긴다.

## 시트 읽는 법
- 1행은 타입, 2행은 컬럼 이름, 3행부터 데이터다. 1~2행과 숨겨진 `_meta` 탭은 시트에서 고치지 않는다.
- `[솔라뱅크_화폐]` 같은 대괄호 값은 `data/_meta/id_map.json`의 ID 태그다.

## 번역 텍스트
- `Localization` 탭: 프리팹/코드에서 쓰는 키. 원본은 `data/GameData/Localization.json`. 프리팹은 `LocalizationText` 컴포넌트에 키를 지정하고, 코드에서 쓸 키만 `UseInCode`를 켠다.
- `LocalizationColumn` 탭: 데이터 시트의 `local_string` 컬럼에서 쓰는 키. 원본은 `data/GameData/LocalizationColumn.json`이다. 값이 있는 셀만 키가 생긴다.
- `LocalizationColumn`에서는 ko/en/ja만 고친다. 행 추가/삭제는 데이터 탭에서 한다. 다른 탭과 함께 `pull`할 수 없다.
- 데이터 탭을 `pull`하면 키와 en/ja가 자동으로 맞춰진다. en/ja는 키가 아니라 같은 ko를 따라간다.
- `pull` 결과에 "번역 확인 필요"나 "번역 삭제됨"이 나오면 `--apply` 전에 유저에게 보여준다.

## JSON 직접 수정
- 새 ID는 `data/_meta/id_map.json`에 최댓값+1로 추가한다. 기존 ID는 바꾸지 않는다.
- `local_string` 컬럼에는 키가 들어가고 실제 텍스트는 `data/GameData/LocalizationColumn.json`에 있다. 키는 `폴더.시트.참조컬럼값` 형식이고(`local_string;[MinigameType].Title`처럼 고정 글자를 붙여 같은 시트의 다른 컬럼과 구분할 수 있다), 참조 컬럼(Order 등)이 바뀌면 키도 함께 바꾼다.
- 컬럼 추가/삭제/타입 변경은 시트가 아니라 JSON에서 한다.
- 행을 직접 추가/삭제하면 `LocalizationColumn.json`의 키와 번역도 함께 추가/삭제한다. 이때는 자동으로 맞춰지지 않는다.
- 수정 후 `python3 tools/sheet.py validate`와 `selftest`를 통과해야 한다.

## 반영 후
- 컬럼, 타입, enum, `GameSetting` 항목, `UseInCode` 키가 바뀌면 Unity에서 `Lunaria > Json Data > [Generate Data from JSON Repository]` 실행이 필요하다고 알린다. `Generated/*.cs`는 직접 편집하지 않는다.
- 이 저장소를 먼저 커밋/푸시하고, `lunaria-client`에서 서브모듈과 생성된 코드를 함께 커밋한다.
