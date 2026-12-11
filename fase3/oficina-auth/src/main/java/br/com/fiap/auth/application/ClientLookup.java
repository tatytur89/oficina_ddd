package br.com.fiap.auth.application;

import br.com.fiap.auth.domain.ClientIdentity;
import java.sql.SQLException;
import java.util.Optional;

public interface ClientLookup {
    Optional<ClientIdentity> findByCpf(String cpf) throws SQLException;
}
