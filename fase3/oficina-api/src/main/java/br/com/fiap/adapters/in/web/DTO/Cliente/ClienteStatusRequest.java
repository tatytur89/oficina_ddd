package br.com.fiap.adapters.in.web.DTO.Cliente;

import br.com.fiap.domain.valueobjects.StatusCliente;
import io.swagger.v3.oas.annotations.media.Schema;
import jakarta.validation.constraints.NotNull;

public record ClienteStatusRequest(
        @NotNull(message = "O status do cliente e obrigatorio")
        @Schema(example = "INATIVO") StatusCliente status
) {}
