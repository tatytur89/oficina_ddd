package br.com.fiap.ports.in;

import java.util.List;

import br.com.fiap.domain.entities.Cliente;
import br.com.fiap.domain.valueobjects.StatusCliente;

public interface ClienteUseCase {
    Cliente cadastrarCliente(Cliente cliente);
    List<Cliente> listarTodos();
    Cliente buscarPorDocumento(String documento);
    Cliente atualizarCliente(Cliente cliente);
    void excluirCliente(Long id);
    Cliente alterarStatus(Long id, StatusCliente status);
    
}
