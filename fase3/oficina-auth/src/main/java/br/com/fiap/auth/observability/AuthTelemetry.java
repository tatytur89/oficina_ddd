package br.com.fiap.auth.observability;

import br.com.fiap.auth.adapters.http.HttpResult;
import br.com.fiap.auth.application.ClientLookup;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.sun.net.httpserver.HttpServer;
import io.opentelemetry.api.common.AttributeKey;
import io.opentelemetry.api.common.Attributes;
import io.opentelemetry.api.trace.Span;
import io.opentelemetry.api.trace.SpanKind;
import io.opentelemetry.api.trace.StatusCode;
import io.opentelemetry.api.trace.Tracer;
import io.opentelemetry.api.trace.propagation.W3CTraceContextPropagator;
import io.opentelemetry.context.Context;
import io.opentelemetry.context.propagation.TextMapGetter;
import io.opentelemetry.exporter.otlp.http.trace.OtlpHttpSpanExporter;
import io.opentelemetry.sdk.OpenTelemetrySdk;
import io.opentelemetry.sdk.resources.Resource;
import io.opentelemetry.sdk.trace.SdkTracerProvider;
import io.opentelemetry.sdk.trace.export.BatchSpanProcessor;
import java.io.IOException;
import java.io.PrintWriter;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.sql.SQLException;
import java.time.Duration;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.DoubleAdder;
import java.util.concurrent.atomic.LongAdder;
import java.util.function.Supplier;

/** Bounded, deliberately data-minimal telemetry; no raw URI, SQL, body or exception text. */
public final class AuthTelemetry implements AutoCloseable {
    private static final Set<String> ROUTES = Set.of("token", "jwks", "outros");
    private static final Set<String> METHODS = Set.of("GET", "POST", "OUTROS");
    private static final Set<String> OUTCOMES = Set.of("sucesso", "recusa", "falha_tecnica");
    private static final ObjectMapper JSON = new ObjectMapper();
    private final Map<String, LongAdder> requests = new LinkedHashMap<>();
    private final Map<String, DoubleAdder> durations = new LinkedHashMap<>();
    private final LongAdder dbCount = new LongAdder();
    private final LongAdder dbErrors = new LongAdder();
    private final DoubleAdder dbSeconds = new DoubleAdder();
    private final long started = System.nanoTime();
    private final OpenTelemetrySdk sdk;
    private final Tracer tracer;
    private final PrintWriter log;
    private final boolean ownedLog;
    private HttpServer metricsServer;
    private ThreadPoolExecutor metricsExecutor;

    public AuthTelemetry(OpenTelemetrySdk sdk, PrintWriter log) {
        this(sdk, log, false);
    }

    private AuthTelemetry(OpenTelemetrySdk sdk, PrintWriter log, boolean ownedLog) {
        this.sdk = sdk;
        this.tracer = sdk.getTracer("oficina-auth");
        this.log = log;
        this.ownedLog = ownedLog;
        for (String route : ROUTES) for (String method : METHODS) for (String outcome : OUTCOMES) {
            String key = route + ":" + method + ":" + outcome;
            requests.put(key, new LongAdder());
            durations.put(key, new DoubleAdder());
        }
    }

