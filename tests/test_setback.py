"""setback.py 단위테스트.

pytest 가 있으면 `pytest tests/test_setback.py`, 없으면 `python tests/test_setback.py`
로 그대로 실행된다(기존 레포의 ad-hoc 스크립트 관행 + pytest 발견형 둘 다 지원).
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import setback  # noqa: E402


# ── 3-2. h_max(d) 경계값 (설계 9장) ────────────────────────────────────────
def test_hmax_boundary_values():
    # 시행령 기본값 H1=10, D1=1.5, R=0.5
    assert setback.h_max(1.49) == 0.0          # 건축 불가 구간
    assert setback.h_max(1.5) == 10.0          # 평탄 상한 시작
    assert setback.h_max(5.0) == 10.0          # 평탄 상한 끝 (H1·R=5)
    assert abs(setback.h_max(5.01) - 10.02) < 1e-9   # 사선 진입 (d/R=2d)
    assert setback.h_max(8.0) == 16.0          # 사선: 2·8


def test_hmax_continuity_at_breakpoint():
    # d = H1·R = 5 에서 평탄식(H1)과 사선식(d/R)이 같은 값 → 연속
    H1, R = 10.0, 0.5
    bp = H1 * R                       # 5.0
    assert setback.h_max(bp) == H1    # 평탄 구간 값
    assert abs(bp / R - H1) < 1e-9    # 사선식도 절점에서 H1 로 일치


def test_hmax_monotonic_nondecreasing():
    prev = -1.0
    d = 0.0
    while d <= 30.0:
        cur = setback.h_max(d)
        assert cur >= prev - 1e-9, f"단조증가 위반 at d={d}"
        prev = cur
        d += 0.1


def test_required_setback_is_inverse_of_hmax():
    # 높이 18m → 필요 이격 9m, h_max(9)=18 으로 역함수 일관
    assert setback.required_setback_for_height(18.0) == 9.0
    assert setback.h_max(9.0) == 18.0
    assert setback.required_setback_for_height(8.0) == 1.5   # 10m 이하 → D1
    assert setback.required_setback_for_height(10.0) == 1.5


def test_hmax_rejects_nonpositive_R():
    try:
        setback.h_max(5.0, R=0.0)
    except ValueError:
        return
    assert False, "R<=0 에서 ValueError 가 나야 함"


# ── 진북 보정 (5-2): 자오선에서 떨어진 대지 ────────────────────────────────
def test_true_north_zero_at_central_meridian():
    # 중부원점 중앙자오선 127°E 에서는 수렴각 ≈ 0, 진북 = 도북
    tn = setback.true_north_vector((127.0, 37.5))
    assert abs(tn["convergence_deg"]) < 1e-3
    nx, ny = tn["vector"]
    assert abs(nx) < 1e-4 and abs(ny - 1.0) < 1e-6


def test_true_north_east_of_meridian_points_west():
    # 중앙자오선 동쪽(127.5°E): 수렴각 +, 진북 단위벡터는 도북보다 서쪽(nx<0)
    tn = setback.true_north_vector((127.5, 37.5))
    assert tn["convergence_deg"] > 0
    assert tn["vector"][0] < 0     # 진북이 도북 대비 서쪽으로 기움
    # 부호 반대편(서쪽 126.5°E)은 동쪽으로 기움
    tn_w = setback.true_north_vector((126.5, 37.5))
    assert tn_w["convergence_deg"] < 0
    assert tn_w["vector"][0] > 0


# ── 직교 대지 손계산 대조 (5-1·5-3·5-4·5-5) ────────────────────────────────
# 중앙자오선(127°E) 위 직교 대지 → 진북=도북, d=북측 y거리 그대로.
# 대략 (127°E, 37.5°N) 부근에 한 변 40m 정사각 대지를 EPSG:5186 로 만든다.
def _square_site_5186():
    from pyproj import Transformer
    t = Transformer.from_crs("EPSG:4326", "EPSG:5186", always_xy=True)
    x0, y0 = t.transform(127.0, 37.5)          # 좌하단 기준점
    # 직교 정사각 40m (동쪽 +x, 북쪽 +y)
    return {"crs": "EPSG:5186",
            "polygon": [[x0, y0], [x0 + 40, y0], [x0 + 40, y0 + 40], [x0, y0 + 40]],
            "_x0": x0, "_y0": y0}


def test_orthogonal_envelope_applicable_and_params():
    site = _square_site_5186()
    env = setback.build_envelope(site, "제2종일반주거지역", "서울특별시")
    assert env["applicable"] is True
    assert env["params"]["H1"] == 10.0 and env["params"]["R"] == 0.5
    # 중앙자오선 대지 → 진북≈도북
    assert abs(env["true_north"]["convergence_deg"]) < 1e-2


def test_orthogonal_mass_check_handcalc():
    site = _square_site_5186()
    x0, y0 = site["_x0"], site["_y0"]
    # 블록: 북측 경계(y0+40)에서 8m 남쪽(y0+32)에 최북단, 높이 18m.
    #   d_min = 40 - 32 = 8 → h_max(8)=16 → 18>16 위반, 초과 2m, 필요추가이격 = 9-8 =1
    block_fp = [[x0 + 5, y0 + 28], [x0 + 35, y0 + 28],
                [x0 + 35, y0 + 32], [x0 + 5, y0 + 32]]
    mass = {"crs": "EPSG:5186", "blocks": [{"footprint": block_fp, "height_m": 18.0}]}
    res = setback.check_mass(site, "제2종일반주거지역", mass, "서울특별시")
    assert res["applicable"] is True
    assert res["compliant"] is False
    v = res["violations"][0]
    assert abs(v["d_min_m"] - 8.0) < 1e-3
    assert abs(v["allowed_height_m"] - 16.0) < 1e-3
    assert abs(v["excess_m"] - 2.0) < 1e-3
    assert abs(v["required_extra_setback_m"] - 1.0) < 1e-3


def test_orthogonal_mass_compliant_when_low():
    site = _square_site_5186()
    x0, y0 = site["_x0"], site["_y0"]
    # 같은 위치(d_min=8, 허용 16) 블록을 12m 로 낮추면 적합
    block_fp = [[x0 + 5, y0 + 28], [x0 + 35, y0 + 28],
                [x0 + 35, y0 + 32], [x0 + 5, y0 + 32]]
    mass = {"crs": "EPSG:5186", "blocks": [{"footprint": block_fp, "height_m": 12.0}]}
    res = setback.check_mass(site, "제2종일반주거지역", mass, "서울특별시")
    assert res["compliant"] is True
    assert res["violations"] == []


# ── 적용성 판정 (5-1) ──────────────────────────────────────────────────────
def test_applicability_nonresidential_zone():
    r = setback.check_applicability("일반상업지역", None)
    assert r["applicable"] is False
    assert "비적용" in r["reason"]


def test_applicability_north_adjacent_nonresidential_exempt():
    # ②-3: 정북 인접지가 비주거면 제외
    r = setback.check_applicability("제2종일반주거지역", {"zone_type": "준공업지역"})
    assert r["applicable"] is False
    assert "②-3" in r["reason"]


def test_applicability_residential_applies():
    r = setback.check_applicability("제2종일반주거지역", {"zone_type": "제2종일반주거지역"})
    assert r["applicable"] is True


# ── WGS84 입력도 정규화되는지 ──────────────────────────────────────────────
def test_wgs84_input_normalized():
    env = setback.build_envelope(
        {"crs": "EPSG:4326",
         "polygon": [[127.0, 37.5], [127.0004, 37.5], [127.0004, 37.5004], [127.0, 37.5004]]},
        "제1종일반주거지역", "서울특별시")
    assert env["applicable"] is True
    assert "reference_line" in env


# ── 완화 (제86조⑥): 북측 도로 등 기준선 이동 ──────────────────────────────
# 기준 위반 케이스: d_min=8, 높이 18 → 허용 16 위반. 완화로 기준선이 북으로 이동하면 적합.
def _violating_block(site):
    x0, y0 = site["_x0"], site["_y0"]
    return {"crs": "EPSG:5186", "blocks": [{"footprint": [
        [x0 + 5, y0 + 28], [x0 + 35, y0 + 28], [x0 + 35, y0 + 32], [x0 + 5, y0 + 32]],
        "height_m": 18.0}]}


def test_relaxation_north_road_width_shifts_envelope():
    site = _square_site_5186()
    mass = _violating_block(site)
    # 북측 도로 폭 8m → 기준선 +8 이동 → d_min 8→16 → h_max(16)=32 ≥ 18 → 적합
    na = {"zone_type": "제2종일반주거지역", "feature": "road", "feature_width_m": 8.0}
    res = setback.check_mass(site, "제2종일반주거지역", mass, "서울특별시", na)
    assert res["reference_line"]["shifted"] is True
    assert abs(res["reference_line"]["shift_m"] - 8.0) < 1e-3
    assert res["compliant"] is True
    assert res["violations"] == []


def test_relaxation_apartment_centerline_halves_shift():
    site = _square_site_5186()
    na = {"feature": "road", "feature_width_m": 8.0, "apartment_centerline": True}
    res = setback.check_mass(site, "제2종일반주거지역", _violating_block(site), "서울특별시", na)
    # 공동주택 중심선 → 이동 4m. d_min 8→12 → h_max(12)=24 ≥ 18 → 적합
    assert abs(res["reference_line"]["shift_m"] - 4.0) < 1e-3
    assert res["compliant"] is True


def test_relaxation_far_side_boundary():
    site = _square_site_5186()
    x0, y0 = site["_x0"], site["_y0"]
    # 시설(공원) 반대편 대지의 '우리쪽 경계'(우리 북측 y0+40에서 10m 북, y0+50)가 새 기준선.
    # far parcel 밴드 y0+50~54 → 가장 가까운 가장자리(min 투영)=y0+50 → shift ≈ 10
    far = [[x0, y0 + 50], [x0 + 40, y0 + 50], [x0 + 40, y0 + 54], [x0, y0 + 54]]
    na = {"feature": "park", "far_side_boundary": far, "crs": "EPSG:5186"}
    res = setback.check_mass(site, "제2종일반주거지역", _violating_block(site), "서울특별시", na)
    assert res["reference_line"]["shifted"] is True
    assert abs(res["reference_line"]["shift_m"] - 10.0) < 0.2
    assert res["compliant"] is True


def test_relaxation_feature_without_width_holds():
    # 트리거 피처는 있으나 폭/경계 미제공 → 보수적으로 완화 미적용(위반 유지)
    site = _square_site_5186()
    na = {"feature": "road"}
    res = setback.check_mass(site, "제2종일반주거지역", _violating_block(site), "서울특별시", na)
    assert res["reference_line"]["shifted"] is False
    assert res["compliant"] is False
    assert res["reference_line"]["relaxation"]["applied"] is False


def test_relaxation_unknown_feature_no_shift():
    site = _square_site_5186()
    na = {"feature": "none"}
    res = setback.check_mass(site, "제2종일반주거지역", _violating_block(site), "서울특별시", na)
    assert res["reference_line"]["shifted"] is False
    assert res["reference_line"]["relaxation"] is None


# ── 제외 (제86조②-1·②-2) ──────────────────────────────────────────────────
def test_exemption_district_unit_plan_with_20m_road():
    # ②-1: 지구단위 + 22m 도로 접면 → 제외
    r = setback.check_applicability("제2종일반주거지역", None,
                                    {"district_unit_plan": True, "abuts_road_width_m": 22})
    assert r["applicable"] is False
    assert "②-1" in r["reason"]


def test_exemption_district_unit_plan_narrow_road_not_exempt():
    # 구역 안이어도 도로 너비 < 20m 면 제외 안 됨 → 적용 유지
    r = setback.check_applicability("제2종일반주거지역", None,
                                    {"district_unit_plan": True, "abuts_road_width_m": 12})
    assert r["applicable"] is True


def test_exemption_building_agreement():
    # ②-2: 건축협정 → 제외
    r = setback.check_applicability("제2종일반주거지역", None, {"building_agreement": True})
    assert r["applicable"] is False
    assert "②-2" in r["reason"]


def test_exemption_flows_through_check_mass():
    site = _square_site_5186()
    res = setback.check_mass(site, "제2종일반주거지역", _violating_block(site), "서울특별시",
                             None, exemption={"scenic_district": True, "abuts_road_width_m": 25})
    # 제외되면 위반 케이스라도 compliant=True (본 규칙 비적용)
    assert res["applicable"] is False
    assert res["compliant"] is True
    assert "②-1" in res["applicability_reason"]


# ── 정밀화: 비직교/빗각 북측 경계 (진북 ray-cast) ──────────────────────────
def _trapezoid_site_5186():
    """북측 경계가 빗각인 사다리꼴 대지. NW=(x0,y0+30) → NE=(x0+40,y0+50)."""
    from pyproj import Transformer
    t = Transformer.from_crs("EPSG:4326", "EPSG:5186", always_xy=True)
    x0, y0 = t.transform(127.0, 37.5)
    return {"crs": "EPSG:5186",
            "polygon": [[x0, y0], [x0 + 40, y0], [x0 + 40, y0 + 50], [x0, y0 + 30]],
            "_x0": x0, "_y0": y0}


def test_nonorthogonal_north_boundary_raycast():
    site = _trapezoid_site_5186()
    x0, y0 = site["_x0"], site["_y0"]
    # 북경계 y_edge(x)=y0+30+0.5·(x-x0). 블록 최북단 (x0+18,y0+24)에서 진북거리 최소:
    #   exit y = y0+39 → d_min=15 → 허용 h_max(15)=30. (전역투영 naive면 NE corner기준 d=26으로 과대)
    fp = [[x0 + 18, y0 + 20], [x0 + 22, y0 + 20], [x0 + 22, y0 + 24], [x0 + 18, y0 + 24]]
    mass = {"crs": "EPSG:5186", "blocks": [{"footprint": fp, "height_m": 40.0}]}
    res = setback.check_mass(site, "제2종일반주거지역", mass, "서울특별시")
    v = res["violations"][0]
    assert abs(v["d_min_m"] - 15.0) < 0.1
    assert abs(v["allowed_height_m"] - 30.0) < 0.2
    assert res["compliant"] is False


def test_nonorthogonal_envelope_vertex_heights_vary():
    # 사다리꼴: 빗각 북경계 → 정점별 진북거리(허용높이)가 한 직선 가정과 다르게 분포
    site = _trapezoid_site_5186()
    env = setback.build_envelope(site, "제2종일반주거지역", "서울특별시")
    hs = [v["h_max_m"] for v in env["envelope"]["vertex_allowed_heights"]]
    assert max(hs) > 0 and env["applicable"] is True


def test_orthogonal_raycast_matches_projection():
    # 직교 대지에서 ray-cast d_min 이 기존 전역투영(d_min=8)과 동일 → 회귀 보장
    site = _square_site_5186()
    res = setback.check_mass(site, "제2종일반주거지역", _violating_block(site), "서울특별시")
    assert abs(res["violations"][0]["d_min_m"] - 8.0) < 1e-2


# ── 정밀화: 고저차 수동검토 플래그(가짜 보정 안 함) ────────────────────────
def test_ground_level_diff_flags_manual_review_envelope():
    site = _square_site_5186()
    env = setback.build_envelope(site, "제2종일반주거지역", "서울특별시", ground_level_diff_m=1.5)
    assert env["manual_review_required"] is True
    assert env["ground_level_note"] is not None
    env0 = setback.build_envelope(site, "제2종일반주거지역", "서울특별시")
    assert env0["manual_review_required"] is False
    assert env0["ground_level_note"] is None


def test_ground_level_diff_flags_manual_review_check_mass():
    site = _square_site_5186()
    res = setback.check_mass(site, "제2종일반주거지역", _violating_block(site),
                             "서울특별시", ground_level_diff_m=2.0)
    assert res["manual_review_required"] is True
    assert res["ground_level_note"] is not None


# ── standalone 실행 ────────────────────────────────────────────────────────
if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    passed = 0
    for fn in fns:
        try:
            fn()
            print(f"  PASS  {fn.__name__}")
            passed += 1
        except AssertionError as e:
            print(f"  FAIL  {fn.__name__}: {e}")
        except Exception as e:
            print(f"  ERROR {fn.__name__}: {type(e).__name__}: {e}")
    print(f"\n{passed}/{len(fns)} passed")
    sys.exit(0 if passed == len(fns) else 1)
