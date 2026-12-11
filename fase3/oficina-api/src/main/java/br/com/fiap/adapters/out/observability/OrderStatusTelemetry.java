package br.com.fiap.adapters.out.observability;

import br.com.fiap.domain.entities.OrdemServico;
import java.sql.Timestamp;
import java.time.Instant;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;

/** History writes join the same transaction as the OS; process counters wait for commit. */
@Component
public final class OrderStatusTelemetry {
    private static final Logger LOG = LoggerFactory.getLogger(OrderStatusTelemetry.class);
    private final JdbcTemplate jdbc;
    private final BusinessMetrics metrics;

    private record OpenInterval(long id, String status, Instant inicio) { }

    public OrderStatusTelemetry(JdbcTemplate jdbc, BusinessMetrics metrics) {
        this.jdbc = jdbc;
        this.metrics = metrics;
    }

    public void saved(OrdemServico order, boolean created) {
        if (!TransactionSynchronizationManager.isActualTransactionActive()) {
            throw new IllegalStateException("Status history requires the OS transaction.");
        }
        var intervals = jdbc.query("SELECT id, status, inicio FROM historico_status_os "
                + "WHERE ordem_servico_id = ? AND fim IS NULL FOR UPDATE", (row, index) ->
                new OpenInterval(row.getLong("id"), row.getString("status"), row.getTimestamp("inicio").toInstant()), order.getId());
        if (intervals.size() > 1) throw new IllegalStateException("Inconsistent OS status history.");
        if (!intervals.isEmpty() && intervals.getFirst().status().equals(order.getStatus().name())) return;
        Instant now = Instant.now();
        if (!intervals.isEmpty()) {
            OpenInterval previous = intervals.getFirst();
            if (now.isBefore(previous.inicio())) now = previous.inicio();
            int changed = jdbc.update("UPDATE historico_status_os SET fim = ? WHERE id = ? AND fim IS NULL",
                    Timestamp.from(now), previous.id());
            if (changed != 1) throw new IllegalStateException("Concurrent OS history update.");
        }
        jdbc.update("INSERT INTO historico_status_os (ordem_servico_id, status, inicio, inicio_conhecido) VALUES (?, ?, ?, ?)",
                order.getId(), order.getStatus().name(), Timestamp.from(now), created || !intervals.isEmpty());
        TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
            @Override public void afterCommit() {
                if (created) metrics.committedCreation();
                else metrics.invalidate();
                LOG.info("os_status_committed status={}", order.getStatus().name());
            }
        });
    }
}
