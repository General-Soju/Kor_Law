"""setback.py — 건축법 시행령 제86조① 정북(正北) 일조권 사선제한 계산.

순수 로직 모듈(MCP/네트워크 무의존, 단독 테스트 가능). mcp_server.py 의
get_setback_envelope / check_north_setback 두 도구가 이 모듈을 호출한다.
zoning.py ↔ calculate_maximum_far 와 동일한 "로직 모듈 + 얇은 tool 래퍼" 구조.

수학적 핵심은 h_max(d): 측정 기준선(정북측 대지경계)에서 진북 방향으로 거리 d
만큼 떨어진 지점의 허용 최고높이.
    d < D1          →  0      (건축 불가 구간)
    D1 ≤ d ≤ H1·R   →  H1     (평탄 상한)
    d > H1·R        →  d / R  (사선 상한)
시행령 기본 파라미터: H1=10m, D1=1.5m, R=0.5  ⇒ d>5m 이면 h_max=2d.

좌표 규약: 모든 기하 계산은 내부 표준 EPSG:5186(중부원점 TM, m)에서 수행한다.
입력 폴리곤이 WGS84(경위도)면 내부에서 5186으로 정규화한다.
진북(眞北)은 도북(grid north)과 다르므로 pyproj 자오선수렴각으로 보정한다(MVP 필수).

구현 범위: 진북 보정 + CRS 정규화 + 적용성 판정(전용·일반주거 게이트, ②-1·②-2·②-3 제외)
+ 기준선 완화(⑥) + 비직교/다중세그먼트 경계(진북 ray-cast d 측정) + 등고높이 블록 검사.
고저차 보정은 가산 해석이 법·조례상 불확실해 평탄 가정(고저차≠0이면 수동 검토 플래그).
"""
import math

from pyproj import Transformer, Proj
from shapely.geometry import Polygon, LineString
from shapely.affinity import rotate as _shp_rotate

WGS84 = "EPSG:4326"
KOREA_TM_5186 = "EPSG:5186"   # GRS80 중부원점 TM (m) — 내부 표준

# ── 규칙 파라미터 (H1: 1단 높이, D1: 1단 이격, R: 상단 이격비) ───────────────
# 시행령 제86조① 기본값. 실제값은 건축조례가 정하나 대다수 지자체가 기본값을 그대로 채택.
DEFAULT_PARAMS = {"H1": 10.0, "D1": 1.5, "R": 0.5}

# 검증된 지역 파라미터 테이블(시드). 미수집 지역은 시행령 기본값을 적용한다.
# 값을 확정 검증하기 전에는 기본값과 동일하게 두고 source 로 출처만 구분한다(거짓 정밀 회피).
_REGION_PARAMS = {
    "서울특별시": {"H1": 10.0, "D1": 1.5, "R": 0.5, "source": "건축법 시행령 제86조①(서울시 건축 조례 동일 채택)"},
}
_DEFAULT_SOURCE = "건축법 시행령 제86조①(기본값)"

# 정북 사선제한 적용 용도지역 — 전용·일반주거지역만 해당(준주거 제외).
_TARGET_ZONES = {
    "제1종전용주거지역", "제2종전용주거지역",
    "제1종일반주거지역", "제2종일반주거지역", "제3종일반주거지역",
}

_transformers: dict = {}


def _tf(src: str, dst: str) -> Transformer:
    key = (src, dst)
    if key not in _transformers:
        _transformers[key] = Transformer.from_crs(src, dst, always_xy=True)
    return _transformers[key]


# ── 3-2. 사선 봉투 함수 ────────────────────────────────────────────────────
def h_max(d: float, H1: float = 10.0, D1: float = 1.5, R: float = 0.5) -> float:
    """기준선에서 진북거리 d(m)에서 허용 최고높이(m). 모듈의 수학적 핵심."""
    if R <= 0:
        raise ValueError(f"R must be > 0, got {R}")
    if d < D1:
        return 0.0
    if d <= H1 * R:        # 평탄 상한 구간 [D1, H1·R]
        return H1
    return d / R           # 사선 상한


