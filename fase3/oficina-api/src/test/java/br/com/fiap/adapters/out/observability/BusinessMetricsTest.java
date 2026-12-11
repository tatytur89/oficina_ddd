package br.com.fiap.adapters.out.observability;

import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.sql.Timestamp;
import java.time.Instant;
import java.time.Clock;
import java.time.ZoneOffset;
import java.time.LocalDateTime;
import java.util.UUID;
import java.util.concurrent.TimeUnit;
import org.h2.jdbcx.JdbcDataSource;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;

import static org.junit.jupiter.api.Assertions.*;

class BusinessMetricsTest {
    static final Instant NOW = Instant.parse("2026-12-11T12:00:00Z");
    static final Clock CLOCK = Clock.fixed(NOW, ZoneOffset.UTC);
    private JdbcTemplate database() {
        var source = new JdbcDataSource();
        source.setURL("jdbc:h2:mem:metrics-" + UUID.randomUUID() + ";MODE=PostgreSQL;DB_CLOSE_DELAY=-1");
        var jdbc = new JdbcTemplate(source);
        jdbc.execute("CREATE TABLE ordens_servico (data_abertura TIMESTAMP NOT NULL)");
        jdbc.execute("CREATE TABLE historico_status_os (ordem_servico_id BIGINT, status VARCHAR(32), inicio TIMESTAMP WITH TIME ZONE, "
                + "fim TIMESTAMP WITH TIME ZONE, inicio_conhecido BOOLEAN)");
        return jdbc;
    }

    @Test
    void aggregatesPersistedIntervalsWithoutInventingLegacyDurationAndInitializesFiniteLabels() {
        JdbcTemplate jdbc = database();
        jdbc.update("INSERT INTO ordens_servico VALUES (?)", LocalDateTime.ofInstant(NOW, ZoneOffset.UTC));
        Instant now = NOW.minusSeconds(1);
        jdbc.update("INSERT INTO historico_status_os VALUES (1, ?, ?, ?, ?)", "EM_DIAGNOSTICO",
                Timestamp.from(now.minusSeconds(10)), Timestamp.from(now), true);
        jdbc.update("INSERT INTO historico_status_os VALUES (1, ?, ?, ?, ?)", "EM_DIAGNOSTICO",
                Timestamp.from(now.minusSeconds(100)), Timestamp.from(now), false);
        jdbc.update("INSERT INTO historico_status_os VALUES (1, ?, ?, ?, ?)", "EM_EXECUCAO",
                Timestamp.from(now.minusSeconds(60)), null, true);
        var registry = new SimpleMeterRegistry();
        try {
            var metrics = new BusinessMetrics(registry, jdbc, 30, CLOCK);
            assertEquals(1, registry.get("oficina.os.criadas.dia").gauge().value());
            var diagnostic = registry.get("oficina.os.tempo.status").tag("status", "EM_DIAGNOSTICO").functionTimer();
            assertEquals(1, diagnostic.count());
            assertEquals(10, diagnostic.totalTime(TimeUnit.SECONDS), 0.01);
            assertTrue(registry.get("oficina.os.status.mais.antiga.seconds").tag("status", "EM_EXECUCAO").gauge().value() >= 59);
            assertEquals(0, registry.get("oficina.os.tempo.status").tag("status", "ENTREGUE").functionTimer().count());
            assertEquals(1, registry.get("oficina.observabilidade.consulta.sucesso").gauge().value());
            metrics.integration("smtp", false);
            metrics.integration("jwks", true);
            metrics.integration("untrusted-value-12345678909", false);
            metrics.processingError("arbitrary-resource-id");
            metrics.committedCreation();
            assertEquals(1, registry.get("oficina.os.criadas").counter().count());
            assertEquals(1, registry.get("oficina.integracao.requisicoes").tags("integracao", "smtp", "resultado", "erro").counter().count());
            assertEquals(1, registry.get("oficina.integracao.requisicoes").tags("integracao", "jwks", "resultado", "sucesso").counter().count());
            assertEquals(1, registry.get("oficina.os.processamento.erros").tag("operacao", "outros").counter().count());
            assertTrue(registry.getMeters().stream().flatMap(meter -> meter.getId().getTags().stream())
                    .noneMatch(tag -> tag.getValue().contains("untrusted") || tag.getValue().contains("resource-id")));
        } finally {
            registry.close();
        }
    }

