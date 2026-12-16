import { backendFetch } from '@/lib/backend'
import type { ExperienceRecord, TailoringListItem } from '@/types'

export async function fetchDisplayName(
  userId: string,
  userEmail: string,
  userName?: string | null,
): Promise<string | null> {
  try {
    const res = await backendFetch('users/me', {
      method: 'GET',
      user: { userId, userEmail, userName },
      cache: 'no-store',
    })
    if (!res.ok) return userName ?? null
    const data = await res.json()
    const preferred = [data.preferred_first_name, data.preferred_last_name].filter(Boolean).join(' ')
    return preferred || userName || null
  } catch {
    return userName ?? null
  }
}

export async function fetchExperience(
  userId: string,
  userEmail: string,
  userName?: string | null,
): Promise<ExperienceRecord | null> {
  try {
    const res = await backendFetch('experience', {
      method: 'GET',
      user: { userId, userEmail, userName },
      cache: 'no-store',
    })
    if (!res.ok) return null
    return await res.json()
  } catch {
    return null
  }
}

export async function fetchTailorings(
  userId: string,
  userEmail: string,
  userName?: string | null,
): Promise<TailoringListItem[]> {
  try {
    const res = await backendFetch('tailorings', {
      method: 'GET',
      user: { userId, userEmail, userName },
      cache: 'no-store',
    })
    if (!res.ok) return []
    const data = await res.json()
    return data.tailorings ?? []
  } catch {
    return []
  }
}
