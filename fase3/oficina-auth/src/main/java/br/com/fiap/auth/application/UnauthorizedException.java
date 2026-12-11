package br.com.fiap.auth.application;

public final class UnauthorizedException extends AuthenticationFailure {
    public UnauthorizedException() {
        super(401, "NAO_AUTORIZADO", "Nao foi possivel autenticar o cliente.");
    }
}
