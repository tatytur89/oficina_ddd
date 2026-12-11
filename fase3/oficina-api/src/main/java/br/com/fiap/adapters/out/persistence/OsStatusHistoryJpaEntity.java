package br.com.fiap.adapters.out.persistence;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.GeneratedValue;
import jakarta.persistence.GenerationType;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import java.time.Instant;

/** Mapping also allows disposable Hibernate test schemas to include the history. */
@Entity
@Table(name = "historico_status_os")
public class OsStatusHistoryJpaEntity {
    @Id @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;
    @Column(name = "ordem_servico_id", nullable = false)
    private Long ordemServicoId;
    @Column(nullable = false, length = 32)
    private String status;
    @Column(nullable = false)
    private Instant inicio;
    private Instant fim;
    @Column(name = "inicio_conhecido", nullable = false)
    private boolean inicioConhecido;

    protected OsStatusHistoryJpaEntity() { }
}
