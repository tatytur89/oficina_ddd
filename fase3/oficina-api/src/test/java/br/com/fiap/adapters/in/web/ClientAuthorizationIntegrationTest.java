package br.com.fiap.adapters.in.web;

import br.com.fiap.adapters.out.security.TokenService;
import br.com.fiap.domain.entities.Cliente;
import br.com.fiap.domain.entities.OrdemServico;
import br.com.fiap.domain.entities.Servico;
import br.com.fiap.domain.entities.Veiculo;
import br.com.fiap.domain.valueobjects.Preco;
import br.com.fiap.domain.valueobjects.StatusCliente;
import br.com.fiap.domain.valueobjects.TipoServico;
import br.com.fiap.ports.out.ClienteRepositoryPort;
import br.com.fiap.ports.out.OrdemServicoRepositoryPort;
import br.com.fiap.ports.out.ServicoRepositoryPort;
import br.com.fiap.ports.out.VeiculoRepositoryPort;
import br.com.fiap.testfixture.ClientJwtFixture;
import com.jayway.jsonpath.JsonPath;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.MediaType;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.transaction.annotation.Transactional;

import java.time.Instant;
import java.net.URI;
import java.util.Set;
import java.util.UUID;
import java.util.stream.Collectors;

import static org.junit.jupiter.api.Assertions.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

@SpringBootTest(properties = {
        "app.notifications.email.enabled=false",
        "spring.datasource.url=${OFICINA_TEST_DATABASE_URL:jdbc:h2:mem:cliente-authorization;DB_CLOSE_DELAY=-1;MODE=PostgreSQL}",
        "spring.datasource.driver-class-name=${OFICINA_TEST_DATABASE_DRIVER:org.h2.Driver}",
        "spring.datasource.username=${OFICINA_TEST_DATABASE_USER:sa}",
        "spring.datasource.password=${OFICINA_TEST_DATABASE_PASSWORD:}",
        "spring.jpa.hibernate.ddl-auto=${OFICINA_TEST_DATABASE_DDL:create-drop}",
        "api.security.token.secret=segredo-dos-testes-de-autorizacao-cliente",
        "app.admin.default-user=admin-client-auth",
        "app.admin.default-password=senha-client-auth-integracao"
})
@AutoConfigureMockMvc
@Transactional
class ClientAuthorizationIntegrationTest {
    private static final ClientJwtFixture JWKS = fixture();
    @Autowired MockMvc mvc;
    @Autowired ClienteRepositoryPort clientes;
    @Autowired VeiculoRepositoryPort veiculos;
    @Autowired OrdemServicoRepositoryPort ordens;
    @Autowired ServicoRepositoryPort servicos;
    @Autowired TokenService adminTokens;
    private Long clienteA;
    private Long clienteB;
    private Long veiculoA;
    private Long veiculoB;
    private Long osA;
    private Long osB;
    private Long servico;

    private static ClientJwtFixture fixture() {
        try { return new ClientJwtFixture(); }
        catch (Exception failure) { throw new IllegalStateException(failure); }
    }

    @DynamicPropertySource
    static void clientJwtSettings(DynamicPropertyRegistry properties) {
        properties.add("app.security.client.enabled", () -> true);
        properties.add("app.security.client.issuer", () -> ClientJwtFixture.ISSUER);
        properties.add("app.security.client.jwks-uri", () -> JWKS.uri().toString());
    }

    @AfterAll
    static void closeJwks() { JWKS.close(); }

    @BeforeEach
    void seedSeparateOwners() {
        clienteA = clientes.salvar(new Cliente(null, "Cliente A", "52998224725", "a@example.com", "11999999999")).getId();
        clienteB = clientes.salvar(new Cliente(null, "Cliente B", "12345678909", "b@example.com", "11988888888")).getId();
        veiculoA = veiculos.salvar(new Veiculo(null, "Toyota", "Corolla", 2022, "ABC1D23", clienteA)).getId();
        veiculoB = veiculos.salvar(new Veiculo(null, "Honda", "Civic", 2021, "XYZ9A87", clienteB)).getId();
        osA = ordens.salvar(OrdemServico.abrir(clienteA, veiculoA, "OS de A")).getId();
        osB = ordens.salvar(OrdemServico.abrir(clienteB, veiculoB, "OS de B")).getId();
        servico = servicos.salvar(new Servico(null, "Servico " + UUID.randomUUID(), "Revisao",
                new Preco(100), TipoServico.REVISAO, 60)).getId();
    }

