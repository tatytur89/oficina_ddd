package br.com.fiap.adapters.out.security;

public record ClientTokenPrincipal(long clienteId) {
    public ClientTokenPrincipal {
        if (clienteId <= 0) {
            throw new IllegalArgumentException("Identidade de cliente invalida.");
        }
    }
}
