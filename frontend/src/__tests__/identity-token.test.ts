/**
 * @jest-environment node
 */
import { createHmac } from 'crypto'
import { signIdentityToken, TOKEN_AUDIENCE, TOKEN_ISSUER } from '@/lib/identity-token'

const decode = (part: string) => JSON.parse(Buffer.from(part, 'base64url').toString())

describe('signIdentityToken', () => {
  it('produces an HS256 JWT the backend can verify', async () => {
    const token = await signIdentityToken('secret-key', { sub: 'abc', email: 'a@example.com', name: 'A' })
    const [header, payload, signature] = token.split('.')

    expect(decode(header)).toEqual({ alg: 'HS256', typ: 'JWT' })
    expect(createHmac('sha256', 'secret-key').update(`${header}.${payload}`).digest('base64url')).toBe(signature)

    const claims = decode(payload)
    expect(claims).toMatchObject({ iss: TOKEN_ISSUER, aud: TOKEN_AUDIENCE, sub: 'abc', email: 'a@example.com', name: 'A' })
    expect(claims.exp - claims.iat).toBe(60)
  })

  it('omits user claims for public routes', async () => {
    const claims = decode((await signIdentityToken('secret-key')).split('.')[1])
    expect(claims.sub).toBeUndefined()
    expect(claims.email).toBeUndefined()
  })
})