def required_setback_for_height(h: float, H1: float = 10.0, D1: float = 1.5, R: float = 0.5) -> float:
    """높이 h(m)를 지으려면 필요한 최소 이격거리(m). h_max 의 역함수."""
    if h <= 0:
        return 0.0
    if h <= H1:
        return D1
    return h * R


# ── 3-1. 파라미터·조례 소싱 ────────────────────────────────────────────────
def resolve_params(region: str | None = None) -> dict:
    """region 키로 파라미터 테이블 조회. 미수집/None 이면 시행령 기본값."""
    if region:
        for key, p in _REGION_PARAMS.items():
            if key in str(region):
                return {"H1": p["H1"], "D1": p["D1"], "R": p["R"], "source": p["source"]}
    return {**DEFAULT_PARAMS, "source": _DEFAULT_SOURCE}


# ── 좌표 정규화 ────────────────────────────────────────────────────────────
def _extract_rings(polygon) -> list[list[list[float]]]:
    """폴리곤 입력을 외곽 링 좌표열 리스트로 정규화.

    허용 입력: [[x,y],...](단일 링), [[[x,y],...]](Polygon),
    GeoJSON geometry dict(Polygon/MultiPolygon), {"coordinates": ...}.
    반환: 각 폴리곤의 외곽(첫) 링들의 리스트.
    """
    if isinstance(polygon, dict):
        polygon = polygon.get("coordinates", polygon)
    if not polygon:
        raise ValueError("빈 폴리곤")

    def depth(x):
        d = 0
        while isinstance(x, (list, tuple)):
            x = x[0]
            d += 1
        return d

    dp = depth(polygon)
    if dp == 2:                       # [[x,y],...] 단일 링
        return [[list(c[:2]) for c in polygon]]
    if dp == 3:                       # [[[x,y],...]] Polygon (외곽+홀)
        return [[list(c[:2]) for c in polygon[0]]]
    if dp == 4:                       # [[[[x,y],...]]] MultiPolygon
        return [[list(c[:2]) for c in poly[0]] for poly in polygon]
    raise ValueError(f"인식할 수 없는 폴리곤 구조(depth={dp})")


def normalize_site(site_boundary: dict) -> dict:
    """site_boundary({"crs","polygon"}) → 내부 5186 좌표 + 대표 외곽링 + 중심(경위도).

    반환: {"crs_in", "rings_5186"(list of ring), "ring_5186"(가장 큰 외곽링),
           "centroid_lonlat"(lon,lat)}.
    """
    crs_in = (site_boundary.get("crs") or KOREA_TM_5186).upper()
    poly = site_boundary.get("polygon", site_boundary.get("coordinates"))
    if poly is None:
        raise ValueError("site_boundary 에 polygon 이 없습니다.")
    rings = _extract_rings(poly)

    # 입력 CRS → 5186
    if crs_in in (WGS84, "EPSG:4326", "WGS84"):
        t = _tf(WGS84, KOREA_TM_5186)
        rings_5186 = [[list(t.transform(c[0], c[1])) for c in r] for r in rings]
    elif crs_in in (KOREA_TM_5186, "EPSG:5186"):
        rings_5186 = [[list(c[:2]) for c in r] for r in rings]
    else:
        t = _tf(crs_in, KOREA_TM_5186)
        rings_5186 = [[list(t.transform(c[0], c[1])) for c in r] for r in rings]

    ring = max(rings_5186, key=_ring_area)            # 대표(최대 면적) 외곽링
    cx, cy = _centroid(ring)
    lon, lat = _tf(KOREA_TM_5186, WGS84).transform(cx, cy)
    return {"crs_in": crs_in, "rings_5186": rings_5186,
            "ring_5186": ring, "centroid_5186": (cx, cy), "centroid_lonlat": (lon, lat)}


def _ring_area(ring) -> float:
    """shoelace 절대면적(㎡). 링 정규화·중심 산출용."""
    n = len(ring)
    s = 0.0
    for i in range(n):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return abs(s) / 2.0


def _centroid(ring) -> tuple[float, float]:
    """폴리곤 무게중심(면적가중). 면적 0이면 정점 평균."""
    n = len(ring)
    a = sx = sy = 0.0
    for i in range(n):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % n]
        cross = x1 * y2 - x2 * y1
        a += cross
        sx += (x1 + x2) * cross
        sy += (y1 + y2) * cross
    if abs(a) < 1e-9:
        xs = [p[0] for p in ring]
        ys = [p[1] for p in ring]
        return sum(xs) / n, sum(ys) / n
    a *= 0.5
    return sx / (6 * a), sy / (6 * a)


