"""Notion 법학 자료 블록 색상 자동 적용 스크립트.

페이지 안의 블록을 훑어서 다음 규칙으로 색상을 일괄 적용한다.

[블록 색상]
  1. 판례번호 블록(예: "대법원 1997. 5. 30. 선고 97다2986 판결")
     -> 회색 배경(gray_background) + 텍스트 전체(서식 없는 부분만) 글자색 회색
     -> 그 부모 블록(판례 내용) -> 파란색 배경(blue_background) + 텍스트 전체(서식 없는 부분만) 글자색 회색
     (밑줄/볼드/다른 색 등 이미 서식이 있는 부분은 그대로 두고 나머지에만 적용)
  2. 조문 블록(예: "제141조(취소의 효과) ...", 앞에 이모지 허용) — quote 블록일 때만
     -> 회색 배경(gray_background), 조문명 부분만 볼드 처리
  3. 조문명 토글(예: "제750조 — 불법행위의 내용" 제목의 토글/중첩 불릿. toggle 블록,
     토글형 헤딩(heading_1/2/3+is_toggleable), 자식이 있는 bulleted/numbered_list_item
     모두 인식)
     -> 제목 텍스트 배경 초록(green_background)
     -> 토글/불릿들을 담고 있는 부모 블록 -> 블록 초록색 배경

[텍스트(인라인) 색상]
  4. 이모지만 들어 있는 괄호  (🚨🌟♥️)   -> 텍스트 배경 빨간색
     단, (⭕)(❌) 등 ⭕·❌로만 구성된 괄호는 예외로 색상 없음(다른 규칙보다 우선)
  5. 괄호 조문               (제145조)   -> 텍스트 배경 초록색
     ※ Notion은 텍스트 하나에 색상 값을 하나만 저장하므로
       "배경 초록 + 글자 회색" 동시 적용은 불가. 배경 초록을 적용한다.
  6. 대괄호                  [ABCD]      -> 텍스트 색상 회색
  7. 不可/可 괄호            (不可)(可)  -> 괄호 제외, 안쪽 텍스트만 글자색 빨간색
  8. ∵ 근거 괄호             (∵ABCDEFG) -> 괄호 포함 텍스트 배경 핑크색

사용법:
    python color_blocks.py <페이지 URL 또는 ID> [--dry-run]

토큰은 --token 인자, NOTION_TOKEN 환경변수, 또는 스크립트 옆 .env 파일의
NOTION_TOKEN=... 줄에서 읽는다.
"""

import argparse
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request

API = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"

# 블록 색상(color 속성)을 지원하는 블록 타입
COLORABLE = {
    "paragraph", "bulleted_list_item", "numbered_list_item",
    "quote", "toggle", "callout", "to_do",
    "heading_1", "heading_2", "heading_3",
}

# 사건번호 핵심 패턴: 97다2986, 2020두12345, 2019헌바117 ...
CASE_CORE = re.compile(r"\d{2,4}\s*[가-힣]{1,5}\s*\d+")
COURT_HINT = re.compile(
    r"(대법원|헌법재판소|헌재|고등법원|지방법원|가정법원|행정법원|특허법원|"
    r"회생법원|선고|판결|결정|전원합의체)"
)
CASE_ONLY = re.compile(r"\d{2,4}[가-힣]{1,5}\d+(\s*(판결|결정))?")

# 법원명으로 시작해 "...선고 사건번호(,사건번호...) 판결/결정"로 이어지는 문장 맨 앞부분.
# 이 뒤에 판시사항 요약처럼 긴 설명이 콜론과 함께 붙어 있어도(길이 제한 없이) 인식한다.
CASE_PREFIX = re.compile(
    r"^(?:대법원|헌법재판소|헌재|고등법원|지방법원|가정법원|행정법원|특허법원|회생법원)"
    r"[^\n]{0,60}?선고\s*"
    r"\d{2,4}\s*[가-힣]{1,5}\s*\d+(?:\s*,\s*\d{2,4}\s*[가-힣]{1,5}\s*\d+)*"
    r"\s*(?:전원합의체\s*)?(?:판결|결정)"
)

# 조문명: 제141조, 제10조의2, 제141조(취소의 효과) ...
STATUTE_HEAD = re.compile(r"^제\s*\d+\s*조(?:의\s*\d+)?\s*(?:\([^)]*\))?")


