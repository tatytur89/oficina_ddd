package br.com.fiap.adapters.out.observability;

import br.com.fiap.adapters.in.web.CorrelationLoggingFilter;
import br.com.fiap.adapters.out.notification.SmtpStatusOsNotificationListener;
import br.com.fiap.adapters.out.security.ClientJwtValidator;
import br.com.fiap.adapters.out.security.ClientTokenException;
import br.com.fiap.domain.valueobjects.StatusOS;
import br.com.fiap.ports.out.StatusOsNotification;
import br.com.fiap.testfixture.ClientJwtFixture;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import jakarta.mail.Session;
import jakarta.mail.internet.MimeMessage;
import jakarta.servlet.ServletException;
import java.time.Instant;
import java.util.Properties;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.support.StaticListableBeanFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.mail.MailSendException;
import org.springframework.mail.javamail.JavaMailSender;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;
import org.springframework.web.servlet.HandlerMapping;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.*;

/** Verifies real alert counters at their adapters; never sends email or changes a database. */
class AlertMetricEmissionTest {
    private static final class Fixture implements AutoCloseable {
        final SimpleMeterRegistry registry = new SimpleMeterRegistry();
        final BusinessMetrics metrics = new BusinessMetrics(registry, mock(JdbcTemplate.class));
        final StaticListableBeanFactory beans = new StaticListableBeanFactory();
        Fixture() { beans.addBean("businessMetrics", metrics); }
        double processing(String operation) {
            return registry.get("oficina.os.processamento.erros").tag("operacao", operation).counter().count();
        }
        double integration(String name, String outcome) {
            return registry.get("oficina.integracao.requisicoes").tags("integracao", name, "resultado", outcome).counter().count();
        }
        public void close() { registry.close(); }
    }

    @Test void os500AndEscapedExceptionIncrementActualCounterBut4xxAndOtherRoutesDoNot() throws Exception {
        try (var fixture = new Fixture()) {
            var filter = new CorrelationLoggingFilter(fixture.beans.getBeanProvider(BusinessMetrics.class));
            for (int status : new int[] {400, 401, 403, 404, 409, 422, 200}) {
                var request = new MockHttpServletRequest("POST", "/api/v1/ordens-servico");
                request.setAttribute(HandlerMapping.BEST_MATCHING_PATTERN_ATTRIBUTE, "/api/v1/ordens-servico");
                filter.doFilter(request, new MockHttpServletResponse(), (req, res) -> ((jakarta.servlet.http.HttpServletResponse) res).setStatus(status));
            }
            assertEquals(0, fixture.processing("abertura"));
            var request = new MockHttpServletRequest("POST", "/api/v1/ordens-servico");
            request.setAttribute(HandlerMapping.BEST_MATCHING_PATTERN_ATTRIBUTE, "/api/v1/ordens-servico");
            filter.doFilter(request, new MockHttpServletResponse(), (req, res) -> ((jakarta.servlet.http.HttpServletResponse) res).setStatus(500));
            assertEquals(1, fixture.processing("abertura"));
            assertThrows(ServletException.class, () -> filter.doFilter(request, new MockHttpServletResponse(), (req, res) -> { throw new ServletException("private error"); }));
            assertEquals(2, fixture.processing("abertura"));
            filter.doFilter(new MockHttpServletRequest("GET", "/api/v1/clientes"), new MockHttpServletResponse(), (req, res) -> ((jakarta.servlet.http.HttpServletResponse) res).setStatus(503));
            assertEquals(0, fixture.processing("outros"));
        }
    }

    @Test void smtpSendSuccessAndMailSendFailureIncrementSeparateRealCounters() {
        try (var fixture = new Fixture()) {
            var sender = mock(JavaMailSender.class);
            when(sender.createMimeMessage()).thenAnswer(invocation -> new MimeMessage(Session.getInstance(new Properties())));
            var listener = new SmtpStatusOsNotificationListener(sender, "sender@test.invalid", fixture.beans.getBeanProvider(BusinessMetrics.class));
            var notification = new StatusOsNotification(42L, StatusOS.EM_EXECUCAO, "recipient@test.invalid");
            listener.onStatusChanged(notification);
            assertEquals(1, fixture.integration("smtp", "sucesso"));
            assertEquals(0, fixture.integration("smtp", "erro"));
            doThrow(new MailSendException("private SMTP failure")).when(sender).send(any(MimeMessage.class));
            assertDoesNotThrow(() -> listener.onStatusChanged(notification));
            assertEquals(1, fixture.integration("smtp", "sucesso"));
            assertEquals(1, fixture.integration("smtp", "erro"));
            verify(sender, times(2)).send(any(MimeMessage.class));
        }
    }

    @Test void jwksFetchSuccessCountsOnceAndCacheHitDoesNotInventAnIntegrationCall() throws Exception {
        try (var fixture = new Fixture(); var jwks = new ClientJwtFixture()) {
            var validator = new ClientJwtValidator(true, ClientJwtFixture.ISSUER, jwks.uri().toString(), fixture.beans.getBeanProvider(BusinessMetrics.class));
            String token = ClientJwtFixture.token(42L, Instant.now());
            assertEquals(42L, validator.validate(token).clienteId());
            assertEquals(42L, validator.validate(token).clienteId());
            assertEquals(1, fixture.integration("jwks", "sucesso"));
            assertEquals(0, fixture.integration("jwks", "erro"));
            assertEquals(1, jwks.requests.get());
        }
    }

    @Test void jwks503EmitsIntegrationErrorButInvalidTokenWithoutFetchDoesNot() throws Exception {
        try (var fixture = new Fixture(); var jwks = new ClientJwtFixture()) {
            var validator = new ClientJwtValidator(true, ClientJwtFixture.ISSUER, jwks.uri().toString(), fixture.beans.getBeanProvider(BusinessMetrics.class));
            assertEquals(401, assertThrows(ClientTokenException.class, () -> validator.validate("invalid-token")).status());
            assertEquals(0, fixture.integration("jwks", "erro"));
            jwks.responseStatus = 503;
            assertEquals(503, assertThrows(ClientTokenException.class, () -> validator.validate(ClientJwtFixture.token(42L, Instant.now()))).status());
            assertEquals(1, fixture.integration("jwks", "erro"));
            assertEquals(0, fixture.integration("jwks", "sucesso"));
        }
    }
}
