package br.com.fiap.domain.entities;

import br.com.fiap.domain.valueobjects.StatusCliente;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.*;

class ClienteStatusTest {
    private Cliente cliente() {
        return new Cliente(1L, "Cliente", "12345678909", "cliente@example.com", "11999999999");
    }

    @Test
    void cadastroCompativelComCincoArgumentosComecaAtivo() {
        assertEquals(StatusCliente.ATIVO, cliente().getStatus());
    }

    @Test
    void podeInativarReativarERepetirEstadoSemAlterarIdentidade() {
        Cliente cliente = cliente();
        cliente.alterarStatus(StatusCliente.INATIVO);
        cliente.alterarStatus(StatusCliente.INATIVO);
        assertEquals(StatusCliente.INATIVO, cliente.getStatus());
        cliente.alterarStatus(StatusCliente.ATIVO);
        assertEquals(StatusCliente.ATIVO, cliente.getStatus());
        assertEquals(1L, cliente.getId());
        assertEquals("12345678909", cliente.getDocumento());
    }

    @Test
    void alterarMetadadosNaoReativaClienteInativo() {
        Cliente cliente = new Cliente(1L, "Cliente", "12345678909", "a@example.com", "11999999999",
                StatusCliente.INATIVO);
        cliente.atualizarDados("Novo nome", "12345678909", "b@example.com", "11988888888");
        assertEquals(StatusCliente.INATIVO, cliente.getStatus());
        assertEquals("Novo nome", cliente.getNome());
    }

    @Test
    void rejeitaEstadoNuloSemModificarEstadoValido() {
        Cliente cliente = cliente();
        assertThrows(IllegalArgumentException.class, () -> cliente.alterarStatus(null));
        assertEquals(StatusCliente.ATIVO, cliente.getStatus());
        assertThrows(IllegalArgumentException.class, () -> new Cliente(1L, "Cliente", "12345678909",
                "a@example.com", "11999999999", null));
    }
}
