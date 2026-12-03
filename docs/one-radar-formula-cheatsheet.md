# One Radar — Formula cheat-sheet

One page, every equation in `public/one-radar.html`, grouped by domain.
Line refs point at `public/one-radar.html`. Settings keys come from `DEFAULT_SETTINGS` (line 942) and live in `S.settings`.

**Global conventions**
- Trade values in USD, books in INR. `fxRef() = S.settings.fx || 84` (line 962).
- Display helpers: `pair/$m/Rm/unit/unitI/kv` (964–973) honour the ₹/$/both switch `UI.cur`. Rounding is display-only.
- Date helpers: `addDays/addMonths/diff` (979–981); `diff(a,b)` = whole days a − b.

---

## 1. Order economics — `calc(o)` (line 991)

**Quote build-up (USD per tonne)**
```
bu         = price − freight − marineIns − customsDuty − gst − inland − portTHC
             − packing − commission − otherCharges
landedEff  = bu − inland − portTHC − packing − commission − otherCharges
value      = T × bu
proceeds   = value × (1 − bankChg% × (1 − gstCreditable))
```

**Costs and margin (INR)**
```
costInr    = T × costPerTon × fx
marginActual = value × fx − costInr
marginUsd/T  = marginActual / T / fx
marginPct    = marginActual / (value × fx)
quoteMargin  = (quotedBu − bu) / quotedBu × 100        (quoted vs computed build-up)
```

**Receipts and FX**
```
R          = proceeds × receiptPct/100
inr        = R × fx;      usd = R
fxGain     = fxRef × (value − costUsd)                 (costUsd = T × cost/ton)
netReceived= R × (1 − bankChg%) × (fx − fxRef)
```

**Security / LC**
```
lcMarginInr = LCBanks × fx × LCmarginPct/100
exposureInr = value × fx × (1 + bufferPct)
LCavail     = LCBanks − LCutilised
```

**Dates (each missing date defaults to previous + 1 day)**
```
BLdate       = max(flightDate, plantDate + QCdays + docPrepDays)
invoiceDate  = BLdate + docPresentDays
presentation = BLdate + presentToBankDays
maturity     = presentation + LCtenureDays
expectedRemit= maturity + bankReciptsDays
dueDate      = invoiceDate + creditDays
overdueDays  = max(0, today − dueDate)
```

**Status:** realised > due → "Realised"; else "Pending"; no invoice → "Awaiting invoice"; no BL → "Awaiting docs".

**Costs**
```
creditCost   = proceeds × interest% × days/365
costPerTon   = (plantPO + packing + inland + port) / T
plantDue     = plantPOdate + creditDays
```

## 2. Gate check — `gateCheck(o, k)` (line 1033)
13 steps, each OK / blocker / N/A:
`enquiry → quote(minMargin) → contract(PO+terms) → security(LC|Advance|BG) → plantpo → qc(COA+TÜV) → docs(6 docs) → shipment(BL+ETA) → invoice → presentation(bank ref) → finance(LCavail ≥ exposure) → collection(receipts ≥ value) → settlement(fxGain+incentives booked)`.

Dynamic blockers: LC expiring <30d, receivable past due, remittance overdue.

## 3. Stage / status — `curStage(o)`, `status(o)` (1020s)
```
curStage = first stage in SK where !o.done[stage] (skips o.skip[])
status   = {t, c} label + colour derived from curStage, overdueDays, cancelled
```

## 4. Alerts (lines 1077 / 1608 / 2467 region)
Order alerts: missing docs, docs past stage, LC expiring, receivable overdue (`diff(due,today) < 0`), remittance overdue, `marginPct < minMargin`, `LCavail < exposure`.
Finance alerts: runway `<6` (crit `<3`) months, cash < `minCashLakh × 1e5`, facility utilisation >85%, renewal ≤30d, compliance overdue/due ≤7d.
CRM alerts: buyer concentration >25% of sales, stale/slip, overdue samples (`diff(today,sentOn) > 21`), missing bank details.

