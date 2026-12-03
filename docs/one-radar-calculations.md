# One Radar — Calculation document

All formulas implemented in `One Radar (7).html` (script block HTML lines 571–3825).
References are *function name (script line n)* where script line = HTML line − 570.
Conventions: `num()` = parseFloat or 0, `nz(v,d)` = default when blank, `fxRef()` =
Settings reference ₹/$ (default 94.86 in `DEFAULT_SETTINGS`, line 24 of script).
Trade values are USD; books are INR. Nothing here is server-validated — see the
*Business logic boundary* note in [one-radar-technical.md](one-radar-technical.md).

## 1. Core order maths — `calc(o)` (line 71)

Run for every order on demand; returns all downstream figures.

### 1.1 Rates and quote build-up
```
fx    = invoice.fx || quote.fx || fxRef()        # booking rate
qfx   = quote.fx || fx                           # quote-time rate
qty   = invoice.qty || enquiry.qty               # tonnes
rateKg= plantpo.rateKg || product.exwKg          # ₹/kg plant price
price = quote.price || enquiry.targetPrice       # $/t sold
```
Build-up `bu` (all $/t):
```
plant  = rateKg × 1000 / qfx
freight= quote.freight
cha    = nz(quote.chaInrT, Settings.chaInrT) / qfx
ins    = price × nz(quote.insPct, Settings.insPct) / 100      # default 0.3 %
ecgc   = price × nz(quote.ecgcPct, Settings.ecgcPct) / 100    # default 0.5 %
fin    = price × nz(quote.finPct, Settings.finPct) / 100      # default 1.0 %
margin = price − plant − freight − cha − ins − ecgc − fin
quoteMargin % = margin / price × 100                          # vs margin floor (10 %)
```
`buildup()` (line 381) renders this table with ₹/kg, $/t, totals and % of price.

### 1.2 Values, receipts, FX
```
expected      = price × enquiry.qty                 # un-invoiced order value $
invAmt        = invoice.qty × invoice.rate
received      = Σ receipts.amount                   # $
charges       = Σ receipts.charges                  # $ bank charges
realisedInr   = Σ amount × receipt.fx
chargesInr    = Σ charges × receipt.fx
creditedInr   = realisedInr − chargesInr
fxGain        = Σ amount × (receipt.fx − fx)        # realised vs booking rate
outstanding   = max(invAmt − received, 0) if invoiced else 0
```

### 1.3 Dates
```
due        = creditDays>0 ? B/L (or inv) date + creditDays : presentation date + 7
realiseBy  = invoice date + Settings.realiseMonths (default 9)
plantDue   = B/L (or dispatch/PO) date + plantpo.creditDays   [after Plant PO]
presBy     = B/L date + security.presDays (default 21)        [after Shipment]
```

### 1.4 Costs and margin
```
plantCost  = qty × 1000 × rateKg                      # ₹
shipCost   = freightInr + insuranceInr + ecgcInr + otherInr
otherCost  = security.confirmCostInr + qc.testCostInr
finCost    = finance.costInr
incentives = incentive.amountInr if status ≠ "Not claimed"
fobUsd     = max(invAmt − qty×freight − invAmt×insPct/100, 0)
marginActual = creditedInr − plantCost − shipCost − otherCost − finCost + incentives
actual margin % (shown in UI) = marginActual / creditedInr × 100
```

### 1.5 Document set
`docsNeeded` = base `DOCS` list, plus *Beneficiary certificate* if security is LC-type,
plus *DG declaration* if enquiry IMDG class ≠ Non-hazardous, plus *REACH/OR letter* if
destination ∈ EU country list. `docsDone` counts ticks.

## 2. Stage gates — `gateCheck(o,k)` (line 113)

| Stage | Rule (return blocks "Complete step") |
| ----- | ------------------------------------ |
| any | required fields of the stage must be filled; previous non-skipped stage must be complete |
| quote | `quoteMargin < marginFloor` (10 %) without an override reason |
| contract | sanctioned buyer ⇒ block; *Open account* without ECGC limit ⇒ block |
| security | ECGC: `ecgcLimit ≥ exposure(other orders) + expected`; else `cover ≥ expected × (1 − tolerance/100)`; LC: expiry + last-ship required, text verified, not expired |
| qc | result = Pass and plant COA received |
| docs | every `docsNeeded` ticked |
| shipment | B/L date ≤ LC latest shipment date |
| invoice | `qty×rate ≤ LC amount × (1 + tolerance/100)`; IGST amount entered if claimed |
| presentation | date ≤ `presBy`; date ≤ LC expiry; status ≠ Refused; discrepant needs waiver; status must not stay *Submitted* |
| collection | invoice raised; outstanding ≤ $0.5; every receipt has eBRC/FIRC |