    private String bearer(long clientId) {
        return "Bearer " + ClientJwtFixture.token(clientId, Instant.now());
    }

    private String opening(long clientId, long vehicleId) {
        return """
                {"clienteId":%d,"veiculoId":%d,"servicos":[{"servicoId":%d,"quantidade":1}]}
                """.formatted(clientId, vehicleId, servico);
    }

    @Test
    void activeClientReadsOwnResourcesAndOpensOsWithServerResolvedPrices() throws Exception {
        String token = bearer(clienteA);
        mvc.perform(get("/api/v1/ordens-servico/" + osA).header("Authorization", token))
                .andExpect(status().isOk()).andExpect(jsonPath("$.dados.clienteId").value(clienteA));
        mvc.perform(get("/api/v1/ordens-servico/cliente/" + clienteA).header("Authorization", token))
                .andExpect(status().isOk()).andExpect(jsonPath("$.dados.length()").value(1));
        mvc.perform(get("/api/v1/veiculos/cliente/" + clienteA).header("Authorization", token))
                .andExpect(status().isOk()).andExpect(jsonPath("$.dados.length()").value(1));
        mvc.perform(get("/api/v1/servicos").header("Authorization", token)).andExpect(status().isOk());
        mvc.perform(get("/api/v1/servicos/" + servico).header("Authorization", token)).andExpect(status().isOk());
        mvc.perform(post("/api/v1/ordens-servico").header("Authorization", token)
                        .contentType(MediaType.APPLICATION_JSON).content(opening(clienteA, veiculoA)))
                .andExpect(status().isCreated()).andExpect(jsonPath("$.dados.clienteId").value(clienteA))
                .andExpect(jsonPath("$.dados.status").value("RECEBIDA"))
                .andExpect(jsonPath("$.dados.valorTotal").value(100));
    }

    @Test
    void foreignOsAndMissingOsAreIndistinguishableAndOtherClientListsAreForbidden() throws Exception {
        String token = bearer(clienteA);
        mvc.perform(get("/api/v1/ordens-servico/" + osB).header("Authorization", token))
                .andExpect(status().isNotFound());
        mvc.perform(get("/api/v1/ordens-servico/" + Long.MAX_VALUE).header("Authorization", token))
                .andExpect(status().isNotFound());
        mvc.perform(get("/api/v1/ordens-servico/cliente/" + clienteB).header("Authorization", token))
                .andExpect(status().isForbidden());
        mvc.perform(get("/api/v1/veiculos/cliente/" + clienteB).header("Authorization", token))
                .andExpect(status().isForbidden());
    }

    @Test
    void forgedIdentityHeadersCannotOverrideTheValidatedClientOrAuthenticateWithoutJwt() throws Exception {
        mvc.perform(get("/api/v1/ordens-servico/" + osB)
                        .header("Authorization", bearer(clienteA))
                        .header("X-Cliente-Id", clienteB.toString())
                        .header("X-Client-Id", clienteB.toString())
                        .header("X-User-Role", "ADMIN")
                        .header("X-Authenticated-User", "admin-client-auth"))
                .andExpect(status().isNotFound());
        mvc.perform(get("/api/v1/ordens-servico/" + osB)
                        .header("X-Cliente-Id", clienteB.toString())
                        .header("X-User-Role", "ADMIN")
                        .header("X-Authenticated-User", "admin-client-auth"))
                .andExpect(status().isForbidden());
    }

    @Test
    void percentEncodedForeignIdsCannotBypassResourceOwnership() throws Exception {
        String token = bearer(clienteA);
        for (String path : new String[] {
                "/api/v1/ordens-servico/" + percentEncoded(osB),
                "/api/v1/ordens-servico/cliente/" + percentEncoded(clienteB),
                "/api/v1/veiculos/cliente/" + percentEncoded(clienteB)
        }) {
            // URI overload preserves percent escapes; the String overload would encode '%' again.
            mvc.perform(get(URI.create(path)).header("Authorization", token))
                    .andExpect(result -> assertTrue(Set.of(400, 403, 404).contains(result.getResponse().getStatus()),
                            "Encoded IDs must be rejected or subject to the same ownership checks: " + path));
        }
    }

