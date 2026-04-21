"""
Minimal simulator for Bunnu V2 exploit

USDC/USDT pool attack. Emits stream of events 
that runtime monitor can subscribe to.

"""

from dataclasses import dataclass, field

@dataclass
class Event:
    kind: str             # 'swap', 'deposit', 'withdraw', 'flash_loan'
    caller: str           # address of the caller IRL but here using 'attacker' and 'victim'
    block: int
    payload: dict = field(default_factory=dict)  # details of the event, e.g. amounts, tokens

@dataclass
class BunniPool:
    """
    USDC/USDT pool with active/idle bucket
    
    Invariant: 
    active_bucket + idle_bucket = true_balance

    Bug introduces a deformed split between active and idle when performing withdrawls.
    Initially money is mislabeled between the buckets and this is an issue since the 
    swap math reads the active bucket as the source of truth for the pool balance.
    """

    # True pool holdings
    true_balance_usdc: int
    true_balance_usdt: int

    # LP share accounting
    total_shares: int

    # Active
    active_usdc: int
    active_usdt: int

    # Idle
    idle_usdc: int
    idle_usdt: int

    # Configuration
    use_fix_flag: bool = False  # Whether the fix is active or not
    leak_per_call: float = 0.04 # We are estimating this to be ~4% across
                                # the LDF roudning error + withdraw bug
    
    # Event log for monitoring
    event_log: list = field(default_factory=list)

    def swap_usdt_for_usdc(self, caller: str, amount_in: int, block: int) -> int:
        """Trader dumps USDT into pool recieves USDC."""

        fee = amount_in * 30 // 10000  # 0.3% fee
        amt_in_after_fee = amount_in - fee

        k = self.active_usdc * self.active_usdt
        new_active_usdt = self.active_usdt + amt_in_after_fee
        new_active_usdc = k // new_active_usdt
        amount_out = self.active_usdc - new_active_usdc

        self.active_usdt = new_active_usdt
        self.active_usdc = new_active_usdc
        self.true_balance_usdt += amount_in 
        self.true_balance_usdc -= amount_out
        self.idle_usdt += fee  

        self.event_log.append(Event(
            kind='swap',
            caller=caller,
            block=block,
            payload={
                'in': 'USDT', 'amount_in': amount_in, 
                'out': 'USDC', 'amount_out': amount_out
            }
        ))
        return amount_out
    
    def swap_usdc_for_usdt(self, caller: str, amount_in: int, block: int) -> int:
        """Trader dumps USDC inot pool recieves USDT."""

        fee = amount_in * 30 // 10000 # 0.3% fee
        amt_after_fee = amount_in - fee

        k = self.active_usdc * self.active_usdt
        new_active_usdc = self.active_usdc + amt_after_fee
        new_active_usdt = k // new_active_usdc
        amount_out = self.active_usdt - new_active_usdt

        self.active_usdc = new_active_usdc
        self.active_usdt = new_active_usdt
        self.true_balance_usdc += amount_in
        self.true_balance_usdt -= amount_out
        self.idle_usdc += fee

        self.event_log.append(Event(
            kind='swap',
            caller=caller,
            block=block,
            payload={
                'in': 'USDC', 'amount_in': amount_in,
                'out': 'USDT', 'amount_out': amount_out 
            }
        ))
        return amount_out
    
    def withdraw(self, caller: str, shares: int, block: int) -> tuple[int, int]:
        """
        LP burns shares and recieves tokens
        
        Correct: [use_fix_flag = True] reduce active and idle to match true_balance WITH
        preserved 50/50 split. Active/idle ratio stays constant
        
        Buggy: [use_fix_flag = False] reduce active by slightly more than LP's proportional
        share. Excess is shifted into idle. Conservation still holds (active + idle = 
        true_balance) but the ratio has drifted from original. Compounding calls caus active
        to get deformed to a tiny fraction of true_balance over time.
        
        """

        payout_usdc = self.true_balance_usdc * shares // self.total_shares
        payout_usdt = self.true_balance_usdt * shares // self.total_shares
        self.total_shares -= shares

        self.true_balance_usdc -= payout_usdc
        self.true_balance_usdt -= payout_usdt

        if self.use_fix_flag:
            # Correct re-split for 50/50 ratio
            self.active_usdc = self.true_balance_usdc // 2
            self.idle_usdc = self.true_balance_usdc - self.active_usdc
            self.active_usdt = self.true_balance_usdt //2
            self.idle_usdt = self.true_balance_usdt - self.active_usdt
        else:
            # Buggy split that shifts excess into idle.
            # reduce scarcer side active by extra leak_per_call fraction

            share_frac = shares / (self.total_shares + shares)

            if self.active_usdc < self.active_usdt:
                skim_usdc = int(self.active_usdc * self.leak_per_call)
                skim_usdt = 0
            else:
                skim_usdt = int(self.active_usdt * self.leak_per_call)
                skim_usdc = 0

            base_red_usdc = int(self.active_usdc * share_frac)
            base_red_usdt = int(self.active_usdt * share_frac)

            self.active_usdc = max(0, self.active_usdc - base_red_usdc - skim_usdc)
            self.active_usdt = max(0, self.active_usdt - base_red_usdt - skim_usdt)

            # Idle absorbs the payout residual + the skim
            idle_change_usdc = skim_usdc - max(0, payout_usdc - base_red_usdc)
            idle_change_usdt = skim_usdt - max(0, payout_usdt - base_red_usdt)
            self.idle_usdc = max(0, self.idle_usdc + idle_change_usdc)
            self.idle_usdt = max(0, self.idle_usdt + idle_change_usdt)

        self.event_log.append(Event(
            kind='withdraw',
            caller=caller,
            block=block,
            payload={
                'shares_burned': shares,
                'shares_fraction': shares / max(self.total_shares + shares, 1),
                'usdc_out': payout_usdc,
                'usdt_out': payout_usdt,
            }
        ))

        return payout_usdc, payout_usdt
    
    def active_to_true_ratio_usdc(self) -> float:
        if self.true_balance_usdc == 0:
            return 0.0
        
        return self.active_usdc / self.true_balance_usdc
    
    def active_to_true_ratio_usdt(self) -> float:
        if self.true_balance_usdt == 0:
            return 0.0
        
        return self.active_usdt / self.true_balance_usdt
    
    def print_state(self, label: str = '') -> None:
        print(f"  [{label}]")
        print(f"    true   USDC {self.true_balance_usdc/1e6:>12,.2f}  "
                f"USDT {self.true_balance_usdt/1e6:>12,.2f}")
        print(f"    active USDC {self.active_usdc/1e6:>12,.2f}  "
                f"USDT {self.active_usdt/1e6:>12,.2f}")
        print(f"    ratio  USDC {self.active_to_true_ratio_usdc()*100:>6.2f}%   "
                f"USDT {self.active_to_true_ratio_usdt()*100:>6.2f}%")
        

    
