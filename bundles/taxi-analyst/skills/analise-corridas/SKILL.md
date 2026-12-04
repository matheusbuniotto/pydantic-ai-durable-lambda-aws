---
name: analise-corridas
description: Roteiro para analisar corridas de táxi (volume, sazonalidade, tarifa, distância, zonas) em samples.nyctaxi.trips e escrever o relatório. Use no início de qualquer task de análise de corridas.
---

# Análise de corridas de táxi

Tabela única: `samples.nyctaxi.trips` (colunas na memória `schema-notes.md`). Período: 01/01/2016 a 29/02/2016.

## Roteiro (no máximo 4 consultas agregadas)
1. **Volume e sazonalidade**
   - por hora: `hour(tpep_pickup_datetime)`;
   - por dia da semana: `dayofweek(tpep_pickup_datetime)` (1 = domingo no Spark);
   - por dia: `to_date(tpep_pickup_datetime)`.
2. **Tarifa:** `avg(fare_amount)`, `percentile_approx(fare_amount, 0.5)`; compare por hora e por faixa de distância.
3. **Distância:** faixas com `CASE WHEN trip_distance < 1 THEN '<1' WHEN trip_distance < 3 THEN '1-3' ... END`; tarifa por milha só onde `trip_distance > 0`.
4. **Zonas:** top 10 `pickup_zip` e `dropoff_zip` por volume, com tarifa média.
5. **Duração (opcional):** `(unix_timestamp(tpep_dropoff_datetime) - unix_timestamp(tpep_pickup_datetime)) / 60` em minutos; ignore negativos e > 300.

## Cuidados com a qualidade
- Há `trip_distance = 0` e tarifas extremas: filtre `fare_amount > 0` e use mediana junto da média.
- A base é pequena (~22 mil corridas, amostra do Databricks): diga isso; não extrapole para NYC inteira.
- **Gorjeta, forma de pagamento, passageiros e valor total NÃO existem** nesta tabela. Se a task pedir gorjeta, registre a limitação e ofereça o que dá (tarifa).
- Zonas são CEPs (`pickup_zip`, `dropoff_zip`), não bairros.

## Formato do relatório (Markdown)
```
# <título>
**Task:** <a task recebida>
## Resumo
<3 a 5 linhas com os achados principais, com números>
## Resultados
<uma tabela Markdown por consulta, com o título do que mede>
## Limitações
<o que a tabela não permite, tamanho/período da base>
## Consultas usadas
<cada SQL em bloco de código>
```
Envie o mesmo conteúdo estruturado em `data_json` (`{"queries":[{"name","sql","columns","rows"}]}`).