## 5. Receivables / ageing (line 1199, 1357)
```
outstanding = invoiced ? invAmt − received : expected
bucket     = d≤0 → current | ≤30 → 1-30 | ≤60 → 31-60 | ≤90 → 61-90 | else 90+
avgDays    = weighted mean of bucket midpoints
```

## 6. Cash engine
```
cashPosition()  (1578): bal = opening + Σ signed(ledger entries) per account
monthlyBurn()   (1619): Σ operating-expense ledger rows over last 90 days / 3
runway          (1612): available / burn   (months)
orderFlows()          : expected receipts & plant payments by date (from calc())
cashForecast()   (3830): per week
  inflow  = Σ receivables due (× on-time probability) + expected receipts
  outflow = Σ vendor bills due + overheads + interest
  closing = opening + inflow − outflow
  scenarios: pessimistic inflow×0.7 / outflow×1.2 · base ×1 · optimistic ×1.3 / ×0.85
```

## 7. Working capital (1594)
```
DSO = AR / inflow × 30      DIO = inventory / outflow × 30
DPO = AP / outflow × 30     CCC = DIO + DSO − DPO
release(N days) = (inflow|outflow)/30 × N
```

## 8. P&L — `pl()` (1584), `plDetail()` (2050)
```
revenue   = Σ invoiced order value (INR)
COGS      = Σ costInr (plant + packing + inland + port)
gross     = revenue − COGS
opex      = Σ ledger "Operating expense" by month
OPBIT     = gross − opex
fin       = Σ ledger "Interest and bank charges"
inc       = Σ ledger "Other income"
PBT       = OPBIT − fin + inc
PAT       = PBT × (1 − 0.2517)                    (TAX_RATE 25.17%)
```

## 9. Product margins — `productMargins()` (2086)
```
gp     = revenue − plant − logistics − other          (per product, invoiced orders)
gpPct  = gp / revenue × 100
quotedPct = quotedValue / revenue × 100
netPct = netMargin / netRevenue × 100
```

## 10. Budget — `budgetActuals()` / utilisation (1605, 1663)
```
actual   = Σ ledger opex by head, filtered to FY (fyStart)
utilised = actual / (head.lakh × 1e5) × 100
forecast = actual + (budget − actual) × elapsed%
```

## 11. Market / opportunity scoring
```
signal      = (chinaCIF − ourUsdT) / chinaCIF × 100     → >10 WIN · −5..10 WATCH · <−5 LOSE
ourPrice    = fobRate × 0.979                            (CIF→FOB + handling)
marketPrice = Σ valueUsd / Σ qtyKg
opp score   = margin≥floor ? min(100, margin%×2.6 + importers×1.4 + chinaShare×0.25) : 0   (1437)
  where sell = cif×0.97, exw = exwKg×1000/fxRef,
        cost = exw + freight + chaInrT/fxRef + sell×(insPct+ecgcPct+finPct)/100
pcVerdict(Δ%)  = >10 WEAK · −5..10 FAIR · <−5 STRONG     (2436)
```

## 12. FX (1397, 2295 region)
```
fxPosition(): open = Σ USD value of open orders
              hedged = Σ (amountUsd − fwdUsed(f)) over live forwards
              un = open − hedged
fwdUsed(f)   = Σ receipts whose r.fwd === f.id
mtm          = (spot − fwdRate) × unusedUsd
```

## 13. Incentives (1409, 3988 region)
```
amt        = fobUsd × fx × (rodtepPct + dbkPct) / 100        (per order, overridable)
status     = Not claimed → Claimed → Received
```

