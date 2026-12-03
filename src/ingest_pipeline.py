import os
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
import re
import unicodedata

import json
from paths import DATA_DIR, TARGET_JSON_PATH, get_oc_key  # 경로 + 사용자 OC 키(법제처)

BASE_OUTPUT_DIR = DATA_DIR

# 행정규칙명 등에 섞여 쓰이는 가운뎃점 변형들을 표준 MIDDLE DOT(·)으로 통일
_DOT_VARIANTS = "ㆍ・‧⋅∙･ᆞ"
_NAME_SUFFIXES = ["고시", "훈령", "예규", "규정", "지침", "공고"]

# target별 (검색결과 컨테이너 태그, 이름 태그, 상세조회에 쓸 ID 태그)
# 주의: admrul 상세(lawService.do)는 '행정규칙ID'가 아니라 '행정규칙일련번호'를 ID로 받는다.
_TARGET_FIELDS = {
    "ordin":  ("law",    "자치법규명", "자치법규ID"),
    "law":    ("law",    "법령명한글", "법령ID"),
    "admrul": ("admrul", "행정규칙명", "행정규칙일련번호"),
}

def _norm(s):
    """가운뎃점 통일 → NFKC 정규화 → 공백 축약. (가운뎃점 치환을 NFKC보다 먼저 해야 함)"""
    if not s:
        return ""
    for ch in _DOT_VARIANTS:
        s = s.replace(ch, "·")
    s = unicodedata.normalize("NFKC", s)
    return re.sub(r"\s+", " ", s).strip()

def load_target_data():
    if not os.path.exists(TARGET_JSON_PATH):
        return {}
    with open(TARGET_JSON_PATH, "r", encoding="utf-8") as f:
        return json.load(f)

TARGET_DATA = load_target_data()

def get_law_id(query, target):
    fields = _TARGET_FIELDS.get(target)
    if not fields:
        return None
    container, name_tag, id_tag = fields
    encoded_query = urllib.parse.quote(query)

    candidates = []  # [(name, id)]
    for page in range(1, 10):
        search_url = f"https://www.law.go.kr/DRF/lawSearch.do?OC={get_oc_key()}&target={target}&type=XML&query={encoded_query}&page={page}"
        try:
            req = urllib.request.Request(search_url)
            with urllib.request.urlopen(req, timeout=30) as response:
                root = ET.fromstring(response.read())
        except Exception as e:
            print(f"Error during search for {query}:", e)
            break

        rows = root.findall(container)
        if not rows:
            break
        for row in rows:
            name = row.findtext(name_tag)
            law_id = row.findtext(id_tag)
            if name and law_id:
                candidates.append((name, law_id))

    if not candidates:
        return None

    nq = _norm(query)
    # 1) 원문 정확일치 (기존 law/ordin 동작 보존)
    for name, law_id in candidates:
        if name == query:
            return law_id
    # 2) 정규화 정확일치 (가운뎃점/공백/호환문자 차이 흡수: 예) '실내건축의 구조ㆍ시공방법…')
    for name, law_id in candidates:
        if _norm(name) == nq:
            return law_id
    # 3) 정규화 + 알려진 접미사 ('범죄예방 건축기준' → '범죄예방 건축기준 고시'), 가장 짧은 이름 우선
    best = None
    for name, law_id in candidates:
        nname = _norm(name)
        for suf in _NAME_SUFFIXES:
            if nname == nq + " " + suf:
                if best is None or len(name) < len(best[0]):
                    best = (name, law_id)
    return best[1] if best else None