# ── 5-2. 진북 결정 ─────────────────────────────────────────────────────────
def true_north_vector(centroid_lonlat: tuple[float, float],
                       internal_crs: str = KOREA_TM_5186) -> dict:
    """대지 중심점의 자오선수렴각(γ)으로 내부 CRS에서의 진북 단위벡터를 산출.

    pyproj 자오선수렴각은 중앙자오선 동쪽에서 +(deg). 진북은 도북에서 γ만큼
    회전하며, 내부 CRS 좌표계의 진북 단위벡터 = (−sinγ, cosγ).
    반환: {"convergence_deg", "bearing_deg"(도북 기준 진북 방위), "vector"(nx,ny)}.
    """
    lon, lat = centroid_lonlat
    gamma_deg = Proj(internal_crs).get_factors(lon, lat).meridian_convergence
    g = math.radians(gamma_deg)
    nx, ny = -math.sin(g), math.cos(g)
    # 도북(+y) 기준 진북 방위각(시계방향 +). 동쪽 대지(γ>0)면 진북은 도북보다 서쪽(−).
    bearing = math.degrees(math.atan2(nx, ny))
    return {"convergence_deg": gamma_deg, "bearing_deg": bearing, "vector": (nx, ny)}


def _proj(pt, n) -> float:
    """점 pt 의 진북축(n) 투영 스칼라."""
    return pt[0] * n[0] + pt[1] * n[1]


# ── 비직교/다중세그먼트 경계 대응: 진북 ray-cast 거리 측정 (5-3·5-5 정밀화) ──
_RAY_LEN = 100000.0   # 진북 ray 길이(m) — 어떤 대지보다 충분히 큼


def _site_polygon(ring_5186):
    """외곽링 → shapely Polygon(자기교차·중복정점은 buffer(0)로 보정 시도)."""
    poly = Polygon(ring_5186)
    if not poly.is_valid:
        fixed = poly.buffer(0)
        if fixed.geom_type == "Polygon" and not fixed.is_empty:
            poly = fixed
    return poly


def _align(poly, n):
    """진북 n 을 정확히 +y 로 보내는 회전 프레임. 반환 (poly_r, rot_rad, cx, cy).

    원본 5186에서 ray를 쏘면 진북이 살짝 기운 만큼(자오선에서 떨어진 대지) ray가
    깊이에 비례해 옆으로 흘러 경계를 놓친다. 정렬 프레임에서 '수직(+y)' ray를 쏘면
    기울기 0 → 경계 위/꼭짓점/측변 평행도 안정적으로 측정된다.
    """
    nx, ny = n
    rot = math.pi / 2 - math.atan2(ny, nx)          # n → +y
    c = poly.centroid
    cx, cy = c.x, c.y
    poly_r = _shp_rotate(poly, math.degrees(rot), origin=(cx, cy))
    return poly_r, rot, cx, cy


def _to_aligned(P, rot, cx, cy):
    """점 P 를 _align 프레임으로 회전."""
    dx, dy = P[0] - cx, P[1] - cy
    cs, sn = math.cos(rot), math.sin(rot)
    return (cx + dx * cs - dy * sn, cy + dx * sn + dy * cs)


def _aligned_edges(poly_r):
    """정렬 프레임 외곽 변 목록 [(uA,vA,uB,vB), ...]. _north_distance 용(1회 계산)."""
    cs = list(poly_r.exterior.coords)
    return [(cs[i][0], cs[i][1], cs[i + 1][0], cs[i + 1][1]) for i in range(len(cs) - 1)]


