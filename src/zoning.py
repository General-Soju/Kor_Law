"""zoning.py — 수집된 조례/시행령 md에서 용도지역별 건폐율·용적률을 파싱한다.

calculate_maximum_far가 하드코딩 테이블 대신 이 모듈을 통해 값을 얻어,
데이터 재수집 시 자동으로 최신 법규 수치를 반영한다.
파싱이 실패하거나 빈약하면 하드코딩 fallback을 사용해 안전하게 동작한다.

출처:
- 서울 건폐율/용적률: 「서울특별시 도시계획 조례」 제44조 / 제48조
- 전국 법정상한:     「국토의 계획 및 이용에 관한 법률 시행령」 제84조 / 제85조
"""
import os
import re
import glob

from paths import BASE_DIR, DATA_DIR  # 실행환경(개발/exe) 무관 경로 해석

# ── 하드코딩 fallback (파싱 실패/누락 시) ──────────────────────────────
_FALLBACK_NATIONAL = {
    "제1종전용주거지역": (50, 100), "제2종전용주거지역": (50, 150),
    "제1종일반주거지역": (60, 200), "제2종일반주거지역": (60, 250),
    "제3종일반주거지역": (50, 300), "준주거지역": (70, 500),
    "중심상업지역": (90, 1500), "일반상업지역": (80, 1300),
    "근린상업지역": (70, 900), "유통상업지역": (80, 1100),
    "전용공업지역": (70, 300), "일반공업지역": (70, 350), "준공업지역": (70, 400),
    "보전녹지지역": (20, 80), "생산녹지지역": (20, 100), "자연녹지지역": (20, 100),
    "보전관리지역": (20, 80), "생산관리지역": (20, 80), "계획관리지역": (40, 100),
    "농림지역": (20, 80), "자연환경보전지역": (20, 80),
}
_FALLBACK_SEOUL = {
    "제1종전용주거지역": (50, 100), "제2종전용주거지역": (40, 120),
    "제1종일반주거지역": (60, 150), "제2종일반주거지역": (60, 200),
    "제3종일반주거지역": (50, 250), "준주거지역": (60, 400),
    "중심상업지역": (60, 1000), "일반상업지역": (60, 800),
    "근린상업지역": (60, 600), "유통상업지역": (60, 600),
    "전용공업지역": (60, 200), "일반공업지역": (60, 200), "준공업지역": (60, 400),
    "보전녹지지역": (20, 50), "생산녹지지역": (20, 50), "자연녹지지역": (20, 50),
}
_FALLBACK_SEOUL_DOWNTOWN = {"중심상업지역": 800, "일반상업지역": 600, "근린상업지역": 500, "유통상업지역": 500}

_LINE_RE = re.compile(r'^\s*\d+\.\s*(\S*?지역)\s*[:：]\s*(.+)$')
_PCT_RE = re.compile(r'([\d천,]+)\s*퍼센트')


def _to_int_pct(s: str) -> int:
    """'1천300' -> 1300, '1천' -> 1000, '800' -> 800."""
    s = s.replace(",", "").strip()
    if "천" in s:
        a, _, b = s.partition("천")
        return (int(a) if a.strip() else 1) * 1000 + (int(b) if b.strip() else 0)
    return int(s)


def _find_article_md(law_substr: str, article: str):
    hits = glob.glob(os.path.join(DATA_DIR, f"**/*{law_substr}*/md/*_{article}.md"), recursive=True)
    return hits[0] if hits else None


def _parse(md_path, mode: str):
    """mode: 'bcr'(첫 퍼센트), 'far_range'(이상~이하 중 최대), 'far_seoul'(단일값+서울도심).
    반환: (값dict, 서울도심dict)."""
    out, downtown = {}, {}
    if not md_path or not os.path.exists(md_path):
        return out, downtown
    with open(md_path, encoding="utf-8") as f:
        for line in f:
            m = _LINE_RE.match(line)
            if not m:
                continue
            zone, rest = m.group(1), m.group(2)
            main = rest.split("(")[0]   # 괄호(서울도심 등) 분리
            nums = [_to_int_pct(n) for n in _PCT_RE.findall(main)]
            if not nums:
                continue
            if mode == "far_range":
                out[zone] = max(nums)          # 'X 이상 Y 이하' -> Y
            else:
                out[zone] = nums[0]            # bcr / far_seoul -> 첫 값
            if mode == "far_seoul":
                dm = re.search(r'서울도심\s*[:：]\s*([\d천,]+)\s*퍼센트', rest)
                if dm:
                    downtown[zone] = _to_int_pct(dm.group(1))
    return out, downtown


def _merge_limits(bcr: dict, far: dict, fallback: dict, min_zones: int) -> dict:
    limits = {z: (bcr[z], far[z]) for z in (set(bcr) & set(far))}
    if len(limits) < min_zones:           # 파싱 빈약 -> 전체 fallback
        return dict(fallback)
    for z, v in fallback.items():         # 누락 zone만 fallback 보충
        limits.setdefault(z, v)
    return limits


_cache = {}

