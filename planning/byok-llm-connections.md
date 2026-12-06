# Bring-your-own-key (BYOK) LLM connections

Status: **idea / not scheduled.** Captured 2026-12-06 from a design discussion. Written for crowspeak
(a sibling project) using tailord's `llm_registry.py` / `llm_client.py` as the reference design.
Nothing here is built.

## Goal

Let users either use platform-provided LLMs, or point the platform at models they choose (their own
key, their own host: OpenAI, Azure Foundry, Bedrock, Anthropic, local, proxies). The platform acts as
a harness around whatever model they bring.

## Why it is hard

The gpt-5.4 → gpt-6+ move introduced `reasoning_effort` and removed `temperature` on some
models/efforts. Parameter rules change per model and over time, and on Azure Foundry the deployment
name is user-chosen, so the model name does not tell you what the model accepts. Tailord handles this
today with hand-written registry entries (`reasoning_effort`, `temperature: bool`) and a request
wrapper (`_with_request_settings`). That works because we control every entry; BYOK needs the same
information discovered at runtime.

## Design

### Three layers
| Layer | Question | Examples |
|---|---|---|
| Protocol (adapter) | What shape is the request? | OpenAI Chat Completions, OpenAI Responses, Anthropic Messages, Bedrock Converse |
| Connection | Where is it, how do I authenticate? | base URL + key, Azure Entra, AWS role/SigV4 |
| Model profile | What does this model accept? | temperature, effort values, structured output, max-token param name, context size |

Tailord already has the first two (`adapter`, `ProviderConfig`). The model profile is the new part.
Put a `protocol` field in the schema from day one so new protocols do not change its shape.

### Normalize intent, not parameters
Call sites say what they want (`reasoning="low"`, `output=Schema`); the adapter + profile translate to
wire parameters and drop what the model cannot take. Avoid call sites passing raw `temperature`.

### Discover the profile by probing
"Test connection" at setup sends a few small requests: basic call, temperature accepted, which effort
values, native JSON schema vs tool calling vs JSON mode vs prompt-and-validate. Store the result, show
it to the user, allow override. A shipped catalog of known models can pre-fill; the probe wins.
Re-probe on "unsupported parameter" errors. Always validate output with Pydantic.

- Probes cost the user money; say so.
- Do **not** use `max_tokens: 1`. Reasoning models often require `max_completion_tokens`, and a tiny
  budget can be consumed by reasoning, so a correct setup fails the test. Use a small realistic
  budget and the protocol's right parameter name.
- Some endpoints silently ignore unsupported parameters (no error). Verify the output actually
  matches the schema, not just that the request succeeded.
- Capability flags belong on the connection + model pair, not the connection alone.
- Surface the provider's error (status, code, sanitized message) so users can self-debug
  (`DeploymentNotFound`, `UnrecognizedClientException`).

### Connection form
Varies by type. Model ID / deployment name is **free text** with preset suggestions.
- OpenAI-compatible: base URL, key, model.
- Azure Foundry: endpoint, key or Entra, deployment name. API version optional (the v1 endpoint does
  not need it; tailord's committed config sets none).
- Bedrock: region, inference profile / model id, and credentials. Prefer a role the user grants us to
  assume (with external ID) over long-lived access keys.
- Local/self-hosted: `localhost` from a hosted backend is our server, not their machine. Needs
  self-hosting, a tunnel, or a local agent.
- Record which OpenAI protocol an endpoint supports (Chat Completions vs Responses).

### User-facing tiers, not per-task settings
Expose two or three tiers (fast, smart, optionally embeddings) and map internal tasks onto them.
Platform models become one more set of connections through the same path.

### Build vs buy
LiteLLM (Python) or Vercel AI SDK (TypeScript) normalize streaming, tools and auth (including
Bedrock SigV4). Keep it behind our own interface; it can lag new models and is a large dependency.
Suggested v1: **OpenAI-compatible base URL + key + free-text model only**, add Anthropic/Bedrock on
demand.

## Risks and requirements

- **SSRF**: user-supplied base URLs make our server request arbitrary hosts. Require HTTPS, block
  private/metadata ranges after DNS resolution and on redirects, and do not echo raw upstream errors
  in a way that works as a network probe.
- **Keys**: envelope encryption (KMS-held master key, per-user data keys; tailord's `EncryptedJSON`
  Fernet is a single-key version), write-only in the UI, scrubbed from logs/traces/provider errors,
  decrypted only for the outbound call.
- **No silent fallback** to platform keys when a user's key fails, and never send user data to a
  provider they did not choose.
- **Platform identity isolation**: user connections must never use our managed identity or env vars.
  Tailord's `auth: auto` mode would do exactly that in production, so user config needs a separate,
  stricter schema. Same for Bedrock: never fall back to the server's own role.
- **Client cache**: `_clients` in `llm_client.py` is keyed by connection (including the key) and never
  evicted. Per-user keys need a size bound and invalidation on rotation.
- **Embeddings**: vectors from different models are not comparable and dimensions differ. Fix
  embeddings to a platform model at first, or plan for re-embedding.
- **Quality is not compatibility**: a model can pass every probe and still write poorly with prompts
  tuned for others. Label models "tested" (via the eval harness) vs "at your own risk".
- **Keys in browser `localStorage`**: readable by any XSS and loses background jobs. Not planned.

## Open questions for crowspeak
- Stack (Python/FastAPI vs Next.js/Node)? Decides LiteLLM vs Vercel AI SDK.
- Does it stream or use tools? Both make cross-provider support much harder.
- Does it run background jobs (needs server-side key storage) or only interactive requests?
- What does the platform promise: "any model works" or "these protocols work, these models tested"?
  Recommendation: the second.

## Reminder: discuss the pricing calculation approach

**Revisit before building any of the above.** The conversation with Gemini suggested using LiteLLM's
pricing JSON (`model_prices_and_context_window.json`) as the price source, and **freezing the cost on
each call at run time** instead of recomputing it later.

The problem in tailord today:
- `app/core/llm_pricing.py` holds a hand-maintained `PRICING` dict plus registry overrides.
- Cost is computed **at read time** from stored token counts (`usage_summary.py` calls
  `compute_cost_usd`). Changing a price silently rewrites the cost of every historical call.
- The same constants are mirrored as a SQL `CASE` in `observability/dashboards/generate.py`, so
  there are two copies to keep in sync, and both are recomputed from tokens.
- The `cost_usd` column exists on the LLM log table (`database.py`, around line 374). Check whether
  it is populated at write time and whether readers use it.

To discuss:
1. Compute cost when the call completes and persist it (plus the rates or a price-version id used),
   so history is immutable. Read paths and dashboards sum the stored value.
2. Whether to adopt LiteLLM's price JSON as the catalog (vendored snapshot with a refresh job vs
   fetched at runtime), and how that interacts with registry `pricing` overrides.
3. What to do for BYOK models with unknown pricing: store tokens with `cost_usd = NULL` and mark
   "unpriced", or let the user supply rates. Platform-side cost is only meaningful for platform keys;
   for BYOK it is informational.
4. Whether to backfill existing rows (and with which prices, since the old ones are unknown).
5. Cached-input and reasoning-token rates, which differ per model and should be part of the frozen
   record.