def _north_distance(Pr, edges):
    """정렬 프레임에서 점 Pr(u,v) 의 진북(+y) 방향 대지경계까지 거리(m).

    Pr 의 가로위치 u 를 포함하는 변들 중, 그 u 에서의 변 높이 v_edge 가 v_Pr 보다
    북(위)에 있는 '가장 북쪽'(정북 대지경계선) 까지의 차(v_edge − v_Pr)를 d로 쓴다.
    세로변(진북과 평행, u 폭 0)은 건너뛰고, 점이 놓인 자기 변(거의 같은 높이)이 아니라
    최상단 변을 잡으므로 측변·꼭짓점에 놓여도 0으로 새지 않는다(ray 그레이징 회피).
    직교 대지에선 전역 투영차와 정확히 일치. 북쪽에 변이 없으면 None.
    (볼록·단순 대지에 정확. 요(凹) 북측 경계의 다중 교차는 상단포락선 기준 — 향후 정밀화.)
    """
    up, vp = Pr
    best = None
    for ua, va, ub, vb in edges:
        if abs(ub - ua) < 1e-12:                       # 세로변(진북 평행) → 제외
            continue
        # u 범위 포함(꼭짓점은 회전오차로 변끝을 미세하게 벗어날 수 있어 1mm 허용 + 클램프)
        if up < min(ua, ub) - 1e-3 or up > max(ua, ub) + 1e-3:
            continue
        t = (up - ua) / (ub - ua)
        t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
        ve = va + t * (vb - va)                          # u 에서의 변 높이
        if ve > vp + 1e-9:
            best = (ve - vp) if best is None else max(best, ve - vp)   # 최상단(정북 경계)
    return best


