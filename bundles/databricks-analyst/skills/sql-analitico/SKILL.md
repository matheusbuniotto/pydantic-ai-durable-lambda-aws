---
name: sql-analitico
description: Roteiro para responder perguntas de negócio com SQL analítico (Spark SQL / Databricks) usando a tool run_sql_readonly. Use antes de escrever qualquer consulta.
---

# SQL analítico (somente leitura)

1. **Entenda a pergunta** em uma frase: métrica, dimensão, período.
2. **Descubra o esquema** só se não souber: `SHOW TABLES IN catalogo.schema`, depois `DESCRIBE catalogo.schema.tabela`. Não use `SELECT *` para explorar; escolha colunas.
3. **Escreva UMA consulta** (Spark SQL):
   - nomes completos `catalogo.schema.tabela`;
   - agregue no servidor (`GROUP BY`, `COUNT`, `SUM`, `AVG`), nunca traga linhas cruas para somar;
   - filtre período cedo (`WHERE data >= date_sub(current_date(), 30)`);
   - ordene (`ORDER BY ... DESC`) e limite (`limit` da tool, 10 a 50);
   - `WITH` (CTE) em vez de subconsultas aninhadas quando houver mais de 2 passos.
4. **Valide o resultado**: se vier vazio, relaxe o filtro uma vez; se vier `REJECTED`, leia a mensagem e reescreva; se `FAILED`, corrija o erro de SQL.
5. **Responda** no formato do AGENTS.md. Cite a consulta e os números exatos; arredonde só na frase do RESUMO.

Cuidados:
- Colunas sensíveis (ex.: `cardNumber`) são removidas do resultado; não tente recuperá-las.
- Sem escrita: nada de `INSERT`, `UPDATE`, `DELETE`, `CREATE`, `DROP`, `SET`, `USE`.
- Dados do lab: `samples.bakehouse` (Databricks Free Edition) — confirme os nomes com `SHOW TABLES` antes de usar.
