// Bindings declared in wrangler.jsonc that the app uses.
interface CloudflareEnv {
  /** Workers VPC service: the private tailord-api container app, via Cloudflare Tunnel. */
  BACKEND?: { fetch: (input: RequestInfo | URL, init?: RequestInit) => Promise<Response> }
}
