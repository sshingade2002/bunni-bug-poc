# Bunni V2 Exploit Analysis

## Why I picked this exploit

I chose the Bunni V2 exploit to focus on for this project. I was consider the Drift exploit as that was one of the more recent situations (Drift protocol is a Solana-based perpetuals DEX and they lose $270-285 million in this attack). However the attack wasn't a code bug it was a social engineering attack. The Drift security council was comprised and an attacker got signer to the admin keys for the protocol. This was a socially engineered attack so I think that the best solution for this problem would also be socially produced (ie either signer bar since 2/5 multisig is pretty low, add some sort of time lock for admin actions as well). The Bunni V2 exploit was pretty interesting since it seemed more of a accounting bug. From what I can understand, the bug was introduced when an LP was trying to withdraw money from the pool this operation would deplete the active pool more than the idle pool which caused drift in the ratios (active to idle). The LDF redistributes from the idle to the active after every swap and the swap math only looks at the distribution of each asset in the active pool. Individually the drift is tiny since it was a fraction of a percent per call but the reduction was proportional to the current active balance which caused it to compound. 44 transactions were placed and each time about 4-5% of the active was redistributed to idle causing the active pool to have about 0.96^44 of what was left ~16% of what it should have been. Since the swap engine only looks at the values in the active bucket it seemed like USDC (asset that was shrank and thus worth more) was scarce. The attacker than ran a link of sandwich operations to extract USDT since they had some from a flash loaned priming back into the pool leaving with profit.

## Stage-by-stage walkthrough

All numbers are for the Ethereum USDC/USDT pool. USDT mirrors USDC.

### Stage 0 — initial pool
- active: 2M / idle: 2M / true: 4M
- active/true: **50%**
- Price: 1 USDC = 1 USDT ✓

### Stage 1 — flash-borrow $3M USDT
Pool unchanged. Attacker now has 3M USDT to work with (must repay by end of transaction).

### Stage 2 — priming swap ($3M USDT → USDC)
- active: 801k / idle: 2M / true: 2.8M
- active/true: **29%** (dropped from 50%)
- Price the pool now sees: 1 USDC ≈ 6 USDT (badly wrong)
- Attacker walks away with 1.2M USDC.

### Stage 3 — attacker deposits 5% LP position
- active: 871k / idle: 2.07M / true: 2.94M
- active/true: **30%**
- Attacker now holds LP shares they can burn.

### Stage 4 — 44 tiny withdrawals (the bug compounds)
Each call drains active by ~4% more than it should. The excess shifts into idle.

| Call | active | active/true |
|------|--------|-------------|
| 1    | 836k   | 28.5%       |
| 10   | 572k   | 19.7%       |
| 20   | 376k   | 13.1%       |
| 44   | **137k** | **4.9%**  |

- Conservation holds throughout: `active + idle = true` ✓
- No tokens disappear — only the *label* on the tokens drifts.

### Stage 5 — exit swap (1.2M USDC back into deformed pool)
Pool thinks USDC is scarce (active = 137k), so it pays out ~4.4M USDT in exchange.

### Stage 6 — repay flash loan, keep the rest
- Received: 4.4M USDT + small withdrawal proceeds
- Paid: 3M flash repayment + 490k LP deposit
- **Net: +$1.4M on Ethereum**

The same pattern drained ~$6M on Unichain, for a total of $8.4M across both chains.