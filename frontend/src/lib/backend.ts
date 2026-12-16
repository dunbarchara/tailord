import { getCloudflareContext } from '@opennextjs/cloudflare'
import { env } from './env'
import { signIdentityToken } from './identity-token'

export interface UserContext {
  userId: string
  userEmail: string
  userName?: string | null
  userImage?: string | null
}

/** True only inside the deployed Worker (not in `next dev` or a Node container). */
function onWorkers(): boolean {
  return typeof navigator !== 'undefined' && navigator.userAgent === 'Cloudflare-Workers'
}

/**
 * Deployed, the backend has no public address: the Worker reaches it through the BACKEND
 * VPC service binding (Cloudflare Tunnel into the private Container Apps environment).
 * Everywhere else, including local dev, it is a plain fetch to API_BASE_URL.
 */
function transport(): typeof fetch {
  if (onWorkers()) {
    const binding = getCloudflareContext().env.BACKEND
    if (binding) return binding.fetch.bind(binding) as typeof fetch
  }
  return fetch
}

export async function backendHeaders(
  user?: UserContext,
  extra: Record<string, string> = {},
): Promise<Record<string, string>> {
  const token = await signIdentityToken(
    env.apiKey,
    user
      ? { sub: user.userId, email: user.userEmail, name: user.userName, picture: user.userImage }
      : {},
  )
  return { ...extra, Authorization: `Bearer ${token}` }
}

/** Fetch from the backend with a freshly signed identity token. `path` has no leading slash. */
export async function backendFetch(
  path: string,
  init: RequestInit & { user?: UserContext; unsigned?: boolean } = {},
): Promise<Response> {
  const { user, unsigned, headers, ...rest } = init
  const base = Object.fromEntries(new Headers(headers).entries())
  // unsigned: routes the backend leaves open (health, signature-checked webhooks)
  const merged = unsigned ? base : await backendHeaders(user, base)
  return transport()(`${env.apiBaseUrl}/${path}`, { ...rest, headers: merged })
}
