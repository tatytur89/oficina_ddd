package br.com.fiap.adapters.in.web;

import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.read.ListAppender;
import jakarta.servlet.ServletException;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.slf4j.LoggerFactory;
import org.slf4j.MDC;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;
import org.springframework.web.servlet.HandlerMapping;

import static org.junit.jupiter.api.Assertions.*;

class CorrelationLoggingFilterTest {
    @Test
    void correlationIsBoundedCanonicalAndUntrustedTextIsReplaced() {
        String uuid = UUID.randomUUID().toString();
        assertEquals(uuid, CorrelationLoggingFilter.correlationId(uuid.toUpperCase()));
        for (String invalid : new String[] {"12345678909", "a".repeat(5000), "x\r\nAuthorization: secret", "1-1-1-1-1"}) {
            String replacement = CorrelationLoggingFilter.correlationId(invalid);
            assertEquals(replacement, UUID.fromString(replacement).toString());
            assertNotEquals(invalid, replacement);
        }
        assertNotNull(CorrelationLoggingFilter.correlationId(null));
    }

    @Test
    void requestLogUsesMappedRouteAndRestoresOnlyItsOwnMdcEvenWhenTheChainFails() throws Exception {
        Logger logger = (Logger) LoggerFactory.getLogger(CorrelationLoggingFilter.class);
        var events = new ListAppender<ILoggingEvent>() {
            @Override protected void append(ILoggingEvent event) {
                event.prepareForDeferredProcessing();
                super.append(event);
            }
        };
        events.start();
        logger.addAppender(events);
        String correlation = UUID.randomUUID().toString();
        var request = new MockHttpServletRequest("POST", "/api/v1/ordens-servico/999");
        request.setAttribute(HandlerMapping.BEST_MATCHING_PATTERN_ATTRIBUTE, "/api/v1/ordens-servico/{id}/status/{status}");
        request.addHeader("X-Correlation-ID", correlation);
        request.addHeader("Authorization", "Bearer must-not-be-logged");
        request.setQueryString("cpf=12345678909");
        request.setContent("private request body".getBytes());
        var response = new MockHttpServletResponse();
        MDC.put("correlation_id", "previous");
        MDC.put("traceId", "trace-from-outer-observation");
        try {
            var filter = new CorrelationLoggingFilter(null);
            assertThrows(ServletException.class, () -> filter.doFilter(request, response, (ignoredRequest, ignoredResponse) -> {
                assertEquals(correlation, MDC.get("correlation_id"));
                throw new ServletException("failure with private text");
            }));
            assertEquals(correlation, response.getHeader("X-Correlation-ID"));
            assertEquals("previous", MDC.get("correlation_id"));
            assertEquals("trace-from-outer-observation", MDC.get("traceId"));
            assertEquals(1, events.list.size());
            ILoggingEvent event = events.list.getFirst();
            String fields = String.valueOf(event.getKeyValuePairs());
            assertTrue(fields.contains("/api/v1/ordens-servico/{id}/status/{status}"));
            assertTrue(fields.contains("500"));
            assertFalse(fields.contains("/api/v1/ordens-servico/999"));
            assertFalse(fields.contains("12345678909"));
            assertFalse(fields.contains("must-not-be-logged"));
            assertFalse(fields.contains("private request body"));
            assertEquals(correlation, event.getMDCPropertyMap().get("correlation_id"));
            assertNull(event.getThrowableProxy());
        } finally {
            MDC.remove("correlation_id");
            MDC.remove("traceId");
            logger.detachAppender(events);
            events.stop();
        }
    }
}
