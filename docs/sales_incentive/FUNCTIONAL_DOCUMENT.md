# Sales Incentive – Functional Document (A2Z CR-001)

App: `a2z_core_erp` (settings tab and four settings tables live in `a2z_erp_app`). ERPNext v15. Module "A2Z Core Erp", workspace **Sales Incentive**.

## 1. What the feature does

A client site (customer) has a **Sales Incentive Policy**. When a Sales Invoice is raised for that client site, the invoice remembers the policy and its team. **Money received** against the invoice, not the invoice itself, earns incentive. Each receipt is checked and turned into **Incentive Ledger** rows, one per team member. Each month Finance picks the earned rows into a **Payout Batch**, which is certified and approved. The batch is then booked: a **Purchase Invoice** for each external referrer and an **Additional Salary** for each employee. If a receipt is cancelled or a credit note is raised after payout, the money is taken back (**clawback**).

### The formula

- **Earned = Adjusted Base × Rate × Realisation Ratio**
- **Adjusted Base** = invoice Net Total minus credit note Net Total.
- **Rate** = the policy's net commission rate (from the slab matrix, or entered by hand for an exception policy).
- **Realisation Ratio** = money received in eligible accounts ÷ (invoice Grand Total − credit note Grand Total), never above 100%.
- The calculation is **idempotent**. It compares what should be earned with what is already in the ledger and writes only the difference. Reversals are written as minus rows, so the history is kept.

## 2. Roles and who does what

Four incentive roles are normal Frappe Roles. They are given to users through the **Incentive Role Holders** table in General Settings. Adding or removing a row gives or takes the role. Administrator holds all of them.

| Role | Does | Cannot do |
|---|---|---|
| **Incentive Admin** | Creates slab matrices and policies; edits the team; sends a policy for approval; activates a normal policy; closes a policy | Approve an exception policy; touch payout batches (read only) |
| **Incentive Senior Management** | Approves or rejects a policy that needs approval (fee below the exception limit) | Create policies (can edit a draft policy) |
| **Incentive Finance** | Creates the payout batch, runs Get Earnings, certifies the batch, creates the vouchers, raises a Debit Note for a referrer, runs the realisation check | Approve a batch; Hold or Exclude rows after certifying |
| **Incentive Approver** | Approves, sends back or cancels a payout batch; may Hold or Exclude rows | Create the batch |
| **Accounts Manager** | Read, report and export on all incentive records and reports; can see the Sales Invoice incentive tab | Change incentive records |
| **System Manager** | Read-only on incentive records; sees the invoice incentive tab | |

Every other user does not see the Sales Incentive tab on a Sales Invoice (it sits on permission level 2). The Ledger and Realisation Entry are read-only for everybody; only the system writes them.

## 3. Settings (General Settings > "Sales Incentive Parameters" tab)

| Setting | Meaning |
|---|---|
| **Enable Sales Incentive** (tick box, first field) | Affects the Sales Invoice only. When unticked, a new or edited draft Sales Invoice does not pick a policy. Policies can still be created. Invoices that already carry a policy are not affected: receipts still make Realisation Entries and every incentive calculation, payout, booking and clawback works as usual. |
| **Eligible Receipt Accounts** (table) | Money received in a listed account counts as real money. List the bank accounts, and add the cash account to count cash receipts. A receipt in any other account becomes an **Exception** and counts as lost. |
| **Deduction Account Map** (table: account, type) | Says what a deduction line on a receipt is: TDS, GST-TDS, Security Deposit or Retention, Penalty or LD, Labour Cess, Write-off, Set-off, Other. The amount on a mapped account counts as settled but not received (it lowers the ratio). A Supplier or Payable debit on a Journal Entry counts as Set-off. |
| **Incentive Role Holders** (table: user, role) | Who holds the four incentive roles. |
| **Exception Fee Below (%)** | A policy whose management fee is below this value needs Senior Management approval and a manually entered rate. Sample site value: 5. |
| **Cut-off Rule** / **Cut-off Day** | "Calendar Month-end" (default) or "Fixed Day of Month" (day 1 to 28). Only earnings realised up to the cut-off date go into a batch. |
| **Additional Salary Date** | "First Day of Next Month" (default) puts the employee's incentive in the salary slip of the month after the payout month. "Last Day of Payout Month" puts it in the payout month itself. |
| **Commission Expense Account** | Expense account on the referrer's Purchase Invoice. |
| **Service Item for Purchase Invoice** | Item used on each Purchase Invoice row. |
| **Incentive Salary Component** | Earning component on the employee's Additional Salary ("Sales Incentive"). |
| **Recovery Salary Component** | Deduction component to take back an employee's clawback ("Incentive Recovery"). |
| **Default Ageing Brackets** / **Custom Ageing Brackets** | 0-30, 31-60, 61-90, 90+ days (fixed), or one set you define. A report filter picks which. |