## 14. Invoices (3174 region)
```
invCalc(v):  total = Σ lines(qty×rate) + freight + insurance − discount
             gst/igst = taxable × rate;  tds = × tdsRate
             inr = total × (fx || 1);  due = total − paid
invStatus:   cancelled → CANCELLED · paid≥total → PAID · paid>0 → PARTIAL
             · dueDate<today → OVERDUE · else DRAFT/ISSUED
nextInvNo:   prefix + zero-padded max(seq)+1
```
HSN `25*` → 18% GST, else `defaultGstRate`.

## 15. Vendor payments (3794)
```
plant bills: amount = calc(o).plantCost, due = plantDue, paid = settlement.plantPaid
services:    ledger opex rows (non-salary) as paid bills
status:      paid≥amount PAID · paid>0 PARTIAL · due<today OVERDUE · else OPEN
```

## 16. Ledger / statements (3420–3500)
```
derivedJournals(): opening balances, every ledger entry, per-order:
  invoice → DR receivable / CR sales;  receipt → DR bank / CR receivable (+FX gain)
  plantPO → DR COGS / CR payables;  settlement → DR payables / CR bank
balances(acc)   = opening + Σ signed(entry)          (signed: debit−credit by type)
trialBalance   : Σ debit must equal Σ credit (difference shown, must be 0)
P&L / BS / CF  : as §8; assets = cash + AR + inventory + NBV; equity = capital + retained
```

## 17. Assets / depreciation (3855)
```
monthsUsed  = months between putToUse and min(today, life end)
dep/yr      = cost × (1 − residualPct/100) / life
accDep      = dep/yr × monthsUsed/12        (straight-line, capped at life)
bookValue   = cost − accDep
```

## 18. Debt / covenants (1683, 3878)
```
utilisation = outstanding / limit        (warn > 85%)
interest/mo = outstanding × rate / 12
covenant    : DSCR = ebitdaA / finA ; leverage = out / limit ; minCash = minCashLakh × 1e5
```

## 19. Shipments (3691–3745)
```
shipInfo(o): from/to ports, route via waypoint table, eta = blDate + transitDays
position    = interpolate along great-circle legs by elapsed/transit (in-transit only)
map px      : x = (lon+180)/360 × w ;  y = (90 − lat)/180 × h   (equirectangular)
status      : PLANNED · IN TRANSIT · ARRIVED · DELIVERED (from stage + eta vs today)
```

## 20. Chemistry engine
```
molWt(F)        = Σ atomic mass × count                       (formula parser)
vpKpa(c, T°)    = Antoine-style estimate from boiling point   (2962)
cmpScore(a, b)  = weighted match % over decoded spec keys     (2979)
bldCalc(b):  cost   = Σ (pct% × pricePerKg) + pkgCost + qc + toll
             cost/ton = cost × 1000 / batchT
             price    = cost/ton × (1 + margin%)
             spec-out = Σ (pct × param) / Σ pct   per parameter
fit models  : linear · quadratic · exponential · power · log
              fitted by Nelder–Mead (2913); R² = 1 − SSres/SStot; best RSS wins
```

## 21. Buyer risk (1459 region)
```
exposure(b)   = Σ outstanding over open contracted orders
cleanOrders   = count of settled on-time orders (+ priorClean)
termFor(b)    = allowed payment term from score/ECGC
risk          = f(overdue, paymentScore = avg(daysLate vs creditDays))
creditUtil    = exposure / ecgcLimit × 100
```

## 22. Samples (1441, 1099)
```
responseTime  = respondedOn − sentOn
overdue       = status "Sent" and diff(today, sentOn) > 21 days
```

## 23. Finder / trade data (1738–1790)
```
sizeClass = $1m | 1–10m | 10–50m | >50m   (annual import value)
freq      = <3 | 3–10 | >10 orders/yr
market    = Σ value, Σ qty, avg = value/qty   over HS/cas/name matches
```

**Known display-only simplifications** (see `one-radar-calculations.md` §16): tax at flat 25.17%; GST credit assumed fully recoverable on bank charges; demo/example rows removable via Settings.