def normalize_for_match(text):
    """CJK 호환용 이체자(예: U+F967 '不') 등을 표준 문자로 정규화한다.
    PDF 등에서 복사한 한자가 육안으로는 같아 보여도 다른 코드포인트인 경우가 있어,
    패턴 매칭 시에만 이 정규화된 텍스트를 쓰고 실제 저장/출력은 원본 그대로 유지한다.
    NFKC가 글자 수를 바꾸면(리거처 등) 위치가 어긋나므로 그 경우 원본을 그대로 쓴다."""
    norm = unicodedata.normalize("NFKC", text)
    return norm if len(norm) == len(text) else text

# 이모지/기호 문자 (블록 맨 앞 장식용 + 괄호 안 판별용)
EMOJI = r"[‍️※←-⇿☀-➿⬀-⯿\U0001F000-\U0001FAFF]"
LEAD_TRIVIA = re.compile(r"^(?:\s|" + EMOJI + r")+")


def paren(inner):
    """반각 괄호 ( ) 와 전각 괄호 （ ） 를 모두 지원하는 패턴을 만든다."""
    return rf"(?:\({inner}\)|（{inner}）)"


def bracket(inner):
    """반각 대괄호 [ ] 와 전각 대괄호 ［ ］ 를 모두 지원하는 패턴을 만든다."""
    return rf"(?:\[{inner}\]|［{inner}］)"


# 인라인 색상 규칙: (패턴, 적용할 색)
INLINE_RULES = [
    (re.compile(paren(f"(?:{EMOJI})+")), "red_background"),  # (🚨🌟♥️) / （🚨🌟♥️）
    (re.compile(paren(r"제\s*\d+\s*조(?:의\s*\d+)?[^()（）]{0,15}")), "green_background"),  # (제145조)
    (re.compile(bracket(r"[^\[\]［］\n]{1,30}")), "gray"),     # [ABCD] / ［ABCD］
    (re.compile(r"(?<=[(（])(?:不可|可)(?=[)）])"), "red"),   # (不可)(可) -> 괄호 제외 안쪽만 빨간 글자색
    (re.compile(paren(r"∵[^()（）]{1,200}")), "pink_background"),  # (∵대리인의 대리행위 부재)
]

# 예외: (⭕)(❌) 등은 이모지 괄호로 보이지만 색상을 넣지 않는다.
# 다른 규칙(위 INLINE_RULES)보다 우선 적용되며, 기존에 잘못 색이 들어가 있었다면 벗겨낸다.
NO_COLOR_PATTERN = re.compile(paren(r"(?:[⭕❌]️?)+"))

TOKEN = None


def log(msg):
    print(msg)