## 4. Master data

### 4.1 Incentive Slab Matrix (`SIM`, named by matrix name)
Fields: matrix name, effective from, **Slabs** table (fee from, fee to, internal rate, external rate). A slab with fee-to 0 is open-ended. Slabs must not overlap or leave gaps. The policy takes the **internal** rate when its *Referred By* is Internal and the **external** rate when it is External, using the slab that covers the applied management fee.

Sample matrix **Sample Slabs FY 2026-27**: 5-7.5% fee gives 0.5 internal / 1.0 external; 7.5-10: 0.75 / 1.5; 10-15: 1.0 / 2.0; 15-20: 1.5 / 2.5; 20+: 2.0 / 3.0.

### 4.2 Sales Incentive Policy (`SIP-.YYYY.-.####`)
- **Fields:** entity (company), client site (customer of that entity), referred by (Internal / External), applied management fee, effective from / to, net commission rate (read-only unless an exception), internal team eligible, is exception, status, slab matrix used, exception approval note, **Commission Team** table.
- **Commission Team Member:** member type, employee or supplier, role (Opportunity Originator, BD Team Lead, Technical, HR, Account Value Owner, External Referrer), allocation %, active, effective from / to, approval note. Allocation of the active members must add up to 100%.
- **Rules:**
  - Two policies of the same client site may not overlap in dates.
  - The client site must belong to the policy's entity. A team needs at least one active member and the active allocations must total 100%.
  - An Internal policy takes employees only. An External policy must include the external referrer, and employees are allowed on it only when *Internal Team Eligible* is ticked.
  - Employees must be Active and belong to the policy's entity. An external member must be a Supplier of the **External Referral** supplier group.
  - A member added after the policy is Active needs an approval note. An exception policy needs an approval note to be activated.
  - An employee marked **Left** has their team rows switched off from the relieving date.
  - A daily job moves an Active policy to **Expired** after its end date.
  - Editing a policy does not change invoices already raised.
- **Workflow "Sales Incentive Policy Approval":**

| From | Action | To | Role |
|---|---|---|---|
| Draft | Activate | Active | Incentive Admin (normal policy) |
| Draft | Send for Approval | Pending Approval | Incentive Admin |
| Pending Approval | Approve | Active | Incentive Senior Management (note is asked in a pop-up) |
| Pending Approval | Reject | Draft | Incentive Senior Management |
| Active | Close | Closed | Incentive Admin |

  Every action except Approve asks for a confirmation.

### 4.3 Sales Invoice (custom fields, "Sales Incentive" tab)
The tab is read-only. When the invoice is saved, the system finds the Active policy for the customer and date and copies policy, referred by, rate, base, pool and the **team** onto the invoice. From then on the invoice uses its own copy. A later change of policy does not alter old invoices. Credit notes are linked to the original invoice.

### 4.4 Other custom fields
- **Supplier Group:** "Is External Referral Group" (set on **External Referral**).
- **Purchase Invoice:** incentive booking flag and payout batch; **Purchase Invoice Item:** the Sales Invoice behind each row.
- **Additional Salary:** no custom field. The batch is held in the standard reference fields, and the remarks say why it was created.

## 5. Transaction records

### 5.1 Incentive Realisation Entry (`IRE-.YYYY.-.#####`, read-only, no delete)
One entry per receipt voucher (Payment Entry or Journal Entry) per invoice. Fields: sales invoice, company, client site, voucher type and voucher, receiving account, clearance date, amount settled, amount received (eligible), realisation date, status, review needed, exception reason, and a **Deductions** table (type, account, amount lost).

| Status | Meaning |
|---|---|
| Awaiting Clearance | Bank receipt not yet cleared. No incentive yet. |
| Realised | Money counts. Realisation date: bank = clearance date, cash = voucher date, advance = the later of the voucher date and the date it was allocated to the invoice. |
| Exception | Needs a person: account not in Eligible Receipt Accounts, unmapped deduction, etc. The reason is shown. |
| Reversed | The voucher was cancelled or no longer points to the invoice. |

The entries follow the vouchers automatically (submit, cancel, amend, bank clearance). A daily job and the **Run Realisation Check** button on the list catch clearance dates set directly in the database and advances allocated later.

### 5.2 Incentive Ledger (`SIL-.YYYY.-.#####`, read-only, no delete)
One row per member per receipt. A reversal is a minus row.

