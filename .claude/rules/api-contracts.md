---
description: Next.js API route conventions for Tailord
globs: frontend/src/app/api/**
---

- User-scoped routes: `proxyToBackendWithUser` — puts the user in the signed identity token. All backend calls go through `backendFetch` (`lib/backend.ts`); never call `fetch` on the backend directly.
- Public or non-user routes: `proxyToBackend`.
- Always validate `getServerSession(authOptions)` before proxying. Return 401 if no session.
- Routes are thin proxies only — no business logic, no JSON reshaping.
