package br.com.fiap.adapters.out.security;

import jakarta.servlet.FilterChain;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import java.io.PrintWriter;
import java.io.StringWriter;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.security.core.context.SecurityContextHolder;

import br.com.fiap.domain.entities.Usuario;
import br.com.fiap.ports.out.UsuarioRepositoryPort;
import br.com.fiap.ports.out.ClienteRepositoryPort;
import br.com.fiap.testfixture.ClientJwtFixture;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.dao.DataAccessResourceFailureException;

import java.time.Instant;
import java.util.Optional;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

@ExtendWith(MockitoExtension.class)
class SecurityFilterTest {

    @Mock
    private TokenService tokenService;

    @Mock
    private UsuarioRepositoryPort usuarioRepositoryPort;

    @Mock
    private HttpServletRequest request;

    @Mock
    private HttpServletResponse response;

    @Mock
    private FilterChain filterChain;

    @BeforeEach
    void prepararRespostaDeErro() throws Exception {
        lenient().when(response.getWriter()).thenReturn(new PrintWriter(new StringWriter()));
    }

    @AfterEach
    void limparContextoDeSeguranca() {
        SecurityContextHolder.clearContext();
    }

    @Test
    void deveAutenticarComRoleQuandoTokenEUsuarioValidos() throws Exception {
        SecurityFilter filter = new SecurityFilter(tokenService, usuarioRepositoryPort);
        when(request.getHeader("Authorization")).thenReturn("Bearer token-valido");
        when(tokenService.validarToken("token-valido")).thenReturn("admin");
        when(usuarioRepositoryPort.buscarPorUsername("admin"))
                .thenReturn(Optional.of(new Usuario(1L, "admin", "hash", "ROLE_ADMIN")));

        filter.doFilterInternal(request, response, filterChain);

        var auth = SecurityContextHolder.getContext().getAuthentication();
        assertNotNull(auth);
        assertEquals("admin", auth.getPrincipal());
        assertTrue(auth.getAuthorities().stream().anyMatch(a -> a.getAuthority().equals("ROLE_ADMIN")));
        verify(filterChain, times(1)).doFilter(request, response);
    }

    @Test
    void deveRejeitarTokenQuandoUsuarioNaoEncontrado() throws Exception {
        SecurityFilter filter = new SecurityFilter(tokenService, usuarioRepositoryPort);
        when(request.getHeader("Authorization")).thenReturn("Bearer token-valido");
        when(tokenService.validarToken("token-valido")).thenReturn("admin");
        when(usuarioRepositoryPort.buscarPorUsername("admin")).thenReturn(Optional.empty());

        filter.doFilterInternal(request, response, filterChain);

        var auth = SecurityContextHolder.getContext().getAuthentication();
        assertNull(auth);
        verify(response).setStatus(401);
        verify(filterChain, never()).doFilter(request, response);
    }

    @Test
    void naoDeveAutenticarQuandoTokenForInvalido() throws Exception {
        SecurityFilter filter = new SecurityFilter(tokenService, usuarioRepositoryPort);
        when(request.getHeader("Authorization")).thenReturn("Bearer token-invalido");
        when(tokenService.validarToken("token-invalido")).thenReturn("");

        filter.doFilterInternal(request, response, filterChain);

        assertNull(SecurityContextHolder.getContext().getAuthentication());
        verify(response).setStatus(401);
        verify(filterChain, never()).doFilter(request, response);
    }

    @Test
    void naoDeveAutenticarQuandoNaoHouverHeaderAuthorization() throws Exception {
        SecurityFilter filter = new SecurityFilter(tokenService, usuarioRepositoryPort);
        when(request.getHeader("Authorization")).thenReturn(null);

        filter.doFilterInternal(request, response, filterChain);

        assertNull(SecurityContextHolder.getContext().getAuthentication());
        verify(tokenService, never()).validarToken(any());
    }

    @Test
    void naoDeveAutenticarQuandoHeaderNaoComecaComBearer() throws Exception {
        SecurityFilter filter = new SecurityFilter(tokenService, usuarioRepositoryPort);
        when(request.getHeader("Authorization")).thenReturn("Basic algumacoisa");

        filter.doFilterInternal(request, response, filterChain);

        assertNull(SecurityContextHolder.getContext().getAuthentication());
        verify(tokenService, never()).validarToken(any());
    }

    @Test
    @SuppressWarnings("unchecked")
    void falhaAoConsultarStatusDoClienteRetorna503SemLiberarAcessoOuExporCredenciais() throws Exception {
        ClientJwtValidator validator = mock(ClientJwtValidator.class);
        ClienteRepositoryPort clientes = mock(ClienteRepositoryPort.class);
        ObjectProvider<ClientJwtValidator> validators = mock(ObjectProvider.class);
        ObjectProvider<ClienteRepositoryPort> repositories = mock(ObjectProvider.class);
        when(validators.getIfAvailable()).thenReturn(validator);
        when(repositories.getIfAvailable()).thenReturn(clientes);
        String token = ClientJwtFixture.token(42L, Instant.now());
        when(request.getHeader("Authorization")).thenReturn("Bearer " + token);
        when(tokenService.validarToken(token)).thenReturn("");
        when(validator.validate(token)).thenReturn(new ClientTokenPrincipal(42L));
        when(clientes.buscarPorId(42L)).thenThrow(new DataAccessResourceFailureException("password=fixture-secret"));
        StringWriter errorBody = new StringWriter();
        when(response.getWriter()).thenReturn(new PrintWriter(errorBody));

        new SecurityFilter(tokenService, usuarioRepositoryPort, validators, repositories)
                .doFilterInternal(request, response, filterChain);

        verify(response).setStatus(503);
        verify(filterChain, never()).doFilter(request, response);
        assertNull(SecurityContextHolder.getContext().getAuthentication());
        assertFalse(errorBody.toString().contains("fixture-secret"));
        assertFalse(errorBody.toString().contains(token));
    }
}
