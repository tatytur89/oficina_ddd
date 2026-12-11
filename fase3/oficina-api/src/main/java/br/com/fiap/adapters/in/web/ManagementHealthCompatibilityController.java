package br.com.fiap.adapters.in.web;

import java.sql.Connection;
import java.util.Map;
import javax.sql.DataSource;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.boot.autoconfigure.condition.ConditionalOnExpression;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

/** Keeps legacy main-port probes when the management listener moves to 9090. */
@RestController
@ConditionalOnExpression("'${management.server.port:${server.port:8080}}' != '${server.port:8080}'")
public final class ManagementHealthCompatibilityController {
    private final ObjectProvider<DataSource> database;

    public ManagementHealthCompatibilityController(ObjectProvider<DataSource> database) {
        this.database = database;
    }

    @GetMapping("/actuator/health/liveness")
    public Map<String, String> liveness() { return Map.of("status", "UP"); }

    @GetMapping({"/actuator/health", "/actuator/health/readiness"})
    public ResponseEntity<Map<String, String>> readiness() {
        try {
            DataSource source = database.getIfAvailable();
            if (source == null) return down();
            try (Connection connection = source.getConnection()) {
                return connection.isValid(2) ? ResponseEntity.ok(Map.of("status", "UP")) : down();
            }
        } catch (Exception failure) {
            return down();
        }
    }

    private ResponseEntity<Map<String, String>> down() {
        return ResponseEntity.status(503).body(Map.of("status", "DOWN"));
    }
}