Supporting credit maths:
```
exposure(buyer, except) = Σ (invoiced ? outstanding : expected) over buyer's open contracted orders   # line 140
cleanOrders(buyer)      = count of collected orders whose last receipt ≤ due + 5 days                 # line 143
termFor(buyer)          = sanctioned → "Do not trade"
                          clean≥6 & ECGC>0 → up to 90 days, ECGC-insured
                          clean≥3          → sight LC or CAD with ECGC
                          score < 60       → confirmed LC only, else LC                              # line 146
```

## 3. Invoice maths — `invCalc(v)` (line 2223)

```
line_i   = qty × rate
sub      = Σ line_i
extra    = freight + insurance − discount
taxable  = sub + extra
pct      = taxMode==="lut" ? 0 : taxRate            # LUT ⇒ IGST 0 %, else default 18 %
tax      = taxable × pct/100
total    = taxable + tax
paid     = Σ payments.amount ;  due = max(total − paid, 0)
fx       = INR ? 1 : invoice.fx || fxRef()
inr      = total × fx ;  dueInr = due × fx
```
`invStatus` (line 2230): Cancelled → Draft (status ≠ issued) → Paid (due ≤ 0.005) →
Overdue (dueDate < today) → Part paid (paid > 0) → Issued.
`nextInvNo` (line 2234): prefix `PI/` if proforma + `Settings.invPrefix` (OC/26-27/) +
max existing sequence + 1, zero-padded to 4.
Validation `invChecks` (line 2302): red/warn/info findings as listed in the
[BRD](one-radar-brd.md#5-business-rules-enforced-in-the-browser); any *red* disables
issuing. `amountWords()` (line 2354) spells out totals for the PDF.

## 4. Portfolio KPIs and ageing

`totals()` (line 216) per non-cancelled order:
```
pipeline   += expected                if no contract yet
booked     += invoiced ? invAmt : expected, once contracted
invoiced   += invAmt                  if invoiced
collected  += received ; collectedInr += realisedInr
outstanding+= outstanding ; overdue   += outstanding if due < today
plantDue   += plantCost               if plant PO done and not settled
margin     += marginActual            if settled
unsecured  += expected                if plant PO done and no security
             + (buyerExposure − ecgcLimit) for ECGC/Open-account buyers over limit
```
`ageing()` (line 279): buckets on `daysLate = today − due` → Not yet due / 1–30 / 31–60 /
61–90 / >90, in USD and INR.

`fxPosition()` (line 265): open = invoiced outstanding + contracted expected;
hedged = Σ `max(forward.amountUsd − fwdUsed, 0)`; unhedged = max(open − hedged, 0);
average booking and forward rates; sensitivity line: *each ₹1 fall costs unhedged × ₹1*.

## 5. Order economics and analytics

```
orderEcon(o)  (line 1589):  rev = invAmt × fx
                            gp  = rev − plantCost − logistics − other
                            (logistics = freight+insurance+ecgc+other ₹; other = otherCost+bank charges)
productMargins() (1141):    per product over FY: rev, plant, logistics, other, fin, incentives
                            gp = rev − plant − log − other ;  gm% = gp/rev
                            net% only for collected orders = netMargin/creditedInr
                            quoted% = Σ(quoteMargin% × rev) / rev
breakdown(dim, from) (1590): same aggregation by country / sales rep / plant / product / buyer (AN_DIMS)
rmImpact() (1372):           Δcost = Σ (raw-material share% × price change%) per product
                             plantDelta = plantCost × Δcost/100 ; gmAfter = (gp − plantDelta)/rev
```

## 6. Management P&L — `plDetail()` (line 1105), `pl()` (657), `plBridge()` (1361)

Per financial-year month (`fyMonths()` from `Settings.fyStart`, default 2026-04):
```
rev    = Σ invAmt × fx of orders invoiced in that month          (booking rate)
cos    = plantCost + freightInr + insuranceInr+ecgcInr + otherInr(CHA) + otherCost + bankCharges
gp     = rev − cos
opex   = Σ ledger entries category "Operating expense" by budget head (+ "Other")
ebitda = gp + incentives/other income − opex
pbt    = ebitda − financeCost + fxGainLoss
tax    = Δ(max(cumulative pbt,0)) × TAX_RATE/100                 TAX_RATE = 25.17 % (line 1104)
pat    = pbt − tax
fx     = Σ receipt.amount × (receipt.fx − booking fx) in receipt month
incentives counted in claim month (claimDate, else B/L month)
```
The simpler `pl()` powers dashboards with the same logic in coarser buckets.

## 7. Cash, working capital, forecast

```
signed(ledger entry) = +amount for IN_CATS (equity, loan drawn, transfer in, other income) else −amount   # line 633
orderFlows()  (637):  every rupee moving because of an order, dated:
                      + buyer receipts net of charges × realised rate
                      − plant payment, − shipCost, − otherCost, + finance advance,
                      − finance interest, − finance repaid, + incentive received
cashPosition()(650):  per account: opening + Σ signed(ledger) ; collection account additionally
                      + Σ orderFlows ; available = total − restricted (lien/margin accounts)
monthlyBurn()(691):   Σ operating expense last 90 days / 3 ; fallback = budget total/18
runway                = available / burn  (warn < 6 mo, critical < 3 mo, line 685)
cashSeries() (1348):  month-end balance = opening + all flows ≤ month end
workingCapital()(667): rec = outstanding ₹ ; stock = plant cost of shipped-not-invoiced
                       pay = plant cost of not-settled
                       DSO = rec/rev90×90 ; DIO = stock/cogs90×90 ; DPO = pay/cogs90×90
                       CCC = DSO + DIO − DPO
cashForecast() (2877): 13 weekly buckets from the current week; inflows = order outstanding
                       due + free-invoice dues; outflows = vendor bills + weekly burn
                       (monthlyBurn × 12/52). Scenarios:
                         base    {shift 0 d, overdue-in 14 d, fx 1.00, loss 0}
                         upside  {shift 0 d, overdue-in  7 d, fx 1.01, loss 0}
                         downside{shift 30 d, overdue-in 45 d, fx 0.98, loss 10 % of overdue}
                       closing balance per week; low point and low week reported vs min cash
```

## 8. Vendor payments — `vendorStats()` (line 2850)

Open bills = unpaid plant PO orders (`vendorBills`) + service bills.
```
out = Σ open amount ; overdue = due < today ; due14 = due within 14 days
onTime% = paid plant bills paid ≤ due / paid plant bills
dtp     = average (paidDate − billDate) days
funded  = buyer has already collected on that order (payment calendar split)
payment run = bills due ≤ 7 days, funded first then oldest due,
              warned when available cash − run < minCash
```

## 9. Finance alerts and early-warning thresholds

`alerts()` (line 157) uses `Settings.alertDays` (15) for deadline proximity.
`finAlerts()` (681): compliance overdue/≤7 d, runway < 6 / < 3 months, available cash
below `minCashLakh × 1e5`, budget use ≥ 90 % (>100 % critical), facility utilisation
> 85 %, renewal ≤ 30 days.
`signals()` (1378) thresholds:

| Signal | critical | warn | good |
| ------ | -------- | ---- | ---- |
| Raw-material price change | ≥ +15 % | ≥ +5 % | ≤ −5 % |
| Product margin after pass-through | below floor | drop ≥ 2 pts | rise ≥ 1 pt |
| Market selling price | — | ≤ −3 % | ≥ +3 % |
| FX spot vs reference | — | gap ≥ 2 % (rupee stronger) | gap ≥ 2 % (rupee weaker) |
| Buyer concentration | — | top buyer > 25 % of YTD sales | — |
| Plant concentration | — | one plant group > 60 % of purchases (watch) | — |
| Margin trend | latest month < floor | latest month ≥ 3 pts below average | — |
| Collections | — | any overdue (critical if > ₹50 L) | — |

`rmChange()` (1370): % change from first to last stored price point (or stated `chg`).

## 10. Market pricing (vs China)

```
costPerT(product) (822)  = exwKg × 1000 / fxRef + 110 + Settings.chaInrT / fxRef
                           (landed: plant + $110/t sea freight + CHA)
priceComp() (1469)       market price = Σ usd / (Σ kg / 1000) over matching shipments (12 mo)
                           all = all origins, cn = China origin, our = invoices, quoted = open quotes
                           gapCn = (our − cn)/cn × 100 ; gapAll likewise
suggested quote          = all-origin price × 0.97   (3 % under market)  [lines 1512, 1514]
verdicts pcVerdict(1491) > +10 % above China → sell on quality; 0…+10 % → hold;
                           ≤ 0 % → we are cheaper, raise price; no sales → quote 3 % under market
originComp() (1642)      per-origin average, min/max, volume, exporters, markets; China vs other
```

## 11. Product builder — `bldCalc(b)` (line 1897)

```
grade mode:   base  = plant ₹/kg (or catalogue/market price via chemPriceKg)
              prem  = base × gradePremium% (GRADES: Technical 0 %, …)
blend mode:   base  = Σ (pct_i/Σpct) × price_i + toll ₹/kg
              density  = harmonic-style: 1 / Σ (share_i / density_i)
              molar mass = 1 / Σ (share_i / MW_i) ; flash = min ; bp = min–max
exw     = base + prem + packaging(₹/kg, PKGS defaults) + QC/(batchT×1000)
fixT    = 110 + chaInrT/fx                          # fixed $/t
pctC    = (insPct + ecgcPct + finPct)/100           # variable % of price
landed  = exw × 1000/fx + fixT                      # $/t
price   = landed / (1 − pctC − margin)              # target margin m ⇒ price covers costs+margin
varC    = price × pctC ; marg = price × margin
mPct at market = (allOrigin×0.97 − landed − allOrigin×0.97×pctC) / (allOrigin×0.97) × 100
UN 1993 assigned to blends with flash point < 60 °C; HS 3814.00.10 for blends
screening: RESTRICT hit with lvl "block" ⇒ product cannot be saved
```

## 12. Chemistry engine

| Calculation | Function (line) | Formula / method |
| ----------- | --------------- | ---------------- |
| Formula parse | `parseFormula` (1678) | nested brackets, hydrate dots/`·`, leading multipliers |
| Molar mass | `molWt` (1694) | Σ atomic weight × count (`AW` table, H = 1.008 …) |
| Composition % | `massPct` (1695) | AW·n / MW × 100, Hill order |
| Degree of unsaturation | `dbe` (1696) | C − (H+X)/2 + N/2 + 1 (X = F,Cl,Br,I; D counted as H; P as N) |
| SMILES → graph | `parseSmiles` (1698) | organic subset + brackets, rings, implicit H |
| Functional groups | `funcGroups` (1727) | pattern match on the atom graph |
| Enthalpy of vapourisation estimate | `dSvap` (2017) | 109 kJ/mol if Alcohol/Carboxylic/Phenol; 100 if O or N present; else 88 |
| Vapour pressure | `vpKpa` (2018) | Clausius–Clapeyron: 101.325 × exp(−ΔH/R × (1/T − 1/Tb)), ΔH = Tb × dSvap, R = 8.314 |
| Heat-cut screening | `screenChem` (1759) | name/CAS lookup in `RESTRICT`, sorted block-first |
| Candidate score | `cmpScore` (2034) | min–max normalise per property, weights per goal: safest {flash 3, hz 3, price 1}, cost {price 4, cn 1, hz 1}, fast {bp −3, flash 1, price 1}, slow {bp 3, flash 1, price 1}, balanced {flash 2, hz 2, price 2} → 0–100 |
| Linear fit | `linFit` (1979) | least squares slope/intercept |
| General fit | `nelderMead` (1968) | 600-iteration simplex optimisation |
| 3×3 solve | `solve3` (1978) | Gaussian elimination (vapour-pressure / property curves) |
| Price in ₹/kg | `chemPriceKg` (1896) | product ex-works, else raw-material last point USD/t × fx/1000 |

## 13. Incentives, assets, borrowings

```
incentivePanel() (418):  fobI = fobUsd × fx
                         default claim = round( fobI × (rodtepPct + dbkPct) / 100 )
                         defaults: RoDTEP 0.5 %, drawback 1.0 % (Settings)
assetDep(a) (2902):      straight-line: annual = cost × (1 − residual%) / life
                         acc = min(annual × yearsInUse, cost × (1 − residual%))
                         NBV = cost − acc ; FY charge clipped to depreciable amount
                         Land, life 0, or not yet in use ⇒ no depreciation
borrowings alerts:       utilisation = outstanding/limit; > 85 % warns; renewal ≤ 30 d warns
```

## 14. Double-entry derivation — `derivedJournals()` (line 2477)

Accounts (`COA_BASE`, line 2465): 1100 bank accounts (sub = account), 1200 AR, 1300 input
GST, 1400 advances to plants, 2100 AP–plants, 2200 bank finance, 2300 output GST,
2400 TDS, 3100 share capital, 3200 opening equity, 4100 export sales, 4200 domestic
sales, 4300 export incentives, 4400 other income, 4500 FX gain/loss, 5100 purchases,
5200 freight/CHA/insurance/ECGC, 5300 LC & testing, 5400 bank charges & interest,
6000 operating expenses (sub = budget head).

| Event | Debit | Credit |
| ----- | ----- | ------ |
| Opening bank balance | 1100:acct | 3200 |
| Equity infusion | 1100 | 3100 |
| Operating expense | 6000:head (amt − GST), 1300 (GST) | 1100 |
| Interest/bank charges | 5400 | 1100 |
| Loan drawn | 1100 | 2200 |
| Other income / transfers | 1100 | 4400 |
| Export invoice (order, if no linked issued invoice) | 1200 (invAmt × booking fx) | 4100 |
| Standalone issued invoice | 1200 (total × fx) | 4100/4200 (taxable) + 2300 (tax) |
| Buyer receipt | 1100:collection ((amt − chg) × realised), 5400 (chg × realised) | 1200 (amt × booking), 4500 FX diff (or Dr if loss) |
| Invoice payment (free invoice) | 1100:acct (amt × pay fx) | 1200 (amt × invoice fx) ± 4500 |
| Plant payment | 5100 | 1100:collection |
| Freight/CHA/insurance/ECGC | 5200 | 1100:collection |
| LC charges & testing | 5300 | 1100:collection |
| Finance drawn | 1100:collection | 2200 |
| Finance interest | 5400 | 1100:collection |
| Finance repaid | 2200 | 1100:collection |
| Incentive received | 1100:collection | 4300 |

`balances()` (2505) sums derived + posted-manual journals (drafts excluded);
`trialBalance()` (2510) reports Dr/Cr columns (balanced if |Dr − Cr| < 1);
`statements()` (2511) groups natural balances (asset/expense = Dr−Cr, else Cr−Dr) into
P&L and balance sheet; profit = income − expense.

## 15. Reporting helpers

- `fyMonths()` / `inFY()` (630–632): 12 months from `Settings.fyStart`.
- `stackByMonth()` (1601): top-5 series + "Other" for stacked charts.
- `cashForecast` and `cashSeries` use `signed()` for ledger and `orderFlows()` for trade
  so cash, P&L and dashboards are built from the same events (comment at line 636).
- All ₹/$ displays go through `pair()/$m/Rm` (lines 44–50); calculations keep full
  precision, rounding is display-only (`money()`, `inrC`, `usdC`).

## 16. Known calculation caveats

1. FX: no FX rate history table — changing `Settings.fx` re-tints every ₹ figure that
   uses `fxRef()` (order booking rates are stored per order and do not move).
2. Tax in `plDetail` is an estimate at a flat 25.17 % with no slabs, surcharge or MAT.
3. Depreciation never posts to the ledger; P&L has no depreciation line.
4. `costPerT` freight is a hard-coded $110/t plus CHA — not per-lane actuals.
5. Market prices in demo data are "example data calibrated to published benchmarks"
   (note rendered in Price vs China, line 1514).
6. `plantCost` uses invoiced quantity if present, else enquiry quantity — partial
   shipments change COGS only when the invoice stage quantity differs.
7. Downside forecast assumes 10 % of overdue receipts never arrive within the horizon.

## Related documentation

- [BRD](one-radar-brd.md)
- [Workflow document](one-radar-workflow-engine.md)
- [Workflow acceptance checklist](one-radar-workflow.md)
- [Technical architecture](one-radar-technical.md)
