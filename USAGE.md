# 사용 설명서 (새 컴퓨터에서 시작하기)

`color_blocks.py`를 처음 쓰거나, 다른 컴퓨터로 옮겨서 이어서 쓸 때 보는 문서.
규칙 자체(어떤 텍스트에 어떤 색이 적용되는지)는 [notion.md](notion.md)를 참고.

## 최초 1회 설정 (새 노트북에서)

### ① 저장소 clone

```bash
git clone https://github.com/hankchoi92-ux/Notion_Block.git
cd Notion_Block
```

### ② Notion API 토큰 발급

1. https://www.notion.so/my-integrations 접속
2. **새 API 통합** 생성 (워크스페이스 선택, 권한은 "콘텐츠 읽기/업데이트"면 충분)
3. 발급된 토큰(`ntn_...`) 복사

### ③ 토큰을 `.env`에 저장

```bash
copy .env.example .env
```

`.env` 파일을 열어 `NOTION_TOKEN=` 뒤에 방금 복사한 토큰을 붙여넣는다.

`.env`는 `.gitignore`에 등록되어 있어 GitHub에는 올라가지 않는다. 노트북을 옮길 때마다
이 파일은 매번 새로 만들어야 한다.

### ④ 색칠할 Notion 페이지에 통합 연결

색칠하려는 **최상위** Notion 페이지에서 우측 상단 `⋯` → `연결(Connections)` → `연결 추가`
→ 방금 만든 통합 선택. 최상위 페이지에 한 번만 연결하면 하위 페이지 전체에 자동 적용된다.

### ⑤ Python

표준 라이브러리(`urllib`, `json`, `re` 등)만 사용하므로 별도 `pip install`은 필요 없다.
Python 3만 설치되어 있으면 바로 실행 가능.

## 실제 사용 (매번)

### 1) 미리보기 (변경 없이 대상만 확인)

```bash
python color_blocks.py <Notion 페이지 URL> --dry-run
```

### 2) 실제 적용

```bash
python color_blocks.py <Notion 페이지 URL>
```

- 페이지 URL은 Notion에서 `Ctrl+L` 또는 `⋯ → 링크 복사`로 얻는다.
- 이미 색이 적용된 블록은 자동으로 건너뛰므로, 같은 페이지에 여러 번 실행해도 안전하다
  (재실행 가능).

### 3) 색이 안 먹힐 때 진단

```bash
python color_blocks.py <Notion 페이지 URL> --inspect 검색어
```

`검색어`가 포함된 블록의 rich_text 원본과 문자 코드(코드포인트)를 그대로 출력한다.
쉼표로 여러 검색어를 동시에 넣을 수 있다 (예: `--inspect 不,可`).
CJK 호환 이체자(PDF에서 복사한 한자가 코드포인트만 다른 경우) 등을 확인할 때 쓴다.

## 자주 겪는 문제

| 증상 | 원인 / 해결 |
|---|---|
| `Notion 토큰이 없습니다` 에러 | `.env` 파일이 없거나 `NOTION_TOKEN=` 줄이 없음. ②③단계 다시 확인 |
| `페이지 ID를 찾을 수 없습니다` 에러 | 페이지 URL이 잘못 복사됨. `⋯ → 링크 복사`로 다시 복사 |
| 실행은 되는데 아무 것도 안 바뀜 | 통합이 해당 페이지에 연결 안 됨(④단계), 또는 이미 색이 다 적용된 상태 |
| 일부 블록만 색이 안 들어감 | 이미 다른 색이 수동으로 칠해져 있으면 보호를 위해 건너뜀 (의도된 동작) |
| 특정 한자/기호에만 색이 안 먹힘 | PDF 복사본이 호환용 이체자일 수 있음. `--inspect`로 코드포인트 확인 |
