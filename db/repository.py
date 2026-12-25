from __future__ import annotations

import sqlite3
from typing import Any

from core.paths import DB_PATH, SCHEMA_PATH

TIPOS_DEDUCAO_DINHEIRO = ("troco_ida", "recebimento_anterior", "devolucao", "outros")


def get_connection() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def _migrar_schema_se_necessario(conn: sqlite3.Connection) -> None:
    cols = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(fechamentos)").fetchall()
    }
    if "entrada_dinheiro_contado" not in cols:
        conn.execute(
            "ALTER TABLE fechamentos ADD COLUMN entrada_dinheiro_contado REAL NOT NULL DEFAULT 0.0"
        )
    conn.executescript(
        """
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

        CREATE TABLE IF NOT EXISTS fechamento_acertos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fechamento_id INTEGER NOT NULL REFERENCES fechamentos(id) ON DELETE CASCADE,
            descricao TEXT NOT NULL DEFAULT '',
            valor REAL NOT NULL DEFAULT 0.0
        );
        """
    )


def init_db() -> None:
    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
    with get_connection() as conn:
        conn.executescript(schema_sql)
        _migrar_schema_se_necessario(conn)
        conn.commit()


def list_locais() -> list[dict[str, Any]]:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT id, nome, taxa_cartao_padrao, ativo FROM locais WHERE ativo = 1 ORDER BY id"
        ).fetchall()
    return [dict(r) for r in rows]


def list_produtos(include_inactive: bool = False) -> list[dict[str, Any]]:
    sql = "SELECT id, nome, custo_padrao, venda_padrao, ativo FROM produtos"
    if not include_inactive:
        sql += " WHERE ativo = 1"
    sql += " ORDER BY nome COLLATE NOCASE"
    with get_connection() as conn:
        rows = conn.execute(sql).fetchall()
    return [dict(r) for r in rows]


def add_produto_rapido(nome: str, custo: float = 0.0, venda: float = 0.0) -> int:
    nome_limpo = " ".join(nome.strip().split())
    if not nome_limpo:
        raise ValueError("Nome do produto não pode ser vazio.")
    with get_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO produtos (nome, custo_padrao, venda_padrao, ativo)
            VALUES (?, ?, ?, 1)
            ON CONFLICT(nome) DO UPDATE SET
                ativo = 1,
                custo_padrao = CASE WHEN excluded.custo_padrao > 0 THEN excluded.custo_padrao ELSE produtos.custo_padrao END,
                venda_padrao = CASE WHEN excluded.venda_padrao > 0 THEN excluded.venda_padrao ELSE produtos.venda_padrao END
            """,
            (nome_limpo, float(custo), float(venda)),
        )
        conn.commit()
        row = conn.execute("SELECT id FROM produtos WHERE nome = ?", (nome_limpo,)).fetchone()
        return int(row["id"]) if row else int(cur.lastrowid)


def get_ultimo_preco_custo_local(local_id: int, produto_id: int) -> tuple[float, float]:
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT fi.custo_unit, fi.venda_unit
            FROM fechamento_itens fi
            JOIN fechamentos f ON f.id = fi.fechamento_id
            WHERE f.local_id = ? AND fi.produto_id = ?
            ORDER BY f.data_fim DESC, f.id DESC
            LIMIT 1
            """,
            (local_id, produto_id),
        ).fetchone()
        if row:
            return float(row["custo_unit"]), float(row["venda_unit"])

        prod = conn.execute(
            "SELECT custo_padrao, venda_padrao FROM produtos WHERE id = ?",
            (produto_id,),
        ).fetchone()
        if prod:
            return float(prod["custo_padrao"]), float(prod["venda_padrao"])
    return 0.0, 0.0


