package br.com.fiap.auth.config;

import br.com.fiap.auth.adapters.postgres.PostgresClientLookup;
import br.com.fiap.auth.application.AuthenticationService;
import br.com.fiap.auth.security.RsaTokenIssuer;
import com.fasterxml.jackson.core.JsonFactory;
import com.fasterxml.jackson.core.StreamReadFeature;
import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.KeyFactory;
import java.security.interfaces.RSAPrivateKey;
import java.security.interfaces.RSAPublicKey;
import java.security.spec.PKCS8EncodedKeySpec;
import java.security.spec.X509EncodedKeySpec;
import java.time.Clock;
import java.util.Base64;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

public final class AuthConfiguration {
    private static final ObjectMapper PUBLIC_JSON = new ObjectMapper(JsonFactory.builder()
            .enable(StreamReadFeature.STRICT_DUPLICATE_DETECTION).build())
            .enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS);

    private AuthConfiguration() { }

    public record Components(AuthenticationService service, RsaTokenIssuer tokenIssuer) { }

    public static Components fromEnvironment() {
        return fromEnvironment(System.getenv());
    }

    public static Components fromEnvironment(Map<String, String> environment) {
        return fromEnvironment(environment, Clock.systemUTC());
    }

    public static Components fromEnvironment(Map<String, String> environment, Clock clock) {
        return fromEnvironment(environment, clock, null);
    }

    public static Components fromEnvironment(Map<String, String> environment, Clock clock,
                                             br.com.fiap.auth.observability.AuthTelemetry telemetry) {
        try {
            KeyFactory factory = KeyFactory.getInstance("RSA");
            var publicKey = (RSAPublicKey) factory.generatePublic(new X509EncodedKeySpec(
                    keyBytes(Path.of(required(environment, "AUTH_PUBLIC_KEY_FILE")), "PUBLIC KEY")));
            var privateKey = (RSAPrivateKey) factory.generatePrivate(new PKCS8EncodedKeySpec(
                    keyBytes(Path.of(required(environment, "AUTH_PRIVATE_KEY_FILE")), "PRIVATE KEY")));
            var issuer = new RsaTokenIssuer(publicKey, privateKey, required(environment, "AUTH_KID"),
                    required(environment, "AUTH_ISSUER"), clock, additionalPublicKeys(environment));
            var clients = new PostgresClientLookup(required(environment, "JDBC_DATABASE_URL"),
                    required(environment, "DB_USERNAME"), databasePassword(environment));
            return new Components(new AuthenticationService(telemetry == null ? clients : telemetry.observeLookup(clients), issuer), issuer);
        } catch (Exception failure) {
            // Configuration may contain paths, secret contents or JDBC parameters.
            // Keep startup errors safe even if a transport prints the exception.
            throw new IllegalStateException("Configuracao de autenticacao invalida.");
        }
    }

    private static String required(Map<String, String> environment, String key) {
        String value = environment.get(key);
        if (value == null || value.isBlank()) {
            throw new IllegalArgumentException("Configuracao obrigatoria ausente.");
        }
        return value;
    }

    /** Cloud-only in-memory bootstrap. No private material is written to /tmp or environment. */
    public static Components fromRuntimeSecret(Map<String, String> secret, Clock clock) {
        try {
            KeyFactory factory = KeyFactory.getInstance("RSA");
            var publicKey = (RSAPublicKey) factory.generatePublic(new X509EncodedKeySpec(
                    decodeKeyBytes(required(secret, "AUTH_PUBLIC_KEY_PEM").getBytes(StandardCharsets.US_ASCII), "PUBLIC KEY")));
            var privateKey = (RSAPrivateKey) factory.generatePrivate(new PKCS8EncodedKeySpec(
                    decodeKeyBytes(required(secret, "AUTH_PRIVATE_KEY_PEM").getBytes(StandardCharsets.US_ASCII), "PRIVATE KEY")));
            String additional = secret.get("AUTH_ADDITIONAL_JWKS_JSON");
            var issuer = new RsaTokenIssuer(publicKey, privateKey, required(secret, "AUTH_KID"),
                    required(secret, "AUTH_ISSUER"), clock, additional == null ? List.of()
                    : parseAdditionalPublicKeys(additional.getBytes(StandardCharsets.UTF_8)));
            var clients = new PostgresClientLookup(required(secret, "JDBC_DATABASE_URL"),
                    required(secret, "DB_USERNAME"), required(secret, "DB_PASSWORD"));
            return new Components(new AuthenticationService(clients, issuer), issuer);
        } catch (Exception failure) {
            throw new IllegalStateException("Configuracao de autenticacao invalida.");
        }
    }

    private static String databasePassword(Map<String, String> environment) throws Exception {
        String password = environment.get("DB_PASSWORD");
        String filename = environment.get("DB_PASSWORD_FILE");
        boolean direct = password != null && !password.isBlank();
        boolean file = filename != null && !filename.isBlank();
        if (direct == file) {
            throw new IllegalArgumentException("Configuracao de credencial invalida.");
        }
        if (file) {
            password = Files.readString(Path.of(filename), StandardCharsets.UTF_8).replaceFirst("\\r?\\n$", "");
        }
        if (password == null || password.isBlank() || password.indexOf('\n') >= 0 || password.indexOf('\r') >= 0) {
            throw new IllegalArgumentException("Configuracao de credencial invalida.");
        }
        return password;
    }

    private static byte[] keyBytes(Path path, String type) throws Exception {
        if (Files.size(path) > 100_000) {
            throw new IllegalArgumentException("Arquivo de chave invalido.");
        }
        return decodeKeyBytes(Files.readAllBytes(path), type);
    }

    private static byte[] decodeKeyBytes(byte[] bytes, String type) {
        if (bytes.length > 100_000) throw new IllegalArgumentException("Arquivo de chave invalido.");
        String text = new String(bytes, StandardCharsets.US_ASCII).strip();
        if (!text.startsWith("-----BEGIN ")) {
            return bytes;
        }
        String begin = "-----BEGIN " + type + "-----";
        String end = "-----END " + type + "-----";
        if (!text.startsWith(begin) || !text.endsWith(end)) {
            throw new IllegalArgumentException("Formato de chave invalido.");
        }
        return Base64.getDecoder().decode(text.substring(begin.length(), text.length() - end.length())
                .replaceAll("\\s", ""));
    }

    private static List<Map<String, Object>> additionalPublicKeys(Map<String, String> environment) throws Exception {
        String filename = environment.get("AUTH_ADDITIONAL_JWKS_FILE");
        if (filename == null || filename.isBlank()) {
            return List.of();
        }
        final byte[] bytes;
        try (var input = Files.newInputStream(Path.of(filename))) {
            bytes = input.readNBytes(100_001);
        }
        if (bytes.length > 100_000) {
            throw new IllegalArgumentException("Arquivo de chaves publicas invalido.");
        }
        return parseAdditionalPublicKeys(bytes);
    }

    private static List<Map<String, Object>> parseAdditionalPublicKeys(byte[] bytes) throws Exception {
        if (bytes.length > 100_000) throw new IllegalArgumentException("Formato de chaves publicas invalido.");
        JsonNode document = PUBLIC_JSON.readTree(bytes);
        if (document == null || !document.isObject() || document.size() != 1
                || !document.has("keys") || !document.get("keys").isArray()
                || document.get("keys").size() > 4) {
            throw new IllegalArgumentException("Formato de chaves publicas invalido.");
        }
        List<Map<String, Object>> keys = new ArrayList<>();
        for (JsonNode node : document.get("keys")) {
            if (!node.isObject()) {
                throw new IllegalArgumentException("Formato de chave publica invalido.");
            }
            Map<String, Object> key = new LinkedHashMap<>();
            var fields = node.fields();
            while (fields.hasNext()) {
                var field = fields.next();
                if (!field.getValue().isTextual()) {
                    throw new IllegalArgumentException("Formato de chave publica invalido.");
                }
                key.put(field.getKey(), field.getValue().textValue());
            }
            keys.add(key);
        }
        // Publish a future key before changing the signing pair; retain the old
        // public key during its validity window. No runtime key generation/rotation.
        return keys;
    }
}
