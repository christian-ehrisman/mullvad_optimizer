"""Tests for the bandwidth fast-fail heuristic."""

from conftest import make_relay

from mullvad_optimizer.config import BandwidthConfig
from mullvad_optimizer.models import BandwidthResult
from mullvad_optimizer.pipeline import FastFailTracker


def _cfg(**overrides) -> BandwidthConfig:
    defaults = dict(
        fast_fail=True,
        fast_fail_ratio=0.5,
        fast_fail_min_observations_s=2.0,
        fast_fail_sustained_s=2.0,
    )
    defaults.update(overrides)
    return BandwidthConfig(**defaults)


def _completed(mbps: float, hostname: str = "relay-a") -> BandwidthResult:
    return BandwidthResult(hostname=hostname, mbps=mbps, seconds=8.0, bytes=1)


def test_no_benchmark_means_no_stop():
    """Before any relay completes, should_stop always returns False."""
    tracker = FastFailTracker(_cfg())
    assert tracker.benchmark is None
    # Even very low throughput shouldn't trigger without a benchmark
    assert tracker.should_stop(10.0, 5.0) is False
    assert tracker.should_stop(1.0, 10.0) is False


def test_first_completed_sets_benchmark():
    tracker = FastFailTracker(_cfg())
    tracker.record_completed(_completed(500.0))
    assert tracker.benchmark == 500.0


def test_errored_result_does_not_set_benchmark():
    tracker = FastFailTracker(_cfg())
    tracker.record_completed(BandwidthResult(hostname="x", error="boom"))
    assert tracker.benchmark is None


def test_fast_failed_result_does_not_set_benchmark():
    """A fast-failed result shouldn't replace the benchmark."""
    tracker = FastFailTracker(_cfg())
    tracker.record_completed(_completed(500.0))
    tracker.record_completed(BandwidthResult(hostname="y", mbps=100.0, fast_failed=True))
    assert tracker.benchmark == 500.0


def test_zero_mbps_result_does_not_set_benchmark():
    tracker = FastFailTracker(_cfg())
    tracker.record_completed(BandwidthResult(hostname="x", mbps=0.0))
    assert tracker.benchmark is None


def test_stop_when_sustained_below_threshold():
    """Throughput below ratio for sustained_s seconds should trigger stop."""
    tracker = FastFailTracker(_cfg())
    tracker.record_completed(_completed(500.0))
    threshold = 250.0  # 50% of 500

    # During warm-up (elapsed < 2s), no stop
    assert tracker.should_stop(threshold - 1, 1.0) is False

    # At 2s, below threshold starts being tracked
    assert tracker.should_stop(threshold - 1, 2.0) is False

    # Still below at 4s (2s sustained) → should stop
    assert tracker.should_stop(threshold - 1, 4.0) is True


def test_no_stop_when_above_threshold():
    tracker = FastFailTracker(_cfg())
    tracker.record_completed(_completed(500.0))

    # Above threshold should never trigger
    assert tracker.should_stop(300.0, 5.0) is False
    assert tracker.should_stop(500.0, 10.0) is False


def test_recovery_resets_sustained_timer():
    """If throughput recovers above threshold, the sustained timer resets."""
    tracker = FastFailTracker(_cfg())
    tracker.record_completed(_completed(500.0))
    threshold = 250.0

    # Below threshold at 2s — starts tracking
    assert tracker.should_stop(threshold - 1, 2.0) is False
    # Below threshold at 3s — 1s sustained, not enough
    assert tracker.should_stop(threshold - 1, 3.0) is False
    # Recovers above threshold at 3.5s — resets timer
    assert tracker.should_stop(threshold + 50, 3.5) is False
    # Drops below again at 4s — timer restarts
    assert tracker.should_stop(threshold - 1, 4.0) is False
    # 2s sustained from 4s → should stop at 6s
    assert tracker.should_stop(threshold - 1, 6.0) is True


def test_custom_ratio():
    """A stricter ratio (0.8) stops relays closer to the benchmark."""
    tracker = FastFailTracker(_cfg(fast_fail_ratio=0.8))
    tracker.record_completed(_completed(500.0))
    threshold = 400.0  # 80% of 500

    # 350 Mbps is below 80% threshold but above 50% threshold
    assert tracker.should_stop(350.0, 2.0) is False
    assert tracker.should_stop(350.0, 4.0) is True


def test_custom_sustained_window():
    """A shorter sustained window triggers faster."""
    tracker = FastFailTracker(_cfg(fast_fail_sustained_s=1.0))
    tracker.record_completed(_completed(500.0))
    threshold = 250.0

    # Below threshold at 2s — starts tracking
    assert tracker.should_stop(threshold - 1, 2.0) is False
    # 1s sustained → should stop at 3s
    assert tracker.should_stop(threshold - 1, 3.0) is True


def test_custom_min_observations():
    """A longer min_observations delays the start of tracking."""
    tracker = FastFailTracker(_cfg(fast_fail_min_observations_s=4.0))
    tracker.record_completed(_completed(500.0))
    threshold = 250.0

    # Before min_observations (4s), no tracking
    assert tracker.should_stop(threshold - 1, 3.0) is False
    # At 4s, tracking starts
    assert tracker.should_stop(threshold - 1, 4.0) is False
    # 2s sustained → stop at 6s
    assert tracker.should_stop(threshold - 1, 6.0) is True
