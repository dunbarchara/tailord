# Do Jev's judgments have merit? (independent of the labels)

The comparison in `pipelines.md` scores Jev against labels written by other models. That says how
much two models agree, not whether Jev's answers are reasonable. This review asks the second
question.

## Method
- Sample: the 200 mock requirements in the pipelines comparison, with Jev's scores as the platform
  would store them (strong answers under 0.8 probability shown as partial).
- The 43 requirements where Jev's score differs from the adjudicated label, plus 12 where it agrees
  as a control, shuffled together: 55 in all. Labels and Jev's explanations were hidden.
- Each was judged from the evidence shown, by the product rules: advocate from real adjacent
  experience, never overstate, a gap only for a genuine requirement with no supporting evidence,
  an introduction scored only when there is something to showcase and otherwise not scored.
  Verdicts: **defensible**, **borderline** (a reasonable reviewer could go either way) or **not
  defensible**.
- Types: the 13 requirements where Jev's type differs from the label, reviewed the same way.
- The reviewer is a language model of the same family as the labelers, working in one pass. It is
  not a human review, and the borderline calls are its judgment.

## Scores
| | defensible | borderline | not defensible |
|---|---|---|---|
| Differs from the label (43) | 25 | 12 | 6 |
| Agrees with the label, control (12) | 11 | 1 | 0 |

Scaled to the 200 (the 157 that agree with the label are assumed to behave like the control
sample, which is small): about **85% clearly defensible, 12% borderline, 3% not defensible**.
Roughly 97% have merit or could reasonably go either way.

**The six not defensible**
- Not requirements that should not have been scored (3): a "Minimum Qualifications:" line, a
  paragraph describing the interview process, and a paragraph describing an unrelated role that was
  scored as a gap.
- Partial where there was no real evidence (2): a machine-learning role paragraph and "5+ years in
  security engineering".
- A gap where there was direct evidence (1): "Advanced Excel and experience with SQL, Tableau or
  Power BI" scored as a gap despite PostgreSQL experience.

**Borderline (13).** Eight are company or role introductions and culture statements that Jev scores
partial, where the labels say not scored: the question is how much of a surface to showcase an
introduction needs, not whether Jev is wrong. The rest are soft-skill requirements ("excellent
communication") scored strong or partial, and a conjunction (Kubernetes and a cloud provider) scored
as a gap when AWS experience covers half.

## Types
Of 13 differing types, 12 are defensible and 1 is borderline (an interview process typed "other"
rather than application information). Most are lead-in lines such as "Minimum Qualifications:",
which have no category of their own, and team paragraphs that fit two categories.

## What this suggests
- Jev's judgment on real requirements is sound. Most of its differences from the labels are
  reasonable readings.
- The real problems are chunks that are not requirements but get scored. Two cheap code rules would
  cover them: a short lead-in line ending in a colon is not scored, and a role-description
  paragraph is never a gap (as for company descriptions). Both were built afterwards: on these
  200 results they change two requirements, a "Minimum Qualifications:" line that Jev had scored
  strong and the sales-role paragraph scored as a gap, both labelled not scored.
- The confidence threshold (strong needs 0.8) stands as a product rule against overstating
  experience, not as a way to match the labels.
