/**
 * Next.js instrumentation hook — runs once at server startup.
 * Initialises the OpenTelemetry Node SDK to send traces to the configured
 * OTLP HTTP endpoint (local Tempo or Azure Application Insights via the
 * OTEL_EXPORTER_OTLP_ENDPOINT environment variable).
 *
 * Uses sdk-trace-node (tracing-only) rather than sdk-node so we don't pull
 * in the metrics SDK and its Prometheus exporter (GHSA-q7rr-3cgh-j5r3).
 *
 * Guarded to the Node.js runtime so it never runs in the Edge runtime, and skipped on
 * Cloudflare Workers.
 */
export async function register() {
  // On Cloudflare Workers the Node SDK does not apply; logs go to Workers Logs instead
  // (see "observability" in wrangler.jsonc).
  const onWorkers = typeof navigator !== 'undefined' && navigator.userAgent === 'Cloudflare-Workers'
  if (process.env.NEXT_RUNTIME === 'nodejs' && !onWorkers) {
    const { NodeTracerProvider, BatchSpanProcessor } = await import(
      '@opentelemetry/sdk-trace-node'
    );
    const { OTLPTraceExporter } = await import(
      '@opentelemetry/exporter-trace-otlp-http'
    );
    const { resourceFromAttributes } = await import('@opentelemetry/resources');
    const { ATTR_SERVICE_NAME } = await import(
      '@opentelemetry/semantic-conventions'
    );

    const exporter = new OTLPTraceExporter({
      url:
        process.env.OTEL_EXPORTER_OTLP_ENDPOINT ??
        'http://localhost:4318/v1/traces',
    });

    const provider = new NodeTracerProvider({
      resource: resourceFromAttributes({
        [ATTR_SERVICE_NAME]: 'tailord-frontend',
      }),
      spanProcessors: [new BatchSpanProcessor(exporter)],
    });

    provider.register();
  }
}
