package br.com.fiap.adapters.out.persistence;

import br.com.fiap.domain.valueobjects.StatusCliente;
import jakarta.persistence.Enumerated;
import jakarta.persistence.EnumType;
import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.GeneratedValue;
import jakarta.persistence.GenerationType;
import jakarta.persistence.Id;
import jakarta.persistence.Table;

@Entity
@Table(name = "clientes")
public class ClienteJpaEntity {
    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    private String nome;

    @Column(unique = true, nullable = false)
    private String documento;

    private String email;

    private String telefone;

    @Enumerated(EnumType.STRING)
    @Column(nullable = false, length = 16)
    private StatusCliente status = StatusCliente.ATIVO;

    public ClienteJpaEntity() {
    }

    public ClienteJpaEntity(Long id, String nome, String documento, String email, String telefone) {
        this(id, nome, documento, email, telefone, StatusCliente.ATIVO);
    }

    public ClienteJpaEntity(Long id, String nome, String documento, String email, String telefone, StatusCliente status) {
        this.id = id;
        this.nome = nome;
        this.documento = documento;
        this.email = email;
        this.telefone = telefone;
        this.status = status;
    }

    public StatusCliente getStatus() {return status;}

    public Long getId() {return id;}
    public String getNome() {return nome;}
    public String getDocumento() {return documento;}
    public String getEmail() {return email;}
    public String getTelefone() {return telefone;}

}
