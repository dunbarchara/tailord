import { sourceNames } from '@/lib/sources';

describe('sourceNames', () => {
  it('groups stored sources under three names without repeats', () => {
    expect(sourceNames(['gap_response', 'resume', 'user_input', 'github_pr', 'github'])).toEqual([
      'Additional Context',
      'Resume',
      'GitHub',
    ]);
  });

  it('renames the old letter label and keeps unknown values', () => {
    expect(sourceNames(['Direct Input', 'Additional Context', 'something'])).toEqual([
      'Additional Context',
      'something',
    ]);
  });
});