def fresh_pool(use_fix_flag: bool = False) -> BunniPool:
    """Helper to create a fresh pool with balanced active/idle buckets."""
    amt = 4_000_000 * 1_000_000 # 4M of each token, 6 decimals
    return BunniPool(
        true_balance_usdc=amt,
        true_balance_usdt=amt,
        total_shares=1_000_000_000_000,
        active_usdc=amt // 2,
        active_usdt=amt //2,
        idle_usdc=amt // 2,
        idle_usdt=amt // 2,
        use_fix_flag=use_fix_flag
    )

def run_attack(pool: BunniPool,
                monitor_hook=None,
                verbose: bool = True) -> dict:
    """
    Execute the 5-step Bunni exploit.

    monitor_hook: callable(event, pool) -> bool
        Called after every event. If it returns False, the attack
        aborts — simulating a runtime monitor pausing the pool.

    Returns a dict with status, profit, and withdraw count.
    """
    ATTACKER = 'attacker'
    BLOCK = 1000
    FLASH_AMT = 3_000_000 * 1_000_000

    def monitor_says_abort(step: str):
        if monitor_hook and not monitor_hook(pool.event_log[-1], pool):
            if verbose:
                print(f"  [monitor] ABORT at {step}")
            withdraws = sum(1 for e in pool.event_log if e.kind == 'withdraw')
            return {'status': 'aborted', 'step': step,
                    'attacker_profit_usd': 0.0,
                    'withdrawals_completed': withdraws}
        return None

    # Step 1: flash-borrow $3M USDT
    pool.event_log.append(Event(
        kind='flash_borrow', caller=ATTACKER, block=BLOCK,
        payload={'token': 'USDT', 'amount': FLASH_AMT}
    ))
    abort = monitor_says_abort('flash_borrow')
    if abort: return abort
    if verbose: print("\n[1] Flash-borrowed $3M USDT")

    # Step 2: priming swap
    usdc_received = pool.swap_usdt_for_usdc(ATTACKER, FLASH_AMT, BLOCK)
    abort = monitor_says_abort('priming_swap')
    if abort: return abort
    if verbose:
        print(f"\n[2] Primed pool: got {usdc_received/1e6:,.0f} USDC for $3M USDT")
        pool.print_state('after priming swap')

    # Step 3: attacker deposits small LP position (flash-financed)
    lp_usdc = pool.true_balance_usdc // 20
    lp_usdt = pool.true_balance_usdt // 20
    lp_shares = pool.total_shares // 20

    pool.true_balance_usdc += lp_usdc
    pool.true_balance_usdt += lp_usdt
    pool.active_usdc += lp_usdc // 2
    pool.idle_usdc += lp_usdc - lp_usdc // 2
    pool.active_usdt += lp_usdt // 2
    pool.idle_usdt += lp_usdt - lp_usdt // 2
    pool.total_shares += lp_shares

    pool.event_log.append(Event(
        kind='deposit', caller=ATTACKER, block=BLOCK,
        payload={'usdc_in': lp_usdc, 'usdt_in': lp_usdt, 'shares_minted': lp_shares}
    ))
    abort = monitor_says_abort('deposit')
    if abort: return abort
    if verbose:
        print(f"\n[3] Attacker deposits LP: {lp_usdc/1e6:,.0f} USDC + {lp_usdt/1e6:,.0f} USDT")

    # Step 4: 44 tiny withdrawals
    per_call_shares = lp_shares // 44
    total_usdc_out = 0
    total_usdt_out = 0
    if verbose: print("\n[4] 44 tiny withdrawals...")

    for i in range(44):
        c, t = pool.withdraw(ATTACKER, per_call_shares, BLOCK)
        total_usdc_out += c
        total_usdt_out += t
        abort = monitor_says_abort(f'withdraw_{i+1}')
        if abort: return abort
        if verbose and (i + 1) in (1, 10, 22, 44):
            pool.print_state(f'after withdraw #{i+1}')

    # Step 5: exit swap
    usdt_received = pool.swap_usdc_for_usdt(ATTACKER, usdc_received, BLOCK)
    abort = monitor_says_abort('exit_swap')
    if abort: return abort
    if verbose:
        print(f"\n[5] Exit swap: {usdc_received/1e6:,.0f} USDC -> {usdt_received/1e6:,.0f} USDT")
        pool.print_state('after exit swap')

    # P&L
    net_usdt = total_usdt_out + usdt_received - FLASH_AMT - lp_usdt
    net_usdc = total_usdc_out - lp_usdc
    profit = (net_usdt + net_usdc) / 1e6

    if verbose:
        print(f"\n    Attacker P&L: {profit:>+,.0f} USD")

    return {
        'status': 'success',
        'attacker_profit_usd': profit,
        'withdrawals_completed': 44,
    }


if __name__ == '__main__':
    print("=" * 60)
    print("Bunni V2 exploit — buggy pool, no monitor")
    print("=" * 60)
    pool = fresh_pool(use_fix_flag=False)
    pool.print_state('initial')
    result = run_attack(pool, verbose=True)
    print(f"\nOutcome: {result}")

    print("\n" + "=" * 60)
    print("Control — same attack, FIXED pool")
    print("=" * 60)
    result_fixed = run_attack(fresh_pool(use_fix_flag=True), verbose=False)
    print(f"Outcome on fixed pool: {result_fixed}")