def _densify(ring, step: float = 1.0, max_pts: int = 600):
    """폴리곤 외곽을 따라 ~step(m) 간격으로 표본점 생성(정점 + 변 위 표본).

    블록 footprint 에서 진북거리 최솟값(가장 구속되는 지점)을 빗각 경계에서도
    놓치지 않도록 변 위까지 표본한다.
    """
    out = []
    n = len(ring)
    for i in range(n):
        a, b = ring[i], ring[(i + 1) % n]
        out.append((a[0], a[1]))
        seg = math.hypot(b[0] - a[0], b[1] - a[1])
        if seg < 1e-9:
            continue
        k = int(seg // step)
        for j in range(1, k + 1):
            t = j * step / seg
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
        if len(out) > max_pts:
            break
    return out


def _ground_level_note(diff: float):
    """인접 대지 고저차 처리(평탄 가정) — 검토 플래그/주석. 가짜 보정은 하지 않는다."""
    if not diff:
        return False, None
    return True, ("인접 대지 고저차≠0(±%.2fm): v1.0은 가산 보정의 법·조례 해석이 불확실해 "
                  "평탄 가정으로 계산함. 경사 인접지는 수동 검토 필요." % float(diff))


# ── 5-3. 기준선 식별 + 완화(제86조⑥) ──────────────────────────────────────
# 완화 트리거 피처(설정 가능 집합). 완화 기하 연산은 피처 종류와 무관하게 동일하므로
# 단일 "기준선 이동" 메커니즘으로 처리한다(구현은 도로 검출부터 확장).
_RELAX_FEATURES = {
    "road": "도로", "motorway": "자동차전용도로", "park": "공원", "river": "하천",
    "railway": "철도", "plaza": "광장", "public_open_space": "공공공지",
    "green": "녹지", "retention_basin": "유수지", "amusement_park": "유원지",
}


def _relaxation_shift(north_adjacent, north_vec, s_north_base, site_crs):
    """제86조⑥ 기준선 이동량(m, 진북축 방향)과 근거 dict. 트리거 없으면 (0.0, None).

    우선순위: 시설 반대편 경계 좌표(정밀) → 시설 폭(공동주택은 중심선=1/2) → 보류.
    이동 방향은 진북(+) — 기준선이 북으로 멀어져 d가 늘고 사선이 완화된다.
    """
    na = north_adjacent or {}
    feature = str(na.get("feature", "none") or "none")
    if feature not in _RELAX_FEATURES:
        return 0.0, None
    label = _RELAX_FEATURES[feature]

    # 1) 정밀: 시설 반대편 경계 좌표 → 시설의 '먼 쪽 가장자리'(= 반대편 대지의 우리쪽 경계,
    #    진북축 투영 최솟값)를 새 기준선으로. 최댓값을 쓰면 과도 완화(너무 관대)가 된다.
    fsb = na.get("far_side_boundary")
    if fsb:
        crs = na.get("crs", site_crs)
        pts = normalize_site({"crs": crs, "polygon": fsb})["ring_5186"]
        s_far = min(_proj(p, north_vec) for p in pts)
        gap = max(0.0, s_far - s_north_base)
        shift = gap / 2.0 if na.get("apartment_centerline") else gap   # 공동주택=중심선
        return shift, {"applied": shift > 1e-9, "feature": label,
                       "method": "far_side_boundary",
                       "centerline": bool(na.get("apartment_centerline")),
                       "basis": "건축법 시행령 제86조⑥"}

    # 2) 폭 기반: 시설 폭만큼 이동(공동주택은 인접·반대편 중심선 → 1/2).
    w = na.get("feature_width_m")
    if w:
        centerline = bool(na.get("apartment_centerline"))
        shift = float(w) / 2.0 if centerline else float(w)
        return shift, {"applied": True, "feature": label, "method": "feature_width_m",
                       "width_m": float(w), "centerline": centerline,
                       "basis": "건축법 시행령 제86조⑥"}

    # 3) 트리거 피처는 있으나 폭/경계 미제공 → 완화 보류(보수적: 미적용).
    return 0.0, {"applied": False, "feature": label,
                 "note": "북측 피처 있으나 폭/반대편경계 미제공 → 완화 보류(보수적)",
                 "basis": "건축법 시행령 제86조⑥"}


def reference_line(ring_5186, north_vec, north_adjacent: dict | None = None,
                   site_crs: str = KOREA_TM_5186) -> dict:
    """정북측 기준선을 식별하고 제86조⑥ 완화(기준선 이동)를 적용한다.

    s_north_base = 외곽링 정점 진북축 투영 최댓값(대지 최북단 경계). d 측정 기준.
    북측에 트리거 피처(도로·공원·하천 등)가 있으면 기준선을 시설 반대편으로 이동해
    s_north 가 북으로 커지고(d 증가) 사선이 완화된다(공동주택은 중심선).
    표시용 segment_5186 = 진북축 투영 중점이 가장 큰 외곽 변(물리적 북측 변, 불변).
    """
    s_vals = [_proj(p, north_vec) for p in ring_5186]
    s_north_base = max(s_vals)
    s_south = min(s_vals)

    best_edge, best_mid = None, -math.inf
    nseg = len(ring_5186)
    for i in range(nseg):
        a, b = ring_5186[i], ring_5186[(i + 1) % nseg]
        mid = (_proj(a, north_vec) + _proj(b, north_vec)) / 2.0
        if mid > best_mid:
            best_mid, best_edge = mid, (a, b)

    shift, relax = _relaxation_shift(north_adjacent, north_vec, s_north_base, site_crs)
    return {"s_north": s_north_base + shift, "s_north_base": s_north_base,
            "s_south": s_south, "shift_m": round(shift, 3), "shifted": shift > 1e-9,
            "relaxation": relax,
            "segment_5186": [list(best_edge[0]), list(best_edge[1])]}


def _to_wgs84_pt(x, y):
    lon, lat = _tf(KOREA_TM_5186, WGS84).transform(x, y)
    return [lon, lat]


# ── 5-1. 적용성 판정 ───────────────────────────────────────────────────────
def check_applicability(zone_type: str, north_adjacent: dict | None,
                        exemption: dict | None = None) -> dict:
    """정북 사선(①) 적용 여부 + 사유.

    게이트 순서: 대상 용도지역 → ②-3 비주거 인접 → ②-1 지구단위+20m도로 → ②-2 건축협정.
    exemption 입력은 호출자(VWorld 등으로 사실 확인)가 채워 전달한다.
    """
    zone = str(zone_type).replace(" ", "")
    if zone not in _TARGET_ZONES:
        return {"applicable": False,
                "reason": f"대상 용도지역(전용·일반주거)이 아님: '{zone_type}' → 제86조① 비적용"}

    na = north_adjacent or {}
    na_zone = str(na.get("zone_type", "")).replace(" ", "")
    if na_zone and na_zone not in _TARGET_ZONES:
        return {"applicable": False,
                "reason": f"정북 인접지가 비주거({na.get('zone_type')}) → 제86조②-3 적용 제외"}

    ex = exemption or {}
    # ②-1: 지구단위·경관·중점경관·특별가로·허가권자지정 구역 안 + 너비 20m 이상 도로 접면
    in_special_district = any(ex.get(k) for k in (
        "district_unit_plan", "scenic_district", "key_landscape_zone",
        "special_street_zone", "permitter_designated"))
    road_w = ex.get("abuts_road_width_m") or 0
    if in_special_district and road_w >= 20:
        return {"applicable": False,
                "reason": f"도시미관 구역(지구단위·경관·특별가로 등) + 너비 {road_w}m(≥20m) 도로 접면 → 제86조②-1 적용 제외"}

    # ②-2: 건축협정구역 + 협정에 이격 내용 포함
    if ex.get("building_agreement"):
        return {"applicable": False,
                "reason": "건축협정구역 + 협정상 이격 내용 포함 → 제86조②-2 적용 제외"}

    return {"applicable": True,
            "reason": "전용·일반주거 + 정북 인접지 주거(또는 미지정) → 제86조① 적용"}


# ── 5-4 / 5-5. 봉투 생성 + 매스 검토 ───────────────────────────────────────
def _height_profile(params: dict) -> list[dict]:
    """h_max(d) 절점(시각화·근거용)."""
    H1, D1, R = params["H1"], params["D1"], params["R"]
    return [
        {"d_m": D1, "h_max_m": 0.0, "note": "건축 가능 시작"},
        {"d_m": D1, "h_max_m": H1, "note": "평탄 상한 시작"},
        {"d_m": round(H1 * R, 4), "h_max_m": H1, "note": "사선 시작"},
        {"d_m": round(H1 * R + 5, 4), "h_max_m": round((H1 * R + 5) / R, 4), "note": "사선(예시점)"},
    ]


def build_envelope(site_boundary: dict, zone_type: str, region: str | None,
                   north_adjacent: dict | None = None,
                   ground_level_diff_m: float = 0.0,
                   exemption: dict | None = None) -> dict:
    """get_setback_envelope 핵심 — 허용 사선 봉투(생성 제약용)를 산출."""
    appl = check_applicability(zone_type, north_adjacent, exemption)
    params = resolve_params(region)
    site = normalize_site(site_boundary)
    north = true_north_vector(site["centroid_lonlat"])
    ref = reference_line(site["ring_5186"], north["vector"], north_adjacent, site["crs_in"])

    if not appl["applicable"]:
        return {
            "applicable": False, "applicability_reason": appl["reason"],
            "params": params, "true_north": north,
            "legal_basis": "건축법 시행령 제86조①·②",
            "note": "정북 사선 비적용 — 봉투 제약 없음(다른 높이제한은 별도).",
        }

    # 외곽링 각 정점에서 허용높이(봉투 하부 = 건축가능 볼륨) 샘플.
    # d는 진북 ray-cast 거리(비직교 경계 정확) + 완화 이동량.
    H1, D1, R = params["H1"], params["D1"], params["R"]
    poly = _site_polygon(site["ring_5186"])
    poly_r, rot, cx, cy = _align(poly, north["vector"])
    edges = _aligned_edges(poly_r)
    shift = ref["shift_m"]
    samples = []
    for p in site["ring_5186"]:
        dn = _north_distance(_to_aligned(p, rot, cx, cy), edges)
        d = (0.0 if dn is None else dn) + shift   # 북측 경계 위 정점은 d=0(+완화)
        samples.append({"xy_5186": [round(p[0], 3), round(p[1], 3)],
                        "d_m": round(d, 3), "h_max_m": round(h_max(d, H1, D1, R), 3)})
    gl_review, gl_note = _ground_level_note(ground_level_diff_m)

    return {
        "applicable": True,
        "applicability_reason": appl["reason"],
        "params": params,
        "true_north": north,
        "reference_line": {
            "shifted": ref["shifted"],
            "shift_m": ref["shift_m"],
            "relaxation": ref["relaxation"],
            "segment_5186": ref["segment_5186"],
            "segment_wgs84": [_to_wgs84_pt(*ref["segment_5186"][0]),
                              _to_wgs84_pt(*ref["segment_5186"][1])],
        },
        "envelope": {
            "type": "north_setback_inclined_plane",
            "formula": "h_max(d): d<D1→0 ; D1≤d≤H1·R→H1 ; d>H1·R→d/R",
            "height_profile": _height_profile(params),
            "vertex_allowed_heights": samples,
        },
        "ground_level_diff_m": ground_level_diff_m,
        "manual_review_required": gl_review,
        "ground_level_note": gl_note,
        "legal_basis": f"건축법 시행령 제86조① + {params['source']}",
    }


def check_mass(site_boundary: dict, zone_type: str, building_mass: dict,
               region: str | None, north_adjacent: dict | None = None,
               ground_level_diff_m: float = 0.0,
               exemption: dict | None = None) -> dict:
    """check_north_setback 핵심 — 등고높이 블록 매스를 봉투에 대조해 위반 추출(5-5)."""
    appl = check_applicability(zone_type, north_adjacent, exemption)
    params = resolve_params(region)
    site = normalize_site(site_boundary)
    north = true_north_vector(site["centroid_lonlat"])
    ref = reference_line(site["ring_5186"], north["vector"], north_adjacent, site["crs_in"])
    H1, D1, R = params["H1"], params["D1"], params["R"]

    base = {
        "applicable": appl["applicable"],
        "applicability_reason": appl["reason"],
        "params": params,
        "true_north": north,
        "reference_line": {"shifted": ref["shifted"], "shift_m": ref["shift_m"],
                           "relaxation": ref["relaxation"], "segment_5186": ref["segment_5186"]},
        "ground_level_diff_m": ground_level_diff_m,
        "manual_review_required": _ground_level_note(ground_level_diff_m)[0],
        "ground_level_note": _ground_level_note(ground_level_diff_m)[1],
        "legal_basis": f"건축법 시행령 제86조① + {params['source']}",
    }
    if not appl["applicable"]:
        return {**base, "compliant": True, "violations": [],
                "note": "정북 사선 비적용 — 본 규칙상 위반 없음."}

    # 매스 블록을 site 와 동일 CRS(5186)로 정규화.
    mass_crs = (building_mass.get("crs") or KOREA_TM_5186)
    poly = _site_polygon(site["ring_5186"])
    poly_r, rot, cx, cy = _align(poly, north["vector"])
    edges = _aligned_edges(poly_r)
    shift = ref["shift_m"]
    blocks = building_mass.get("blocks", [])
    violations, block_reports = [], []
    for idx, blk in enumerate(blocks):
        fp = normalize_site({"crs": mass_crs, "polygon": blk["footprint"]})["ring_5186"]
        h = float(blk["height_m"])
        # 블록 footprint 전체에서 진북거리 최솟값(가장 구속). h_max 단조증가 → 최소 d가 한계.
        # 빗각·다중세그먼트 경계까지 정확하도록 footprint 변 위를 표본(_densify) 후 ray-cast.
        ds = [_north_distance(_to_aligned(q, rot, cx, cy), edges) for q in _densify(fp)]
        valid = [x for x in ds if x is not None]   # None=북측 경계 없음 → 구속점 아님(제외)
        d_min = (min(valid) if valid else 0.0) + shift
        allowed = h_max(d_min, H1, D1, R)
        report = {"block": idx, "d_min_m": round(d_min, 3),
                  "actual_height_m": round(h, 3), "allowed_height_m": round(allowed, 3)}
        block_reports.append(report)
        if h > allowed + 1e-6:
            req_d = required_setback_for_height(h, H1, D1, R)
            violations.append({
                "block": idx,
                "actual_height_m": round(h, 3),
                "allowed_height_m": round(allowed, 3),
                "excess_m": round(h - allowed, 3),
                "d_min_m": round(d_min, 3),
                "required_extra_setback_m": round(max(0.0, req_d - d_min), 3),
            })

    return {
        **base,
        "compliant": len(violations) == 0,
        "violations": violations,
        "block_reports": block_reports,
        "envelope_hint": "허용 봉투는 get_setback_envelope 참조.",
    }


if __name__ == "__main__":
    # h_max 경계값 빠른 점검
    for d in (1.49, 1.5, 5.0, 5.01, 8.0):
        print(f"h_max({d}) = {h_max(d)}")
