package br.com.fiap.auth.domain;

import java.util.Objects;

public record ClientIdentity(long id, String status) {
    public ClientIdentity {
        if (id <= 0) {
            throw new IllegalArgumentException("Identidade de cliente invalida.");
        }
        Objects.requireNonNull(status, "Status de cliente ausente.");
    }
}
