/**
 * The three names users see for where evidence came from. Stored values stay detailed.
 * Mirrors SOURCE_LABELS in backend/app/services/chunk_display.py.
 */
const SOURCE_DISPLAY_NAMES: Record<string, string> = {
  resume: 'Resume',
  github: 'GitHub',
  github_pr: 'GitHub',
  user_input: 'Additional Context',
  gap_response: 'Additional Context',
  partial_response: 'Additional Context',
  additional_experience: 'Additional Context',
  // The letter stores display names; older letters used this one.
  'Direct Input': 'Additional Context',
};

/** Display names in order, without repeats. An unknown value is shown as it is. */
export function sourceNames(sources: string[]): string[] {
  return Array.from(new Set(sources.map((s) => SOURCE_DISPLAY_NAMES[s] ?? s)));
}
