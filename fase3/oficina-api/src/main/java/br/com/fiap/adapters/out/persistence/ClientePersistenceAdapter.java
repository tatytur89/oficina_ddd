package br.com.fiap.adapters.out.persistence;

import java.util.List;
import java.util.Optional;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Repository;

import br.com.fiap.domain.entities.Cliente;
import br.com.fiap.ports.out.ClienteRepositoryPort;

@Repository
public class ClientePersistenceAdapter implements ClienteRepositoryPort {

    private static final Logger log = LoggerFactory.getLogger(ClientePersistenceAdapter.class);

    private final ClienteJpaRepository jpaRepository;
    public ClientePersistenceAdapter(ClienteJpaRepository jpaRepository) {
        this.jpaRepository = jpaRepository;
    }

    @Override
    public Cliente salvar(Cliente cliente) {
       // Mapeia do Domínio para JPA
        ClienteJpaEntity entity = new ClienteJpaEntity(
            cliente.getId(),
            cliente.getNome(),
            cliente.getDocumento(),
            cliente.getEmail(),
            cliente.getTelefone(),
            cliente.getStatus()
        );

        ClienteJpaEntity savedEntity = jpaRepository.save(entity);
        
        return new Cliente(
            savedEntity.getId(),
            savedEntity.getNome(),
            savedEntity.getDocumento(),
            savedEntity.getEmail(),
            savedEntity.getTelefone(),
            savedEntity.getStatus()
        );
    }

    @Override
    public List<Cliente> buscarTodos() {
        return jpaRepository.findAll().stream()
                .map(this::mapearParaDominioSeguro)
                .flatMap(Optional::stream)
                .toList();
    }

    private Optional<Cliente> mapearParaDominioSeguro(ClienteJpaEntity entity) {
        try {
            return Optional.of(mapearParaDominio(entity));
        } catch (IllegalArgumentException ex) {
            log.warn("Cliente com ID {} possui dados inválidos e foi ignorado na listagem: {}", entity.getId(), ex.getMessage());
            return Optional.empty();
        }
    }
    
    @Override
    public Optional<Cliente> buscarPorId(Long id) {
    	return jpaRepository.findById(id).map(this::mapearParaDominio);
    }
    
    @Override
    public Optional<Cliente> buscarPorIdParaAtualizacao(Long id) {
        return jpaRepository.buscarPorIdParaAtualizacao(id).map(this::mapearParaDominio);
    }

    @Override
    public Optional<Cliente> buscarPorDocumento(String documento) {
        return jpaRepository.findByDocumento(documento)
                .map(this::mapearParaDominio);
    }

    // Método auxiliar para evitar duplicação de mapeamento
    private Cliente mapearParaDominio(ClienteJpaEntity entity) {
        return new Cliente(
            entity.getId(),
            entity.getNome(),
            entity.getDocumento(),
            entity.getEmail(),
            entity.getTelefone(),
            entity.getStatus()
        );
    }

	@Override
    public void excluirPorId(Long id) {
		jpaRepository.deleteById(id);
		
	}
}