def salvar_fechamento(
    fechamento_id: int | None,
    cabecalho: dict[str, Any],
    itens: list[dict[str, Any]],
    mao_de_obra: list[dict[str, Any]],
    reparticoes: list[dict[str, Any]],
    deducoes_dinheiro: list[dict[str, Any]] | None = None,
    saidas_dinheiro: list[dict[str, Any]] | None = None,
    acertos: list[dict[str, Any]] | None = None,
) -> int:
    deducoes_lista = deducoes_dinheiro or []
    saidas_lista = saidas_dinheiro or []
    acertos_lista = acertos or []

    deducoes_validas = [
        (
            tipo if (tipo := str(d.get("tipo", "outros")).strip()) in TIPOS_DEDUCAO_DINHEIRO else "outros",
            str(d.get("descricao", "")).strip(),
            float(d.get("valor", 0.0) or 0.0),
        )
        for d in deducoes_lista
    ]
    saidas_validas = [
        (
            str(s.get("descricao", "")).strip(),
            float(s.get("valor", 0.0) or 0.0),
        )
        for s in saidas_lista
    ]
    acertos_validos = [
        (
            str(a.get("descricao", "")).strip(),
            float(a.get("valor", 0.0) or 0.0),
        )
        for a in acertos_lista
    ]

    total_deducoes = sum(v for _, _, v in deducoes_validas if v > 0)
    total_saidas_din = sum(v for _, v in saidas_validas if v > 0)
    total_acertos = round(sum(v for _, v in acertos_validos if v != 0.0), 2)

    dinheiro_contado = float(
        cabecalho.get(
            "entrada_dinheiro_contado",
            cabecalho.get("entrada_dinheiro", 0.0),
        )
        or 0.0
    )
    dinheiro_liquido = round(dinheiro_contado - total_deducoes + total_saidas_din, 2)

    with get_connection() as conn:
        _migrar_schema_se_necessario(conn)
        if fechamento_id is None:
            cur = conn.execute(
                """
                INSERT INTO fechamentos (
                    local_id, data_inicio, data_fim, status, taxa_cartao_pct,
                    entrada_cartao, entrada_dinheiro, entrada_dinheiro_contado, entrada_pix, entrada_acertos,
                    desp_embalagem, desp_almoco, desp_outros,
                    comb_qtd, comb_valor_unit, gelo_qtd, gelo_valor_unit, observacoes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cabecalho["local_id"],
                    cabecalho["data_inicio"],
                    cabecalho["data_fim"],
                    cabecalho["status"],
                    cabecalho["taxa_cartao_pct"],
                    cabecalho["entrada_cartao"],
                    dinheiro_liquido,
                    dinheiro_contado,
                    cabecalho["entrada_pix"],
                    total_acertos,
                    cabecalho["desp_embalagem"],
                    cabecalho["desp_almoco"],
                    cabecalho["desp_outros"],
                    cabecalho["comb_qtd"],
                    cabecalho["comb_valor_unit"],
                    cabecalho["gelo_qtd"],
                    cabecalho["gelo_valor_unit"],
                    cabecalho.get("observacoes", ""),
                ),
            )
            fid = int(cur.lastrowid)
        else:
            fid = int(fechamento_id)
            conn.execute(
                """
                UPDATE fechamentos SET
                    local_id = ?, data_inicio = ?, data_fim = ?, status = ?, taxa_cartao_pct = ?,
                    entrada_cartao = ?, entrada_dinheiro = ?, entrada_dinheiro_contado = ?,
                    entrada_pix = ?, entrada_acertos = ?,
                    desp_embalagem = ?, desp_almoco = ?, desp_outros = ?,
                    comb_qtd = ?, comb_valor_unit = ?, gelo_qtd = ?, gelo_valor_unit = ?,
                    observacoes = ?, atualizado_em = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (
                    cabecalho["local_id"],
                    cabecalho["data_inicio"],
                    cabecalho["data_fim"],
                    cabecalho["status"],
                    cabecalho["taxa_cartao_pct"],
                    cabecalho["entrada_cartao"],
                    dinheiro_liquido,
                    dinheiro_contado,
                    cabecalho["entrada_pix"],
                    total_acertos,
                    cabecalho["desp_embalagem"],
                    cabecalho["desp_almoco"],
                    cabecalho["desp_outros"],
                    cabecalho["comb_qtd"],
                    cabecalho["comb_valor_unit"],
                    cabecalho["gelo_qtd"],
                    cabecalho["gelo_valor_unit"],
                    cabecalho.get("observacoes", ""),
                    fid,
                ),
            )
            conn.execute("DELETE FROM fechamento_itens WHERE fechamento_id = ?", (fid,))
            conn.execute("DELETE FROM fechamento_mao_de_obra WHERE fechamento_id = ?", (fid,))
            conn.execute("DELETE FROM fechamento_reparticoes WHERE fechamento_id = ?", (fid,))
            conn.execute("DELETE FROM fechamento_deducoes_dinheiro WHERE fechamento_id = ?", (fid,))
            conn.execute("DELETE FROM fechamento_saidas_dinheiro WHERE fechamento_id = ?", (fid,))
            conn.execute("DELETE FROM fechamento_acertos WHERE fechamento_id = ?", (fid,))

        for item in itens:
            conn.execute(
                """
                INSERT INTO fechamento_itens
                    (fechamento_id, produto_id, ida_kg, volta_kg, custo_unit, venda_unit)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    fid,
                    item["produto_id"],
                    float(item["ida_kg"]),
                    float(item["volta_kg"]),
                    float(item["custo_unit"]),
                    float(item["venda_unit"]),
                ),
            )

        for mo in mao_de_obra:
            nome = str(mo.get("nome_pessoa", "")).strip()
            qtd = max(1, int(mo.get("quantidade", 1) or 1))
            val = float(mo.get("valor", 0.0) or 0.0)
            if nome or val > 0:
                conn.execute(
                    """
                    INSERT INTO fechamento_mao_de_obra (fechamento_id, nome_pessoa, quantidade, valor)
                    VALUES (?, ?, ?, ?)
                    """,
                    (fid, nome or "Sem nome", qtd, val),
                )

        for rep in reparticoes:
            dest = str(rep.get("destino", "")).strip()
            if dest or float(rep.get("percentual", 0.0) or 0.0) > 0:
                conn.execute(
                    "INSERT INTO fechamento_reparticoes (fechamento_id, destino, percentual) VALUES (?, ?, ?)",
                    (fid, dest or "Sócio", float(rep.get("percentual", 0.0) or 0.0)),
                )

        for tipo, desc, val in deducoes_validas:
            if desc or val != 0.0:
                conn.execute(
                    """
                    INSERT INTO fechamento_deducoes_dinheiro (fechamento_id, tipo, descricao, valor)
                    VALUES (?, ?, ?, ?)
                    """,
                    (fid, tipo, desc, val),
                )

        for desc, val in saidas_validas:
            if desc or val != 0.0:
                conn.execute(
                    """
                    INSERT INTO fechamento_saidas_dinheiro (fechamento_id, descricao, valor)
                    VALUES (?, ?, ?)
                    """,
                    (fid, desc, val),
                )

        for desc, val in acertos_validos:
            if desc or val != 0.0:
                conn.execute(
                    """
                    INSERT INTO fechamento_acertos (fechamento_id, descricao, valor)
                    VALUES (?, ?, ?)
                    """,
                    (fid, desc, val),
                )

        conn.commit()
        return fid


def listar_fechamentos(local_id: int | None = None) -> list[dict[str, Any]]:
    sql = """
        SELECT f.*, l.nome AS local_nome
        FROM fechamentos f
        JOIN locais l ON l.id = f.local_id
    """
    params: list[Any] = []
    if local_id is not None:
        sql += " WHERE f.local_id = ?"
        params.append(local_id)
    sql += " ORDER BY f.data_fim DESC, f.id DESC"
    with get_connection() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def carregar_fechamento_completo(fechamento_id: int) -> dict[str, Any] | None:
    with get_connection() as conn:
        _migrar_schema_se_necessario(conn)
        cab = conn.execute(
            """
            SELECT f.*, l.nome AS local_nome
            FROM fechamentos f
            JOIN locais l ON l.id = f.local_id
            WHERE f.id = ?
            """,
            (fechamento_id,),
        ).fetchone()
        if not cab:
            return None

        itens = conn.execute(
            """
            SELECT fi.*, p.nome AS produto_nome
            FROM fechamento_itens fi
            JOIN produtos p ON p.id = fi.produto_id
            WHERE fi.fechamento_id = ?
            ORDER BY p.nome COLLATE NOCASE
            """,
            (fechamento_id,),
        ).fetchall()

        mo = conn.execute(
            "SELECT nome_pessoa, quantidade, valor FROM fechamento_mao_de_obra WHERE fechamento_id = ? ORDER BY id",
            (fechamento_id,),
        ).fetchall()

        rep = conn.execute(
            "SELECT destino, percentual FROM fechamento_reparticoes WHERE fechamento_id = ? ORDER BY id",
            (fechamento_id,),
        ).fetchall()

        ded = conn.execute(
            """
            SELECT tipo, descricao, valor
            FROM fechamento_deducoes_dinheiro
            WHERE fechamento_id = ?
            ORDER BY id
            """,
            (fechamento_id,),
        ).fetchall()

        sai = conn.execute(
            """
            SELECT descricao, valor
            FROM fechamento_saidas_dinheiro
            WHERE fechamento_id = ?
            ORDER BY id
            """,
            (fechamento_id,),
        ).fetchall()

        acertos = conn.execute(
            """
            SELECT descricao, valor
            FROM fechamento_acertos
            WHERE fechamento_id = ?
            ORDER BY id
            """,
            (fechamento_id,),
        ).fetchall()

    return {
        "cabecalho": dict(cab),
        "itens": [dict(r) for r in itens],
        "mao_de_obra": [dict(r) for r in mo],
        "reparticoes": [dict(r) for r in rep],
        "deducoes_dinheiro": [dict(r) for r in ded],
        "saidas_dinheiro": [dict(r) for r in sai],
        "acertos": [dict(r) for r in acertos],
    }


def excluir_fechamento(fechamento_id: int) -> None:
    with get_connection() as conn:
        conn.execute("DELETE FROM fechamentos WHERE id = ?", (fechamento_id,))
        conn.commit()