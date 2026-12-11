package br.com.fiap.domain.entities;

import br.com.fiap.domain.valueobjects.Documento;
import br.com.fiap.domain.valueobjects.StatusCliente;

public class Cliente {
    private Long id;
    private String nome;
    private Documento documento;
    private String email;
    private String telefone;
    private StatusCliente status;

    public Cliente(Long id, String nome, String documento, String email, String telefone) {
        this(id, nome, documento, email, telefone, StatusCliente.ATIVO);
    }

    public Cliente(Long id, String nome, String documento, String email, String telefone, StatusCliente status) {
        this.id = id;
        this.nome = nome;
        this.documento = new Documento(documento);
        this.email = email;
        this.telefone = telefone;
        alterarStatus(status);
    }
    
    public void atualizarDados(String nome, String documento, String email, String telefone) {
        this.nome = nome;
        this.documento = new Documento(documento);
        this.email = email;
        this.telefone = telefone;
    }

    public void alterarStatus(StatusCliente status) {
        if (status == null) {
            throw new IllegalArgumentException("O status do cliente e obrigatorio.");
        }
        this.status = status;
    }

    public StatusCliente getStatus() { return status; }

    public Long getId() {
        return id;
    }
    public String getNome() {
        return nome;
    }
    public String getDocumento() {
        return documento.getNumero();
    }
    public String getEmail() {
        return email;
    }
    public String getTelefone() {
        return telefone;
    }
}
