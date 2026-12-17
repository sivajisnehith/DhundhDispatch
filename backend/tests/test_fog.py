import pytest

from dhundh.fog import FogLevel, HourlyWeather, classify, level_from_radiation_rule, level_from_visibility


def wx(vis=5000.0, rh=60.0, wind=12.0, temp=15.0, dew=5.0):
    return HourlyWeather(visibility_m=vis, humidity_pct=rh, wind_kmh=wind, temp_c=temp, dew_point_c=dew)


@pytest.mark.parametrize("vis, expected", [
    (50, FogLevel.DENSE), (199.9, FogLevel.DENSE), (200, FogLevel.MODERATE),
    (1000, FogLevel.MODERATE), (1000.1, FogLevel.CLEAR), (None, FogLevel.CLEAR),
])
def test_visibility_bands_follow_imd_categories(vis, expected):
    assert level_from_visibility(wx(vis=vis)) is expected


def test_radiation_rule_flags_dense_on_saturated_calm_night():
    assert level_from_radiation_rule(wx(rh=97, wind=5, temp=8.0, dew=7.5), local_hour=3) is FogLevel.DENSE


def test_radiation_rule_dense_window_wraps_midnight():
    foggy = wx(rh=97, wind=5, temp=8.0, dew=7.5)
    assert level_from_radiation_rule(foggy, local_hour=22) is FogLevel.DENSE
    assert level_from_radiation_rule(foggy, local_hour=9) is FogLevel.DENSE
    # Outside 22:00-10:00 the same air only counts as moderate.
    assert level_from_radiation_rule(foggy, local_hour=10) is FogLevel.MODERATE
    assert level_from_radiation_rule(foggy, local_hour=15) is FogLevel.MODERATE


def test_radiation_rule_wind_breaks_up_fog():
    assert level_from_radiation_rule(wx(rh=97, wind=20, temp=8.0, dew=7.5), local_hour=3) is FogLevel.CLEAR


def test_radiation_rule_moderate_band():
    assert level_from_radiation_rule(wx(rh=91, wind=14, temp=9.0, dew=7.2), local_hour=3) is FogLevel.MODERATE


def test_radiation_rule_ignores_missing_values():
    assert level_from_radiation_rule(wx(rh=None), local_hour=3) is FogLevel.CLEAR


def test_classify_takes_the_worse_of_both_checks():
    # Model visibility says clear, but the air is saturated and calm at night.
    assert classify(wx(vis=8000, rh=98, wind=3, temp=6.0, dew=5.8), local_hour=4) is FogLevel.DENSE
    # Rule says clear, but model visibility says dense.
    assert classify(wx(vis=100), local_hour=14) is FogLevel.DENSE
