from conftest import make_relay

from mullvad_optimizer.config import ScoreConfig
from mullvad_optimizer.models import BandwidthResult, ProbeResult, RelayResult
from mullvad_optimizer.pipeline import assign_combined_scores, effective_ms


def probe(avg: float, jitter: float = 0.0, loss: float = 0.0) -> ProbeResult:
    return ProbeResult(
        hostname="x", address="1.2.3.4", sent=10,
        received=int(10 * (1 - loss / 100)), loss_pct=loss,
        rtt_min=avg, rtt_avg=avg, rtt_max=avg, jitter=jitter,
    )


def test_effective_ms_penalizes_jitter_and_loss():
    score = ScoreConfig(jitter_weight=0.5, loss_weight_ms=5.0)
    clean = effective_ms(probe(20.0), score)
    jittery = effective_ms(probe(20.0, jitter=10.0), score)
    lossy = effective_ms(probe(20.0, loss=10.0), score)
    assert clean == 20.0
    assert jittery == 25.0
    assert lossy == 70.0


def test_combined_scores_prefer_fast_and_high_bandwidth():
    score = ScoreConfig()

    def rr(host: str, eff: float, mbps: float) -> RelayResult:
        result = RelayResult(relay=make_relay(hostname=host))
        result.effective_ms = eff
        result.bandwidth = BandwidthResult(hostname=host, mbps=mbps, seconds=8, bytes=1)
        return result

    best = rr("fast-fat", 10.0, 900.0)     # best latency and best bandwidth
    slow_fat = rr("slow-fat", 100.0, 900.0)
    fast_thin = rr("fast-thin", 10.0, 100.0)
    ranked = assign_combined_scores([slow_fat, fast_thin, best], ScoreConfig())
    assert ranked[0] is best
    assert {r.relay.hostname for r in ranked} == {"fast-fat", "slow-fat", "fast-thin"}


def test_combined_scores_skip_errored_bandwidth():
    ok = RelayResult(relay=make_relay(hostname="ok"))
    ok.effective_ms = 10.0
    ok.bandwidth = BandwidthResult(hostname="ok", mbps=500.0, seconds=8, bytes=1)
    bad = RelayResult(relay=make_relay(hostname="bad"))
    bad.effective_ms = 5.0
    bad.bandwidth = BandwidthResult(hostname="bad", error="boom")
    ranked = assign_combined_scores([bad, ok], ScoreConfig())
    assert [r.relay.hostname for r in ranked] == ["ok"]
    assert bad.score is None