    public static AuthTelemetry fromEnvironment(Map<String, String> env) throws IOException {
        var provider = SdkTracerProvider.builder().setResource(Resource.create(
                Attributes.of(AttributeKey.stringKey("service.name"), "oficina-auth")));
        String endpoint = env.getOrDefault("AUTH_OTLP_TRACES_ENDPOINT", "");
        if (!endpoint.isBlank()) {
            URI uri;
            try { uri = URI.create(endpoint); }
            catch (IllegalArgumentException invalid) { throw new IllegalArgumentException("Invalid telemetry endpoint configuration"); }
            if (uri.getHost() == null || uri.getUserInfo() != null || uri.getQuery() != null || uri.getFragment() != null
                    || !Set.of("http", "https").contains(uri.getScheme()) || !"/v1/traces".equals(uri.getPath())) {
                throw new IllegalArgumentException("Invalid telemetry endpoint configuration");
            }
            provider.addSpanProcessor(BatchSpanProcessor.builder(OtlpHttpSpanExporter.builder()
                    .setEndpoint(endpoint).setTimeout(Duration.ofSeconds(2)).build())
                    .setMaxQueueSize(1024).setMaxExportBatchSize(128).setScheduleDelay(Duration.ofSeconds(1)).build());
        }
        var sdk = OpenTelemetrySdk.builder().setTracerProvider(provider.build()).build();
        String filename = env.getOrDefault("LOGGING_FILE_NAME", "");
        if (filename.isBlank()) return new AuthTelemetry(sdk, new PrintWriter(System.out, true));
        return new AuthTelemetry(sdk, new PrintWriter(Files.newBufferedWriter(Path.of(filename), StandardCharsets.UTF_8,
                StandardOpenOption.CREATE, StandardOpenOption.APPEND), true), true);
    }

    public void startMetrics(String bind, int port) throws IOException {
        if (metricsServer != null || port < 1 || port > 65535) throw new IllegalArgumentException("Invalid metrics listener");
        metricsServer = HttpServer.create(new InetSocketAddress(bind, port), 16);
        metricsExecutor = new ThreadPoolExecutor(1, 2, 30, TimeUnit.SECONDS,
                new ArrayBlockingQueue<>(16), new ThreadPoolExecutor.AbortPolicy());
        metricsServer.setExecutor(metricsExecutor);
        metricsServer.createContext("/", exchange -> {
            boolean valid = "GET".equals(exchange.getRequestMethod()) && "/metrics".equals(exchange.getRequestURI().getPath());
            byte[] bytes = (valid ? prometheus() : "").getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().set("Content-Type", "text/plain; version=0.0.4; charset=utf-8");
            exchange.getResponseHeaders().set("Cache-Control", "no-store");
            exchange.sendResponseHeaders(valid ? 200 : 404, valid ? bytes.length : -1);
            if (valid) try (var output = exchange.getResponseBody()) { output.write(bytes); }
            exchange.close();
        });
        metricsServer.start();
    }

    public static String correlation(String candidate) {
        if (candidate != null && candidate.matches("[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")) {
            return UUID.fromString(candidate).toString();
        }
        return UUID.randomUUID().toString();
    }

    public HttpResult request(String method, String path, String traceparent, String correlationId, Supplier<HttpResult> operation) {
        String route = "/api/v1/auth/clientes/token".equals(path) ? "token" : "/.well-known/jwks.json".equals(path) ? "jwks" : "outros";
        String safeMethod = method != null && METHODS.contains(method) ? method : "OUTROS";
        Context parent = Context.root();
        if (traceparent != null && traceparent.matches("00-[0-9a-f]{32}-[0-9a-f]{16}-0[01]")
                && !traceparent.substring(3, 35).equals("0".repeat(32)) && !traceparent.substring(36, 52).equals("0".repeat(16))) {
            parent = W3CTraceContextPropagator.getInstance().extract(parent, Map.of("traceparent", traceparent),
                    new TextMapGetter<Map<String, String>>() {
                        public Iterable<String> keys(Map<String, String> carrier) { return carrier.keySet(); }
                        public String get(Map<String, String> carrier, String key) { return carrier.get(key); }
                    });
        }
        Span span = tracer.spanBuilder(safeMethod + " " + route).setSpanKind(SpanKind.SERVER).setParent(parent)
                .setAttribute("http.request.method", safeMethod).setAttribute("http.route", route).startSpan();
        long start = System.nanoTime();
        HttpResult result;
        try (var scope = span.makeCurrent()) {
            try { result = operation.get(); }
            catch (RuntimeException failure) { result = br.com.fiap.auth.adapters.http.AuthHttpHandler.unavailable(); }
            span.setAttribute("http.response.status_code", result.status());
            if (result.status() >= 500) span.setStatus(StatusCode.ERROR);
            double seconds = (System.nanoTime() - start) / 1_000_000_000D;
            String outcome = result.status() >= 500 ? "falha_tecnica" : result.status() >= 400 ? "recusa" : "sucesso";
            String key = route + ":" + safeMethod + ":" + outcome;
            requests.get(key).increment(); durations.get(key).add(seconds);
            safeLog(route, safeMethod, result.status(), outcome, seconds, correlation(correlationId), span);
        } finally { span.end(); }
        return result;
    }

