"""위성 통과(pass) 계산.

skyfield의 find_events는 (시각, 이벤트) 목록을 돌려준다.
이벤트 0 = 최저 앙각 위로 올라옴(AOS), 1 = 최대 앙각(TCA), 2 = 내려감(LOS).
계산 구간의 시작·끝에 걸려 잘린 통과는 AOS~LOS가 온전하지 않으므로 버린다.
"""
from dataclasses import dataclass
from datetime import datetime
from typing import List, Sequence


@dataclass
class Pass:
    aos: datetime
    tca: datetime
    los: datetime
    max_elevation_deg: float


def group_events(times: Sequence[datetime], events: Sequence[int]):
    """이벤트 열을 (AOS, TCA, LOS) 묶음으로 나눈다. 순수 함수라 단위 테스트한다.

    반환값: [(aos, tca, los), ...]  — 온전한 통과만.
    """
    passes = []
    aos = tca = None
    for t, e in zip(times, events):
        if e == 0:
            aos, tca = t, None
        elif e == 1 and aos is not None:
            # 한 통과에 최대점이 둘 이상 잡히면 첫 번째를 쓴다 (앙각은 따로 계산).
            if tca is None:
                tca = t
        elif e == 2:
            if aos is not None and tca is not None:
                passes.append((aos, tca, t))
            aos = tca = None
    return passes


def compute_passes(satellite, station, t0, t1, ts) -> List[Pass]:
    """satellite: skyfield EarthSatellite, station: dict(lat, lon, alt, min_el)."""
    from skyfield.api import wgs84

    site = wgs84.latlon(station["lat"], station["lon"], elevation_m=station["alt"])
    times, events = satellite.find_events(site, t0, t1, altitude_degrees=station["min_el"])
    groups = group_events(list(times), list(events))

    result = []
    for aos, tca, los in groups:
        alt, _, _ = (satellite - site).at(tca).altaz()
        result.append(
            Pass(
                aos=aos.utc_datetime().replace(tzinfo=None, microsecond=0),
                tca=tca.utc_datetime().replace(tzinfo=None, microsecond=0),
                los=los.utc_datetime().replace(tzinfo=None, microsecond=0),
                max_elevation_deg=round(float(alt.degrees), 1),
            )
        )
    return result
