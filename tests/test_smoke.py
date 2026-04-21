"""
Smoke tests for the Bunni defender POC.

  1. The attack nets positive profit on a buggy pool.
  2. The same attack nets negative on a fixed pool.
  3. The monitor aborts the attack within the first few withdrawals.
"""

import sys
from pathlib import Path

# Add src/ to path so imports work from tests/
sys.path.insert(0, str(Path(__file__).parent.parent / 'src'))

from simulator import fresh_pool, run_attack
from monitor import InvariantMonitor


def test_buggy_pool_attack_profits():
    pool = fresh_pool(use_fix_flag=False)
    result = run_attack(pool, verbose=False)
    assert result['status'] == 'success'
    assert result['attacker_profit_usd'] > 500_000, \
        f"attacker should profit > $500k on buggy pool, got {result['attacker_profit_usd']}"
    print(f"  PASS  buggy pool: attacker profits "
            f"${result['attacker_profit_usd']:,.0f}")


def test_fixed_pool_attack_fails():
    pool = fresh_pool(use_fix_flag=True)
    result = run_attack(pool, verbose=False)
    assert result['attacker_profit_usd'] < 0, \
        f"attacker should lose money on fixed pool, got {result['attacker_profit_usd']}"
    print(f"  PASS  fixed pool: attacker loses "
            f"${-result['attacker_profit_usd']:,.0f}")


def test_monitor_aborts_attack():
    pool = fresh_pool(use_fix_flag=False)
    monitor = InvariantMonitor()
    hook = lambda e, p: monitor.on_event(e, p)
    result = run_attack(pool, monitor_hook=hook, verbose=False)
    assert result['status'] == 'aborted'
    assert result['withdrawals_completed'] < 10, \
        f"monitor should abort early, but {result['withdrawals_completed']} withdrawals completed"
    assert len(monitor.alerts) > 0
    print(f"  PASS  monitor aborts at step '{result['step']}' "
            f"after {result['withdrawals_completed']} withdrawals")


if __name__ == '__main__':
    print("Running smoke tests...\n")
    test_buggy_pool_attack_profits()
    test_fixed_pool_attack_fails()
    test_monitor_aborts_attack()
    print("\nAll tests passed.")