def search_catalog(query, target, max_pages=3):
    """법제처 검색 API로 '제목 카탈로그'만 수집한다(제목+ID+소관/지자체+시행일자). 본문은 받지 않음.
    선택 수집 UI의 발견(discovery) 단계용. 반환: [{name, id, target, org, date}]."""
    fields = _TARGET_FIELDS.get(target)
    if not fields:
        return []
    container, name_tag, id_tag = fields
    org_tag = "지자체기관명" if target == "ordin" else "소관부처명"
    encoded = urllib.parse.quote(query)
    out, seen = [], set()
    for page in range(1, max_pages + 1):
        url = (f"https://www.law.go.kr/DRF/lawSearch.do?OC={get_oc_key()}&target={target}"
               f"&type=XML&query={encoded}&display=100&page={page}")
        try:
            with urllib.request.urlopen(urllib.request.Request(url), timeout=15) as resp:
                root = ET.fromstring(resp.read())
        except Exception as e:
            print(f"catalog search error for {query}/{target}:", e)
            break
        rows = root.findall(container)
        if not rows:
            break
        for r in rows:
            name = r.findtext(name_tag)
            rid = r.findtext(id_tag)
            if not name or not rid or name in seen:
                continue
            seen.add(name)
            out.append({
                "name": name, "id": rid, "target": target,
                "org": (r.findtext(org_tag) or "").strip(),
                "date": (r.findtext("시행일자") or "").strip(),
            })
    return out


def parse_and_save_articles(root, md_dir, law_name, safe_law_name):
    # '조' 태그와 '조문' 태그를 모두 찾음 (자치법규와 국가법령/행정규칙 차이)
    articles = root.findall('.//조')
    if not articles:
        articles = root.findall('.//조문단위')
    if not articles:
        articles = root.findall('.//조문')
        
    saved_count = 0
    if not articles:
        return saved_count
        
    for article in articles:
        jo_no_elem = article.find('조문번호')
        jo_yn_elem = article.find('조문여부')
        
        # 제목: '조제목' 또는 '조문제목'
        title_elem = article.find('조제목')
        if title_elem is None:
            title_elem = article.find('조문제목')
            
        # 본문 전체 추출 ('항', '호', '목' 포함)
        jo_content_elem = article.find('조내용')
        if jo_content_elem is None:
            jo_content_elem = article.find('조문내용')
            
        full_content = ""
        if jo_content_elem is not None and jo_content_elem.text:
            full_content += jo_content_elem.text.strip() + "\n\n"
            
        for child in article:
            if child.tag == '항':
                hang_content = child.find('항내용')
                if hang_content is not None and hang_content.text:
                    full_content += hang_content.text.strip() + "\n"
                for ho in child.findall('.//호'):
                    ho_content = ho.find('호내용')
                    if ho_content is not None and ho_content.text:
                        full_content += "  " + ho_content.text.strip() + "\n"
                    for mok in ho.findall('.//목'):
                        mok_content = mok.find('목내용')
                        if mok_content is not None and mok_content.text:
                            full_content += "    " + mok_content.text.strip() + "\n"
                full_content += "\n"
            elif child.tag == '호':
                ho_content = child.find('호내용')
                if ho_content is not None and ho_content.text:
                    full_content += "  " + ho_content.text.strip() + "\n"
                for mok in child.findall('.//목'):
                    mok_content = mok.find('목내용')
                    if mok_content is not None and mok_content.text:
                        full_content += "    " + mok_content.text.strip() + "\n"
                full_content += "\n"
                
        jo_no = jo_no_elem.text if jo_no_elem is not None else ""
        jo_yn = jo_yn_elem.text if jo_yn_elem is not None else ""
        title = title_elem.text if title_elem is not None else ""
        
        # 삭제/이동 사유가 담긴 참고자료 태그 파싱
        ref_elem = article.find('조문참고자료')
        if ref_elem is not None and ref_elem.text:
            full_content += "\n\n> **참고사항**: " + ref_elem.text.strip() + "\n"
            
        content = full_content.strip()
        
        if not content:
            continue
            
        if jo_yn in ('N', '전문'):
            continue
            
        match = re.match(r'^(제\d+조(?:의\d+)?)', content.strip())
        if match:
            article_str = match.group(1)
        else:
            if not jo_no:
                jo_no = str(saved_count + 1)
            article_str = f"조문_{jo_no}"
            
        file_name = f"{safe_law_name}_{article_str}.md"
        file_path = os.path.join(md_dir, file_name)
        
        title_str = f" ({title})" if title else ""
        md_content = f"# {law_name} {article_str}{title_str}\n\n"
        md_content += f"**조문번호**: {jo_no}\n\n"
        md_content += f"## 내용\n\n"
        md_content += content.strip() + "\n"
        
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(md_content)
        saved_count += 1
    return saved_count

