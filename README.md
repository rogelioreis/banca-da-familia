<div align="center">

# 🐟 Banca da Família — Sistema de Fechamento

**Gestão de caixa, balança, despesas, acertos e relatórios para feiras livres e peixaria**

[![Versão](https://img.shields.io/badge/release-v1.1.0-1f6feb?style=for-the-badge)](https://github.com/rogelioreis/banca-da-familia/releases/latest)
[![Plataforma](https://img.shields.io/badge/Windows-10%20%7C%2011-0ea5e9?style=for-the-badge)](https://github.com/rogelioreis/banca-da-familia/releases/latest)
[![Stack](https://img.shields.io/badge/Streamlit%20%2B%20Plotly%20%2B%20SQLite-local-334155?style=for-the-badge)](#arquitetura-e-stack)

<br>

[![Baixar e Instalar](https://img.shields.io/badge/⬇_BAIXAR_E_INSTALAR_BANCA_DA_FAMÍLIA-latest-2ea44f?style=for-the-badge)](https://github.com/rogelioreis/banca-da-familia/releases/latest/download/Instalar_Banca_da_Familia.bat)

*Instalação automática com atalhos na Área de Trabalho e atualização via GitHub Releases*

</div>

---

## 🚀 Instalação rápida (Windows)

1. Clique no botão verde **Baixar e Instalar** acima para baixar o **`Instalar_Banca_da_Familia.bat`**.
2. Dê **clique duplo** no arquivo baixado.
   > Se o Windows exibir a tela *"O Windows protegeu o seu computador"*, clique em **Mais informações → Executar assim mesmo**.
3. O instalador configura automaticamente:
   - Pasta do app em `%LocalAppData%\BancaDaFamilia\` (com `data\` e `exports\` preservados nas atualizações)
   - Atalho **`Banca da Familia`** na Área de Trabalho (uso diário)
   - Atalho **`Atualizar Banca da Familia`** na Área de Trabalho (baixa a release mais recente e faz backup do banco)
   - Primeira abertura do sistema pronta para uso

> **Banco de dados inicial (`.db`):** arquivos em `data/*.db` e backups locais (`data/*.bak*`) não vão para o Git por segurança. Na primeira instalação em um novo computador, copie o `.db` atualizado com os fechamentos anteriores para `%LocalAppData%\BancaDaFamilia\data\` com o aplicativo fechado.

---

## 📍 Operações suportadas

| Ponto de venda | Tipo de operação | Fluxo |
| :--- | :--- | :--- |
| **Box Jacaraípe** | Peixaria / ponto fixo | Fechamento, histórico e base de preços |
| **Jardim da Penha** | Feira livre | Fechamento, histórico e base de preços |
| **Praia do Canto** | Feira livre | Fechamento, histórico e base de preços |

---

## ✨ Funcionalidades

### Importação, lançamento e precificação
- **Importação e parsers (`core/csv_importer.py`, `core/parser.py`):** suporte a expressões matemáticas em ida e volta, tratamento de `ERRO` parcial e sinalização de volta vazia.
- **Prévia com validações (`ui/tab_fechamento.py`):** prévia de importação com suporte a `SEM DADO`, alertas de **margem invertida** (custo maior que venda) e **volta maior que ida** no Bloco 1.
- **Atalhos e sugestão de preços:** itens rápidos (ex.: `MERLO`), ocultação de zerados e sugestão baseada no último fechamento do mesmo ponto, com edição livre antes de salvar.

### Controle financeiro, devoluções e caixa
- **Devoluções sem quebrar o fechamento:** lançamento da justificativa com prefixo **`[DEV]`** na entrada efetiva para fechar no zero, mantendo as fórmulas de cálculo e sem relatório separado de auditoria de devolução.
- **Despesas estruturadas:** mão de obra (identificada por nome), combustível (`qtd × valor`), gelo (`qtd × valor`), embalagem, alimentação, outros e taxa de cartão (%).
- **Conferência de caixa:** consolidação de Cartão, Dinheiro, Pix e Acertos com diferença de caixa, lucro aparente, lucro real e capital empatado (volta).
- **Repartição da sociedade:** divisão em `%` com aviso de repartição no Bloco 5 quando a soma não fecha `100%`.

### Relatórios e segurança dos dados
- **Exportação A4 Paisagem (1 folha):** HTML pronto para `Ctrl + P` / *Salvar como PDF*, com opção de exibir ou ocultar a repartição.
- **Backups locais:** cópias de segurança do SQLite em `data/backups/` antes de atualizações via `atualizar.ps1`.

---

## 🔄 Como atualizar no dia a dia

1. Quando sair uma nova versão (ex.: `v1.2.0`), dê **clique duplo** em **`Atualizar Banca da Familia`** na Área de Trabalho.
2. O script encerra o executável se estiver aberto, salva backup do `.db`, baixa e extrai o pacote **`BancaDaFamilia-win64.zip`** da release preservando seus dados e reabre o sistema.

---

## 🛠️ Arquitetura e stack

- **Interface & gráficos:** Streamlit + Plotly
- **Persistência:** SQLite local (`data/*.db`)
- **Empacotamento & distribuição:** PyInstaller (`build_exe.ps1` em `--onedir`), GitHub Releases (`BancaDaFamilia-win64.zip`), `atualizar.ps1` e `Instalar_Banca_da_Familia.bat`

### Rodar em desenvolvimento

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
streamlit run app.py
