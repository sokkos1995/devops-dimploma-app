# Умный дом

Демо для диплома: FastAPI-приложение принимает показания дома и показывает графики и состояние источников. Реальных датчиков нет. Генератор пишет те же точки, которые потом сможет присылать сборщик с метеостанции, щитка и остальных приборов.

Источники:

- метеостанция на улице: температура, влажность, давление, ветер
- электрощит: напряжение, ток, мощность
- котёл: подача, обратка, давление контура
- климат гостиной: температура, влажность, CO₂
- датчик протечки на кухне

Напряжение, температура подачи и протечка влияют на статус «норма / внимание / авария». Если от источника нет точек дольше 30 секунд, он переходит в «нет связи». История хранится в SQLite и обрезается через 24 часа.

Графики рисует Chart.js 4.4.7 (MIT), файл лежит в `app/static/chart.umd.min.js`.

## Один контейнер

Генератор работает внутри процесса приложения. Так удобно смотреть демо одной командой `docker run`.

```bash
docker build -t diploma-home .
docker run --rm -p 8000:8000 diploma-home
```

Откройте http://127.0.0.1:8000 и http://127.0.0.1:8000/status

## Генератор отдельным процессом

Тот же образ, вторая команда. В кластере это второй контейнер в поде или отдельный Deployment.

```bash
docker compose up --build
```

Приложение при этом само ничего не генерирует: `SIMULATOR_ENABLED=false`, а сервис `simulator` шлёт `POST /api/readings`.

Без Docker:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
SIMULATOR_ENABLED=false uvicorn app.main:app --host 0.0.0.0 --port 8000
```

В другом терминале:

```bash
source .venv/bin/activate
python -m app.simulator
```

Чтобы генератор жил в том же процессе, запустите uvicorn без `SIMULATOR_ENABLED=false`. Это значение по умолчанию.

## Переменные

| Переменная | По умолчанию | Смысл |
| --- | --- | --- |
| `SIMULATOR_ENABLED` | `true` | фоновый генератор в процессе приложения |
| `SIMULATOR_TOKEN` | `diploma-sim` | секрет заголовка `X-Simulator-Token` |
| `SIMULATOR_INTERVAL` | `5` | пауза между пачками, секунды |
| `APP_URL` | `http://127.0.0.1:8000` | куда пишет отдельный генератор |
| `DATA_DIR` | `data` | каталог файла SQLite |

Запись без верного токена отклоняется. Токен демо-стенда не секрет продакшена.

## HTTP

- `GET /` — графики
- `GET /status` — состояние системы
- `GET /health` — проба для Kubernetes
- `GET /metrics` — счётчик принятых точек и последние значения
- `GET /api/devices`
- `GET /api/readings?device=weather&hours=6`
- `GET /api/status`
- `POST /api/readings` с заголовком `X-Simulator-Token`

Тело записи:

```json
{
  "points": [
    {"device": "weather", "metric": "temperature", "value": 12.4}
  ]
}
```

## Проверка

```bash
pytest
curl -s http://127.0.0.1:8000/health
```

## Кластер

Манифесты в `k8s/`: одна реплика, генератор в том же контейнере, SQLite на `emptyDir`. Ingress `nginx` отдаёт приложение на host `diploma.netology-kdsoko.com` с `/`. Мониторинг и сам ingress ставятся из репозитория инфраструктуры (`k8s/install-cluster.sh`). Grafana после этого на `http://153.51.184.213/ (DNS: http://diploma.netology-kdsoko.com/ после делегирования NS)grafana`, логин `admin`, пароль `diploma-admin`.

Образ: `cr.yandex/<registry_id>/home`. В манифесте вместо id стоит `REGISTRY_ID`, workflow подставляет настоящий.

Текущий стенд: `cr.yandex/crp1ga1cgkv6mfhh652q/home:v1.0.0`, приложение `http://153.51.184.213/ (DNS: http://diploma.netology-kdsoko.com/ после делегирования NS)`, Grafana `http://153.51.184.213/ (DNS: http://diploma.netology-kdsoko.com/ после делегирования NS)grafana` (`admin` / `diploma-admin`).

## CI

`.github/workflows/app.yml`:

- push в `main` гоняет pytest, собирает образ и пушит теги короткого sha и `latest` в Yandex Container Registry `diploma`;
- тег `v*` (например `v1.0.0`) пушит образ с этим тегом и выкатывает его в кластер: `kubectl apply` и `kubectl set image`.

Нужен секрет `YC_SA_JSON` — JSON authorized key `sokkos-netology`. Реестр и кластер `diploma` должны уже существовать.

```bash
git tag v1.0.0
git push origin v1.0.0
```