def parse_and_save_admrul_articles(root, md_dir, law_name, safe_law_name):
    """행정규칙(admrul)은 <조문내용> 블록들에 본문이 평문으로 담긴다(law/ordin의 조/항/호 트리 아님).
    조문형식(Y)이면 블록별로 '제N조'를 잘라 파일화, 비조문형식(지침 등)이면 전문 1개로 저장."""
    blocks = [(c.text or "").strip() for c in root.findall('조문내용')]
    blocks = [b for b in blocks if b]
    if not blocks:
        return 0

    saved_count = 0
    seen = set()
    for block in blocks:
        m = re.match(r'^(제\d+조(?:의\d+)?)', block)
        if not m:
            continue  # 장/절 제목 등 비조문 블록은 건너뜀
        article_str = m.group(1)
        if article_str in seen:
            continue
        seen.add(article_str)

        tm = re.match(r'^제\d+조(?:의\d+)?\s*\(([^)]*)\)', block)
        title = tm.group(1).strip() if tm else ""
        title_str = f" ({title})" if title else ""

        md_content = f"# {law_name} {article_str}{title_str}\n\n## 내용\n\n{block}\n"
        with open(os.path.join(md_dir, f"{safe_law_name}_{article_str}.md"), "w", encoding="utf-8") as f:
            f.write(md_content)
        saved_count += 1

    if saved_count == 0:
        # 비조문 형식(지침 등): 전문을 한 파일로 저장
        full = "\n\n".join(blocks)
        with open(os.path.join(md_dir, f"{safe_law_name}_전문.md"), "w", encoding="utf-8") as f:
            f.write(f"# {law_name} 전문\n\n## 내용\n\n{full}\n")
        saved_count = 1
    return saved_count

def parse_and_save_addenda(root, md_dir, safe_law_name):
    addenda = root.findall('.//부칙')
    if not addenda:
        return False
        
    file_path = os.path.join(md_dir, f"{safe_law_name}_부칙.md")
    has_content = False
    
    with open(file_path, "w", encoding="utf-8") as f:
        f.write(f"# 부칙\n\n")
        for buchik in addenda:
            gongpo_no = buchik.get('공포번호', '')
            gongpo_date = buchik.get('공포일자', '')
            buchik_content = buchik.find('부칙내용')
            
            f.write(f"### 부칙 (공포일자: {gongpo_date}, 공포번호: {gongpo_no})\n\n")
            if buchik_content is not None and buchik_content.text:
                f.write(buchik_content.text.strip() + "\n\n")
                has_content = True
            else:
                f.write("내용 없음\n\n")
                
    if not has_content and len(addenda) == 0:
        os.remove(file_path)
        return False
    return True

