# One Radar — Data-flow map

Which view reads which table, which derived engine feeds it, and where writes land.
Line refs point at `public/one-radar.html`.

## Storage model

All records live in `S` (line 946), one key per table, mirrored to the backend
(PostgreSQL adapter, `startDataSync()` line 4212 polls every collection):

```
COLS (945) = orders · buyers · products · plants · markets · forwards · samples ·
             accounts · ledger · facilities · compliance · tradedata · users ·
             intel · rmprices · news · leads · chemlib · experiments ·
             invoices · journals · coa · assets          +  settings/main
```

Writes go through `save(col, rec)` / `remove(col, id)` (1108/1111) → `S[col]` + `db.doc(col/id)`.
Views never write directly; every edit is a modal/action that calls `save()` then `render()`.

```mermaid
flowchart LR
  subgraph Tables
    ORD[orders] ; BUY[buyers] ; PRD[products] ; PLT[plants] ; MKT[markets]
    FWD[forwards] ; SMP[samples] ; ACC[accounts] ; LED[ledger] ; FAC[facilities]
    CMP[compliance] ; TRD[tradedata] ; USR[users] ; INT[intel] ; RM[rmprices]
    NEWS[news] ; LD[leads] ; CHEM[chemlib] ; EXP[experiments] ; INV[invoices]
    JE[journals] ; COA[coa] ; AST[assets] ; SET[settings]
  end
  subgraph Engines
    CALC[calc / gateCheck / status]
    MONEY[cashPosition / orderFlows / cashForecast]
    PL[pl / plDetail / productMargins]
    WC[workingCapital / monthlyBurn]
    AG[ageing / exposure / alerts]
    SHP[shipInfo / sailPath]
    JRN[derivedJournals / balances / trialBalance / statements]
  end
  subgraph Views
    V1[Trade Desk / Shipments] ; V2[Finance MIS] ; V3[Invoices / Ledger]
    V4[Market Radar / CRM] ; V5[Chem Engine] ; V6[Admin]
  end
  ORD --> CALC --> V1
  ORD --> AG --> V1
  ORD & INV & LED & ACC --> MONEY --> V2
  ORD & LED --> PL --> V2
  ORD & LED --> WC --> V2
  ORD --> SHP --> V1
  ORD & INV & LED & ACC & JE --> JRN --> V3
  TRD & MKT & RM & NEWS --> V4
  LD & SMP & INT --> V4
  CHEM & EXP --> V5
  USR & FAC & CMP & AST --> V6
  SET -.fx / marginFloor / rates.-> Engines
```

## View → tables read

| View (line) | Tables read (via) |
|---|---|
| vHome (3142) | orders, invoices, journals, buyers, products, users (badge counts) |
| **Market Radar** | |
| vDash (1168) | orders, buyers, products, forwards, accounts, ledger, compliance, facilities, samples *(through `alerts()`, `ageing()`, `cashPosition()`, `fxPosition()`)*, markets *(price charts)* |
| vPriceComp (2440) | products, markets *(via `pcComp`)*, orders |
| vIntel (2106) | intel *(demo fallback)*, leads, buyers |
| vFinder (1755) | tradedata, products, buyers *(known-buyer flag)* |
| vOpps (1436) | markets, products, settings |
| vSamples (1441) | samples, buyers, products |
| vCalc (1447) | settings only (pure calculator) |
| **CRM** | |
| vCrm (2470) | leads, products, buyers *(link + statement)* |
| vBuyers (1459) | buyers, orders *(lifetime sales, exposure)* |
| vAnalytics (2553) | orders, buyers, products, plants |
| vReports (1425) | orders, buyers, products |
| **Trade Desk** | |
| vOrders (1212) | orders, buyers, products |
| vOrder (1220) | orders, buyers, products, plants, forwards *(receipt↔fwd link)*, markets *(quote-step benchmark)*, settings |
| vReceivables (1357) | orders, buyers |
| vCollections (1366) | orders, buyers |
| vLCs (1381) | orders, buyers |
| vPayables (1388) | orders, plants |
| vCatalog (1464) | products, plants, orders *(owed per plant)* |
| vAudit (1470) | orders *(events)* |
| **Shipments** | |
| vTracker (3748) | orders *(→ `shipInfo`)*, buyers, products |
| vShipments (3784) | orders, buyers |
| **Invoices** | |
| vInvoices (3195) | invoices, buyers, products, accounts *(bank list)* |
| vInv (3270) | invoices, orders *(link, `invFromOrder`)*, buyers, products, accounts, settings |
| **Vendor Payments** | |
| vVendorPay (3812) | orders *(plant bills via `calc`)*, plants, ledger *(service bills)* |
| **Ledger** | |
| vJournal (3468) | journals *(manual)* + derived from accounts, ledger, orders, invoices |
| vCoa (3480) | accounts, ledger, coa, orders, invoices *(derived heads)* |
| vAcct (3486) | accounts, ledger |
| vTb (3495) | allJournals() *(accounts, ledger, orders, invoices, journals)* |
| vFs (3500) | allJournals() + settings *(tax rate)* |
| **Finance MIS** | |
| vCfo (1626) | orders, accounts, ledger, facilities, forwards *(through `cashPosition`, `workingCapital`, `budgetActuals`, `fxPosition`)* |
| vCash (1653) | orders *(orderFlows)*, ledger, accounts |
| vForecast (3845) | orders, invoices, ledger *(inflows/outflows)* |
| vPl (2063) | orders, ledger |
| vProducts (2096) | orders, buyers, products |
| vBudget (1663) | ledger, settings *(fyStart)* |
| vWc (1675) | orders, products |
| vDebt (1683) | facilities, orders *(finance-stage exposure)* |
| vAssets (3862) | assets |
| vFx (1397) | forwards, orders *(via `fxPosition`)* |
| vIncentives (1409) | orders, products, settings *(rodtep/dbk %)* |
| vCompliance (1695) | compliance |
| vSignals (2362) | rmprices, news, orders, buyers, products, plants, markets, tradedata |
| **Chem Engine** | |
| vChem (2803) | chemlib *(save)*, products *(catalogue link)* |
| vChemLib (2822) | chemlib, products |
| vChemCmp (2983) | chemlib *(demo fallback)* |
| vChemFit (3014) | experiments *(saved fits)* |
| vBuilder (2856) | plants, products, rmprices *(via `chemPriceKg`)* |
| **Admin / misc** | |
| vTeam (1870) | users |
| vSettings (1474) | settings |
| AI assistant tools (1979, 3615, 3626) | orders, buyers, products, plants, compliance, ledger, accounts, facilities, forwards, invoices |