    private static String percentEncoded(long id) {
        return Long.toString(id).chars().mapToObj(character -> String.format("%%%02X", character))
                .collect(Collectors.joining());
    }

    @Test
    void rejectsForgedClientIdentityAndForeignOrMissingVehicleWithoutCreatingOs() throws Exception {
        String token = bearer(clienteA);
        int before = ordens.buscarTodas().size();
        mvc.perform(post("/api/v1/ordens-servico").header("Authorization", token)
                        .contentType(MediaType.APPLICATION_JSON).content(opening(clienteB, veiculoB)))
                .andExpect(status().isForbidden());
        for (long vehicleId : new long[] {veiculoB, Long.MAX_VALUE}) {
            mvc.perform(post("/api/v1/ordens-servico").header("Authorization", token)
                            .contentType(MediaType.APPLICATION_JSON).content(opening(clienteA, vehicleId)))
                    .andExpect(status().isNotFound());
        }
        assertEquals(before, ordens.buscarTodas().size());
    }

    @Test
    void clientTokenDoesNotGrantGlobalQueueMetricsStockOrAdministrativeActions() throws Exception {
        String token = bearer(clienteA);
        for (String path : new String[] {
                "/api/v1/ordens-servico", "/api/v1/ordens-servico/status/RECEBIDA",
                "/api/v1/ordens-servico/metricas/tempo-medio-execucao", "/api/v1/pecas", "/api/v1/clientes"
        }) {
            mvc.perform(get(path).header("Authorization", token)).andExpect(status().isForbidden());
        }
        mvc.perform(patch("/api/v1/clientes/" + clienteA + "/status").header("Authorization", token)
                        .contentType(MediaType.APPLICATION_JSON).content("{\"status\":\"INATIVO\"}"))
                .andExpect(status().isForbidden());
        mvc.perform(patch("/api/v1/ordens-servico/" + osA + "/status/EM_DIAGNOSTICO")
                        .header("Authorization", token)).andExpect(status().isForbidden());
    }

    @Test
    void inactiveOrMissingClientIsRejectedEvenWhenTheSignedTokenHasNotExpired() throws Exception {
        String token = bearer(clienteA);
        mvc.perform(get("/api/v1/ordens-servico/" + osA).header("Authorization", token))
                .andExpect(status().isOk());
        Cliente inactive = clientes.buscarPorId(clienteA).orElseThrow();
        inactive.alterarStatus(StatusCliente.INATIVO);
        clientes.salvar(inactive);
        mvc.perform(get("/api/v1/ordens-servico/" + osA).header("Authorization", token))
                .andExpect(status().isUnauthorized());
        mvc.perform(get("/api/v1/ordens-servico/" + osA).header("Authorization", bearer(Long.MAX_VALUE)))
                .andExpect(status().isUnauthorized());
    }

    @Test
    void administrativeLoginAndGlobalAccessRemainValidButUnknownAdminSubjectIsRejected() throws Exception {
        String login = mvc.perform(post("/api/v1/auth/login").contentType(MediaType.APPLICATION_JSON)
                        .content("{\"usuario\":\"admin-client-auth\",\"senha\":\"senha-client-auth-integracao\"}"))
                .andExpect(status().isOk()).andReturn().getResponse().getContentAsString();
        String admin = "Bearer " + JsonPath.read(login, "$.dados.token");
        for (String path : new String[] {"/api/v1/ordens-servico", "/api/v1/pecas",
                "/api/v1/ordens-servico/metricas/tempo-medio-execucao"}) {
            mvc.perform(get(path).header("Authorization", admin)).andExpect(status().isOk());
        }
        int requestsBefore = JWKS.requests.get();
        String unknown = "Bearer " + adminTokens.gerarToken("not-a-real-admin");
        mvc.perform(get("/api/v1/ordens-servico").header("Authorization", unknown))
                .andExpect(status().isUnauthorized());
        assertEquals(requestsBefore, JWKS.requests.get(), "Unknown administrative subjects must not trigger JWKS fallback");
    }
}
