package br.com.fiap.adapters.out.persistence;

import br.com.fiap.domain.entities.OrdemServico;
import br.com.fiap.domain.valueobjects.StatusOS;
import br.com.fiap.ports.out.OrdemServicoRepositoryPort;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.transaction.support.TransactionTemplate;

import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.*;

@SpringBootTest(properties = {
        "app.notifications.email.enabled=false",
        "spring.datasource.url=${OFICINA_TEST_DATABASE_URL:jdbc:h2:mem:os-status-history;DB_CLOSE_DELAY=-1;MODE=PostgreSQL}",
        "spring.datasource.driver-class-name=${OFICINA_TEST_DATABASE_DRIVER:org.h2.Driver}",
        "spring.datasource.username=${OFICINA_TEST_DATABASE_USER:sa}",
        "spring.datasource.password=${OFICINA_TEST_DATABASE_PASSWORD:}",
        "spring.jpa.hibernate.ddl-auto=${OFICINA_TEST_DATABASE_DDL:create-drop}",
        "api.security.token.secret=segredo-exclusivo-dos-testes-historico-status",
        "app.admin.default-user=admin-status-history",
        "app.admin.default-password=senha-status-history-integracao"
})
class OsStatusHistoryIntegrationTest {
    @Autowired OrdemServicoRepositoryPort ordens;
    @Autowired TransactionTemplate tx;
    @Autowired JdbcTemplate jdbc;

    private Long abrir() {
        return tx.execute(status -> ordens.salvar(OrdemServico.abrir(1L, 2L, "Status history test")).getId());
    }

    private List<Map<String, Object>> historico(Long id) {
        return jdbc.queryForList("""
                SELECT status, inicio, fim, inicio_conhecido FROM historico_status_os
                WHERE ordem_servico_id = ? ORDER BY id
                """, id);
    }

    @Test
    void aberturaConfirmadaCriaUmIntervaloAbertoComInicioConhecido() {
        Long id = abrir();
        List<Map<String, Object>> rows = historico(id);
        assertEquals(1, rows.size());
        assertEquals("RECEBIDA", rows.get(0).get("status"));
        assertNotNull(rows.get(0).get("inicio"));
        assertNull(rows.get(0).get("fim"));
        assertEquals(Boolean.TRUE, rows.get(0).get("inicio_conhecido"));
    }

    @Test
    void transicaoFechaIntervaloAnteriorERegravacaoSemMudancaNaoDuplicaHistorico() {
        Long id = abrir();
        tx.executeWithoutResult(status -> {
            OrdemServico os = ordens.buscarPorIdParaAtualizacao(id).orElseThrow();
            os.transicionarPara(StatusOS.EM_DIAGNOSTICO);
            ordens.salvar(os);
        });
        tx.executeWithoutResult(status -> ordens.salvar(ordens.buscarPorIdParaAtualizacao(id).orElseThrow()));

        List<Map<String, Object>> rows = historico(id);
        assertEquals(2, rows.size());
        assertEquals("RECEBIDA", rows.get(0).get("status"));
        assertNotNull(rows.get(0).get("fim"));
        assertEquals("EM_DIAGNOSTICO", rows.get(1).get("status"));
        assertEquals(rows.get(0).get("fim"), rows.get(1).get("inicio"));
        assertNull(rows.get(1).get("fim"));
        assertEquals(Boolean.TRUE, rows.get(1).get("inicio_conhecido"));
    }

    @Test
    void rollbackDaTransicaoPreservaStatusEIntervaloAnteriorAberto() {
        Long id = abrir();
        tx.executeWithoutResult(status -> {
            OrdemServico os = ordens.buscarPorIdParaAtualizacao(id).orElseThrow();
            os.transicionarPara(StatusOS.EM_DIAGNOSTICO);
            ordens.salvar(os);
            status.setRollbackOnly();
        });

        assertEquals(StatusOS.RECEBIDA, tx.execute(status -> ordens.buscarPorId(id).orElseThrow().getStatus()));
        List<Map<String, Object>> rows = historico(id);
        assertEquals(1, rows.size());
        assertEquals("RECEBIDA", rows.get(0).get("status"));
        assertNull(rows.get(0).get("fim"));
    }

    @Test
    void rollbackDaAberturaNaoDeixaOsOuHistoricoOrfaos() {
        Long id = tx.execute(status -> {
            Long created = ordens.salvar(OrdemServico.abrir(1L, 2L, "Rolled back history")).getId();
            status.setRollbackOnly();
            return created;
        });

        assertNotNull(id);
        assertEquals(0, jdbc.queryForObject("SELECT count(*) FROM ordens_servico WHERE id = ?", Integer.class, id));
        assertTrue(historico(id).isEmpty());
    }
}
