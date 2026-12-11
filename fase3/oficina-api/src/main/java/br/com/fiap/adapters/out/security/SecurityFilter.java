package br.com.fiap.adapters.out.security;

import br.com.fiap.domain.valueobjects.StatusCliente;
import br.com.fiap.ports.out.ClienteRepositoryPort;
import br.com.fiap.ports.out.UsuarioRepositoryPort;
import com.auth0.jwt.JWT;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.util.List;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

@Component
public class SecurityFilter extends OncePerRequestFilter {
    private final TokenService tokens;
    private final UsuarioRepositoryPort usuarios;
    private final ObjectProvider<ClientJwtValidator> clientValidator;
    private final ObjectProvider<ClienteRepositoryPort> clientes;

    @Autowired
    public SecurityFilter(TokenService tokens, UsuarioRepositoryPort usuarios,
                          ObjectProvider<ClientJwtValidator> clientValidator,
                          ObjectProvider<ClienteRepositoryPort> clientes) {
        this.tokens = tokens;
        this.usuarios = usuarios;
        this.clientValidator = clientValidator;
        this.clientes = clientes;
    }

    /** Compatibility for isolated administrator-filter tests. Client auth remains fail-closed. */
    public SecurityFilter(TokenService tokens, UsuarioRepositoryPort usuarios) {
        this(tokens, usuarios, null, null);
    }

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response,
                                    FilterChain chain) throws ServletException, IOException {
        String authorization = request.getHeader("Authorization");
        if (authorization == null) {
            chain.doFilter(request, response);
            return;
        }
        if (!authorization.startsWith("Bearer ") || authorization.length() > 8200) {
            reject(response, 401);
            return;
        }
        String token = authorization.substring(7);
        try {
            String subject = tokens.validarToken(token);
            if (subject != null && !subject.isBlank()) {
                var user = usuarios.buscarPorUsername(subject);
                if (user.isEmpty() || user.get().getRole() == null || user.get().getRole().isBlank()) {
                    reject(response, 401);
                    return;
                }
                var authentication = new UsernamePasswordAuthenticationToken(subject, null,
                        List.of(new SimpleGrantedAuthority(user.get().getRole())));
                SecurityContextHolder.getContext().setAuthentication(authentication);
            } else {
                var decoded = JWT.decode(token);
                if (!"RS256".equals(decoded.getAlgorithm())) {
                    reject(response, 401);
                    return;
                }
                var validator = clientValidator == null ? null : clientValidator.getIfAvailable();
                var repository = clientes == null ? null : clientes.getIfAvailable();
                if (validator == null || repository == null) {
                    reject(response, 401);
                    return;
                }
                ClientTokenPrincipal principal = validator.validate(token);
                var cliente = repository.buscarPorId(principal.clienteId());
                if (cliente.isEmpty() || cliente.get().getStatus() != StatusCliente.ATIVO) {
                    reject(response, 401);
                    return;
                }
                var authentication = new UsernamePasswordAuthenticationToken(principal, null,
                        List.of(new SimpleGrantedAuthority("ROLE_CLIENTE")));
                SecurityContextHolder.getContext().setAuthentication(authentication);
            }
        } catch (ClientTokenException failure) {
            reject(response, failure.status());
            return;
        } catch (com.auth0.jwt.exceptions.JWTDecodeException failure) {
            reject(response, 401);
            return;
        } catch (RuntimeException dependencyFailure) {
            reject(response, 503);
            return;
        }
        chain.doFilter(request, response);
    }

    private static void reject(HttpServletResponse response, int status) throws IOException {
        SecurityContextHolder.clearContext();
        response.setStatus(status);
        response.setContentType("application/json");
        response.setCharacterEncoding("UTF-8");
        response.setHeader("Cache-Control", "no-store");
        response.getWriter().write(status == 503
                ? "{\"status\":\"error\",\"message\":\"Servico de autenticacao indisponivel.\",\"dados\":null}"
                : "{\"status\":\"error\",\"message\":\"Autenticacao invalida.\",\"dados\":null}");
    }
}
