# Section 6A.12 — Third-Party Integrations & Vendor Risk Register (TPRM)

**Organization**: One Chemicals Pvt Ltd  
**Application**: One Radar Enterprise Platform  
**Compliance Standard**: Internal Security & Vendor Risk Management (Control 6A.12)  
**Effective Date**: November 2026  
**Status**: Built & Active

---

## 1. Third-Party Vendor & Integration Matrix

This register details each external vendor and integrated service, specifying data shared, written contract/DPA terms, annual review schedules, and formal link removal procedures upon contract termination.

| # | Third Party / Vendor | Service / Capability | Data Shared | Written Terms & DPA | Annual Access Review | Contract Termination & Link Removal SOP |
| :- | :--- | :--- | :--- | :--- | :--- | :--- |
| **1** | **Tracxn Technologies Ltd** | Counterparty registry, financials & company intelligence | Search query terms only (Company name, CIN, domain). No internal financial or personal records shared. | Master Services Agreement (MSA) with strict confidentiality and non-disclosure clauses. | Active · Annual review due Oct 2027 | 1. Revoke API key in `.env` / key manager.<br>2. Clear live search cache.<br>3. Retain past cached company files in cold storage without further outbound queries. |
| **2** | **Commercial Banks** (HDFC, ICICI, SBI, Axis) | Corporate net banking, Host-to-Host (H2H), payment files (CMS), MT940 bank statements | Beneficiary vendor name, bank account number, IFSC, invoice reference/UTR, and payment amount. | Bank Corporate Netbanking & CMS Mandate agreement; adheres to RBI Master Directions on Cyber Security with dual-token maker-checker authorization. | Active · Annual review of corporate signatories and token assignments due Dec 2026 | 1. Cancel bank net banking CMS mandate in writing.<br>2. Deactivate H2H / SFTP server endpoints.<br>3. Delete saved banking credentials from application configuration. |
| **3** | **TallyPrime** (Tally Solutions Pvt Ltd) | Enterprise accounting ERP & ledger synchronisation | Chart of Accounts, approved sales/purchase journals, payment vouchers, and tax entries. | Enterprise Software License; local on-premise XML gateway bridge; zero cloud telemetry sharing. | Active · Annual integration and Rule 3(1) audit trail validation due Jan 2027 | 1. Sever ODBC/XML gateway connector.<br>2. Remove Tally host IP whitelist from firewall.<br>3. Halt background sync daemon. |
| **4** | **TReDS Platforms** (RXIL, M1xchange, Invoicemart) | MSME trade receivables discounting & bill factoring | Accepted invoice number, buyer name, supplier GSTIN, invoice value, due date, and delivery acceptance proof. | Master TReDS Participant Agreement adhering to RBI TReDS Operating Guidelines; enforces double-financing prevention (Control FIN09). | Active · Annual participant KYC and credit limit renewal due Mar 2027 | 1. Formally cancel platform participant membership.<br>2. Revoke DSC / digital certificate tokens.<br>3. Settle open auction commitments. |
| **5** | **GST Suvidha Provider (GSP)** (Licensed GSP/ASP & NIC IRP) | Government e-Invoicing (IRN/QR generation) & e-Way Bill generation | Seller & buyer GSTIN, item HSN, taxable value, IGST/CGST/SGST amounts, transport vehicle details. | Licensed GSP Service Level Agreement (SLA) & Data Protection Agreement adhering to GSTN security guidelines and ISO 27001. | Active · Annual GSP client credentials & DSC review due Nov 2027 | 1. Revoke GSP API credentials in `.env`.<br>2. Revert to manual offline JSON upload on government IRP portal.<br>3. Wipe active session tokens. |
| **6** | **Cloud & Hosting Infrastructure Platform** | Virtual compute, PostgreSQL database, reverse proxy, storage | Encrypted application volumes, database tables, server logs, container images (at rest & in transit). | Enterprise Cloud Agreement with ISO 27001, SOC 2 Type II, DPA, and customer data ownership guarantees. | Active · Annual review of IAM admin accounts, root MFA, and security groups due Q4 2026 | 1. Export complete JSON/CSV database snapshot via BCP-01.<br>2. Cryptographically wipe virtual storage volumes.<br>3. Terminate cloud compute instances. |

---

## 2. Governance & Audit Protocols

1. **Annual Access Review (AAR)**:
   - Conducted every year by the CISO and Head of IT.
   - Verifies whether each vendor integration is still operationally required, whether credentials/tokens need rotation, and whether the vendor has maintained compliance certifications.
2. **Immediate Link Removal upon Contract Termination**:
   - As mandated by Control 6A.12, whenever a contract with a third party ends, the technical link (API tokens, webhooks, SFTP connections, DNS records, or gateway bridges) is removed within 24 hours according to the SOP above.
3. **Audit Evidence & Export**:
   - The register is available in real time under **Settings → Third-Party Integration Register (Control 6A.12)** and **Compliance Desk → Third parties (6A.12)** with a single-click CSV export (`third-party-integrations-register-6A12.csv`).

