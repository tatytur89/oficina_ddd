package br.com.fiap.auth.adapters.postgres;

import br.com.fiap.auth.application.ClientLookup;
import br.com.fiap.auth.domain.ClientIdentity;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.util.Optional;
import java.util.Properties;

public final class PostgresClientLookup implements ClientLookup {
    private static final String QUERY = "SELECT cliente_id, status FROM public.auth_clientes_v1 WHERE cpf = ? LIMIT 2";
    private final String url;
    private final Properties properties;

    public PostgresClientLookup(String url, String user, String password) {
        if (url == null || !url.startsWith("jdbc:postgresql:")
                || user == null || user.isBlank() || password == null || password.isBlank()) {
            throw new IllegalArgumentException("Configuracao de consulta invalida.");
        }
        this.url = url;
        this.properties = new Properties();
        properties.setProperty("user", user);
        properties.setProperty("password", password);
        properties.setProperty("connectTimeout", "5");
        properties.setProperty("socketTimeout", "5");
        properties.setProperty("loginTimeout", "5");
        properties.setProperty("readOnly", "true");
        properties.setProperty("readOnlyMode", "always");
        properties.setProperty("ApplicationName", "oficina-auth");
    }

    @Override
    public Optional<ClientIdentity> findByCpf(String cpf) throws SQLException {
        try (var connection = DriverManager.getConnection(url, properties)) {
            connection.setReadOnly(true);
            try (var query = connection.prepareStatement(QUERY)) {
                query.setString(1, cpf);
                query.setQueryTimeout(5);
                try (var rows = query.executeQuery()) {
                    if (!rows.next()) {
                        return Optional.empty();
                    }
                    long id = rows.getLong("cliente_id");
                    if (rows.wasNull() || id <= 0) {
                        throw new SQLException("Invalid authentication record.");
                    }
                    String status = rows.getString("status");
                    if (status == null || rows.next()) {
                        throw new SQLException("Invalid authentication result.");
                    }
                    return Optional.of(new ClientIdentity(id, status));
                }
            }
        }
    }
}
