# MAVI Vault 2.0

## Run privately

Use the existing virtual environment from the application directory.

```sh
.venv/bin/python -m streamlit run app.py --server.address=127.0.0.1
```

Turso deployments verify the shared passcode against a salted scrypt
verifier in `vault_access`. The login reads that row only on submission.
A missing verifier, missing configured database credential or unavailable
shared database locks access. Shared mode never checks an old app secret.
SQLite-only installations read `app_password` or `MAVI_VAULT_PASSWORD`.

To provision or rotate the shared passcode from a trusted local checkout,
run this command with the existing authorized Turso settings. Restart the
app after rotation to close existing sessions. Do not put the password in
command arguments or Git.

```sh
.venv/bin/python -c 'import db, getpass, vault_login
if db.backend_name() != "turso":
    raise SystemExit("Shared storage unavailable")
password = getpass.getpass("New private passcode ")
if password != getpass.getpass("Confirm passcode "):
    raise SystemExit("Passcodes differ")
db._atomic_batch(vault_login.provision(password))'
```

Lock the Vault before handing over a device.
The viewer name is a self-selected audit label. Both viewers have the same
permissions. Use household-only hosting permissions as well as the passcode.

The app uses Turso if configured. Missing or unreachable configured credentials
block the financial screens. Restart after restoring connectivity. Without
Turso, use a persistent local SQLite disk. Do not rely on a cloud container's
local disk to retain data.

Keep the private plan, acceptance fixture, credentials, database copies, CSV
exports and any uploaded statements outside version control. The local seed
lives in `.streamlit/vault-plan.json`. An absent seed starts an empty draft.
To move a plan to an authorized private host, download its JSON in Scenario
Comparison, import it behind the destination login, then save it as
**Household**. That named plan takes precedence at the next login. Versions
are retained. Saved plans reuse the latest reconciled opening balances.

## Daily prices and monthly history

Command Centre, Current Assets and Portfolio Analytics fetch public prices
after login. The view refreshes hourly while open and catches up on reopening.
Use **Refresh prices** to bypass the hourly cache. The app does not require
a background process. The market estimate is separate from ledger marks,
verified totals, historical snapshots and plan inputs.

AMFI supplies mutual fund NAVs. MFAPI supplies daily history and fallback
NAVs. Yahoo Finance supplies listed prices and USD/INR. Monthly history
shows the last observed price in each month, including the current month.
The estimate uses a common date for each combined fund or currency pair.
Unavailable or stale prices are identified. Statement assets retain their
stored values. Only public instrument identifiers go to price providers.

For a combined fund, review the full balance of each plan and the statement
date in Current Assets. The ledger quantity remains one aggregate. A
scheduled SIP never posts a purchase. Update units from an actual allotment
statement and confirm the reconciliation. An inferred scheme match can
display a reference NAV only until the unit balance is confirmed.

## First reconciliation

1. Review all marks, quantities, dates and evidence in Current Assets and Net
   Worth. The recorded total includes pending active marks. The verified
   subtotal only includes dated, confirmed entries. Use a short statement
   reference. Never enter credentials or account numbers in notes.
2. Check duplicates and closed positions before verification. Archive, redeem
   or close in the review form to preserve the ledger. Reopen by selecting
   Active after review. A full exit supported by ledger units stays excluded.
   Partial disposals require a current quantity check. A redemption label
   does not create a sale or cash credit. Record proceeds only once.
3. Check the two fund plans against statements. Use the Mid-Cap role on
   each corresponding holding. Verify complete signed cash flows in Current
   Assets. Statement XIRR appends the verified terminal mark once and uses
   a 365-day basis. Transaction records retain their original dates and forward baseline convention.
   A changed source row invalidates its prior verification.
4. Tag restricted deposits as Fixed and confirm issue date, lien, compounding,
   maturity, effective rate and tax treatment for each. Plans with linked
   certificates use active holding IDs and the latest ledger marks. Each
   certificate holds its value until its own expected proceeds replace it.
   Same-month maturities add together. Pledged proceeds remain restricted
   even if a loan is projected to close. An optional renewal rate applies
   only to unpledged balances. Older plans without links retain the
   aggregate model. A missing linked record requires review. A plan export
   with links requires the corresponding ledger on the destination host.
5. Use Current Assets and Net Worth to add missing holdings or liabilities. For manually
   valued land and other indivisible property use one unit and a dated mark.
   Reported commitments belong to the plan until entered in the ledger.
   A verified chit receivable converts to cash at payout. Other verified
   assets carry at constant value. Trading positions use Separate trading.
6. Reconcile outstanding principal, EMI, rate, remaining months and lender
   conditions. Use Debt Elimination to refresh loan drafts after ledger
   changes, then include each applicable loan. Missing terms are placeholders
   for review. Terms imported from a statement may be original terms. Do not
   include the separately scheduled personal commitment as another loan.

## Reading a projection

* The plan begins in January 2027. Each calendar month includes both endpoints
  of a recurring schedule. Overrides replace monthly inputs. The separate SIP
  is paid before the salary split. Net side income has its own split. A loss
  reduces free cash. Deficits draw the reserve, unallocated cash, then
  accessible home funds. Unfunded amounts carry forward without interest and
  must be covered before new surplus investments. Negative cash flow is a
  warning even when the plan still shows scheduled payments.