def get_national_limits() -> dict:
    if "national" not in _cache:
        bcr, _ = _parse(_find_article_md("국토의_계획_및_이용에_관한_법률_시행령", "제84조"), "bcr")
        far, _ = _parse(_find_article_md("국토의_계획_및_이용에_관한_법률_시행령", "제85조"), "far_range")
        _cache["national"] = _merge_limits(bcr, far, _FALLBACK_NATIONAL, 15)
    return _cache["national"]


def get_seoul_limits():
    """반환: (용도지역->(건폐율%,용적률%), 서울도심 용적률 특례 dict)."""
    if "seoul" not in _cache:
        bcr, _ = _parse(_find_article_md("서울특별시_도시계획_조례", "제44조"), "bcr")
        far, downtown = _parse(_find_article_md("서울특별시_도시계획_조례", "제48조"), "far_seoul")
        limits = _merge_limits(bcr, far, _FALLBACK_SEOUL, 12)
        _cache["seoul"] = (limits, downtown or dict(_FALLBACK_SEOUL_DOWNTOWN))
    return _cache["seoul"]


def source_status() -> dict:
    """파싱이 실제 md에서 됐는지(데이터 기반) vs fallback인지 진단."""
    nat84 = _find_article_md("국토의_계획_및_이용에_관한_법률_시행령", "제84조")
    seo44 = _find_article_md("서울특별시_도시계획_조례", "제44조")
    return {
        "national_source": "data" if nat84 else "fallback",
        "seoul_source": "data" if seo44 else "fallback",
        "national_zones": len(get_national_limits()),
        "seoul_zones": len(get_seoul_limits()[0]),
    }


# ── 타 지자체 도시계획 조례 파싱 ──────────────────────────────────
_CITY_FOLDERS = {
    "부산": ("부산광역시", "부산광역시_도시계획_조례"),
    "인천": ("인천광역시", "인천광역시_도시계획_조례"),
    "대구": ("대구광역시", "대구광역시_도시계획_조례"),
    "전주": ("전주시", "전주시_도시계획_조례"),
    "군산": ("군산시", "군산시_도시계획_조례"),
}
_EXCLUDE_TITLE = ("특례", "완화", "강화", "성장관리", "세분")


def _extract_pct(s: str):
    """'50퍼센트 이하'->50, '100분의 40'->40, '1천300퍼센트'->1300. 첫 값."""
    m = re.search(r'100\s*분의\s*(\d+)', s)
    if m:
        return int(m.group(1))
    m = re.search(r'([\d천,]+)\s*퍼센트', s)
    return _to_int_pct(m.group(1)) if m else None


def _find_main_zone_article(folder_substr: str, kind: str):
    """제목에 '용도지역'+kind 포함, 특례/완화류 제외, 용도지역 항목이 가장 많은 조문 md 경로."""
    best, best_n = None, 0
    for f in glob.glob(os.path.join(DATA_DIR, f"**/*{folder_substr}*/md/*.md"), recursive=True):
        try:
            lines = open(f, encoding="utf-8").read().splitlines()
        except OSError:
            continue
        title = lines[0] if lines else ""
        if kind not in title or "용도지역" not in title or any(x in title for x in _EXCLUDE_TITLE):
            continue
        n = sum(1 for l in lines if _LINE_RE.match(l))
        if n > best_n:
            best, best_n = f, n
    return best


def _parse_zone_values(md_path) -> dict:
    out = {}
    if not md_path or not os.path.exists(md_path):
        return out
    with open(md_path, encoding="utf-8") as f:
        for line in f:
            m = _LINE_RE.match(line)
            if not m:
                continue
            val = _extract_pct(m.group(2).split("(")[0])
            if val is not None:
                out[m.group(1)] = val
    return out


def _parse_city(folder_substr: str) -> dict:
    bcr = _parse_zone_values(_find_main_zone_article(folder_substr, "건폐율"))
    far = _parse_zone_values(_find_main_zone_article(folder_substr, "용적률"))
    return {z: (bcr[z], far[z]) for z in (set(bcr) & set(far))}


def get_city_limits(region: str):
    """region 문자열에 포함된 도시의 도시계획 조례 limits. 반환 (도시표시명, limits) 또는 (None, None)."""
    for key, (disp, folder) in _CITY_FOLDERS.items():
        if key in str(region):
            ck = ("city", key)
            if ck not in _cache:
                _cache[ck] = _parse_city(folder)
            return (disp, _cache[ck]) if _cache[ck] else (None, None)
    return (None, None)


def supported_regions() -> list:
    return ["서울특별시"] + [disp for disp, _ in _CITY_FOLDERS.values()]


if __name__ == "__main__":
    import json
    nat = get_national_limits()
    seo, dt = get_seoul_limits()
    print("status:", json.dumps(source_status(), ensure_ascii=False))
    print("national 일반상업:", nat.get("일반상업지역"), "| 계획관리:", nat.get("계획관리지역"))
    print("seoul 일반상업:", seo.get("일반상업지역"), "| 2종일반주거:", seo.get("제2종일반주거지역"))
    print("seoul downtown:", json.dumps(dt, ensure_ascii=False))
    # fallback 대조(회귀)
    print("national == fallback:", nat == _FALLBACK_NATIONAL)
    print("seoul == fallback:", seo == _FALLBACK_SEOUL)
    print("downtown == fallback:", dt == _FALLBACK_SEOUL_DOWNTOWN)
