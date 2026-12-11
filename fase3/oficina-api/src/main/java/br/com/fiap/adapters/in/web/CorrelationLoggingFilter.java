package br.com.fiap.adapters.in.web;

import br.com.fiap.adapters.out.observability.BusinessMetrics;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.util.Locale;
import java.util.Set;
import java.util.UUID;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.slf4j.MDC;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;
import org.springframework.web.servlet.HandlerMapping;

/** Logs templates only; no query, request body, bearer token or raw resource path. */
@Component
@Order(Ordered.HIGHEST_PRECEDENCE + 5)
public final class CorrelationLoggingFilter extends OncePerRequestFilter {
    private static final Logger LOG = LoggerFactory.getLogger(CorrelationLoggingFilter.class);
    private static final Set<String> METHODS = Set.of("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS");
    private final ObjectProvider<BusinessMetrics> metrics;

    public CorrelationLoggingFilter(ObjectProvider<BusinessMetrics> metrics) {
        this.metrics = metrics;
    }

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response,
                                    FilterChain chain) throws ServletException, IOException {
        String previous = MDC.get("correlation_id");
        String correlation = correlationId(request.getHeader("X-Correlation-ID"));
        MDC.put("correlation_id", correlation);
        response.setHeader("X-Correlation-ID", correlation);
        long start = System.nanoTime();
        boolean escaped = false;
        try {
            chain.doFilter(request, response);
        } catch (IOException | ServletException | RuntimeException failure) {
            escaped = true;
            throw failure;
        } finally {
            String route = route(request);
            int status = escaped ? 500 : response.getStatus();
            String method = METHODS.contains(request.getMethod()) ? request.getMethod() : "OTHER";
            LOG.atInfo().addKeyValue("event", "http_request_completed").addKeyValue("http_method", method)
                    .addKeyValue("http_route", route).addKeyValue("http_status", status)
                    .addKeyValue("duration_ms", Math.max(0, (System.nanoTime() - start) / 1_000_000D))
                    .log("HTTP request completed");
            if (status >= 500 && request.getRequestURI().startsWith("/api/v1/ordens-servico")) {
                try {
                    BusinessMetrics recorder = metrics == null ? null : metrics.getIfAvailable();
                    if (recorder != null) recorder.processingError(operation(method, route));
                } catch (RuntimeException ignored) {
                    // Telemetry must not replace the actual HTTP response.
                }
            }
            if (previous == null) MDC.remove("correlation_id");
            else MDC.put("correlation_id", previous);
        }
    }

    public static String correlationId(String supplied) {
        if (supplied != null && supplied.length() == 36) {
            try {
                String canonical = UUID.fromString(supplied).toString();
                if (canonical.equals(supplied.toLowerCase(Locale.ROOT))) return canonical;
            } catch (IllegalArgumentException ignored) { }
        }
        return UUID.randomUUID().toString();
    }

    private static String route(HttpServletRequest request) {
        Object pattern = request.getAttribute(HandlerMapping.BEST_MATCHING_PATTERN_ATTRIBUTE);
        String value = pattern == null ? "unmatched" : pattern.toString();
        return value.length() <= 200 ? value : "unmatched";
    }

    private static String operation(String method, String route) {
        if ("POST".equals(method) && "/api/v1/ordens-servico".equals(route)) return "abertura";
        if (route.endsWith("/diagnostico")) return "diagnostico";
        if (route.endsWith("/orcamento")) return "orcamento";
        if (route.endsWith("/decisao-orcamento")) return "decisao";
        if (route.contains("/status/")) return "status";
        return "outros";
    }
}
