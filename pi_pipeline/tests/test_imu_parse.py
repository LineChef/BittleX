"""Direct, dependency-free tests for the shared pi_pipeline/gait/imu_parse.py
-- see test_run_gait_imu.py for the same coverage exercised through
run_gait.py's re-export, and test_sensors.py for SensorHub's consumer side.
"""
import math

import pytest

from pi_pipeline.gait.imu_parse import parse_imu_line


def _rad(deg):
    return pytest.approx(deg * math.pi / 180.0)


def test_mcu_prefix_parses_accel_then_negated_yaw_pitch_roll():
    line = "MCU:  0.02 -0.01  1.00  -12.3  45.6  -78.9"
    roll, pitch, yaw, gx, gy, gz = parse_imu_line(line)
    assert roll == _rad(-78.9)
    assert pitch == _rad(45.6)
    assert yaw == _rad(12.3)
    assert (gx, gy, gz) == (0.0, 0.0, 0.0)


def test_icm_prefix_also_recognised():
    roll, pitch, yaw, *_ = parse_imu_line("ICM: 0.10 0.20 0.98  10.0 -5.0 2.0")
    assert yaw == _rad(-10.0)
    assert pitch == _rad(-5.0)
    assert roll == _rad(2.0)


def test_malformed_and_empty_lines_return_none():
    assert parse_imu_line("MCU: not numbers") is None
    assert parse_imu_line("MCU: 1.0 2.0 3.0") is None
    assert parse_imu_line("garbage") is None
    assert parse_imu_line("") is None


# ------------------------------------------------------------------ ImuFeed
from pi_pipeline.gait.imu_parse import IMU_PREFIXES, ImuFeed  # noqa: E402


def _mcu(roll_deg, pitch_deg=0.0):
    return f"MCU:  0.00  0.00  1.00    0.0{pitch_deg:7.1f}{roll_deg:7.1f}"


def test_imu_prefixes_match_the_serial_link_demux():
    from pi_pipeline.link.serial_link import IMU_PREFIXES as LINK_PREFIXES
    assert IMU_PREFIXES == LINK_PREFIXES


def test_feed_holds_the_latest_frame_between_prints():
    f = ImuFeed()
    assert f.frame is None and f.age(0.0) == math.inf
    assert f.update([_mcu(1.0), "m", _mcu(2.0)], now=1.0)   # non-IMU echo ignored
    assert f.frame[0] == _rad(2.0)
    assert not f.update([], now=1.1)                       # nothing new: frame held
    assert f.frame[0] == _rad(2.0) and f.age(1.1) == pytest.approx(0.1)


def test_feed_finite_differences_roll_pitch_rate_across_frames():
    f = ImuFeed()
    f.update([_mcu(0.0, 0.0)], now=0.0)
    assert f.frame[3:] == (0.0, 0.0, 0.0)                  # one frame: no rate yet
    f.update([_mcu(2.0, -4.0)], now=0.2)
    gx, gy, _ = f.frame[3:]
    assert gx == _rad(10.0) and gy == _rad(-20.0)          # deg/s -> rad/s


def test_feed_ignores_bursts_for_the_rate_but_keeps_the_orientation():
    f = ImuFeed()
    f.update([_mcu(0.0)], now=0.0)
    f.update([_mcu(2.0)], now=0.2)
    f.update([_mcu(9.0)], now=0.21)                        # 10 ms later: buffered burst
    assert f.frame[0] == _rad(9.0)
    assert f.frame[3] == _rad(10.0)                        # rate held from the real interval


def test_feed_zero_rate_mode():
    f = ImuFeed(rate_mode="zero")
    f.update([_mcu(0.0)], now=0.0)
    f.update([_mcu(5.0)], now=0.2)
    assert f.frame[3:] == (0.0, 0.0, 0.0)


def test_feed_passes_a_true_gyro_through():
    f = ImuFeed()
    f.update(["10 20 30 1 2 3"], now=0.0)                  # legacy ypr+gyro shape
    assert f.frame[3:] == (_rad(1.0), _rad(2.0), _rad(3.0))


def test_glued_fixed_width_fields_parse_when_yaw_fills_its_column():
    """Real line from G2's BiBoard (2026-10-01): accumulated yaw ~17640 deg is
    7 chars wide, so it touches accel-Z with no space between them."""
    import math
    from pi_pipeline.gait.imu_parse import parse_imu_line
    r = parse_imu_line("ICM:  0.20  0.17 10.4717640.5    1.1    0.9")
    assert r is not None
    roll, pitch, yaw, *_ = r
    assert roll == pytest.approx(0.9 * math.pi / 180) and pitch == pytest.approx(1.1 * math.pi / 180)
    assert yaw == pytest.approx(-17640.5 * math.pi / 180)
    # a negative yaw that fills the column (-1000.0 or beyond) glues the same way
    assert parse_imu_line("MCU:  0.02 -0.01  1.00-1234.5   45.6  -78.9") is not None
    assert parse_imu_line("ICM: garbage") is None


def test_a_yaw_wider_than_its_column_still_parses_the_two_decimal_accel_and_one_decimal_angles_split_it():
    """2026-10-10: the firmware yaw integrated down to -12746.5 (8 characters, one more than the column), the line ran together as `10.02-12746.5`, the parser returned None, the walk loop saw
    no IMU frames and G2 stopped walking."""
    from pi_pipeline.gait.imu_parse import parse_imu_accel, parse_imu_line
    glued = "ICM:  0.05 -0.05 10.02-12746.5    0.4   -0.3"
    p = parse_imu_line(glued)
    assert p is not None and abs(p[2] - 12746.5 * 3.141592653589793 / 180) < 1e-6          # yaw is re-negated: +12746.5 deg
    assert parse_imu_accel(glued) == (0.05, -0.05, 10.02)
    pos = parse_imu_line("ICM:  0.05 -0.05 10.4017640.5    0.4   -0.3")                     # the older positive case (yaw 17640.5) still works
    assert pos is not None and abs(pos[2] - (-17640.5 * 3.141592653589793 / 180)) < 1e-6
    assert parse_imu_line("ICM:  0.05 -0.05 10.02  -12.5   -0.4    0.3") is not None
    assert parse_imu_line("ICM: nonsense") is None


def test_accel_tilt_reads_gravity_not_the_flipping_angles():
    from pi_pipeline.gait.imu_parse import accel_tilt_from_vertical, body_tilt_deg
    assert accel_tilt_from_vertical(0.0, 0.0, 10.0) == 0.0
    assert abs(accel_tilt_from_vertical(0.05, -9.4, -3.3) - 109.3) < 0.5          # on his side, past 90: the three 2026-12-01 falls
    assert abs(accel_tilt_from_vertical(0.0, 0.0, -10.0) - 180.0) < 0.01
    assert accel_tilt_from_vertical(0.1, 0.1, 0.2) is None                       # free fall: not gravity
    assert body_tilt_deg(-109.0, 180.0, (0.05, -9.4, -3.3)) < 112                # the angles say 180
    assert body_tilt_deg(-30.0, 10.0, None) == 30.0                              # no accelerations: the angles