def req(method, path, body=None):
    payload = json.dumps(body).encode() if body is not None else None
    for _ in range(5):
        r = urllib.request.Request(
            API + path, data=payload, method=method,
            headers={
                "Authorization": f"Bearer {TOKEN}",
                "Notion-Version": NOTION_VERSION,
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(r) as resp:
                return json.loads(resp.read().decode())
        except urllib.error.HTTPError as e:
            if e.code == 429:  # 요청 속도 제한 -> 잠시 대기 후 재시도
                time.sleep(float(e.headers.get("Retry-After", "1")))
                continue
            detail = e.read().decode(errors="replace")
            raise SystemExit(f"Notion API 오류 {e.code} ({method} {path}):\n{detail}")
    raise SystemExit("요청 속도 제한으로 재시도 횟수를 초과했습니다.")


def get_children(block_id):
    results, cursor = [], None
    while True:
        qs = "?page_size=100" + (f"&start_cursor={cursor}" if cursor else "")
        data = req("GET", f"/blocks/{block_id}/children{qs}")
        results += data["results"]
        if not data.get("has_more"):
            break
        cursor = data["next_cursor"]
    return results


def walk(block_id, parent, out):
    for b in get_children(block_id):
        out.append((b, parent))
        if b.get("has_children") and b["type"] not in ("child_page", "child_database"):
            walk(b["id"], b, out)


def rich_text_of(block):
    return block.get(block["type"], {}).get("rich_text", [])


def plain_text(block):
    return "".join(seg.get("plain_text", "") for seg in rich_text_of(block))


def strip_trivia(text):
    """앞머리의 공백/이모지를 제거한 본문 시작 위치와 본문을 돌려준다."""
    m = LEAD_TRIVIA.match(text)
    start = m.end() if m else 0
    return start, text[start:]


def is_case_number(text):
    t = normalize_for_match(text.strip())
    if not t:
        return False
    # 법원명+선고+사건번호+판결/결정으로 "시작"하면, 뒤에 판시사항 요약처럼 긴
    # 설명이 붙어 있어도(길이 제한 없이) 판례번호 블록으로 인정한다.
    _, core = strip_trivia(t)
    if CASE_PREFIX.match(core):
        return True
    if len(t) > 100:
        return False
    if CASE_ONLY.fullmatch(t):
        return True
    return bool(CASE_CORE.search(t) and COURT_HINT.search(t))


def is_statute(text):
    text = normalize_for_match(text)
    _, core = strip_trivia(text)
    return bool(STATUTE_HEAD.match(core))


# ---------------------------------------------------------------- rich text --

def mk_seg(content, base_ann=None, color=None):
    seg = {"type": "text", "text": {"content": content}}
    ann = dict(base_ann or {})
    ann.pop("color", None)
    if color:
        ann["color"] = color
    if ann:
        seg["annotations"] = ann
    return seg


def clean_segments(segments):
    """API 응답의 rich_text를 다시 쓸 수 있는 형태로 복사한다.
    멘션/수식 등 text 타입이 아닌 세그먼트가 섞여 있으면 None (건드리지 않음)."""
    out = []
    for seg in segments:
        if seg.get("type") != "text":
            return None
        a = seg.get("annotations", {})
        ann = {k: v for k, v in a.items() if v and k != "color"}
        if a.get("color") and a["color"] != "default":
            ann["color"] = a["color"]
        s = {"type": "text", "text": {"content": seg["text"]["content"]}}
        if seg["text"].get("link"):
            s["text"]["link"] = {"url": seg["text"]["link"]["url"]}
        if ann:
            s["annotations"] = ann
        out.append(s)
    return out


def seg_ann(seg):
    return seg.get("annotations", {})


def annotate_inline(segments):
    """INLINE_RULES에 맞는 구간에 텍스트 색상을 입힌다.
    (segments는 clean_segments를 거친 쓰기 가능한 형태여야 함)

    Notion은 서식 없는 문장도 여러 rich_text 세그먼트로 쪼개 저장하는 경우가 흔하다.
    "(不可)"처럼 "(" 와 "不可)" 가 서로 다른 세그먼트에 나뉘어 있으면 세그먼트 단위로
    패턴 매칭할 때 lookahead/lookbehind가 경계를 못 넘어가 놓친다. 그래서 전체 텍스트를
    이어붙여 매칭한 뒤, 원래 세그먼트 경계와 매칭 경계를 합쳐서 다시 분할한다.

    반환: (새 rich_text, 변경 여부)"""
    if not segments:
        return segments, False

    offsets, pos = [], 0
    for seg in segments:
        offsets.append(pos)
        pos += len(seg["text"]["content"])
    full_text = "".join(seg["text"]["content"] for seg in segments)
    if not full_text:
        return segments, False
    # 매칭에만 정규화된 텍스트를 쓴다 (CJK 호환 이체자 등). 실제 잘라내는 내용은
    # 항상 원본 full_text에서 가져오므로 글자 모양 자체는 절대 바뀌지 않는다.
    match_text = normalize_for_match(full_text)

    def seg_index_at(p):
        lo, hi = 0, len(offsets) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if offsets[mid] <= p:
                lo = mid
            else:
                hi = mid - 1
        return lo

    def ann_at(p):
        return seg_ann(segments[seg_index_at(p)])

    def link_at(p):
        return segments[seg_index_at(p)]["text"].get("link")

    def has_link(s, e):
        return any(link_at(p) for p in range(s, e))

    no_color_spans = [(m.start(), m.end()) for m in NO_COLOR_PATTERN.finditer(match_text)]

    def overlaps_no_color(s, e):
        return any(s < ne and ns < e for ns, ne in no_color_spans)

    matches = []
    for pat, color in INLINE_RULES:
        for m in pat.finditer(match_text):
            s, e = m.start(), m.end()
            if overlaps_no_color(s, e) or has_link(s, e):
                continue  # (⭕)(❌) 예외 구간 및 링크 위에는 적용하지 않는다
            matches.append((s, e, color))
    for s, e in no_color_spans:
        if has_link(s, e):
            continue
        matches.append((s, e, None))  # 색상 없음(기존 색이 있으면 제거)
    matches.sort(key=lambda t: (t[0], t[1], t[2] or ""))

    picked, last = [], 0
    for s, e, color in matches:
        if s < last:
            continue
        if color is None:
            # (⭕)(❌) 예외: 스크립트가 실수로 색을 넣었을 수 있으므로 항상 벗겨낸다
            if all(ann_at(p).get("color") in (None, "default") for p in range(s, e)):
                continue  # 이미 색이 없으면 변경 불필요
        else:
            # 그 외 규칙: 이미 다른 색(수동 지정 포함)이 있으면 건드리지 않는다
            if any(ann_at(p).get("color") not in (None, "default") for p in range(s, e)):
                continue
        picked.append((s, e, color))
        last = e

    if not picked:
        return segments, False

    boundaries = set(offsets)
    boundaries.add(len(full_text))
    for s, e, _ in picked:
        boundaries.add(s)
        boundaries.add(e)
    boundaries = sorted(boundaries)

    out, pi = [], 0
    for i in range(len(boundaries) - 1):
        s, e = boundaries[i], boundaries[i + 1]
        if s >= e:
            continue
        while pi < len(picked) and picked[pi][1] <= s:
            pi += 1
        base_ann = ann_at(s)
        color = picked[pi][2] if pi < len(picked) and picked[pi][0] <= s < picked[pi][1] \
            else base_ann.get("color")
        seg_out = mk_seg(full_text[s:e], base_ann, color)
        link = link_at(s)
        if link:
            seg_out["text"]["link"] = {"url": link["url"]}
        out.append(seg_out)

    return out, True


def recolor_all(block, color):
    """블록 텍스트 중 서식/색상이 전혀 없는(plain) 세그먼트에만 지정 색을 입힌다.
    이미 밑줄/볼드/다른 색·링크 등이 있는 세그먼트는 건드리지 않고 그대로 둔다.
    (Notion 세그먼트는 서식이 다르면 항상 별도 세그먼트로 나뉘어 있으므로, 세그먼트
    단위로만 판단해도 "일부만 서식이 있는 문장"을 정확히 처리할 수 있다.)
    바뀐 부분이 하나도 없으면 None."""
    segments = clean_segments(rich_text_of(block))
    if segments is None or not segments:
        return None

    def is_plain(seg):
        a = seg_ann(seg)
        return (
            not seg["text"].get("link")
            and not any(a.get(k) for k in ("bold", "italic", "strikethrough", "underline", "code"))
            and a.get("color") in (None, "default")
        )

    out, changed = [], False
    for seg in segments:
        if is_plain(seg):
            out.append(mk_seg(seg["text"]["content"], seg_ann(seg), color))
            changed = True
        else:
            out.append(seg)
    return out if changed else None


def is_plain_segments(segments):
    """모든 세그먼트가 서식/색상 없는 일반 텍스트인지 (기존 서식·수동 색상 보호용)."""
    for seg in segments:
        if seg["text"].get("link"):
            return False
        a = seg_ann(seg)
        if any(a.get(k) for k in ("bold", "italic", "strikethrough", "underline", "code")):
            return False
        if a.get("color") not in (None, "default"):
            return False
    return True


def bold_statute_header(block):
    """조문명 부분만 볼드 처리한 새 rich_text를 만든다. 손댈 필요 없으면 None.
    앞머리 이모지(🌟 등)는 볼드 범위에서 제외한다."""
    plain = plain_text(block)
    start, core = strip_trivia(plain)
    m = STATUTE_HEAD.match(core)
    if not m:
        return None
    segments = clean_segments(rich_text_of(block))
    if segments is None or not is_plain_segments(segments):
        return None  # 이미 서식이 있으면 덮어쓰지 않음
    header_s, header_e = start, start + m.end()
    rt = []
    if header_s:
        rt.append(mk_seg(plain[:header_s]))
    rt.append(mk_seg(plain[header_s:header_e], {"bold": True}))
    rest = plain[header_e:]
    for i in range(0, len(rest), 2000):  # rich_text 세그먼트당 2000자 제한
        rt.append(mk_seg(rest[i:i + 2000]))
    return rt


# --------------------------------------------------------------------- main --

def extract_page_id(arg):
    # 쿼리스트링/앵커 제거 후, URL 맨 끝에 붙는 32자리 ID만 정확히 찾는다.
    # (하이픈을 지우고 앞에서부터 32글자를 찾으면 슬러그 안의 숫자
    #  -예: "AI-1-<id>"의 "1"- 때문에 잘못된 위치에서 잘릴 수 있다.)
    url_part = arg.split("?", 1)[0].split("#", 1)[0].rstrip("/")
    m = re.search(
        r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
        url_part, re.IGNORECASE,
    )
    if m:
        return m.group(0).replace("-", "").lower()
    m = re.search(r"(?:^|[^0-9a-f])([0-9a-f]{32})$", url_part, re.IGNORECASE)
    if m:
        return m.group(1).lower()
    raise SystemExit(f"페이지 ID를 찾을 수 없습니다: {arg}")


def load_token(cli_token):
    if cli_token:
        return cli_token
    if os.environ.get("NOTION_TOKEN"):
        return os.environ["NOTION_TOKEN"]
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if os.path.exists(env_path):
        with open(env_path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith("NOTION_TOKEN="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit(
        "Notion 토큰이 없습니다. .env 파일에 NOTION_TOKEN=... 을 넣거나 "
        "--token 인자 또는 NOTION_TOKEN 환경변수를 사용하세요."
    )


def inspect_blocks(blocks, needle):
    """needle이 포함된 블록을 찾아 원본을 문자 코드포인트까지 그대로 출력한다.
    plain_text가 아니라 블록 전체 JSON 문자열에서 검색하므로 테이블 셀, 캡션 등
    rich_text_of()가 못 읽는 위치에 있어도 찾아낸다. 진단 전용, 아무 것도 수정하지 않는다."""
    found = 0
    for block, parent in blocks:
        raw = json.dumps(block, ensure_ascii=False)
        if needle not in raw:
            continue
        found += 1
        log(f"\n=== 블록 {found}: type={block['type']}  id={block['id']} ===")

        segs = rich_text_of(block)
        if segs:
            log(f"plain_text: {plain_text(block)!r}")
            log(f"세그먼트 수: {len(segs)}")
            for i, seg in enumerate(segs):
                content = seg.get("text", {}).get("content", "")
                ann = seg.get("annotations", {})
                log(f"  [{i}] type={seg.get('type')} content={content!r}")
                log(f"      annotations={ann}")
                codepoints = " ".join(f"U+{ord(c):04X}({c})" for c in content)
                log(f"      codepoints: {codepoints}")
        else:
            # rich_text_of()가 못 읽는 타입(table_row 등) -> 원본 JSON을 그대로 보여준다
            log("이 블록은 일반 rich_text 필드가 없습니다 (표 셀 등일 수 있음). 원본:")
            log(json.dumps(block, ensure_ascii=False, indent=2))
    if not found:
        log(f"'{needle}' 을(를) 포함한 블록을 찾지 못했습니다.")
        log("-> 이 페이지가 아니라 다른 페이지에 있거나, 연결(Connections)이 "
            "안 된 다른 하위 페이지에 있을 수 있습니다.")
    else:
        log(f"\n총 {found}개 블록에서 발견.")


def main():
    global TOKEN
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    ap = argparse.ArgumentParser(description="Notion 블록 색상 일괄 적용")
    ap.add_argument("page", help="Notion 페이지 URL 또는 ID")
    ap.add_argument("--dry-run", action="store_true", help="변경 없이 대상만 출력")
    ap.add_argument("--token", help="Notion Integration 토큰")
    ap.add_argument(
        "--inspect",
        metavar="TEXT",
        help="색이 안 먹히는 블록을 진단: TEXT가 포함된 블록의 rich_text 원본과 "
             "문자 코드(코드포인트)를 그대로 출력하고 종료. 쉼표로 여러 검색어를 "
             "동시에 넣을 수 있다 (예: --inspect 不,可  또는 --inspect 不可,不,可)",
    )
    args = ap.parse_args()

    TOKEN = load_token(args.token)
    page_id = extract_page_id(args.page)
    formatted = f"{page_id[:8]}-{page_id[8:12]}-{page_id[12:16]}-{page_id[16:20]}-{page_id[20:]}"
    log(f"대상 페이지 ID: {formatted}  (URL과 일치하는지 확인하세요)")

    log("페이지 블록을 읽는 중...")
    blocks = []
    walk(page_id, None, blocks)
    log(f"블록 {len(blocks)}개 발견")

    if args.inspect:
        for needle in args.inspect.split(","):
            needle = needle.strip()
            if not needle:
                continue
            log(f"\n{'=' * 10} 검색어: {needle!r} {'=' * 10}")
            inspect_blocks(blocks, needle)
        return

    updates = {}  # block_id -> {"block", "color", "rich_text", "labels"}

    def plan(block, color=None, label=None, rich_text=None):
        bt = block["type"]
        if bt not in COLORABLE:
            return
        u = updates.setdefault(
            block["id"], {"block": block, "color": None, "rich_text": None, "labels": []}
        )
        if color:
            cur = block.get(bt, {}).get("color", "default")
            # 이미 다른 색(수동 지정 포함)이 칠해져 있으면 건드리지 않는다.
            if cur == "default":
                u["color"] = color
        if rich_text is not None:
            u["rich_text"] = rich_text
        if label and label not in u["labels"]:
            u["labels"].append(label)

    for block, parent in blocks:
        if block["type"] not in COLORABLE:
            continue
        text = plain_text(block)
        new_rt = None

        is_toggle_like = block["type"] == "toggle" or (
            block["type"] in ("heading_1", "heading_2", "heading_3")
            and block.get(block["type"], {}).get("is_toggleable")
        ) or (
            # 실제 toggle이 아니라 중첩 불릿(◦/▪) 안에 자식 블록(조문 인용)을 담은
            # bulleted/numbered_list_item 형태로 만드는 경우도 흔하다.
            block["type"] in ("bulleted_list_item", "numbered_list_item")
            and block.get("has_children")
        )
        if is_toggle_like and is_statute(text):
            # 조문명 토글: 제목 전체 텍스트 배경 초록 + 부모 블록 초록 배경
            plan(block, label="조문명(제목 초록 배경)", rich_text=recolor_all(block, "green_background"))
            if parent is not None:
                plan(parent, "green_background", "조문 묶음 블록")
            continue

        if is_case_number(text):
            new_rt = recolor_all(block, "gray")
            plan(block, "gray_background", "판례번호", rich_text=new_rt)
            if parent is not None:
                plan(parent, "blue_background", "판례 내용",
                     rich_text=recolor_all(parent, "gray"))
        elif block["type"] == "quote" and is_statute(text):
            new_rt = bold_statute_header(block)
            plan(block, "gray_background", "조문", rich_text=new_rt)

        # 인라인 강조: (이모지), (제n조), [텍스트]
        base = new_rt if new_rt is not None else clean_segments(rich_text_of(block))
        if base:
            rt2, changed = annotate_inline(base)
            if changed:
                plan(block, label="인라인 강조", rich_text=rt2)

    updates = {k: u for k, u in updates.items() if u["color"] or u["rich_text"]}
    if not updates:
        log("변경할 블록이 없습니다. (패턴에 맞는 블록이 없거나 이미 적용됨)")
        return

    for u in updates.values():
        preview = plain_text(u["block"]).strip().replace("\n", " ")[:40]
        what = " / ".join(u["labels"])
        color = f" -> {u['color']}" if u["color"] else ""
        log(f"  [{what}]{color}  \"{preview}\"")

    if args.dry_run:
        log(f"\n(dry-run) 총 {len(updates)}개 블록이 변경 대상입니다. 실제 변경은 하지 않았습니다.")
        return

    log(f"\n{len(updates)}개 블록에 적용 중...")
    for u in updates.values():
        block, bt = u["block"], u["block"]["type"]
        body = {bt: {}}
        if u["color"]:
            body[bt]["color"] = u["color"]
        # Notion API requires rich_text when patching text blocks, even if unchanged
        rt = u["rich_text"] if u["rich_text"] is not None else block.get(bt, {}).get("rich_text")
        if rt is not None:
            body[bt]["rich_text"] = rt
        req("PATCH", f"/blocks/{block['id']}", body)
        time.sleep(0.34)  # Notion API 속도 제한(약 3req/s) 준수
    log("완료!")


if __name__ == "__main__":
    main()
