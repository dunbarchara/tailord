'use client';

import { useEffect, useState } from 'react';
import { Copy, CheckCircle2, Loader2, AlertCircle, Download } from 'lucide-react';
import { RequirementAnalysis, chunksToMarkdown } from '@/components/dashboard/RequirementAnalysis';
import type { ChunksResponse, GapAnalysis } from '@/types';

/* ─── Types ──────────────────────────────────────────────────────────────── */

interface DebugInfo {
  model: string | null;
  matching_mode: 'vector' | 'llm' | null;
  scoring_pipeline: 'combined' | 'split' | 'mixed';
  requested_pipeline: 'combined' | 'split' | null;
  scoring_ms: number | null;
  usage: Usage;
  generation_duration_ms: number | null;
  detect_bounds_ms: number | null;
  chunk_batch_count: number | null;
  chunk_error_count: number | null;
  // Null for tailorings generated before the scrape was recorded.
  job_markdown: string | null;
  formatted_profile: string;
  profile_snapshot_source: 'snapshot' | 'reconstructed';
  job_extraction_system_prompt: string;
  // The two chunk matching fields are null when split scoring scored every requirement;
  // the two requirement fields are null when combined scoring did.
  chunk_matching_system_prompt: string | null;
  sample_chunk_user_message: string | null;
  requirement_classification_questions: Record<string, unknown> | null;
  requirement_writing_system_prompt: string | null;
  tailoring_system_prompt: string | null;
  gap_analysis: GapAnalysis | null;
  gap_analysis_system_prompt: string | null;
}

interface UsageRow {
  prompt_name: string;
  model: string;
  calls: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  latency_ms: number;
}

interface Usage {
  rows: UsageRow[];
  creation_cost_usd: number;
  total_cost_usd: number;
  has_unpriced_calls: boolean;
}

interface DebugPanelProps {
  tailoringId: string;
  chunksData: ChunksResponse | null;
  chunksError: string | null;
  title?: string | null;
  company?: string | null;
  jobUrl?: string | null;
}

/* ─── Copy button ─────────────────────────────────────────────────────────── */

function CopyButton({ getText }: { getText: () => string }) {
  const [copied, setCopied] = useState(false);

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(getText());
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // ignore
    }
  }

  return (
    <button
      type="button"
      onClick={handleCopy}
      title={copied ? 'Copied!' : 'Copy'}
      className="inline-flex items-center gap-1.5 px-2 py-1 rounded-md text-xs font-medium border border-border-default bg-surface-elevated text-text-secondary hover:bg-surface-overlay hover:text-text-primary transition-colors"
    >
      {copied
        ? <><CheckCircle2 className="h-3 w-3 text-success" /> Copied</>
        : <><Copy className="h-3 w-3" /> Copy</>}
    </button>
  );
}

/* ─── Download button ─────────────────────────────────────────────────────── */

