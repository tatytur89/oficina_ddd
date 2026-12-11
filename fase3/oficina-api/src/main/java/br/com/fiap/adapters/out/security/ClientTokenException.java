package br.com.fiap.adapters.out.security;

/** Safe external authentication error without token, URL or dependency cause. */
public final class ClientTokenException extends RuntimeException {
    private final int status;

    public ClientTokenException(int status) {
        super(status == 503 ? "Servico de autenticacao indisponivel." : "Token de cliente invalido.");
        if (status != 401 && status != 503) {
            throw new IllegalArgumentException("Status de autenticacao invalido.");
        }
        this.status = status;
    }

    public int status() { return status; }
}
