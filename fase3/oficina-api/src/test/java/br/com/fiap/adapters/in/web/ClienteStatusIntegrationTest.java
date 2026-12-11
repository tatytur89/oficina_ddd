package br.com.fiap.adapters.in.web;

import br.com.fiap.adapters.out.security.TokenService;
import br.com.fiap.domain.entities.Cliente;
import br.com.fiap.domain.entities.Usuario;
import br.com.fiap.domain.valueobjects.StatusCliente;
import br.com.fiap.ports.out.ClienteRepositoryPort;
import br.com.fiap.ports.out.UsuarioRepositoryPort;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.transaction.annotation.Transactional;

import static org.junit.jupiter.api.Assertions.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

@SpringBootTest(properties = {
        "app.notifications.email.enabled=false",
        "spring.datasource.url=${OFICINA_TEST_DATABASE_URL:jdbc:h2:mem:cliente-status-integracao;DB_CLOSE_DELAY=-1;MODE=PostgreSQL}",
        "spring.datasource.driver-class-name=${OFICINA_TEST_DATABASE_DRIVER:org.h2.Driver}",
        "spring.datasource.username=${OFICINA_TEST_DATABASE_USER:sa}",
        "spring.datasource.password=${OFICINA_TEST_DATABASE_PASSWORD:}",
        "spring.jpa.hibernate.ddl-auto=${OFICINA_TEST_DATABASE_DDL:create-drop}",
        "api.security.token.secret=segredo-exclusivo-dos-testes-de-status-cliente",
        "app.admin.default-user=admin-status", "app.admin.default-password=senha-status-integracao"
})
@AutoConfigureMockMvc
@Transactional
class ClienteStatusIntegrationTest {
    @Autowired MockMvc mvc;
    @Autowired ClienteRepositoryPort clientes;
    @Autowired UsuarioRepositoryPort usuarios;
    @Autowired TokenService tokens;
    private Long clienteId;

    @BeforeEach
    void cadastrarCliente() {
        clienteId = clientes.salvar(new Cliente(null, "Cliente status", "12345678909", "status@example.com",
                "11999999999")).getId();
    }

    private String admin() { return "Bearer " + tokens.gerarToken("admin-status"); }
    private String caminho() { return "/api/v1/clientes/" + clienteId + "/status"; }

    @Test
    void acessoAnonimoNaoPodeAlterarStatus() throws Exception {
        mvc.perform(patch(caminho()).contentType(MediaType.APPLICATION_JSON).content("{\"status\":\"INATIVO\"}"))
                .andExpect(status().isForbidden());
        assertEquals(StatusCliente.ATIVO, clientes.buscarPorId(clienteId).orElseThrow().getStatus());
    }

    @Test
    void usuarioAutenticadoSemPerfilAdminNaoPodeAlterarStatus() throws Exception {
        usuarios.salvar(new Usuario(null, "usuario-status", "hash-nao-utilizado", "ROLE_USER"));
        String token = "Bearer " + tokens.gerarToken("usuario-status");
        mvc.perform(patch(caminho()).header("Authorization", token)
                        .contentType(MediaType.APPLICATION_JSON).content("{\"status\":\"INATIVO\"}"))
                .andExpect(status().isForbidden());
        assertEquals(StatusCliente.ATIVO, clientes.buscarPorId(clienteId).orElseThrow().getStatus());
    }

    @Test
    void adminPodeInativarRepetirEReativarCliente() throws Exception {
        for (String novoStatus : new String[] {"INATIVO", "INATIVO", "ATIVO"}) {
            mvc.perform(patch(caminho()).header("Authorization", admin()).contentType(MediaType.APPLICATION_JSON)
                            .content("{\"status\":\"" + novoStatus + "\"}"))
                    .andExpect(status().isOk())
                    .andExpect(jsonPath("$.dados.id").value(clienteId))
                    .andExpect(jsonPath("$.dados.status").value(novoStatus));
            assertEquals(StatusCliente.valueOf(novoStatus), clientes.buscarPorId(clienteId).orElseThrow().getStatus());
        }
    }

    @Test
    void putDeMetadadosNaoReativaClienteEConsultasExibemStatus() throws Exception {
        mvc.perform(patch(caminho()).header("Authorization", admin()).contentType(MediaType.APPLICATION_JSON)
                        .content("{\"status\":\"INATIVO\"}"))
                .andExpect(status().isOk());
        mvc.perform(put("/api/v1/clientes/" + clienteId).header("Authorization", admin())
                        .contentType(MediaType.APPLICATION_JSON).content("""
                                {"nome":"Cliente atualizado","documento":"12345678909",
                                 "email":"atualizado@example.com","telefone":"11988888888"}
                                """))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.dados.nome").value("Cliente atualizado"))
                .andExpect(jsonPath("$.dados.status").value("INATIVO"));
        mvc.perform(get("/api/v1/clientes").header("Authorization", admin()))
                .andExpect(status().isOk()).andExpect(jsonPath("$.dados[0].status").value("INATIVO"));
        mvc.perform(get("/api/v1/clientes/documento").param("documento", "12345678909")
                        .header("Authorization", admin()))
                .andExpect(status().isOk()).andExpect(jsonPath("$.dados.status").value("INATIVO"));
        assertEquals(StatusCliente.INATIVO, clientes.buscarPorId(clienteId).orElseThrow().getStatus());
    }

    @ParameterizedTest
    @ValueSource(strings = {"{}", "{\"status\":null}", "{\"status\":\"CANCELADO\"}", "{\"status\":\"\"}"})
    void corpoInvalidoRetorna400SemAlterarStatus(String json) throws Exception {
        mvc.perform(patch(caminho()).header("Authorization", admin()).contentType(MediaType.APPLICATION_JSON)
                        .content(json))
                .andExpect(status().isBadRequest());
        assertEquals(StatusCliente.ATIVO, clientes.buscarPorId(clienteId).orElseThrow().getStatus());
    }

    @Test
    void clienteInexistenteRetorna404() throws Exception {
        mvc.perform(patch("/api/v1/clientes/" + Long.MAX_VALUE + "/status").header("Authorization", admin())
                        .contentType(MediaType.APPLICATION_JSON).content("{\"status\":\"INATIVO\"}"))
                .andExpect(status().isNotFound());
    }
}
