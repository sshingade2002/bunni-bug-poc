"""
End-to-end proof-of-concept.

Runs three scenarios and reports a comparison:
  A. Buggy pool, no monitor    -> reproduces ~$1.4M drain
  B. Buggy pool, with monitor  -> attack aborted early
  C. Fixed pool, no monitor    -> bug fix closes the attack

Usage:
    python3 src/run_poc.py
    python3 src/run_poc.py -v     # verbose step-by-step trace
"""

import argparse
import sys
from pathlib import Path

# Add src/ to path so we can import sibling modules
sys.path.insert(0, str(Path(__file__).parent))

from simulator import fresh_pool, run_attack
from monitor import InvariantMonitor, MonitorConfig


def scenario(name: str, use_fix_flag: bool, with_monitor: bool, verbose: bool):
    """Run one scenario and return the result dict."""
    print(f"\n{'=' * 64}")
    print(f"  {name}")
    print('=' * 64)
    pool = fresh_pool(use_fix_flag=use_fix_flag)
    pool.print_state('initial')

    if with_monitor:
        monitor = InvariantMonitor(MonitorConfig(log_events=verbose))
        hook = lambda e, p: monitor.on_event(e, p)
        result = run_attack(pool, monitor_hook=hook, verbose=verbose)
        print(f"\n  Outcome: {result}")
        print(f"  Monitor: {monitor.summary()}")
        monitor.print_alerts()
    else:
        result = run_attack(pool, verbose=verbose)
        print(f"\n  Outcome: {result}")

    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('-v', '--verbose', action='store_true')
    args = ap.parse_args()

    a = scenario('A — buggy pool, NO monitor', False, False, args.verbose)
    b = scenario('B — buggy pool, MONITOR ON', False, True,  args.verbose)
    c = scenario('C — FIXED pool, no monitor', True,  False, args.verbose)

    # Summary table
    print(f"\n{'=' * 64}\n  SUMMARY\n{'=' * 64}")
    print(f"  {'scenario':<40s} {'profit (USD)':>18s} {'withdraws':>12s}")
    print(f"  {'-' * 40} {'-' * 18} {'-' * 12}")
    for label, r in [('A. buggy, no monitor', a),
                    ('B. buggy, monitor on', b),
                    ('C. fixed pool',        c)]:
        print(f"  {label:<40s} {r['attacker_profit_usd']:>+18,.0f} "
                f"{r['withdrawals_completed']:>12d}")

    print()
    print(f"  Bug value to attacker: "
            f"${a['attacker_profit_usd'] - c['attacker_profit_usd']:,.0f}")
    print(f"  Monitor savings:       "
            f"${a['attacker_profit_usd'] - b['attacker_profit_usd']:,.0f}")
    print(f"  Monitor aborted at:    step '{b.get('step', 'n/a')}'")


if __name__ == '__main__':
    main()