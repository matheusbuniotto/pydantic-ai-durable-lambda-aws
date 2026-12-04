# Analise de corridas de taxi NYC

**Task:** Qual o padrão de demanda e de tarifa por hora do dia e por distância?

## Resumo
- Volume: 21.932 corridas na base; as 3 horas mais cheias (18h, 19h, 20h) concentram 19% do total; a hora mais vazia é 5h (220 corridas).
- Tarifa média por hora: pico de US$ 14.9 às 5h.
- Distância: a tarifa média vai de US$ 5.71 (<1 mi) a US$ 44.55 (10+ mi); a faixa mais comum é 1-3 mi.
- Zonas: o CEP de embarque mais movimentado é 10001 (1227 corridas, tarifa média US$ 10.62); top 3: 10001, 10003, 10011.

## Resultados

### Corridas e tarifa média por hora do dia (embarque)

| hora | corridas | tarifa_media |
|---|---|---|
| 0 | 745 | 13.21 |
| 1 | 573 | 12.74 |
| 2 | 445 | 13.01 |
| 3 | 308 | 13.23 |
| 4 | 250 | 14.73 |
| 5 | 220 | 14.9 |
| 6 | 475 | 12.22 |
| 7 | 801 | 11.55 |
| 8 | 1035 | 12.08 |
| 9 | 1044 | 11.97 |
| 10 | 965 | 12.0 |
| 11 | 1012 | 11.77 |
| 12 | 1060 | 11.8 |
| 13 | 1094 | 12.07 |
| 14 | 1107 | 12.64 |
| 15 | 1172 | 13.17 |
| 16 | 976 | 12.02 |
| 17 | 1187 | 12.6 |
| 18 | 1455 | 11.77 |
| 19 | 1403 | 11.36 |
| 20 | 1248 | 12.34 |
| 21 | 1207 | 12.16 |
| 22 | 1194 | 12.88 |
| 23 | 956 | 13.58 |

### Tarifa média por faixa de distância

| faixa | corridas | dist_media_mi | tarifa_media | tarifa_mediana |
|---|---|---|---|---|
| 1) <1 mi | 5380 | 0.66 | 5.71 | 5.0 |
| 2) 1-3 mi | 10840 | 1.74 | 9.41 | 9.0 |
| 3) 3-6 mi | 3332 | 4.11 | 16.68 | 16.0 |
| 4) 6-10 mi | 1241 | 7.78 | 26.04 | 25.5 |
| 5) 10+ mi | 1129 | 14.79 | 44.55 | 43.5 |

### Top 10 CEPs de embarque por volume

| pickup_zip | corridas | tarifa_media | dist_media_mi |
|---|---|---|---|
| 10001 | 1227 | 10.62 | 2.21 |
| 10003 | 1181 | 10.98 | 2.32 |
| 10011 | 1129 | 10.91 | 2.29 |
| 10021 | 1021 | 10.21 | 2.02 |
| 10018 | 1012 | 11.4 | 2.6 |
| 10023 | 1008 | 10.04 | 2.12 |
| 10028 | 929 | 10.21 | 2.2 |
| 10012 | 834 | 11.35 | 2.43 |
| 10110 | 763 | 10.9 | 2.31 |
| 10065 | 702 | 9.81 | 1.96 |

## Limitações
- Base pequena (amostra `samples.nyctaxi.trips`, ~22 mil corridas, 01/01/2016 a 29/02/2016): não extrapolar para NYC inteira.
- A tabela não tem gorjeta, forma de pagamento, passageiros nem valor total; zonas são CEPs, não bairros.
- Relatório gerado em modo de teste (plano fixo, sem LLM).

## Consultas usadas

```sql
SELECT hour(tpep_pickup_datetime) AS hora, count(*) AS corridas, round(avg(fare_amount), 2) AS tarifa_media FROM samples.nyctaxi.trips GROUP BY 1 ORDER BY 1
```

```sql
SELECT CASE WHEN trip_distance < 1 THEN '1) <1 mi' WHEN trip_distance < 3 THEN '2) 1-3 mi' WHEN trip_distance < 6 THEN '3) 3-6 mi' WHEN trip_distance < 10 THEN '4) 6-10 mi' ELSE '5) 10+ mi' END AS faixa, count(*) AS corridas, round(avg(trip_distance), 2) AS dist_media_mi, round(avg(fare_amount), 2) AS tarifa_media, round(percentile_approx(fare_amount, 0.5), 2) AS tarifa_mediana FROM samples.nyctaxi.trips WHERE fare_amount > 0 GROUP BY 1 ORDER BY 1
```

```sql
SELECT pickup_zip, count(*) AS corridas, round(avg(fare_amount), 2) AS tarifa_media, round(avg(trip_distance), 2) AS dist_media_mi FROM samples.nyctaxi.trips GROUP BY 1 ORDER BY corridas DESC
```
