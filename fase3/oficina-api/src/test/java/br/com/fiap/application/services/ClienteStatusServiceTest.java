package br.com.fiap.application.services;

import br.com.fiap.application.exceptions.ResourceNotFoundException;
import br.com.fiap.domain.entities.Cliente;
import br.com.fiap.domain.valueobjects.StatusCliente;
import br.com.fiap.ports.out.ClienteRepositoryPort;
import br.com.fiap.ports.out.OrdemServicoRepositoryPort;
import br.com.fiap.ports.out.VeiculoRepositoryPort;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.InjectMocks;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import java.util.Optional;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.*;

@ExtendWith(MockitoExtension.class)
class ClienteStatusServiceTest {
    @Mock ClienteRepositoryPort clientes;
    @Mock VeiculoRepositoryPort veiculos;
    @Mock OrdemServicoRepositoryPort ordens;
    @InjectMocks ClienteService service;

    private Cliente cliente(StatusCliente status) {
        return new Cliente(1L, "Cliente", "12345678909", "cliente@example.com", "11999999999", status);
    }

    @Test
    void persisteInativacaoSobBloqueioSemPerderDados() {
        Cliente atual = cliente(StatusCliente.ATIVO);
        when(clientes.buscarPorIdParaAtualizacao(1L)).thenReturn(Optional.of(atual));
        when(clientes.salvar(any())).thenAnswer(invocation -> invocation.getArgument(0));

        Cliente resultado = service.alterarStatus(1L, StatusCliente.INATIVO);

        assertEquals(StatusCliente.INATIVO, resultado.getStatus());
        assertEquals("12345678909", resultado.getDocumento());
        assertEquals("cliente@example.com", resultado.getEmail());
        var ordem = inOrder(clientes);
        ordem.verify(clientes).buscarPorIdParaAtualizacao(1L);
        ordem.verify(clientes).salvar(atual);
    }

    @Test
    void repetirInativacaoEReativarPreservaMesmaIdentidade() {
        Cliente atual = cliente(StatusCliente.INATIVO);
        when(clientes.buscarPorIdParaAtualizacao(1L)).thenReturn(Optional.of(atual));
        when(clientes.salvar(any())).thenAnswer(invocation -> invocation.getArgument(0));

        assertEquals(StatusCliente.INATIVO, service.alterarStatus(1L, StatusCliente.INATIVO).getStatus());
        Cliente reativado = service.alterarStatus(1L, StatusCliente.ATIVO);
        assertEquals(StatusCliente.ATIVO, reativado.getStatus());
        assertEquals(1L, reativado.getId());
    }

    @Test
    void atualizarMetadadosIgnoraEstadoDefaultDosDadosDeEntrada() {
        Cliente atual = cliente(StatusCliente.INATIVO);
        Cliente entrada = new Cliente(1L, "Novo nome", "12345678909", "novo@example.com", "11988888888");
        when(clientes.buscarPorIdParaAtualizacao(1L)).thenReturn(Optional.of(atual));
        when(clientes.buscarPorDocumento("12345678909")).thenReturn(Optional.of(atual));
        when(clientes.salvar(any())).thenAnswer(invocation -> invocation.getArgument(0));

        Cliente resultado = service.atualizarCliente(entrada);

        assertEquals(StatusCliente.INATIVO, resultado.getStatus());
        assertEquals("Novo nome", resultado.getNome());
        assertEquals("novo@example.com", resultado.getEmail());
    }

    @Test
    void rejeitaIdInvalidoOuEstadoNuloAntesDeAcessarRepositorio() {
        for (Long id : new Long[] {null, 0L, -1L}) {
            assertThrows(IllegalArgumentException.class, () -> service.alterarStatus(id, StatusCliente.ATIVO));
        }
        assertThrows(IllegalArgumentException.class, () -> service.alterarStatus(1L, null));
        verifyNoInteractions(clientes);
    }

    @Test
    void clienteInexistenteNaoCriaRegistroDuranteAlteracaoDeEstado() {
        when(clientes.buscarPorIdParaAtualizacao(1L)).thenReturn(Optional.empty());
        assertThrows(ResourceNotFoundException.class, () -> service.alterarStatus(1L, StatusCliente.INATIVO));
        verify(clientes, never()).salvar(any());
    }
}
