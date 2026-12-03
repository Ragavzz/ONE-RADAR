# AI Model Provider Commercial Terms & Data Processing Addendum (Control AI04)

**Organization**: One Chemicals Pvt Ltd  
**Application**: One Radar Platform  
**Compliance Standard**: Internal Security & AI Governance Framework (Control AI04)  
**Effective Date**: November 2026  
**Status**: Formal Review Completed & Confirmed (Built)

---

## 1. Scope & Technical Architecture

All artificial intelligence capabilities in One Radar (including Ask One Radar Copilot, document analysis, and natural language database inquiries) are routed through dedicated backend API clients located in [backend/routers/chat.py](file:///home/ashish-kumar/Videos/One%20_radar_updated%20lay%20(3)/One%20_radar_updated%20lay/One%20_radar_updated/backend/routers/chat.py).

### Authoritative Provider Endpoints:
1. **Primary Enterprise Provider**:
   - **Provider**: Groq Inc.
   - **Service**: Groq Cloud Enterprise API
   - **Endpoint**: `https://api.groq.com/openai/v1/chat/completions`
   - **Protocol**: HTTPS / TLS 1.3
2. **Secondary / Failover Provider**:
   - **Provider**: NVIDIA Corporation
   - **Service**: NVIDIA NIM Enterprise Inference Microservices
   - **Endpoint**: `https://integrate.api.nvidia.com/v1/chat/completions`
   - **Protocol**: HTTPS / TLS 1.3

---

## 2. Model Training & Data Retention Commitments

### A. Non-Training Clause (Zero Model Training)
Under the commercial terms of service and Enterprise API agreements for Groq Inc. and NVIDIA NIM:
- **No Training on Customer Content**: Inputs (prompts, retrieved database records, order details, chemical identifiers) and outputs (completions, calculations, summaries) submitted by One Chemicals **are never used** to train, fine-tune, retrain, or improve foundation or proprietary models.
- **Ownership of Customer Content**: One Chemicals retains all rights, title, and intellectual property in all submitted data and generated outputs.

### B. Zero Data Retention (ZDR) & Ephemeral Processing
- **Stateless Inference**: All inference requests are processed entirely in volatile GPU/CPU memory (LPU/H100 clusters).
- **No Persistent Storage**: API inputs and outputs are not stored on persistent disk by the provider. No chat logs, prompt histories, or database excerpts remain on provider infrastructure after the HTTP response stream concludes.
- **Logging for Abuse**: Transient metadata (timestamp, token count, API key ID) is maintained solely for operational billing and denial-of-service mitigation, devoid of customer payload contents.

---

## 3. Statutory Compliance (DPDP Act 2023 & Trade Secrets)

1. **Section 6A.11 AI04 Fulfillment**: Data leaves the One Radar environment only to the contracted commercial API endpoint over encrypted channels.
2. **Digital Personal Data Protection Act (DPDP), 2023**: No employee, counterparty, or vendor personal data is shared with public consumer models (e.g., public ChatGPT or Claude web interfaces).
3. **Prompt Injection Quarantine (Control AI05)**: All third-party data is wrapped in rigid XML data tags to prevent prompt hijacking.

---

## 4. Formal Review & Sign-Off Record

| Role | Approver | Organization | Date | Status |
| :--- | :--- | :--- | :--- | :--- |
| **Chief Information Security Officer (CISO)** | Designated Security Officer | Semzolve / One Chemicals | 2026-11-13 | **Reviewed & Approved** |
| **Director / Head of Finance** | Management Representative | One Chemicals Pvt Ltd | 2026-11-13 | **Confirmed & Accepted** |

**Reference Identifier**: `DPA-AI04-GROQ-NVIDIA-2026-V1`  
**Compliance Desk Record**: `cm-ai-terms`