    public ClientLookup observeLookup(ClientLookup lookup) {
        return cpf -> {
            Span span = tracer.spanBuilder("auth.client.lookup").setSpanKind(SpanKind.CLIENT)
                    .setAttribute("db.system.name", "postgresql").setAttribute("db.operation.name", "SELECT").startSpan();
            long start = System.nanoTime();
            try (var scope = span.makeCurrent()) { return lookup.findByCpf(cpf); }
            catch (SQLException | RuntimeException failure) { dbErrors.increment(); span.setStatus(StatusCode.ERROR); throw failure; }
            finally { dbCount.increment(); dbSeconds.add((System.nanoTime() - start) / 1_000_000_000D); span.end(); }
        };
    }

    private void safeLog(String route, String method, int status, String outcome, double seconds, String correlationId, Span span) {
        try {
            Map<String, Object> entry = new LinkedHashMap<>();
            entry.put("@timestamp", Instant.now().toString()); entry.put("service.name", "oficina-auth");
            entry.put("log.level", "INFO"); entry.put("event", "http_request_completed");
            entry.put("http.route", route); entry.put("http.method", method); entry.put("http.status_code", status);
            entry.put("outcome", outcome); entry.put("duration_ms", seconds * 1000);
            entry.put("correlation_id", correlationId); entry.put("trace_id", span.getSpanContext().getTraceId());
            entry.put("span_id", span.getSpanContext().getSpanId());
            synchronized (log) { log.println(JSON.writeValueAsString(entry)); log.flush(); }
        } catch (IOException ignored) { /* Telemetry never exposes request data on serialization failure. */ }
    }

    public String prometheus() {
        StringBuilder text = new StringBuilder("# TYPE auth_http_requests_total counter\n# TYPE auth_http_request_duration_seconds summary\n");
        requests.forEach((key, count) -> {
            String[] parts = key.split(":");
            String labels = "{route=\"" + parts[0] + "\",method=\"" + parts[1] + "\",outcome=\"" + parts[2] + "\"}";
            text.append("auth_http_requests_total").append(labels).append(' ').append(count.sum()).append('\n');
            text.append("auth_http_request_duration_seconds_count").append(labels).append(' ').append(count.sum()).append('\n');
            text.append("auth_http_request_duration_seconds_sum").append(labels).append(' ').append(durations.get(key).sum()).append('\n');
        });
        return text.append("# TYPE auth_db_lookup_duration_seconds summary\nauth_db_lookup_duration_seconds_count ").append(dbCount.sum())
                .append("\nauth_db_lookup_duration_seconds_sum ").append(dbSeconds.sum())
                .append("\n# TYPE auth_db_lookup_errors_total counter\nauth_db_lookup_errors_total ").append(dbErrors.sum())
                .append("\n# TYPE auth_uptime_seconds gauge\nauth_uptime_seconds ").append((System.nanoTime() - started) / 1_000_000_000D).append('\n').toString();
    }

    @Override public void close() {
        if (metricsServer != null) metricsServer.stop(0);
        if (metricsExecutor != null) metricsExecutor.shutdown();
        sdk.close();
        if (ownedLog) log.close();
    }
}
