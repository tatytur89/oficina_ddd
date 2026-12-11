package br.com.fiap.adapters.out.observability;

import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.sql.Timestamp;
import java.time.Instant;
import java.time.LocalDateTime;
import java.util.UUID;
import java.util.concurrent.TimeUnit;
import org.h2.jdbcx.JdbcDataSource;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;

import static org.junit.jupiter.api.Assertions.*;

class BusinessMetricsTest {
    private JdbcTemplate database() {
        var source = new JdbcDataSource();
        source.setURL("jdbc:h2:mem:metrics-" + UUID.randomUUID() + ";MODE=PostgreSQL;DB_CLOSE_DELAY=-1");
        var jdbc = new JdbcTemplate(source);
        jdbc.execute("CREATE TABLE ordens_servico (data_abertura TIMESTAMP NOT NULL)");
        jdbc.execute("CREATE TABLE historico_status_os (status VARCHAR(32), inicio TIMESTAMP WITH TIME ZONE, "
                + "fim TIMESTAMP WITH TIME ZONE, inicio_conhecido BOOLEAN)");
        return jdbc;
    }

    @Test
    void aggregatesPersistedIntervalsWithoutInventingLegacyDurationAndInitializesFiniteLabels() {
        JdbcTemplate jdbc = database();
        jdbc.update("INSERT INTO ordens_servico VALUES (?)", LocalDateTime.now());
        Instant now = Instant.now();
        jdbc.update("INSERT INTO historico_status_os VALUES (?, ?, ?, ?)", "EM_DIAGNOSTICO",
                Timestamp.from(now.minusSeconds(10)), Timestamp.from(now), true);
        jdbc.update("INSERT INTO historico_status_os VALUES (?, ?, ?, ?)", "EM_DIAGNOSTICO",
                Timestamp.from(now.minusSeconds(100)), Timestamp.from(now), false);
        jdbc.update("INSERT INTO historico_status_os VALUES (?, ?, ?, ?)", "EM_EXECUCAO",
                Timestamp.from(now.minusSeconds(60)), null, true);
        var registry = new SimpleMeterRegistry();
        try {
            var metrics = new BusinessMetrics(registry, jdbc);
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
            new BusinessMetrics(registry, new JdbcTemplate(source));
            assertEquals(0, registry.get("oficina.observabilidade.consulta.sucesso").gauge().value());
            assertEquals(0, registry.get("oficina.os.criadas.dia").gauge().value());
        } finally {
            registry.close();
        }
    }
}
