package br.com.fiap.adapters.in.web;

import java.sql.Connection;
import java.sql.SQLException;
import javax.sql.DataSource;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.ObjectProvider;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class ManagementHealthCompatibilityControllerTest {
    @SuppressWarnings("unchecked")
    @Test
    void livenessDoesNotContactTheDatabaseAndReadinessExposesOnlySafeStatus() throws Exception {
        ObjectProvider<DataSource> provider = mock(ObjectProvider.class);
        DataSource source = mock(DataSource.class);
        Connection connection = mock(Connection.class);
        var controller = new ManagementHealthCompatibilityController(provider);
        assertEquals("UP", controller.liveness().get("status"));
        verifyNoInteractions(provider);
        when(provider.getIfAvailable()).thenReturn(source);
        when(source.getConnection()).thenReturn(connection);
        when(connection.isValid(2)).thenReturn(true);
        assertEquals(200, controller.readiness().getStatusCode().value());
        verify(connection).close();
        when(connection.isValid(2)).thenReturn(false);
        assertEquals(503, controller.readiness().getStatusCode().value());
        when(source.getConnection()).thenThrow(new SQLException("sensitive details"));
        var down = controller.readiness();
        assertEquals(503, down.getStatusCode().value());
        assertEquals(java.util.Map.of("status", "DOWN"), down.getBody());
        when(provider.getIfAvailable()).thenReturn(null);
        assertEquals(503, controller.readiness().getStatusCode().value());
    }
}
