package br.com.fiap.adapters.out.persistence;

import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;

import org.springframework.stereotype.Repository;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.transaction.annotation.Transactional;
import br.com.fiap.adapters.out.observability.OrderStatusTelemetry;

import br.com.fiap.domain.entities.OrdemServico;
import br.com.fiap.domain.entities.PecaOS;
import br.com.fiap.domain.entities.ServicoOS;
import br.com.fiap.domain.valueobjects.Preco;
import br.com.fiap.domain.valueobjects.StatusOS;
import br.com.fiap.ports.out.OrdemServicoRepositoryPort;

@Repository
public class OrdemServicoPersistenceAdapter implements OrdemServicoRepositoryPort {

    private final OrdemServicoJpaRepository jpaRepository;
    private final ObjectProvider<OrderStatusTelemetry> telemetry;

    public OrdemServicoPersistenceAdapter(OrdemServicoJpaRepository jpaRepository) {
        this(jpaRepository, null);
    }

    @Autowired
    public OrdemServicoPersistenceAdapter(OrdemServicoJpaRepository jpaRepository,
                                          ObjectProvider<OrderStatusTelemetry> telemetry) {
        this.jpaRepository = jpaRepository;
        this.telemetry = telemetry;
    }

    @Override
    public java.util.Optional<Long> buscarClienteIdPorId(Long id) {
        return jpaRepository.buscarClienteIdPorId(id);
    }

    @Override
    @Transactional
    public OrdemServico salvar(OrdemServico os) {
        boolean created = os.getId() == null;
        OrdemServicoJpaEntity entity = new OrdemServicoJpaEntity(
            os.getId(),
            os.getClienteId(),
            os.getVeiculoId(),
            os.getStatus().name(),
            os.getDataAbertura(),
            os.getDataPrevistaEntrega(),
            os.getDataConclusao(),
            os.getObservacoes(),
            os.getValorServicos().getValor(),
            os.getValorPecas().getValor(),
            os.getValorTotal().getValor(),
            os.getChaveAcesso(),
            os.getNotaAvaliacao(),
            os.getComentarioAvaliacao()
        );
        entity.setVersaoOrcamento(os.getVersaoOrcamento());
        entity.setDecisaoOrcamento(os.getDecisaoOrcamento());
        entity.setExcluidaEm(os.getExcluidaEm());

        List<ServicoOSJpaEntity> servicoEntities = os.getServicos().stream()
            .map(s -> new ServicoOSJpaEntity(
                null, s.getServicoId(), s.getNomeServico(), s.getQuantidade(),
                s.getPrecoUnitario().getValor(), s.getValorTotal().getValor()
            ))
            .toList();
        entity.setServicos(new ArrayList<>(servicoEntities));

        List<PecaOSJpaEntity> pecaEntities = os.getPecas().stream()
            .map(p -> new PecaOSJpaEntity(
                null, p.getPecaId(), p.getNomePeca(), p.getCodigoPeca(),
                p.getQuantidade(), p.getPrecoUnitario().getValor(), p.getValorTotal().getValor()
            ))
            .toList();
        entity.setPecas(new ArrayList<>(pecaEntities));

        OrdemServicoJpaEntity savedEntity = jpaRepository.save(entity);
        OrdemServico saved = mapearParaDominio(savedEntity);
        OrderStatusTelemetry recorder = telemetry == null ? null : telemetry.getIfAvailable();
        if (recorder != null) recorder.saved(saved, created);
        return saved;
    }

    @Override
    public Optional<OrdemServico> buscarPorId(Long id) {
        return jpaRepository.findById(id)
                .map(this::mapearParaDominio);
    }

    @Override
    public Optional<OrdemServico> buscarPorIdParaAtualizacao(Long id) {
        return jpaRepository.findByIdParaAtualizacao(id)
                .map(this::mapearParaDominio);
    }

    @Override
    public List<OrdemServico> buscarTodas() {
        return jpaRepository.findAll().stream()
                .map(this::mapearParaDominio)
                .toList();
    }

    @Override
    public List<OrdemServico> buscarPorClienteId(Long clienteId) {
        return jpaRepository.findByClienteId(clienteId).stream()
                .map(this::mapearParaDominio)
                .toList();
    }

    @Override
    public List<OrdemServico> buscarPorVeiculoId(Long veiculoId) {
        return jpaRepository.findByVeiculoId(veiculoId).stream()
                .map(this::mapearParaDominio)
                .toList();
    }

    @Override
    public List<OrdemServico> buscarPorPecaIdEStatus(Long pecaId, List<StatusOS> statusList) {
        List<String> nomes = statusList.stream().map(StatusOS::name).toList();
        return jpaRepository.findByPecas_PecaIdAndStatusIn(pecaId, nomes).stream()
                .map(this::mapearParaDominio)
                .toList();
    }

    @Override
    public List<OrdemServico> buscarPorStatus(StatusOS status) {
        return jpaRepository.findByStatus(status.name()).stream()
                .map(this::mapearParaDominio)
                .toList();
    }

    @Override
    public List<OrdemServico> buscarPorPeriodo(LocalDateTime inicio, LocalDateTime fim) {
        return jpaRepository.findByPeriodo(inicio, fim).stream()
                .map(this::mapearParaDominio)
                .toList();
    }

    private OrdemServico mapearParaDominio(OrdemServicoJpaEntity entity) {
        List<ServicoOS> servicos = entity.getServicos().stream()
            .map(s -> new ServicoOS(
                s.getServicoId(), s.getNomeServico(), s.getQuantidade(),
                new Preco(s.getPrecoUnitario()), new Preco(s.getValorTotal())
            ))
            .toList();

        List<PecaOS> pecas = entity.getPecas().stream()
            .map(p -> new PecaOS(
                p.getPecaId(), p.getNomePeca(), p.getCodigoPeca(),
                p.getQuantidade(), new Preco(p.getPrecoUnitario()), new Preco(p.getValorTotal())
            ))
            .toList();

        return new OrdemServico(
            entity.getId(),
            entity.getClienteId(),
            entity.getVeiculoId(),
            StatusOS.valueOf(entity.getStatus()),
            entity.getDataAbertura(),
            entity.getDataPrevistaEntrega(),
            entity.getDataConclusao(),
            entity.getObservacoes(),
            new Preco(entity.getValorServicos()),
            new Preco(entity.getValorPecas()),
            new Preco(entity.getValorTotal()),
            servicos,
            pecas,
            entity.getChaveAcesso(),
            entity.getNotaAvaliacao(),
            entity.getComentarioAvaliacao(),
            entity.getVersaoOrcamento() == null ? 0L : entity.getVersaoOrcamento(),
            entity.getDecisaoOrcamento(),
            entity.getExcluidaEm()
        );
    }
}
