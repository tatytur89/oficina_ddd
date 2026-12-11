-- Evolucao aditiva do cadastro para autenticacao de clientes na Fase 3.
-- O runner controla a transacao e o historico; nao adicionar COMMIT.
ALTER TABLE public.clientes
    ADD COLUMN status VARCHAR(16) NOT NULL DEFAULT 'ATIVO',
    ADD CONSTRAINT ck_clientes_status
        CHECK (status IN ('ATIVO', 'INATIVO'));

-- Interface SQL versionada: inativos continuam visiveis para a Function
-- decidir a autenticacao; documentos CNPJ nao fazem parte deste contrato.
CREATE VIEW public.auth_clientes_v1 (cliente_id, cpf, status) AS
    SELECT id, documento, status
      FROM public.clientes
     WHERE documento ~ '^[0-9]{11}$';

-- Nao presumir que default privileges do ambiente sejam restritivos.
-- O usuario tecnico e seu GRANT SELECT serao gerenciados pela infra Banco.
REVOKE ALL ON public.auth_clientes_v1 FROM PUBLIC;
