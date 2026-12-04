# Schema real de `samples.nyctaxi.trips` (conferido em 03/12/2026 no workspace do Matheus, via SELECT/DESCRIBE somente leitura)

Única tabela do schema `samples.nyctaxi` (`SHOW TABLES IN samples.nyctaxi` devolve só `trips`).

| coluna | tipo |
|---|---|
| tpep_pickup_datetime | timestamp |
| tpep_dropoff_datetime | timestamp |
| trip_distance | double |
| fare_amount | double |
| pickup_zip | int |
| dropoff_zip | int |

Fatos medidos (uma agregação, mesma data):
- 21.932 corridas; embarques de 2016-01-01 00:04 a 2016-02-29 23:51 (UTC); 128 CEPs de embarque distintos.
- Tarifa média US$ 12,35; distância média 2,85 milhas.

Não existem: gorjeta, forma de pagamento, passageiros, valor total, bairro/zona nomeada, latitude/longitude.
Dono do lab: Matheus. Fuso: America/Sao_Paulo (os timestamps da tabela vêm sem fuso, tratar como horário local de NYC).
