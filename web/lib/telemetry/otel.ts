import 'server-only'
import { context, propagation, trace } from '@opentelemetry/api'
import { AsyncLocalStorageContextManager } from '@opentelemetry/context-async-hooks'
import { W3CTraceContextPropagator } from '@opentelemetry/core'
import {
  BatchSpanProcessor,
  ParentBasedSampler,
  TraceIdRatioBasedSampler,
  TracerProvider,
} from '@opentelemetry/sdk-trace'
import { OTLPTraceExporter } from '@opentelemetry/exporter-trace-otlp-proto'
import { registerInstrumentations } from '@opentelemetry/instrumentation'
import { HttpInstrumentation } from '@opentelemetry/instrumentation-http'
import { UndiciInstrumentation } from '@opentelemetry/instrumentation-undici'
import { resourceFromAttributes } from '@opentelemetry/resources'
import { ATTR_SERVICE_NAME } from '@opentelemetry/semantic-conventions'
import { RELEASE } from './config'

/**
 * Server traces over OTLP, started by instrumentation.ts only when an
 * endpoint is configured. Inbound requests and the proxy's outbound calls
 * to the API (Next's fetch is undici) form one trace, and the W3C
 * propagator carries it into the API's own spans.
 *
 * The exporter reads OTEL_EXPORTER_OTLP_* (endpoint, headers) itself.
 * OTEL_SERVICE_NAME names the service; OTEL_TRACES_SAMPLER_ARG, a ratio
 * in [0, 1], samples root spans.
 */
export function startOtel(): void {
  const resource = resourceFromAttributes({
    [ATTR_SERVICE_NAME]: process.env.OTEL_SERVICE_NAME || 'jobtracker-web',
    ...(RELEASE ? { 'service.version': RELEASE } : {}),
  })
  const ratio = Number(process.env.OTEL_TRACES_SAMPLER_ARG ?? '1')
  const provider = new TracerProvider({
    resource,
    sampler: new ParentBasedSampler({
      root: new TraceIdRatioBasedSampler(
        Number.isFinite(ratio) && ratio >= 0 && ratio <= 1 ? ratio : 1,
      ),
    }),
    spanProcessors: [
      new BatchSpanProcessor({ exporter: new OTLPTraceExporter() }),
    ],
  })
  trace.setGlobalTracerProvider(provider)
  context.setGlobalContextManager(
    new AsyncLocalStorageContextManager().enable(),
  )
  propagation.setGlobalPropagator(new W3CTraceContextPropagator())
  registerInstrumentations({
    instrumentations: [new HttpInstrumentation(), new UndiciInstrumentation()],
  })
}
