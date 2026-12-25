# Banca da Família — Sistema de Fechamento

Sistema local em **Streamlit + Plotly + SQLite** para consolidar os fechamentos de:
- **Box Jacaraípe**
- **Jardim da Penha**
- **Praia do Canto**

## Funcionalidades
- Entrada rápida espelhando a folha de balança (aceita expressões como `23.1+34`, oculta itens zerados, `+ item rápido` como `MERLO`).
- Pré-preenchimento de custo e venda com base no **último fechamento do mesmo local** (editável).
- Despesas estruturadas: Mão de obra (com nomes), Combustível (`qtd * valor`), Gelo (`qtd * valor`), Embalagem, Almoço/café, Outros e **Taxa de Cartão (%)**.
- Caixa real (Cartão, Dinheiro, Pix, Acertos) com **Diferença de Caixa**, **Lucro Aparente**, **Lucro Real** e **Capital Empatado (Volta)** informativo.
- Repartição da sociedade configurável (em `%`, com aviso se não fechar `100%`).
- Exportação **A4 Paisagem em 1 folha** (HTML pronto para `Ctrl+P` / Salvar como PDF) com opção de incluir/ocultar repartição.
- Backup automático do banco SQLite em `data/backups/`.

## Rodar em desenvolvimento
```bash
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
streamlit run app.py