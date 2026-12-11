package br.com.fiap.auth.application;

import java.util.Map;

public interface TokenIssuer {
    Map<String, Object> issue(long clienteId);
}
