package br.com.fiap.adapters.out.observability;

import br.com.fiap.domain.entities.OrdemServico;
import br.com.fiap.ports.out.OrdemServicoRepositoryPort;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.time.Instant;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.transaction.annotation.Transactional;

import static br.com.fiap.adapters.out.observability.BusinessMetricsTest.*;
import static org.junit.jupiter.api.Assertions.*;

@SpringBootTest(properties = {
        "app.notifications.email.enabled=false",
        "spring.datasource.url=${OFICINA_TEST_DATABASE_URL:jdbc:h2:mem:business-metrics;DB_CLOSE_DELAY=-1;MODE=PostgreSQL}",
        "spring.datasource.driver-class-name=${OFICINA_TEST_DATABASE_DRIVER:org.h2.Driver}",
        "spring.datasource.username=${OFICINA_TEST_DATABASE_USER:sa}",
        "spring.datasource.password=${OFICINA_TEST_DATABASE_PASSWORD:}",
        "spring.jpa.hibernate.ddl-auto=${OFICINA_TEST_DATABASE_DDL:create-drop}",
        "api.security.token.secret=segredo-exclusivo-dos-testes-business-metrics",
        "app.admin.default-user=admin-business-metrics",
        "app.admin.default-password=senha-business-metrics-integracao"
})
@Transactional
class BusinessMetricsIntegrationTest {
    @Autowired JdbcTemplate jdbc;
    @Autowired OrdemServicoRepositoryPort ordens;

    private long order() {
        long id = ordens.salvar(OrdemServico.abrir(1L, 2L, "Metrics integration fixture")).getId();
        jdbc.update("DELETE FROM historico_status_os WHERE ordem_servico_id=?", id);
        return id;
    }

    @Test
    void realSchemaAggregatesReentryByOrderAndRespectsUtcCompletionWindow() {
        long first = order();
        long second = order();
        interval(jdbc, first, NOW.minusSeconds(100), NOW.minusSeconds(90), true);
        interval(jdbc, first, NOW.minusSeconds(80), NOW.minusSeconds(60), true);
        interval(jdbc, second, NOW.minusSeconds(100), NOW.minusSeconds(10), true);
        // These histories belong to separate OS and must not enter the denominator.
        Instant lower = NOW.minusSeconds(30L * 86400);
        interval(jdbc, order(), lower.minusSeconds(2), lower.minusSeconds(1), true);
        interval(jdbc, order(), NOW.minusSeconds(10), NOW, true);
        interval(jdbc, order(), NOW.minusSeconds(10), NOW.plusSeconds(1), true);
        interval(jdbc, order(), NOW.minusSeconds(10), null, true);
        interval(jdbc, order(), NOW.minusSeconds(10), NOW.minusSeconds(1), false);
        var registry = new SimpleMeterRegistry();
        try {
            new BusinessMetrics(registry, jdbc, 30, CLOCK);
            assertEquals(60, mean(registry), 0.001);
            assertEquals(2, samples(registry));
            assertEquals(1, registry.get("oficina.observabilidade.consulta.sucesso").gauge().value());
        } finally {
            registry.close();
        }
    }

    @Test
    void lowerBoundaryIncludesEntireIntervalEvenWhenStartedBeforeWindow() {
        Instant lower = NOW.minusSeconds(30L * 86400);
        interval(jdbc, order(), lower.minusSeconds(20), lower, true);
        var registry = new SimpleMeterRegistry();
        try {
            new BusinessMetrics(registry, jdbc, 30, CLOCK);
            assertEquals(20, mean(registry), 0.001);
            assertEquals(1, samples(registry));
        } finally {
            registry.close();
        }
    }
}