def parse_and_save_attachments(root, md_dir, safe_law_name):
    file_path = os.path.join(md_dir, f"{safe_law_name}_별표_및_서식.md")
    lines = ["# 별표 및 서식\n"]
    has_content = False

    # 별표: 별표단위 단위로 제목 + 본문(별표내용) + 첨부 링크
    units = root.findall('.//별표단위')
    if units:
        lines.append("## 별표 목록\n")
        for u in units:
            title = (u.findtext('별표제목') or "제목 없음").strip()
            content = (u.findtext('별표내용') or "").strip()
            link = (u.findtext('별표첨부파일명') or u.findtext('별표서식파일링크') or "").strip()
            has_content = True
            lines.append(f"### {title}\n")
            if content:
                lines.append("```\n" + content + "\n```\n")
            if link:
                if link.startswith("/"):
                    link = "https://www.law.go.kr" + link
                lines.append(f"- 첨부파일: {link}\n")
    else:
        # 폴백: 별표단위가 없으면 평면 별표제목/첨부파일명
        star_titles = root.findall('.//별표제목')
        star_links = root.findall('.//별표첨부파일명')
        if star_titles:
            lines.append("## 별표 목록\n")
            for i, t in enumerate(star_titles):
                has_content = True
                title = (t.text or "제목 없음").strip()
                lines.append(f"- **{title}**")
                if i < len(star_links) and star_links[i] is not None and star_links[i].text:
                    lines.append(f"  - 링크: {star_links[i].text}")

    # 서식
    form_titles = root.findall('.//서식제목')
    if form_titles:
        lines.append("\n## 서식 목록\n")
        form_links = root.findall('.//서식첨부파일명')
        for i, t in enumerate(form_titles):
            has_content = True
            title = (t.text or "제목 없음").strip()
            lines.append(f"- **{title}**")
            if i < len(form_links) and form_links[i] is not None and form_links[i].text:
                lines.append(f"  - 링크: {form_links[i].text}")

    if not has_content:
        return False
    with open(file_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return True


def fetch_and_parse_law(law_id, law_name, target, cat_dir):
    detail_url = f"https://www.law.go.kr/DRF/lawService.do?OC={get_oc_key()}&target={target}&ID={law_id}&type=XML"
    print(f"  Fetching details from API...")
    try:
        req = urllib.request.Request(detail_url)
        with urllib.request.urlopen(req, timeout=30) as response:
            xml_data = response.read()
            
        safe_law_name = law_name.replace(" ", "_")
        
        # Paths
        ord_dir = os.path.join(cat_dir, safe_law_name)
        md_dir = os.path.join(ord_dir, "md")
        xml_dir = os.path.join(ord_dir, "xml")
        os.makedirs(md_dir, exist_ok=True)
        os.makedirs(xml_dir, exist_ok=True)
        
        # 1. Save Raw XML
        raw_xml_path = os.path.join(xml_dir, f"{safe_law_name}_원본.xml")
        with open(raw_xml_path, "wb") as f:
            f.write(xml_data)
            
        root = ET.fromstring(xml_data)
        
        # 2. Parse Articles (조문) — 행정규칙은 구조가 달라 전용 파서 사용
        if target == 'admrul':
            saved_articles = parse_and_save_admrul_articles(root, md_dir, law_name, safe_law_name)
        else:
            saved_articles = parse_and_save_articles(root, md_dir, law_name, safe_law_name)
        
        # 3. Parse Addenda (부칙)
        has_addenda = parse_and_save_addenda(root, md_dir, safe_law_name)
        
        # 4. Parse Attachments (별표/서식)
        has_attachments = parse_and_save_attachments(root, md_dir, safe_law_name)
        
        print(f"  Saved: {saved_articles} articles, 부칙({'O' if has_addenda else 'X'}), 별표/서식({'O' if has_attachments else 'X'})")
        
    except Exception as e:
        print(f"  Error during details fetch/parse:", e)

def run_pipeline():
    """target_laws.json 전체를 (재)수집. /api/update가 in-process로 호출(서브프로세스 불필요·frozen 호환)."""
    for category, laws in load_target_data().items():
        print(f"\n========================================")
        print(f" Processing Category: {category}")
        print(f"========================================")
        
        cat_dir = os.path.join(BASE_OUTPUT_DIR, category)
        
        for item in laws:
            ord_name = item["name"]
            target = item["target"]
            print(f"\n--- [{target}] '{ord_name}' ---")
            
            law_id = get_law_id(ord_name, target)
            if law_id:
                print(f"  Found ID: {law_id}")
                fetch_and_parse_law(law_id, ord_name, target, cat_dir)
            else:
                print(f"  Could not find ID for '{ord_name}'. Please verify the exact name.")
                
    print("\nPipeline finished.")


if __name__ == "__main__":
    run_pipeline()
