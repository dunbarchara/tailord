import { NextResponse } from 'next/server'
import { backendFetch } from '@/lib/backend'

export async function GET(
  _req: Request,
  { params }: { params: Promise<{ userSlug: string; tailoringSlug: string }> }
) {
  const { userSlug, tailoringSlug } = await params

  try {
    const res = await backendFetch(`tailorings/public/${userSlug}/${tailoringSlug}`)

    if (!res.ok) {
      const text = await res.text()
      return NextResponse.json(
        { error: `Backend error: ${res.status}`, detail: text },
        { status: res.status }
      )
    }

    const data = await res.json()
    return NextResponse.json(data)
  } catch (err) {
    const message = err instanceof Error ? err.message : 'Unknown error'
    return NextResponse.json(
      { error: 'Backend unreachable', detail: message },
      { status: 502 }
    )
  }
}