| Status | Meaning |
|---|---|
| Earned | Realised, not yet in a batch |
| Not Eligible | Member cannot earn (inactive, left, ineligible); amount 0, reason shown |
| In Batch | Picked into a draft or certified batch |
| Held | Kept back by the approver; carried to a later batch |
| Excluded | Never paid |
| Approved | In an approved batch, not yet booked |
| Booked | Voucher created / submitted |
| Paid | Purchase Invoice paid or Salary Slip submitted |
| Clawback Pending | Minus row waiting to be recovered |
| Recovered | Clawback taken back (netted in a batch, deducted from salary, or debit-noted) |
| Reversed | Earning and its reversal cancelled out before any payout |

Flag **For Full and Final**: clawback on an employee who has left. Left out of batches for HR to recover in the final settlement.

### 5.3 Incentive Payout Batch (`SIB-.YYYY.-.####`, submittable)
- **Fields:** company, payout month, cut-off date (calculated), status, totals (earned, clawback, net payable), deferred note, **Items** (one per ledger row: Include / Hold / Exclude with reason) and **Member Summary** (earned, clawback netted, net payable, recovery by deduction, booking voucher).
- **Only one open batch per company per month.**
- **Workflow "Incentive Payout Batch Approval":**

| From | Action | To | Role |
|---|---|---|---|
| Draft | Certify | Certified | Incentive Finance |
| Certified | Approve (submits) | Approved | Incentive Approver |
| Certified | Send Back | Draft | Incentive Approver |
| Approved | Cancel | Cancelled | Incentive Approver (frees the rows) |

  Status Booked and Closed are set by the system. A batch with vouchers cannot be cancelled until the vouchers are cancelled. Every action asks for a confirmation.
- **Get Earnings** (Finance, Draft only) first runs the realisation check, then picks all Earned and Held rows up to the cut-off date and all pending clawbacks (except "For Full and Final"). A **referrer** whose clawbacks exceed their earnings is deferred to a later batch; an **employee** stays in and is recovered by deduction.
- Hold and Exclude need a reason; only the Approver may use them after certifying.

## 6. Month-end flow

1. **Invoices and receipts** are done by Accounts as usual. Incentive records are created automatically.
2. **Finance** opens a new Payout Batch (company and month) and presses **Get Earnings**.
3. **Finance** reviews the rows and the member summary and presses **Certify**.
4. **Approver** reviews, optionally Holds or Excludes rows, and presses **Approve**.
5. **Finance** presses **Create Vouchers**:
   - **External referrer:** a draft Purchase Invoice, one row per Sales Invoice, supplier address, billing address and GST tax category filled in. Clawbacks are netted as discount. The supplier's Tax Withholding Category gives TDS. No GST taxes are added; Finance adds them before submit if needed.
   - **Employee:** an Additional Salary created and submitted automatically, dated by the Additional Salary Date setting. The existing payroll code adds it to the employee's draft Salary Slip. If the net is negative, the Additional Salary is a deduction on the Recovery component.
6. **Following the vouchers:** Purchase Invoice submitted: rows Booked. Payment Entry paying it: rows Paid. Salary Slip submitted: rows Paid. A cancelled voucher puts the member back to Approved for re-booking. The batch becomes **Booked** when every member has a voucher and **Closed** when every row is Paid.

Payroll timing: the Additional Salary falls in the month shown by its date. If the employee's Salary Slip for that month is already **submitted**, the date moves to the first day of the next month with no submitted slip, the remark says so, and Create Vouchers lists the moved members. A payroll month that is locked without a submitted slip is not detected (see section 10).

## 7. Reversals and recovery

| Event | Result |
|---|---|
| Receipt cancelled before payout | Earning and minus row become **Reversed** |
| Receipt cancelled after payout | Minus row **Clawback Pending** |
| Credit note after payout | Minus row for the reduced base |
| Cancelling a Sales Invoice whose incentive is **Paid** | **Blocked** until a clawback covers it (cancel the receipt first) |
| Referrer clawback | Netted in the next batch's Purchase Invoice; or **Raise Debit Note** (button on the ledger row) creates a draft return Purchase Invoice for all of that referrer's pending clawbacks |
| Employee clawback | Netted against earnings; any remainder is an Additional Salary on the Recovery component |
| Employee has left | Clawback flagged **For Full and Final**, kept out of batches |

## 8. Reports (workspace > Reports)

Open to Accounts Manager, the four incentive roles and System Manager. The Client Site filter lists only the selected company's client sites.

