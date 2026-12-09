"""위성 통과(pass) 계산.

skyfield의 find_events는 (시각, 이벤트) 목록을 돌려준다.
이벤트 0 = 최저 앙각 위로 올라옴(AOS), 1 = 최대 앙각(TCA), 2 = 내려감(LOS).

계산 구간의 시작·끝에 걸려 잘린 통과(partial pass)도 버리지 않는다.
- 시작에 걸림: 계산을 시작할 때 이미 위성이 떠 있다 → AOS 대신 구간 시작 시각, aos_clipped=True
- 끝에 걸림:   구간이 끝날 때까지 LOS가 오지 않는다 → LOS 대신 구간 끝 시각, los_clipped=True
지상국 운영에서는 "지금 하늘에 떠 있는 위성"이 가장 급한 통과일 수 있기 때문이다.
"""
from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional, Sequence


@dataclass
class Pass:
    aos: datetime
    tca: datetime
    los: datetime
    max_elevation_deg: float
    aos_clipped: bool = False
    los_clipped: bool = False


def group_events(times: Sequence, events: Sequence[int], t_start=None, t_end=None):
    """이벤트 열을 통과 묶음으로 나눈다. 순수 함수라 단위 테스트한다.

    반환값: [(aos, tca, los, aos_clipped, los_clipped), ...]
    t_start/t_end를 주지 않으면 잘린 통과는 버린다(이전 동작).
    """
    passes = []
    aos = tca = None
    aos_clipped = False

    for i, (t, e) in enumerate(zip(times, events)):
        if e == 0:
            aos, tca, aos_clipped = t, None, False
        elif e == 1:
            if aos is None and i == 0 and t_start is not None:
                # 구간 시작에 이미 떠 있었고 아직 올라가는 중
                aos, aos_clipped = t_start, True
            if aos is not None and tca is None:
                tca = t  # 최대점이 둘 이상 잡히면 첫 번째를 쓴다
        elif e == 2:
            if aos is None and i == 0 and t_start is not None:
                # 구간 시작에 이미 최대점을 지나 내려가는 중: 구간 안의 최고점은 시작 시각
                aos, tca, aos_clipped = t_start, t_start, True
            if aos is not None and tca is not None:
                passes.append((aos, tca, t, aos_clipped, False))
            aos = tca = None
            aos_clipped = False

    if aos is not None and t_end is not None:
        # 구간이 끝날 때까지 LOS가 오지 않음. 최대점 전이면 구간 안의 최고점은 끝 시각
        passes.append((aos, tca if tca is not None else t_end, t_end, aos_clipped, True))
    return passes


def merge_pass(existing: Optional[Pass], new: Pass) -> Pass:
    """같은 위성·지상국에서 시간이 겹치는 기존 통과와 새 계산을 합친다. 순수 함수.

    규칙: 잘리지 않은 쪽의 값이 더 정확하다. 둘 다 온전하면 새 계산(최신 TLE)을 따른다.
    - AOS: 새 계산만 잘렸으면 기존 AOS. 둘 다 잘렸으면 더 이른 쪽(통과를 더 많이 본 쪽)
    - LOS: 새 계산만 잘렸으면 기존 LOS. 둘 다 잘렸으면 더 늦은 쪽
    - 최고점(TCA·최대 앙각): 잘린 계산의 최고점은 구간 경계일 수 있어 믿을 수 없다.
      온전한 쪽을 쓰고, 둘 다 잘렸으면 최대 앙각이 더 큰 쪽을 쓴다
    """
    if existing is None:
        return new

    if new.aos_clipped and existing.aos_clipped:
        aos = min(existing.aos, new.aos)
    else:
        aos = existing.aos if new.aos_clipped else new.aos
    if new.los_clipped and existing.los_clipped:
        los = max(existing.los, new.los)
    else:
        los = existing.los if new.los_clipped else new.los

    new_full = not (new.aos_clipped or new.los_clipped)
    old_full = not (existing.aos_clipped or existing.los_clipped)
    if new_full:
        peak = new
    elif old_full:
        peak = existing
    else:
        peak = max(existing, new, key=lambda p: p.max_elevation_deg)

    return Pass(
        aos=aos,
        tca=peak.tca,
        los=los,
        max_elevation_deg=peak.max_elevation_deg,
        aos_clipped=new.aos_clipped and existing.aos_clipped,
        los_clipped=new.los_clipped and existing.los_clipped,
    )


def compute_passes(satellite, station, t0, t1, ts) -> List[Pass]:
    """satellite: skyfield EarthSatellite, station: dict(lat, lon, alt, min_el)."""
    from skyfield.api import wgs84

    site = wgs84.latlon(station["lat"], station["lon"], elevation_m=station["alt"])
    times, events = satellite.find_events(site, t0, t1, altitude_degrees=station["min_el"])
    groups = group_events(list(times), list(events), t_start=t0, t_end=t1)

    def utc(t):
        return t.utc_datetime().replace(tzinfo=None, microsecond=0)

    result = []
    for aos, tca, los, aos_clipped, los_clipped in groups:
        alt, _, _ = (satellite - site).at(tca).altaz()
        result.append(
            Pass(
                aos=utc(aos),
                tca=utc(tca),
                los=utc(los),
                max_elevation_deg=round(float(alt.degrees), 1),
                aos_clipped=aos_clipped,
                los_clipped=los_clipped,
            )
        )
    return result
