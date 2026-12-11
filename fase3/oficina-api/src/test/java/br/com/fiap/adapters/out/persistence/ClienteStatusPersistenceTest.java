package br.com.fiap.adapters.out.persistence;

import br.com.fiap.domain.entities.Cliente;
import br.com.fiap.domain.valueobjects.StatusCliente;
import jakarta.persistence.EntityManager;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.data.jpa.test.autoconfigure.DataJpaTest;
import org.springframework.context.annotation.Import;

import static org.junit.jupiter.api.Assertions.*;

@DataJpaTest
@Import(ClientePersistenceAdapter.class)
class ClienteStatusPersistenceTest {
    @Autowired ClientePersistenceAdapter clientes;
    @Autowired EntityManager entityManager;

    @Test
    void inativacaoEReativacaoSobrevivemAoRecarregamento() {
        Cliente cliente = clientes.salvar(new Cliente(null, "Cliente persistido", "12345678909",
                "persistido@example.com", "11999999999"));
        assertEquals(StatusCliente.ATIVO, cliente.getStatus());
        cliente.alterarStatus(StatusCliente.INATIVO);
        clientes.salvar(cliente);
        entityManager.flush();
        entityManager.clear();
        Cliente inativo = clientes.buscarPorIdParaAtualizacao(cliente.getId()).orElseThrow();
        assertEquals(StatusCliente.INATIVO, inativo.getStatus());
        inativo.alterarStatus(StatusCliente.ATIVO);
        clientes.salvar(inativo);
        entityManager.flush();
        entityManager.clear();
        assertEquals(StatusCliente.ATIVO, clientes.buscarPorId(cliente.getId()).orElseThrow().getStatus());
    }
}
