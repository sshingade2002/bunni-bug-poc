"""
Runtime invariant monitor for Bunni-class pool accounting bugs.

Implements ONE invariant: active-to-true ratio divergence.

In a correct pool, withdrawals reduce active and idle proportionally, so
the active/true ratio stays roughly constant between swaps. A bug that
deforms this ratio will show up as a drop in the signal — even if
conservation still holds and no tokens visibly leave the pool.

Scope: intentionally narrow. A production deployment would add rate
limits, flash-loan + withdrawal combinations, and tiny-withdrawal pattern
detection as defense-in-depth. See WRITEUP.md section 6.
"""

from dataclasses import dataclass
from typing import List, Optional


@dataclass
class MonitorConfig:
    # Max allowed drop in active/true ratio since the last swap/deposit.
    # Swaps legitimately move active; withdrawals should NOT move the ratio.
    # A drop > this threshold after a withdrawal implies buggy accounting.
    max_ratio_drop_per_event: float = 0.03

    # If True, print each event as it's evaluated (debugging aid)
    log_events: bool = False


@dataclass
class Alert:
    invariant: str
    reason: str
    severity: str = 'high'


class InvariantMonitor:
    """
    Consumes events one at a time. For each event, evaluates the invariant
    and returns False if it fires.

    In production, returning False would trigger pause() on the hook
    contract. Here it just aborts the attack loop.

    Used as a callback in run_attack:
        monitor = InvariantMonitor()
        def hook(event, pool): return monitor.on_event(event, pool)
        run_attack(pool, monitor_hook=hook)
    """

    def __init__(self, config: Optional[MonitorConfig] = None):
        self.config = config or MonitorConfig()
        self.alerts: List[Alert] = []
        # Baseline: the active/true ratio at the last swap/deposit.
        # Resets after every swap or deposit. Withdrawals are compared
        # against this baseline to detect drift.
        self._last_ratio_usdc: Optional[float] = None
        self._last_ratio_usdt: Optional[float] = None

    def on_event(self, event, pool) -> bool:
        """
        Returns True if the event passes; False if the invariant fires.
        """
        if self.config.log_events:
            print(f"    [monitor] {event.kind:14s} block={event.block}")

        # Swaps and deposits legitimately change active. Reset baseline to
        # the post-event state. Subsequent withdrawals are compared
        # against THIS baseline until the next swap/deposit.
        if event.kind in ('swap', 'deposit', 'flash_borrow'):
            self._last_ratio_usdc = pool.active_to_true_ratio_usdc()
            self._last_ratio_usdt = pool.active_to_true_ratio_usdt()
            return True

        # Only check on withdrawals (swaps handled above, no-op otherwise)
        if event.kind != 'withdraw':
            return True

        # First event we see is a withdraw with no baseline — set it now
        if self._last_ratio_usdc is None:
            self._last_ratio_usdc = pool.active_to_true_ratio_usdc()
            self._last_ratio_usdt = pool.active_to_true_ratio_usdt()
            return True

        # Check CUMULATIVE drop since the baseline (not per-call drop).
        # A correct pool keeps the ratio flat through any sequence of
        # withdrawals. The bug causes progressive drift; even if each
        # call drops by only ~1-2%, after 2-3 calls cumulative drop
        # crosses the threshold and fires.
        now_usdc = pool.active_to_true_ratio_usdc()
        now_usdt = pool.active_to_true_ratio_usdt()
        drop_usdc = self._last_ratio_usdc - now_usdc
        drop_usdt = self._last_ratio_usdt - now_usdt

        triggered = (drop_usdc > self.config.max_ratio_drop_per_event or
                     drop_usdt > self.config.max_ratio_drop_per_event)

        if triggered:
            self.alerts.append(Alert(
                invariant='active-ratio-divergence',
                reason=(
                    f"active/true ratio dropped beyond threshold since the "
                    f"last swap/deposit. USDC: {self._last_ratio_usdc:.3f} -> "
                    f"{now_usdc:.3f} (delta={drop_usdc:+.3f}). "
                    f"USDT: {self._last_ratio_usdt:.3f} -> {now_usdt:.3f} "
                    f"(delta={drop_usdt:+.3f}). Threshold: "
                    f"{self.config.max_ratio_drop_per_event}. A correct pool "
                    f"preserves this ratio across withdrawals."
                ),
                severity='critical',
            ))
            return False

        return True

    def summary(self) -> dict:
        return {
            'alerts_fired': len(self.alerts),
            'first_alert': self.alerts[0].invariant if self.alerts else None,
        }

    def print_alerts(self) -> None:
        if not self.alerts:
            print("    (no alerts)")
            return
        for a in self.alerts:
            print(f"    [{a.severity.upper()}] {a.invariant}")
            print(f"      {a.reason}")