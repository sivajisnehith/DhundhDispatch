import pytest

from dhundh.geo import haversine_km, sample_route


def test_haversine_delhi_to_lucknow_is_about_417_km_straight_line():
    assert haversine_km(28.614, 77.209, 26.847, 80.947) == pytest.approx(417, abs=5)


def test_sample_route_covers_whole_length_with_midpoints():
    # Due east along the equator: 1 degree of longitude is about 111.2 km.
    line = [[0.0, 0.0], [1.0, 0.0]]
    points = sample_route(line, 25)
    total = haversine_km(0, 0, 0, 1)

    assert len(points) == 5  # 4 full stretches + a short last one
    assert sum(p.stretch_km for p in points) == pytest.approx(total)
    assert points[0].km_mid == pytest.approx(12.5)
    assert points[-1].km_end == pytest.approx(total)
    assert [p.index for p in points] == list(range(5))
    # Midpoint of the first stretch sits 12.5 km east of the origin.
    assert haversine_km(0, 0, points[0].lat, points[0].lon) == pytest.approx(12.5, rel=1e-3)


def test_sample_route_short_route_gives_one_point():
    points = sample_route([[77.0, 28.0], [77.05, 28.0]], 25)
    assert len(points) == 1
    assert points[0].stretch_km == pytest.approx(points[0].km_end)


@pytest.mark.parametrize("coords, interval", [
    ([[77.0, 28.0]], 25),
    ([[77.0, 28.0], [77.0, 28.0]], 25),
    ([[77.0, 28.0], [78.0, 28.0]], 0),
])
def test_sample_route_rejects_bad_input(coords, interval):
    with pytest.raises(ValueError):
        sample_route(coords, interval)
