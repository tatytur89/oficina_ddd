package br.com.fiap.auth.adapters.http;

import br.com.fiap.auth.config.AuthConfiguration;
import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;

public final class LocalServer {
    public static void main(String[] args) throws Exception {
        AuthConfiguration.Components components = AuthConfiguration.fromEnvironment();
        AuthHttpHandler handler = new AuthHttpHandler(components.service(), components.tokenIssuer());
        int port = Integer.parseInt(System.getenv().getOrDefault("AUTH_HTTP_PORT", "8080"));
        String bind = System.getenv().getOrDefault("AUTH_HTTP_BIND", "127.0.0.1");
        HttpServer server = HttpServer.create(new InetSocketAddress(bind, port), 32);
        var executor = new ThreadPoolExecutor(2, 8, 30, TimeUnit.SECONDS,
                new ArrayBlockingQueue<>(32), new ThreadPoolExecutor.AbortPolicy());
        server.setExecutor(executor);
        server.createContext("/", exchange -> {
            HttpResult result;
            try {
                byte[] body = exchange.getRequestBody().readNBytes(AuthHttpHandler.MAX_BODY_BYTES + 1);
                result = handler.handle(exchange.getRequestMethod(), exchange.getRequestURI().getPath(),
                        exchange.getRequestHeaders().getFirst("Content-Type"), body);
            } catch (Exception failure) {
                result = AuthHttpHandler.unavailable();
            }
            byte[] response = result.body().getBytes(StandardCharsets.UTF_8);
            for (var header : result.headers().entrySet()) exchange.getResponseHeaders().set(header.getKey(), header.getValue());
            exchange.sendResponseHeaders(result.status(), response.length);
            try (var output = exchange.getResponseBody()) { output.write(response); }
            exchange.close();
        });
        Runtime.getRuntime().addShutdownHook(new Thread(() -> { server.stop(1); executor.shutdown(); }));
        server.start();
        System.out.println("{\"service\":\"oficina-auth\",\"event\":\"local_http_started\"}");
    }
}
