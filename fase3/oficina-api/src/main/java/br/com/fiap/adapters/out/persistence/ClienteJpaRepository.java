package br.com.fiap.adapters.out.persistence;

import java.util.Optional;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;
import jakarta.persistence.LockModeType;

public interface ClienteJpaRepository extends JpaRepository<ClienteJpaEntity, Long> {
    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("SELECT c FROM ClienteJpaEntity c WHERE c.id = :id")
    Optional<ClienteJpaEntity> buscarPorIdParaAtualizacao(@Param("id") Long id);

    Optional<ClienteJpaEntity> findByDocumento(String documento);
}
