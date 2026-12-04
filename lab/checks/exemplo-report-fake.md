# Analise de corridas de taxi NYC

**Task:** Qual o padrão de demanda e tarifa por hora e distância?

## Resumo
- Volume: 15.612 corridas na base; as 3 horas mais cheias (16h, 15h, 14h) concentram 18% do total; a hora mais vazia é 0h (400 corridas).
- Tarifa média por hora: pico de US$ 15.4 às 6h.
- Distância: a tarifa média vai de US$ 5.9 (<1 mi) a US$ 41.1 (10+ mi); a faixa mais comum é 1-3 mi.
- Zonas: o CEP de embarque mais movimentado é 10000 (900 corridas, tarifa média US$ 12.5); top 3: 10000, 10001, 10002.

## Resultados

### Corridas e tarifa média por hora do dia (embarque)

| hora | corridas | tarifa_media |
|---|---|---|
| 0 | 400 | 10.0 |
| 1 | 437 | 10.9 |
| 2 | 474 | 11.8 |
| 3 | 511 | 12.7 |
| 4 | 548 | 13.6 |
| 5 | 585 | 14.5 |
| 6 | 622 | 15.4 |
| 7 | 659 | 10.0 |
| 8 | 696 | 10.9 |
| 9 | 733 | 11.8 |
| 10 | 770 | 12.7 |
| 11 | 807 | 13.6 |
| 12 | 844 | 14.5 |
| 13 | 881 | 15.4 |
| 14 | 918 | 10.0 |
| 15 | 955 | 10.9 |
| 16 | 992 | 11.8 |
| 17 | 429 | 12.7 |
| 18 | 466 | 13.6 |
| 19 | 503 | 14.5 |
| 20 | 540 | 15.4 |
| 21 | 577 | 10.0 |
| 22 | 614 | 10.9 |
| 23 | 651 | 11.8 |

### Tarifa média por faixa de distância

| faixa | corridas | dist_media_mi | tarifa_media | tarifa_mediana |
|---|---|---|---|---|
| 1) <1 mi | 6000 | 0.6 | 5.9 | 5.5 |
| 2) 1-3 mi | 9000 | 1.8 | 9.4 | 8.5 |
| 3) 3-6 mi | 4500 | 4.2 | 16.3 | 15.5 |
| 4) 6-10 mi | 1700 | 7.9 | 25.8 | 25.0 |
| 5) 10+ mi | 700 | 14.2 | 41.1 | 38.5 |

### Top 10 CEPs de embarque por volume

| pickup_zip | corridas | tarifa_media | dist_media_mi |
|---|---|---|---|
| 10000 | 900 | 12.5 | 2.5 |
| 10001 | 830 | 12.8 | 2.6 |
| 10002 | 760 | 13.1 | 2.7 |
| 10003 | 690 | 13.4 | 2.8 |
| 10004 | 620 | 13.7 | 2.9 |
| 10005 | 550 | 14.0 | 3.0 |
| 10006 | 480 | 14.3 | 3.1 |
| 10007 | 410 | 14.6 | 3.2 |
| 10008 | 340 | 14.9 | 3.3 |
| 10009 | 270 | 15.2 | 3.4 |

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