function DownloadButton({ getText, filename }: { getText: () => string; filename: string }) {
  function handleDownload() {
    const url = URL.createObjectURL(new Blob([getText()], { type: 'text/markdown;charset=utf-8' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <button
      type="button"
      onClick={handleDownload}
      title="Download .md"
      className="inline-flex items-center gap-1.5 px-2 py-1 rounded-md text-xs font-medium border border-border-default bg-surface-elevated text-text-secondary hover:bg-surface-overlay hover:text-text-primary transition-colors"
    >
      <Download className="h-3 w-3" /> Download
    </button>
  );
}

/* ─── Section wrapper ────────────────────────────────────────────────────── */

function DebugSection({
  label,
  badge,
  children,
  onCopy,
  download,
}: {
  label: string;
  badge?: React.ReactNode;
  children: React.ReactNode;
  onCopy: () => string;
  download?: { filename: string };
}) {
  return (
    <section className="mb-10">
      <div className="flex items-center justify-between mb-3">
        <div className="flex items-center gap-2">
          <h2 className="text-xs font-medium uppercase tracking-widest text-text-tertiary">{label}</h2>
          {badge}
        </div>
        <div className="flex items-center gap-2">
          {download && <DownloadButton getText={onCopy} filename={download.filename} />}
          <CopyButton getText={onCopy} />
        </div>
      </div>
      {children}
    </section>
  );
}

/* ─── Code block ─────────────────────────────────────────────────────────── */

function CodeBlock({ text }: { text: string }) {
  return (
    <pre className="text-xs text-text-secondary leading-relaxed bg-surface-base border border-border-subtle rounded-xl p-4 overflow-x-auto whitespace-pre-wrap break-words font-mono">
      {text}
    </pre>
  );
}

/* ─── Scoring prompts ────────────────────────────────────────────────────── */

/** The prompts of whichever scoring pipeline(s) produced this tailoring's scores. */
function scoringPrompts(info: DebugInfo): { label: string; text: string }[] {
  const prompts: { label: string; text: string | null }[] = [
    { label: 'Chunk Matching — System Prompt', text: info.chunk_matching_system_prompt },
    {
      label: info.matching_mode === 'vector'
        ? 'Chunk Matching — Sample User Message (vector mode, 1 call per chunk)'
        : 'Chunk Matching — Sample User Message (llm mode, batched)',
      text: info.sample_chunk_user_message,
    },
    {
      label: 'Requirement Classification — Jev Questions (first scoring)',
      text: info.requirement_classification_questions
        ? JSON.stringify(info.requirement_classification_questions, null, 2)
        : null,
    },
    { label: 'Requirement Writing — System Prompt', text: info.requirement_writing_system_prompt },
  ];
  return prompts.filter((p): p is { label: string; text: string } => !!p.text);
}

/* ─── Cost and time ──────────────────────────────────────────────────────── */

const seconds = (ms: number | null) =>
  ms == null ? '—' : ms >= 1000 ? `${(ms / 1000).toFixed(1)}s` : `${ms}ms`;
const dollars = (usd: number) => `$${usd.toFixed(4)}`;

function usageFacts(info: DebugInfo): [string, string][] {
  return [
    ['Cost to create', dollars(info.usage.creation_cost_usd)],
    ['All logged calls', dollars(info.usage.total_cost_usd)],
    ['Time to create', seconds(info.generation_duration_ms)],
    ['Scoring + embedding phase', seconds(info.scoring_ms)],
  ];
}

const USAGE_COLUMNS = ['Call', 'Model', 'Calls', 'Tokens in', 'Tokens out', 'Cost', 'Summed call time'];

function usageCells(r: UsageRow): (string | number)[] {
  return [r.prompt_name, r.model, r.calls, r.input_tokens, r.output_tokens, dollars(r.cost_usd), seconds(r.latency_ms)];
}

function usageMarkdown(info: DebugInfo): string {
  return [
    `Scoring: ${info.scoring_pipeline}`,
    ...usageFacts(info).map(([label, value]) => `${label}: ${value}`),
    '',
    `| ${USAGE_COLUMNS.join(' | ')} |`,
    `|${USAGE_COLUMNS.map(() => '---').join('|')}|`,
    ...info.usage.rows.map(r => `| ${usageCells(r).join(' | ')} |`),
  ].join('\n');
}

function UsageTable({ info }: { info: DebugInfo }) {
  return (
    <div className="rounded-xl border border-border-default bg-surface-base p-4 space-y-4">
      <dl className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        {usageFacts(info).map(([label, value]) => (
          <div key={label}>
            <dt className="text-xs text-text-tertiary">{label}</dt>
            <dd className="text-sm font-mono text-text-primary">{value}</dd>
          </div>
        ))}
      </dl>
      <div className="overflow-x-auto">
        <table className="w-full text-xs text-text-secondary">
          <thead className="text-text-tertiary">
            <tr>
              {USAGE_COLUMNS.map(h => (
                <th key={h} className="text-left font-medium py-1 pr-3">{h}</th>
              ))}
            </tr>
          </thead>
          <tbody className="font-mono">
            {info.usage.rows.map(r => (
              <tr key={`${r.prompt_name}-${r.model}`} className="border-t border-border-subtle">
                {usageCells(r).map((cell, i) => (
                  <td key={USAGE_COLUMNS[i]} className="py-1 pr-3">{cell}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-text-tertiary">
        Calls run in parallel, so summed call time is more than the wait.
        {info.usage.has_unpriced_calls && ' Some calls have no price and count as $0.'}
      </p>
    </div>
  );
}

/* ─── Component ──────────────────────────────────────────────────────────── */

export function DebugPanel({ tailoringId, chunksData, chunksError, title, company, jobUrl }: DebugPanelProps) {
  const [debugInfo, setDebugInfo] = useState<DebugInfo | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setLoading(true);
    setError(null);
    fetch(`/api/tailorings/${tailoringId}/debug`)
      .then(r => r.ok ? r.json() : Promise.reject(r.status))
      .then(setDebugInfo)
      .catch(() => setError('Failed to load debug info'))
      .finally(() => setLoading(false));
  }, [tailoringId]);

  if (loading) {
    return (
      <div className="flex items-center gap-2 p-8 text-sm text-text-secondary">
        <Loader2 className="h-4 w-4 animate-spin" />
        Loading debug info…
      </div>
    );
  }

  if (error) {
    return (
      <div className="flex items-center gap-2 p-8 text-sm text-text-secondary">
        <AlertCircle className="h-4 w-4 text-error" />
        {error}
      </div>
    );
  }

  const header = [
    `# Debug — ${title ?? 'Tailoring'}${company ? ` @ ${company}` : ''}`,
    debugInfo?.model ? `Model: ${debugInfo.model}` : null,
  ].filter(Boolean).join('\n');

  return (
    <div className="max-w-4xl mx-auto px-6 py-8">

      {/* Meta */}
      {debugInfo && (
        <div className="mb-8 flex flex-wrap items-center gap-x-4 gap-y-2">
          {debugInfo.model && (
            <div className="flex items-center gap-1.5">
              <span className="text-xs text-text-tertiary">Model</span>
              <span className="inline-flex items-center px-1.5 py-0.5 rounded-md text-[10px] font-mono font-medium bg-surface-overlay border border-border-subtle text-text-secondary">
                {debugInfo.model}
              </span>
            </div>
          )}
          {debugInfo.matching_mode && (
            <div className="flex items-center gap-1.5">
              <span className="text-xs text-text-tertiary">Matching</span>
              <span className={`inline-flex items-center px-1.5 py-0.5 rounded-md text-[10px] font-mono font-medium border ${
                debugInfo.matching_mode === 'vector'
                  ? 'bg-blue-100 dark:bg-blue-950/40 border-blue-200 dark:border-blue-800/40 text-blue-700 dark:text-blue-400'
                  : 'bg-surface-overlay border-border-subtle text-text-secondary'
              }`}>
                {debugInfo.matching_mode}
              </span>
            </div>
          )}
          <div className="flex items-center gap-1.5">
            <span className="text-xs text-text-tertiary">Scoring</span>
            <span className="inline-flex items-center px-1.5 py-0.5 rounded-md text-[10px] font-mono font-medium bg-surface-overlay border border-border-subtle text-text-secondary">
              {debugInfo.scoring_pipeline}
              {debugInfo.requested_pipeline ? ' (chosen)' : ''}
            </span>
          </div>
          {debugInfo.generation_duration_ms != null && (
            <div className="flex items-center gap-1.5">
              <span className="text-xs text-text-tertiary">Generation</span>
              <span className="inline-flex items-center px-1.5 py-0.5 rounded-md text-[10px] font-mono font-medium bg-surface-overlay border border-border-subtle text-text-secondary">
                {debugInfo.generation_duration_ms >= 1000
                  ? `${(debugInfo.generation_duration_ms / 1000).toFixed(1)}s`
                  : `${debugInfo.generation_duration_ms}ms`}
              </span>
            </div>
          )}
          {debugInfo.detect_bounds_ms != null && (
            <div className="flex items-center gap-1.5">
              <span className="text-xs text-text-tertiary">Bounds detect</span>
              <span className="inline-flex items-center px-1.5 py-0.5 rounded-md text-[10px] font-mono font-medium bg-surface-overlay border border-border-subtle text-text-secondary">
                {debugInfo.detect_bounds_ms >= 1000
                  ? `${(debugInfo.detect_bounds_ms / 1000).toFixed(1)}s`
                  : `${debugInfo.detect_bounds_ms}ms`}
              </span>
            </div>
          )}
          {debugInfo.chunk_batch_count != null && (
            <div className="flex items-center gap-1.5">
              <span className="text-xs text-text-tertiary">Batches</span>
              <span className="inline-flex items-center px-1.5 py-0.5 rounded-md text-[10px] font-mono font-medium bg-surface-overlay border border-border-subtle text-text-secondary">
                {debugInfo.chunk_batch_count}
              </span>
            </div>
          )}
          {debugInfo.chunk_error_count != null && (
            <div className="flex items-center gap-1.5">
              <span className="text-xs text-text-tertiary">Batch errors</span>
              <span className={`inline-flex items-center px-1.5 py-0.5 rounded-md text-[10px] font-mono font-medium border ${
                debugInfo.chunk_error_count > 0
                  ? 'bg-error-bg border-error text-error'
                  : 'bg-surface-overlay border-border-subtle text-text-secondary'
              }`}>
                {debugInfo.chunk_error_count}
              </span>
            </div>
          )}
          <div className="flex items-center gap-1.5">
            <span className="text-xs text-text-tertiary">Gap analysis</span>
            {debugInfo.gap_analysis === null ? (
              <span className="inline-flex items-center px-1.5 py-0.5 rounded-md text-[10px] font-mono font-medium bg-error-bg border border-error text-error">
                null
              </span>
            ) : (
              <span className={`inline-flex items-center px-1.5 py-0.5 rounded-md text-[10px] font-mono font-medium border ${
                debugInfo.gap_analysis.gaps.length > 0
                  ? 'bg-amber-100 dark:bg-amber-950/40 border-amber-200 dark:border-amber-800/40 text-amber-700 dark:text-amber-400'
                  : 'bg-surface-overlay border-border-subtle text-text-secondary'
              }`}>
                {debugInfo.gap_analysis.gaps.length} gaps
              </span>
            )}
          </div>
        </div>
      )}

      {debugInfo && (
        <DebugSection label="Cost and Time" onCopy={() => usageMarkdown(debugInfo)}>
          <UsageTable info={debugInfo} />
        </DebugSection>
      )}

      {/* Chunk Analysis */}
      <DebugSection
        label="Chunk Analysis"
        onCopy={() => chunksData ? chunksToMarkdown(chunksData, title, company) : '(no chunk data)'}
      >
        <RequirementAnalysis data={chunksData} error={chunksError} jobUrl={jobUrl} />
      </DebugSection>

      {/* Scraped job markdown — exactly what the job LLM calls receive */}
      {debugInfo && (
        <DebugSection
          label="Job Markdown"
          badge={
            debugInfo.job_markdown
              ? <span className="text-[10px] text-text-tertiary">{debugInfo.job_markdown.length.toLocaleString()} chars</span>
              : undefined
          }
          onCopy={() => debugInfo.job_markdown ?? ''}
          download={debugInfo.job_markdown ? { filename: `job-${tailoringId}.md` } : undefined}
        >
          {debugInfo.job_markdown
            ? <CodeBlock text={debugInfo.job_markdown} />
            : <p className="text-xs text-text-tertiary">Not recorded — regenerate this tailoring to capture it.</p>}
        </DebugSection>
      )}

      {/* Profile */}
      {debugInfo && (
        <DebugSection
          label="Formatted Profile"
          badge={
            debugInfo.profile_snapshot_source === 'snapshot'
              ? <span className="inline-flex items-center px-1.5 py-0.5 rounded-md text-[10px] font-medium bg-green-100 dark:bg-green-950/40 text-green-700 dark:text-green-400">Snapshot from generation</span>
              : <span className="inline-flex items-center px-1.5 py-0.5 rounded-md text-[10px] font-medium bg-amber-100 dark:bg-amber-950/40 text-amber-700 dark:text-amber-400">Reconstructed — experience may have changed</span>
          }
          onCopy={() => debugInfo.formatted_profile}
        >
          <CodeBlock text={debugInfo.formatted_profile} />
        </DebugSection>
      )}

      {/* Prompts */}
      {debugInfo && (
        <>
          {debugInfo.job_extraction_system_prompt && (
            <DebugSection
              label="Job Extraction — System Prompt"
              onCopy={() => debugInfo.job_extraction_system_prompt}
            >
              <CodeBlock text={debugInfo.job_extraction_system_prompt} />
            </DebugSection>
          )}

          {scoringPrompts(debugInfo).map(({ label, text }) => (
            <DebugSection key={label} label={label} onCopy={() => text}>
              <CodeBlock text={text} />
            </DebugSection>
          ))}

          {debugInfo.tailoring_system_prompt && (
            <DebugSection
              label="Tailoring Generation — System Prompt"
              onCopy={() => debugInfo.tailoring_system_prompt!}
            >
              <CodeBlock text={debugInfo.tailoring_system_prompt} />
            </DebugSection>
          )}

          {debugInfo.gap_analysis_system_prompt && (
            <DebugSection
              label="Gap Analysis — System Prompt"
              onCopy={() => debugInfo.gap_analysis_system_prompt!}
            >
              <CodeBlock text={debugInfo.gap_analysis_system_prompt} />
            </DebugSection>
          )}

          <DebugSection
            label="Gap Analysis — Result"
            onCopy={() => debugInfo.gap_analysis ? JSON.stringify(debugInfo.gap_analysis, null, 2) : 'null'}
          >
            {debugInfo.gap_analysis === null ? (
              <div className="flex items-center gap-2 p-4 rounded-xl border border-error bg-error-bg text-sm text-error">
                <AlertCircle className="h-4 w-4 shrink-0" />
                <span>
                  <strong>gap_analysis is null</strong> — gap analysis did not run or failed silently.
                  Restart the backend server, then regenerate this tailoring to trigger a fresh run.
                </span>
              </div>
            ) : debugInfo.gap_analysis.gaps.length === 0 ? (
              <div className="p-4 rounded-xl border border-border-default bg-surface-base text-sm text-text-secondary">
                No gaps found — the LLM considered all requirements sufficiently evidenced.
                sourced: {debugInfo.gap_analysis.sourced_claim_count} / unsourced: {debugInfo.gap_analysis.unsourced_claim_count}
              </div>
            ) : (
              <div className="space-y-3">
                <p className="text-xs text-text-tertiary">
                  {debugInfo.gap_analysis.gaps.length} gap{debugInfo.gap_analysis.gaps.length !== 1 ? 's' : ''} found
                  · sourced: {debugInfo.gap_analysis.sourced_claim_count}
                  · unsourced: {debugInfo.gap_analysis.unsourced_claim_count}
                </p>
                {debugInfo.gap_analysis.gaps.map((gap, i) => (
                  <div key={i} className="rounded-xl border border-border-default bg-surface-base p-3 text-xs space-y-1.5">
                    <p className="font-medium text-text-primary">{gap.job_requirement}</p>
                    <p className="text-text-secondary">{gap.question_for_candidate}</p>
                    <p className="text-text-tertiary">{gap.context}</p>
                    <p className="text-text-disabled">
                      chunk_id: {gap.chunk_id
                        ? <span className="font-mono">{gap.chunk_id}</span>
                        : <span className="text-amber-600 dark:text-amber-400">unresolved</span>}
                      · searched: {gap.source_searched}
                    </p>
                  </div>
                ))}
              </div>
            )}
          </DebugSection>

          <DebugSection
            label="Full Debug Dump"
            onCopy={() => [
              header,
              '',
              '## Cost and Time',
              usageMarkdown(debugInfo),
              '',
              '## Formatted Profile',
              debugInfo.formatted_profile,
              '',
              '## Job Extraction — System Prompt',
              debugInfo.job_extraction_system_prompt,
              '',
              ...scoringPrompts(debugInfo).map(({ label, text }) => `## ${label}\n${text}\n`),
              debugInfo.tailoring_system_prompt ? `\n## Tailoring System Prompt\n${debugInfo.tailoring_system_prompt}` : '',
              '',
              '## Chunk Analysis',
              chunksData ? chunksToMarkdown(chunksData, title, company) : '(no chunk data)',
              '',
              '## Gap Analysis',
              debugInfo.gap_analysis ? JSON.stringify(debugInfo.gap_analysis, null, 2) : 'null',
            ].join('\n')}
          >
            <p className="text-xs text-text-tertiary">
              Copies all sections above — formatted profile, all prompts, and full chunk analysis — as a single block for pasting into a review conversation.
            </p>
          </DebugSection>
        </>
      )}

    </div>
  );
}
