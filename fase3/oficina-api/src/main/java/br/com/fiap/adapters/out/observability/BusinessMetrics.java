package br.com.fiap.adapters.out.observability;

import br.com.fiap.domain.valueobjects.StatusOS;
import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.FunctionTimer;
import io.micrometer.core.instrument.Gauge;
import io.micrometer.core.instrument.MeterRegistry;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.util.EnumMap;
import java.util.HashMap;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.TimeUnit;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

/** Finite-label process counters and database-backed historical aggregates. */
@Component
public final class BusinessMetrics {
    private static final Logger LOG = LoggerFactory.getLogger(BusinessMetrics.class);
    private static final Set<StatusOS> ACTIVE = Set.of(StatusOS.RECEBIDA, StatusOS.EM_DIAGNOSTICO,
            StatusOS.AGUARDANDO_APROVACAO, StatusOS.EM_EXECUCAO);
    private static final Set<String> OPERATIONS = Set.of("abertura", "diagnostico", "orcamento", "decisao", "status", "outros");
    private final JdbcTemplate jdbc;
    private final Clock clock = Clock.systemUTC();
    private final Counter created;
    private final Map<String, Counter> integrations = new HashMap<>();
    private final Map<String, Counter> errors = new HashMap<>();
    private volatile Snapshot cached = new Snapshot(0, Map.of(), Map.of(), Map.of());
    private volatile Instant refreshAt = Instant.MIN;
    private volatile boolean queryAvailable;

    private record Snapshot(long daily, Map<StatusOS, Long> counts,
                            Map<StatusOS, Double> seconds, Map<StatusOS, Instant> oldest) { }

    public BusinessMetrics(MeterRegistry registry, JdbcTemplate jdbc) {
        this.jdbc = jdbc;
        this.created = Counter.builder("oficina.os.criadas").description("OS creations committed by this process").register(registry);
        for (String integration : Set.of("smtp", "jwks")) {
            for (String result : Set.of("sucesso", "erro")) {
                integrations.put(integration + ":" + result, Counter.builder("oficina.integracao.requisicoes")
                        .tags("integracao", integration, "resultado", result).register(registry));
            }
        }
        for (String operation : OPERATIONS) {
            errors.put(operation, Counter.builder("oficina.os.processamento.erros").tag("operacao", operation).register(registry));
        }
        Gauge.builder("oficina.os.criadas.dia", this, value -> value.snapshot().daily())
                .description("Persisted OS created in the current Sao Paulo day; use max across replicas").register(registry);
        Gauge.builder("oficina.observabilidade.consulta.sucesso", this, value -> {
            value.snapshot();
            return value.queryAvailable ? 1 : 0;
        }).register(registry);
        for (StatusOS status : StatusOS.values()) {
            FunctionTimer.builder("oficina.os.tempo.status", this,
                    value -> value.snapshot().counts().getOrDefault(status, 0L),
                    value -> value.snapshot().seconds().getOrDefault(status, 0D), TimeUnit.SECONDS)
                    .tag("status", status.name()).description("Completed known intervals from persisted history").register(registry);
            if (ACTIVE.contains(status)) {
                Gauge.builder("oficina.os.status.mais.antiga.seconds", this, value -> value.oldestAge(status))
                        .tag("status", status.name()).description("Oldest tracked active interval; legacy baseline is a lower bound").register(registry);
            }
        }
    }

    public void committedCreation() { created.increment(); invalidate(); }
    public void invalidate() { refreshAt = Instant.MIN; }

    public void integration(String integration, boolean success) {
        Counter counter = integrations.get(integration + ":" + (success ? "sucesso" : "erro"));
        if (counter != null) counter.increment();
    }

    public void processingError(String operation) {
        errors.get(OPERATIONS.contains(operation) ? operation : "outros").increment();
    }

    private double oldestAge(StatusOS status) {
        Instant start = snapshot().oldest().get(status);
        return start == null ? 0 : Math.max(0, Duration.between(start, clock.instant()).toMillis() / 1000D);
    }

    private Snapshot snapshot() {
        Instant now = clock.instant();
        if (now.isBefore(refreshAt)) return cached;
        synchronized (this) {
            now = clock.instant();
            if (now.isBefore(refreshAt)) return cached;
            try {
                ZoneId reportZone = ZoneId.of("America/Sao_Paulo");
                ZoneId storageZone = ZoneId.systemDefault();
                LocalDate today = LocalDate.now(clock.withZone(reportZone));
                LocalDateTime lower = today.atStartOfDay(reportZone).withZoneSameInstant(storageZone).toLocalDateTime();
                LocalDateTime upper = today.plusDays(1).atStartOfDay(reportZone).withZoneSameInstant(storageZone).toLocalDateTime();
                Long daily = jdbc.queryForObject("SELECT COUNT(*) FROM ordens_servico WHERE data_abertura >= ? AND data_abertura < ?",
                        Long.class, lower, upper);
                Map<StatusOS, Long> counts = new EnumMap<>(StatusOS.class);
                Map<StatusOS, Double> seconds = new EnumMap<>(StatusOS.class);
                jdbc.query("SELECT status, COUNT(*) AS total, COALESCE(SUM(EXTRACT(EPOCH FROM (fim - inicio))), 0) AS segundos "
                        + "FROM historico_status_os WHERE fim IS NOT NULL AND inicio_conhecido = TRUE GROUP BY status", row -> {
                    StatusOS status = StatusOS.valueOf(row.getString("status"));
                    counts.put(status, row.getLong("total"));
                    seconds.put(status, Math.max(0, row.getDouble("segundos")));
                });
                Map<StatusOS, Instant> oldest = new EnumMap<>(StatusOS.class);
                jdbc.query("SELECT status, MIN(inicio) AS primeiro FROM historico_status_os WHERE fim IS NULL GROUP BY status", row -> {
                    StatusOS status = StatusOS.valueOf(row.getString("status"));
                    if (ACTIVE.contains(status)) oldest.put(status, row.getTimestamp("primeiro").toInstant());
                });
                cached = new Snapshot(daily == null ? 0 : daily, Map.copyOf(counts), Map.copyOf(seconds), Map.copyOf(oldest));
                queryAvailable = true;
            } catch (RuntimeException failure) {
                queryAvailable = false;
                // Preserve the previous snapshot; availability gauge makes stale data explicit.
                LOG.warn("business_metrics_query_failed");
            }
            refreshAt = clock.instant().plusSeconds(10);
            return cached;
        }
    }
}
