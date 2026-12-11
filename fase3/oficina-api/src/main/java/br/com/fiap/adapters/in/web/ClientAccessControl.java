package br.com.fiap.adapters.in.web;

import br.com.fiap.adapters.in.web.DTO.Dados.Response;
import br.com.fiap.adapters.in.web.DTO.OrdemServico.OrdemServicoCreateRequest;
import br.com.fiap.adapters.out.security.ClientTokenPrincipal;
import br.com.fiap.ports.out.OrdemServicoRepositoryPort;
import br.com.fiap.ports.out.VeiculoRepositoryPort;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.lang.reflect.Type;
import java.util.Map;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.core.MethodParameter;
import org.springframework.http.HttpInputMessage;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageConverter;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.web.bind.annotation.ControllerAdvice;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.servlet.HandlerInterceptor;
import org.springframework.web.servlet.HandlerMapping;
import org.springframework.web.servlet.config.annotation.InterceptorRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;
import org.springframework.web.servlet.mvc.method.annotation.RequestBodyAdviceAdapter;

/** Web-boundary ownership checks, shared by native HTTP and gateway entry. */
@ControllerAdvice
public final class ClientAccessControl extends RequestBodyAdviceAdapter implements WebMvcConfigurer, HandlerInterceptor {
    private final ObjectProvider<OrdemServicoRepositoryPort> ordens;
    private final ObjectProvider<VeiculoRepositoryPort> veiculos;

    public ClientAccessControl(ObjectProvider<OrdemServicoRepositoryPort> ordens,
                               ObjectProvider<VeiculoRepositoryPort> veiculos) {
        this.ordens = ordens;
        this.veiculos = veiculos;
    }

    @Override public void addInterceptors(InterceptorRegistry registry) { registry.addInterceptor(this); }

    @Override
    public boolean preHandle(HttpServletRequest request, HttpServletResponse response, Object handler) {
        ClientTokenPrincipal client = currentClient();
        if (client == null || !"GET".equals(request.getMethod())) return true;
        String path = String.valueOf(request.getAttribute(HandlerMapping.BEST_MATCHING_PATTERN_ATTRIBUTE));
        Object variablesAttribute = request.getAttribute(HandlerMapping.URI_TEMPLATE_VARIABLES_ATTRIBUTE);
        Map<?, ?> variables = variablesAttribute instanceof Map<?, ?> values ? values : Map.of();
        try {
            if (path.equals("/api/v1/ordens-servico/{id}")) {
                Long id = Long.valueOf(String.valueOf(variables.get("id")));
                var repository = ordens.getIfAvailable();
                if (repository == null) throw new AccessFailure(503);
                if (!repository.buscarClienteIdPorId(id).filter(owner -> owner == client.clienteId()).isPresent()) {
                    throw new AccessFailure(404);
                }
            } else if (path.equals("/api/v1/ordens-servico/cliente/{clienteId}")
                    || path.equals("/api/v1/veiculos/cliente/{clienteId}")) {
                long id = Long.parseLong(String.valueOf(variables.get("clienteId")));
                if (id != client.clienteId()) throw new AccessFailure(403);
            }
        } catch (AccessFailure denied) {
            throw denied;
        } catch (NumberFormatException invalidId) {
            throw new AccessFailure(404);
        } catch (RuntimeException unavailable) {
            throw new AccessFailure(503);
        }
        return true;
    }

    @Override
    public boolean supports(MethodParameter parameter, Type targetType,
                            Class<? extends HttpMessageConverter<?>> converterType) {
        return targetType == OrdemServicoCreateRequest.class;
    }

    @Override
    public Object afterBodyRead(Object body, HttpInputMessage input, MethodParameter parameter, Type targetType,
                                Class<? extends HttpMessageConverter<?>> converterType) {
        ClientTokenPrincipal client = currentClient();
        if (client == null || !(body instanceof OrdemServicoCreateRequest request)) return body;
        if (request.clienteId() == null || request.veiculoId() == null
                || request.clienteId() <= 0 || request.veiculoId() <= 0) return body;
        if (request.clienteId() != client.clienteId()) throw new AccessFailure(403);
        try {
            var repository = veiculos.getIfAvailable();
            if (repository == null) throw new AccessFailure(503);
            if (!repository.buscarPorId(request.veiculoId())
                    .filter(vehicle -> vehicle.getClienteId() == client.clienteId()).isPresent()) {
                throw new AccessFailure(404);
            }
        } catch (AccessFailure denied) {
            throw denied;
        } catch (RuntimeException unavailable) {
            throw new AccessFailure(503);
        }
        return body;
    }

    private static ClientTokenPrincipal currentClient() {
        var authentication = SecurityContextHolder.getContext().getAuthentication();
        if (authentication == null) return null;
        boolean isClient = authentication.getAuthorities().stream().anyMatch(a -> "ROLE_CLIENTE".equals(a.getAuthority()));
        if (!isClient) return null;
        if (!(authentication.getPrincipal() instanceof ClientTokenPrincipal client)) throw new AccessFailure(401);
        return client;
    }

    @ExceptionHandler(AccessFailure.class)
    public ResponseEntity<Response<Void>> handleAccessFailure(AccessFailure failure) {
        String message = switch (failure.status) {
            case 401 -> "Autenticacao invalida.";
            case 403 -> "Acesso nao permitido.";
            case 404 -> "Recurso nao encontrado.";
            default -> "Servico temporariamente indisponivel.";
        };
        return ResponseEntity.status(failure.status).body(new Response<>("error", message, null));
    }

    private static final class AccessFailure extends RuntimeException {
        private final int status;
        private AccessFailure(int status) { this.status = status; }
    }
}
