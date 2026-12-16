/**
 * Short-lived HS256 token the frontend sends to the backend on every call. It proves the
 * call came from the frontend (shared secret) and carries the signed-in user, so the backend
 * never trusts a bare user-id header. Uses Web Crypto so it runs in Node and on Workers.
 * The backend verifies it in backend/app/auth.py; keep issuer and audience in step.
 */
export const TOKEN_ISSUER = 'tailord-web'
export const TOKEN_AUDIENCE = 'tailord-api'
const TOKEN_LIFETIME_SECONDS = 60

export interface IdentityClaims {
  sub?: string
  email?: string
  name?: string | null
  picture?: string | null
}

function base64url(input: string | Uint8Array): string {
  const bytes = typeof input === 'string' ? new TextEncoder().encode(input) : input
  let binary = ''
  for (const byte of bytes) binary += String.fromCharCode(byte)
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

export async function signIdentityToken(secret: string, claims: IdentityClaims = {}): Promise<string> {
  const now = Math.floor(Date.now() / 1000)
  const payload: Record<string, unknown> = {
    iss: TOKEN_ISSUER,
    aud: TOKEN_AUDIENCE,
    iat: now,
    exp: now + TOKEN_LIFETIME_SECONDS,
  }
  if (claims.sub) payload.sub = claims.sub
  if (claims.email) payload.email = claims.email
  if (claims.name) payload.name = claims.name
  if (claims.picture) payload.picture = claims.picture

  const signingInput = `${base64url(JSON.stringify({ alg: 'HS256', typ: 'JWT' }))}.${base64url(JSON.stringify(payload))}`
  const key = await crypto.subtle.importKey(
    'raw',
    new TextEncoder().encode(secret),
    { name: 'HMAC', hash: 'SHA-256' },
    false,
    ['sign'],
  )
  const signature = await crypto.subtle.sign('HMAC', key, new TextEncoder().encode(signingInput))
  return `${signingInput}.${base64url(new Uint8Array(signature))}`
}
