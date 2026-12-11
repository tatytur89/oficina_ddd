package br.com.fiap.auth.application;

/** Safe external error; never retains a dependency exception or request value. */
public class AuthenticationFailure extends RuntimeException {
    private final int status;
    private final String code;

    public AuthenticationFailure(int status, String code, String message) {
        super(message);
        this.status = status;
        this.code = code;
    }

    public int status() { return status; }
    public String code() { return code; }

    public static AuthenticationFailure invalidRequest() {
        return new AuthenticationFailure(400, "REQUISICAO_INVALIDA", "Requisicao de autenticacao invalida.");
    }

    public static AuthenticationFailure unavailable() {
        return new AuthenticationFailure(503, "SERVICO_INDISPONIVEL", "Servico de autenticacao indisponivel.");
    }
}