    @Test
    void failedAggregateIsExplicitlyUnavailableInsteadOfPretendingBusinessDataIsFresh() {
        var source = new JdbcDataSource();
        source.setURL("jdbc:h2:mem:missing-tables-" + UUID.randomUUID());
        var registry = new SimpleMeterRegistry();
        try {
            new BusinessMetrics(registry, new JdbcTemplate(source), 30, CLOCK);
            assertEquals(0, registry.get("oficina.observabilidade.consulta.sucesso").gauge().value());
            assertEquals(0, registry.get("oficina.os.criadas.dia").gauge().value());
        } finally {
            registry.close();
        }
    }
    @Test
    void reentryIsSummedPerOrderBeforeAveragingDistinctOrders() {
        var jdbc = database();
        interval(jdbc, 1, NOW.minusSeconds(100), NOW.minusSeconds(90), true);
        interval(jdbc, 1, NOW.minusSeconds(80), NOW.minusSeconds(60), true);
        interval(jdbc, 2, NOW.minusSeconds(100), NOW.minusSeconds(10), true);
        var registry = new SimpleMeterRegistry();
        try {
            new BusinessMetrics(registry, jdbc, 30, CLOCK);
            assertEquals(60, mean(registry), 0.001);
            assertEquals(2, samples(registry));
        } finally {
            registry.close();
        }
    }

    @Test
    void windowUsesCompletionInclusiveLowerExclusiveUpperWithoutTruncatingDuration() {
        var jdbc = database();
        Instant lower = NOW.minusSeconds(30L * 86400);
        interval(jdbc, 1, lower.minusSeconds(20), lower, true);
        interval(jdbc, 2, NOW.minusSeconds(40), NOW, true);
        interval(jdbc, 3, lower.minusSeconds(50), lower.minusSeconds(1), true);
        interval(jdbc, 4, NOW.minusSeconds(90), NOW.plusSeconds(1), true);
        interval(jdbc, 5, NOW.minusSeconds(90), null, true);
        interval(jdbc, 6, NOW.minusSeconds(90), NOW.minusSeconds(1), false);
        var registry = new SimpleMeterRegistry();
        try {
            new BusinessMetrics(registry, jdbc, 30, CLOCK);
            assertEquals(20, mean(registry), 0.001);
            assertEquals(1, samples(registry));
        } finally {
            registry.close();
        }
    }

    @Test
    void emptyWindowHasFiniteZeroSamplesAndMeanAndReportsWindow() {
        var registry = new SimpleMeterRegistry();
        try {
            new BusinessMetrics(registry, database(), 30, CLOCK);
            assertEquals(0, mean(registry));
            assertEquals(0, samples(registry));
            assertEquals(30, registry.get("oficina.os.tempo.status.janela.dias").gauge().value());
            assertEquals(1, registry.get("oficina.observabilidade.consulta.sucesso").gauge().value());
        } finally {
            registry.close();
        }
    }

    @Test
    void failedRefreshRetainsLastSnapshotButMarksItUnavailable() {
        var jdbc = database();
        interval(jdbc, 1, NOW.minusSeconds(20), NOW.minusSeconds(10), true);
        var registry = new SimpleMeterRegistry();
        try {
            var metrics = new BusinessMetrics(registry, jdbc, 30, CLOCK);
            assertEquals(10, mean(registry), 0.001);
            jdbc.execute("DROP TABLE historico_status_os");
            metrics.invalidate();
            assertEquals(0, registry.get("oficina.observabilidade.consulta.sucesso").gauge().value());
            assertEquals(10, mean(registry), 0.001);
            assertEquals(1, samples(registry));
        } finally {
            registry.close();
        }
    }

    @Test
    void rejectsWindowOutsideSupportedRange() {
        var registry = new SimpleMeterRegistry();
        try {
            assertThrows(IllegalArgumentException.class, () -> new BusinessMetrics(registry, database(), 0, CLOCK));
            assertThrows(IllegalArgumentException.class, () -> new BusinessMetrics(registry, database(), 366, CLOCK));
        } finally {
            registry.close();
        }
    }

    static void interval(JdbcTemplate jdbc, long os, Instant inicio, Instant fim, boolean known) {
        jdbc.update("INSERT INTO historico_status_os (ordem_servico_id,status,inicio,fim,inicio_conhecido) VALUES (?,?,?,?,?)",
                os, "EM_DIAGNOSTICO", Timestamp.from(inicio), fim == null ? null : Timestamp.from(fim), known);
    }

    static double mean(SimpleMeterRegistry registry) {
        return registry.get("oficina.os.tempo.status.os.seconds").tag("status", "EM_DIAGNOSTICO").gauge().value();
    }

    static double samples(SimpleMeterRegistry registry) {
        return registry.get("oficina.os.tempo.status.os.amostras").tag("status", "EM_DIAGNOSTICO").gauge().value();
    }

}