* Combined repayment mode uses an assumed final EMI month only when selected.
  Its net worth is partial because bank principal is unknown. Individual mode
  replaces the combined payment completely and includes selected principal.
  Monthly interest uses annual nominal rate divided by 12. Extra-payment fees
  apply to principal above EMI. When early closure is disallowed an extra
  payment that would close the loan is skipped. Review any term overrun.
* The starting profile separates reported marks from verified ledger balances.
  Switching to reported balances replaces both Mid-Cap and Fixed roles. No
  automatic reclassification makes a locked asset available. Emergency cash
  fills first from A and earns the accessible cash assumption. A percentages
  apply to the remaining home deposits. Each instrument has one access date
  for the entire balance. Undated non-immediate instruments stay restricted.
* Effective monthly growth equals `(1 + annual_rate / 100) ** (1/12) - 1`.
  Monthly tax estimates apply to positive gains only. Fixed-income tax uses
  gains over the cycle's modelled opening balance at maturity. No personal tax
  rules, loss offsets or guarantees are inferred. Inflation discounts each
  closing month back to the start. FIRE uses only diversified and Mid-Cap
  holdings, in today's money. It does not simulate a retirement drawdown.
* A booking, construction instalment or closing debit occurs before that
  month's salary. Builder credits are restricted assets until closing.
  The bank draw is paid to the builder once. Pre-EMI is interest-only until
  possession. A cancellation before draw converts credit to an assumed
  receivable until refund. A missed milestone blocks completion. Opportunity
  cost is a separate gross estimate and never debits cash. Price is held flat
  after possession. The reserve is excluded from buyer funding. The purchase
  simulation is hypothetical even when all manual checks are marked complete.
* Dashboard values use compact rupee units. CSV amounts are unrounded INR.
  Exports include overlapping breakdowns. For example, the SIP is already in
  contributions and EMI is already in commitments. Never add columns without
  checking their components. Annual flows are sums and balances are year-end.
  The opening net amount already reflects the previous close.

## Changes and migration

**Retirement and statements** adds a fourteenth screen, EPF & Retirement.
The dashboard displays recorded balances. Portfolio Analytics separates
dated broker costs and values from current price estimates. A missing
fund unit count stays unknown. No automatic trade or SIP is inferred.

A household plan can link two existing EPF accounts with separate monthly
credits, an optional stop month and an annual step. The separate EPS figure
does not earn interest or reduce take-home pay. Use the full balance for
each person in Update a passbook balance. Confirm the date and amount to
save a revision. The calculator has no EPFO login or automatic statement
feed. It advances estimates through the last completed month when opened.
The latest statement is the planning baseline. Each account skips projected
deposits and interest through its statement month. This is a projection,
not a reconstruction of earlier passbooks.

The model accrues interest on monthly opening balances and credits it each
March, rounded per person. It omits earlier unposted interest. The rate is
an editable assumption. Locked savings count once in projected wealth and
remain outside available cash, home funding and the early retirement
crossing test. Plans without links retain verified EPF at a flat value.
The growth, member, target and rotatable 3D views use the same calculation.
The table provides a comparison on devices without WebGL.

**2.0 · December 2026** provides 14 integrated household screens, reconciliation,
verified history, simulation, stress tests, exports and revision history. Ledger entry,
portfolio allocation, scanning and monthly records use these same workspaces. Exam
remains an independent workspace. Login precedes financial reads.
The embedded fallback password has been removed.

Reading the planner requires no DDL. The first explicit save creates
`vault_revisions` if absent. Revisions are unique by kind, record and version.
A confirmed correction to a holding or liability writes field changes with
the revision atomically. Archive actions retain source rows. Existing tables
and transaction history are preserved. Older tools outside this app that
read raw tables directly will not automatically apply archive filters.

## Validation and rollback

Run offline tests from the application directory.

```sh
.venv/bin/python -m unittest test_vault test_market
.venv/bin/python test_scan_engine.py
.venv/bin/python test_app_scanner_tab.py
```

Private benchmarks run only when `.streamlit/benchmarks.private.json` and
the original local profile are present. Test fixtures use disposable SQLite.

For a mistaken scenario, inspect a prior revision in Reports, then save the
corrected draft under a new name. For an incorrect review, use its recorded
before values to submit a corrective revision.

For application rollback, stop writes and take a fresh copy first.
Restore the pre-upgrade `app.tgz` into an empty private directory. Restore
the existing secrets separately and set a unique password before starting
any older version. The archive includes the uncommitted Exam edit. Check the
restored source against the intended version. Point the test installation at
an isolated copy of the matching `local.sqlite` or `turso.sqlite` snapshot
as `wealth.db`, without cloud credentials. Run `PRAGMA integrity_check` and
compare records before switching traffic. Older versions ignore archive
metadata. Keep the new revision table and reconcile intervening changes.
Never overwrite the shared database with a dated backup without separately
authorizing and verifying a restore. No downgrade DDL is needed.