| Report | Shows |
|---|---|
| Invoice Realisation Trace | Invoice > receipt > realisation > incentive earned and paid |
| Sales Incentive Register | Every ledger row with status, batch and voucher, plus total |
| Pending Realisation | Unpaid invoices, amount awaiting clearance, incentive still pending, aged |
| Member-wise Incentive Summary | Per employee or referrer: earned not yet paid, paid, clawback, recovered, excluded, net |
| Lapsed Incentive | Receipts partly lost to deductions and the incentive lost, aged |
| Incentive Exception Queue | Entries in Exception or flagged for review, with reason and days open |

The Sales Invoice, Realisation Entry and Payout Batch screens show their incentive records in the Connections panel.

## 9. Setting up a live site

Do this in order. Then work through checklist 9.1.

1. **Prerequisites.** Same code on the site: `a2z_core_erp`, `a2z_erp_app`, `cn_indian_payroll`, `hrms` and `india_compliance` v15.31.1.
2. **Deploy and migrate.** Run `bench migrate` and `bench clear-cache`. Migrate creates the DocTypes, custom fields, workflows, workflow states and actions, roles, reports and the workspace. It also runs one patch, safe to run again:

| Patch | What it does |
|---|---|
| `add_incentive_field_permissions` | Gives the six incentive roles level-2 read on the Sales Invoice incentive fields |

   No master data is created by patches. Create everything in the checklist below yourself.

3. **Check the patch.** Open a Sales Invoice as one of the six roles and confirm the Sales Incentive tab is readable. If the patch failed, see Error Log (titles start with "Sales Incentive").
4. **Set up the data** using the checklist in 9.1.
5. **Check the payroll tax projection.** Confirm the payroll tax projection (section 192, `cn_indian_payroll`) includes the Sales Incentive earning.
6. **Smoke test.** Do one invoice, receipt, batch and voucher with a test policy, following the UAT checklist ([UAT_CHECKLIST.md](UAT_CHECKLIST.md)).

### 9.1 Everything to create or set up (checklist)

Nothing below is created automatically. Create it on every new site (staging, live).

**A. General Settings > Sales Incentive Parameters**
- [ ] Enable Sales Incentive: ticked. (Tick it and save once after migrate; a field that was never saved reads as unticked.)
- [ ] Eligible Receipt Accounts: every bank account (and the cash account, if cash counts) of every company with policies.
- [ ] Deduction Account Map: one row for each deduction account that appears on receipts (TDS receivable, GST TDS, security deposit or retention, penalty or LD, labour cess, write-off, other).
- [ ] Role Holders: users for Incentive Admin, Senior Management, Finance and Approver.
- [ ] Exception Fee Below (%), Cut-off Rule and Day, Additional Salary Date.
- [ ] Commission Expense Account, Service Item for Purchase Invoice, Incentive Salary Component, Recovery Salary Component (created in B, then selected here).
- [ ] Ageing brackets if you want custom ones.

**B. Masters to create**
- [ ] **Supplier Group "External Referral"**, with the tick box *Is External Referral Group* set.
- [ ] **Expense account** for commissions (for example "Commission Expense - External Referral"), under an expense parent, created at the root company so child companies can use it.
- [ ] **Item "Sales Incentive Commission"**: service item, not stock, SAC 998599, with the same GST tax rows as your other SAC 998599 items.
- [ ] **Salary Component "Sales Incentive"**: Earning, taxable, not dependent on payment days, no formula.
- [ ] **Salary Component "Incentive Recovery"**: Deduction, no formula.
- [ ] **Incentive Slab Matrix**: the real slabs.
- [ ] **Referrers** as Suppliers in the External Referral group, each with an address that has a GST State and, if TDS applies, a Tax Withholding Category.
- [ ] **Company addresses** with a GST state (billing address on the Purchase Invoice).
- [ ] **Sales Incentive Policy** for each client site (Customer's Entity set to the company), with team members, then activate.
- [ ] **Payslip print format**: add the "Sales Incentive" earning and "Incentive Recovery" deduction.

**C. Users and roles**
- [ ] Check each role holder can do only their actions (section 2).

## 10. Known limits and open points

- Only a submitted Salary Slip moves the Additional Salary date. A payroll month that is closed for a client site without a submitted slip is not detected. Finance should create vouchers before payroll closes, or use the "First Day of Next Month" setting.
- The Purchase Invoice is created without GST; Finance adds taxes before submit.
- The sample TDS rate depends on the supplier's own Tax Withholding Category.
- India Compliance's **Tax Withholding Details** report raised an error when run without a supplier filter during testing (existing report, not changed).
- HR roles have no access to incentive records.
- Developer details, phase logs and test counts are in [plan.md](plan.md).
