# TODOS — Nikkei225 AI

## Design Debt

### 1. Run /design-consultation to create DESIGN.md
- **What:** Create a formal design system document (full type scale, spacing scale, component vocabulary, color palette rationale, dark mode tokens)
- **Why:** Without DESIGN.md, every new component is designed ad-hoc with inconsistent sizing/spacing. The PRD has minimum density targets but not a full system.
- **Pros:** Consistency across components, faster implementation, fewer design debates
- **Cons:** 30+ minutes to run the consultation
- **Context:** PRD section 6.3 has strong Japanese cultural specificity (color conventions, font choices, density targets) that should be formalized into a reusable design system
- **Depends on:** Nothing

### 2. Add API error response schema
- **What:** Define standard error response format: `{"error": string, "code": string, "retry_after_seconds"?: number}` for all API endpoints
- **Why:** Frontend needs to distinguish 429 (rate limit) from 500 (server error) from network failures to show appropriate user-facing messages per the interaction state table
- **Pros:** Enables the interaction state table (different messages for rate limit, API error, network error)
- **Cons:** ~15 min to spec and implement
- **Context:** The PRD now has specific error messages per state but the API contract doesn't define error shapes
- **Depends on:** Nothing

### 3. SSE stream parser robustness
- **What:** Replace naive `line.split('\n')` SSE parser with a proper line buffer that handles chunk boundaries
- **Why:** SSE chunks can split across `read()` calls. Current implementation silently drops tokens via empty `catch {}`, causing missing words in AI responses
- **Pros:** Reliable streaming, no missing words, better user trust
- **Cons:** ~20 min to implement
- **Context:** High-traffic periods (50+ earnings announcements) may increase network fragmentation and chunk splitting
- **Depends on:** Nothing
