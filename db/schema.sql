CREATE TABLE IF NOT EXISTS locais (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL UNIQUE,
    taxa_cartao_padrao REAL NOT NULL DEFAULT 3.0,
    ativo INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS produtos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL UNIQUE,
    custo_padrao REAL NOT NULL DEFAULT 0.0,
    venda_padrao REAL NOT NULL DEFAULT 0.0,
    ativo INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS fechamentos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    local_id INTEGER NOT NULL REFERENCES locais(id),
    data_inicio TEXT NOT NULL,
    data_fim TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'rascunho' CHECK(status IN ('rascunho', 'fechado')),
    taxa_cartao_pct REAL NOT NULL DEFAULT 3.0,
    entrada_cartao REAL NOT NULL DEFAULT 0.0,
    entrada_dinheiro REAL NOT NULL DEFAULT 0.0,
    entrada_dinheiro_contado REAL NOT NULL DEFAULT 0.0,
    entrada_pix REAL NOT NULL DEFAULT 0.0,
    entrada_acertos REAL NOT NULL DEFAULT 0.0,
    desp_embalagem REAL NOT NULL DEFAULT 0.0,
    desp_almoco REAL NOT NULL DEFAULT 0.0,
    desp_outros REAL NOT NULL DEFAULT 0.0,
    comb_qtd REAL NOT NULL DEFAULT 0.0,
    comb_valor_unit REAL NOT NULL DEFAULT 100.0,
    gelo_qtd REAL NOT NULL DEFAULT 0.0,
    gelo_valor_unit REAL NOT NULL DEFAULT 9.0,
    observacoes TEXT NOT NULL DEFAULT '',
    criado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    atualizado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS fechamento_itens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fechamento_id INTEGER NOT NULL REFERENCES fechamentos(id) ON DELETE CASCADE,
    produto_id INTEGER NOT NULL REFERENCES produtos(id),
    ida_kg REAL NOT NULL DEFAULT 0.0,
    volta_kg REAL NOT NULL DEFAULT 0.0,
    custo_unit REAL NOT NULL DEFAULT 0.0,
    venda_unit REAL NOT NULL DEFAULT 0.0,
    UNIQUE(fechamento_id, produto_id)
);

CREATE TABLE IF NOT EXISTS fechamento_mao_de_obra (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fechamento_id INTEGER NOT NULL REFERENCES fechamentos(id) ON DELETE CASCADE,
    nome_pessoa TEXT NOT NULL,
    quantidade INTEGER NOT NULL DEFAULT 1,
    valor REAL NOT NULL DEFAULT 150.0
);

CREATE TABLE IF NOT EXISTS fechamento_reparticoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fechamento_id INTEGER NOT NULL REFERENCES fechamentos(id) ON DELETE CASCADE,
    destino TEXT NOT NULL,
    percentual REAL NOT NULL DEFAULT 0.0
);

CREATE TABLE IF NOT EXISTS fechamento_deducoes_dinheiro (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fechamento_id INTEGER NOT NULL REFERENCES fechamentos(id) ON DELETE CASCADE,
    tipo TEXT NOT NULL DEFAULT 'outros' CHECK(tipo IN ('troco_ida', 'recebimento_anterior', 'devolucao', 'outros')),
    descricao TEXT NOT NULL DEFAULT '',
    valor REAL NOT NULL DEFAULT 0.0
);

CREATE TABLE IF NOT EXISTS fechamento_saidas_dinheiro (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fechamento_id INTEGER NOT NULL REFERENCES fechamentos(id) ON DELETE CASCADE,
    descricao TEXT NOT NULL DEFAULT '',
    valor REAL NOT NULL DEFAULT 0.0
);

INSERT OR IGNORE INTO locais (nome, taxa_cartao_padrao) VALUES
    ('Box Jacaraípe', 3.0),
    ('Jardim da Penha', 3.0),
    ('Praia do Canto', 3.0);

INSERT OR IGNORE INTO produtos (nome, custo_padrao, venda_padrao) VALUES
    ('Anchova', 0.0, 0.0),
    ('Badejo', 48.0, 69.0),
    ('Budião', 0.0, 0.0),
    ('Cação', 28.0, 45.0),
    ('Cação Machote', 50.0, 70.0),
    ('Camarão Cinza Grande', 74.0, 95.0),
    ('Camarão Cinza M. Limpo', 0.0, 0.0),
    ('Camarão Cinza M. Limpo Com Tripa', 0.0, 0.0),
    ('Camarão Cinza G. S/ Cabeça', 0.0, 0.0),
    ('Camarão Cinza Médio', 30.0, 55.0),
    ('Camarão Especial', 35.0, 65.0),
    ('Camarão Maluco', 35.0, 55.0),
    ('Camarão Especial Congelado', 42.0, 65.0),
    ('Camarão Maluco Congelado', 0.0, 0.0),
    ('Camarão Rosa Congelado', 0.0, 0.0),
    ('Camarão Rosa M. Limpo', 0.0, 0.0),
    ('Camarão Rosa M. Sereia', 0.0, 0.0),
    ('Camarão Rosa Médio', 0.0, 0.0),
    ('Camarão Rosa Pistola', 0.0, 0.0),
    ('Laguna', 0.0, 0.0),
    ('Cauda de Lagosta', 105.0, 129.0),
    ('Cioba/Ariocó', 38.0, 55.0),
    ('Corvina', 12.0, 25.0),
    ('Dentão', 35.0, 49.0),
    ('Dourado em Postas', 23.0, 38.0),
    ('Farinha Para Empanar', 7.0, 20.0),
    ('Filé de Budião', 0.0, 0.0),
    ('Filé de Linguado', 27.5, 45.0),
    ('Filé de Tilápia (500g)', 0.0, 0.0),
    ('Garoupa', 38.0, 55.0),
    ('Salmão', 56.0, 80.0),
    ('Ova', 0.0, 0.0),
    ('Palombeta', 19.0, 35.0),
    ('Papaterra', 0.0, 0.0),
    ('Peroá Preta', 16.0, 28.0),
    ('Pescada', 35.0, 55.0),
    ('Pescadinha', 18.0, 29.0),
    ('Polvo Grande', 42.0, 65.0),
    ('Robalo', 48.0, 69.0),
    ('Dorminhoco', 0.0, 0.0),
    ('Sardinha', 8.0, 20.0),
    ('Siri Desfiado (Band. 500g)', 15.0, 30.0),
    ('Sururu', 0.0, 0.0),
    ('Tilápia', 14.5, 24.0),
    ('Dourado', 0.0, 0.0),
    ('Merlo', 35.0, 55.0);