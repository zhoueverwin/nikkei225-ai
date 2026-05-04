"""Auth + billing module for Nikkei225 AI SaaS.

Layout:
- tiers.py     — tier definitions and per-tier quota limits
- password.py  — passlib bcrypt hashing
- tokens.py    — itsdangerous signed tokens (email verify, password reset)
- sessions.py  — server-side session rows + cookie helpers
- deps.py      — FastAPI dependencies (get_current_user, require_user, require_tier, enforce_quota, require_admin)
- audit.py     — FIEA uniform-distribution audit_log writer
- email.py     — Resend client + Japanese templates
- oauth.py     — Authlib Google OAuth provider
- routes.py    — /api/auth/* routes (router)
- billing.py   — /api/billing/* routes (router)
"""
