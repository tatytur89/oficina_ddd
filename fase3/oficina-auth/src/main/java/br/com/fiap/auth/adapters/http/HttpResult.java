package br.com.fiap.auth.adapters.http;

import java.util.Map;

public record HttpResult(int status, Map<String, String> headers, String body) {}