## Derived engines → tables

| Engine (line) | Reads |
|---|---|
| `calc` (991) | settings, products, buyers |
| `gateCheck` (1033) | calc output |
| `alerts` (1077) | orders, buyers, forwards, samples |
| `ageing` (1199) | orders (via calc) |
| `exposure` / `cleanOrders` (1061–1064) | orders |
| `cashPosition` (1578) | accounts, ledger |
| `pl` / `plDetail` (1584, 2050) | orders, ledger |
| `workingCapital` (1594) | orders, ledger |
| `budgetActuals` (1605) | ledger |
| `monthlyBurn` (1619) | ledger |
| `finAlerts` (1608–1615) | compliance, accounts, ledger, facilities, settings |
| `fxPosition` / `fwdUsed` (1074, 1397) | orders, forwards |
| `orderFlows` | orders (via calc) |
| `cashForecast` (3830) | orders, invoices, ledger, accounts |
| `vendorBills` / `vendorStats` (3794/3803) | orders, plants, ledger |
| `assetDep` (3855) | assets |
| `covenantStrip` (3878) | pl(), facilities, workingCapital() |
| `derivedJournals` / `balances` / `trialBalance` / `statements` (3420–3500) | accounts, ledger, orders, invoices, journals |
| `shipInfo` / `sailPath` (3691–3745) | orders, buyers, products + settings.routeVia |
| `signals` (2362 region) | rmprices, news, orders, buyers, products, markets, tradedata |
| `priceComp` / `pcComp` (2414 region) | products, markets, orders |
| `productMargins` (2086) | orders, buyers, products |
| `bldCalc` (2842) | products, rmprices, plants, settings |

## Write paths (who mutates what)

| Action (approx. line) | Writes |
|---|---|
| new/edit order, stage save, receipt, eBRC, incentive, file attach (1498, 4042–4161) | orders |
| buyer / product / plant / market modals (1506–1522) | buyers, products, plants, markets |
| forward booking (1526) | forwards |
| sample log (1531) | samples |
| ledger entry, account (1706–1710) | ledger, accounts |
| facility (1711), compliance (1713) | facilities, compliance |
| invoice create/issue/cancel/pay (3187–3582) | invoices (issue also posts to derived journals) |
| journal editor (3515–3519) | journals |
| chem save / experiment save (2801, 3020) | chemlib, experiments |
| CRM lead create/convert (2487–2519) | leads (+ buyers on convert) |
| asset / project (3872–3874) | assets |
| settings / budget / fx (1719, 2400, 4123) | settings (`settings/main`) |
| team member (1878) | users |

## Notes

- `tradedata`, `intel`, `rmprices`, `news`, `chemlib` fall back to bundled demo data when
  the table is empty (`tradeSets()` 1738, `intelList()` 1971, `rmList()` 2313, `newsList()` 2314, `chemLib()` 2719).
- Ledger app + Finance MIS are gated by `canFinance()`; `renderNavApps` (3116) hides them for other roles.
- The chat/AI assistant only sees what the tool functions above read — it never writes directly except through the `propose_journal_entry` draft flow (`journals`, status `draft` until approved).
