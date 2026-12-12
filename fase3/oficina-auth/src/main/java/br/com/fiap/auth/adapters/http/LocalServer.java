package br.com.fiap.auth.adapters.http;

import br.com.fiap.auth.config.AuthConfiguration;
import br.com.fiap.auth.observability.AuthTelemetry;
import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;

public final class LocalServer {
    public static void main(String[] args) throws Exception {
        AuthTelemetry telemetry = AuthTelemetry.fromEnvironment(System.getenv());
        AuthConfiguration.Components components = AuthConfiguration.fromEnvironment(System.getenv(), java.time.Clock.systemUTC(), telemetry);
        AuthHttpHandler handler = new AuthHttpHandler(components.service(), components.tokenIssuer());
        int port = Integer.parseInt(System.getenv().getOrDefault("AUTH_HTTP_PORT", "8080"));
        String bind = System.getenv().getOrDefault("AUTH_HTTP_BIND", "127.0.0.1");
        int metricsPort = Integer.parseInt(System.getenv().getOrDefault("AUTH_METRICS_PORT", "9091"));
        if (port == metricsPort) throw new IllegalArgumentException("Business and metrics listeners must use separate ports");
        HttpServer server = HttpServer.create(new InetSocketAddress(bind, port), 32);
        var executor = new ThreadPoolExecutor(2, 8, 30, TimeUnit.SECONDS,
                new ArrayBlockingQueue<>(32), new ThreadPoolExecutor.AbortPolicy());
        server.setExecutor(executor);
        server.createContext("/", exchange -> {
            String correlation = AuthTelemetry.correlation(exchange.getRequestHeaders().getFirst("X-Correlation-ID"));
            HttpResult result = telemetry.request(exchange.getRequestMethod(), exchange.getRequestURI().getPath(),
                    exchange.getRequestHeaders().getFirst("traceparent"), correlation, () -> {
                        try {
                            byte[] body = exchange.getRequestBody().readNBytes(AuthHttpHandler.MAX_BODY_BYTES + 1);
                            return handler.handle(exchange.getRequestMethod(), exchange.getRequestURI().getPath(),
                                    exchange.getRequestHeaders().getFirst("Content-Type"), body);
                        } catch (Exception failure) { return AuthHttpHandler.unavailable(); }
                    });
            byte[] response = result.body().getBytes(StandardCharsets.UTF_8);
            for (var header : result.headers().entrySet()) exchange.getResponseHeaders().set(header.getKey(), header.getValue());
            exchange.getResponseHeaders().set("X-Correlation-ID", correlation);
            exchange.sendResponseHeaders(result.status(), response.length);
            try (var output = exchange.getResponseBody()) { output.write(response); }
            exchange.close();
        });
        Runtime.getRuntime().addShutdownHook(new Thread(() -> { server.stop(1); executor.shutdown(); telemetry.close(); }));
        try {
            telemetry.startMetrics(System.getenv().getOrDefault("AUTH_METRICS_BIND", "127.0.0.1"), metricsPort);
            server.start();
        } catch (Exception startupFailure) {
            server.stop(0);
            executor.shutdownNow();
            telemetry.close();
            throw new IllegalStateException("Authentication listeners could not start");
        }
        System.out.println("{\"service\":\"oficina-auth\",\"event\":\"local_http_started\"}");
    }
}
