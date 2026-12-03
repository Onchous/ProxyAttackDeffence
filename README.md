# ProxyAttackDeffence

`ProxyAttackDeffence` — контейнерный IPS/firewall для разрешённых Attack-Defense
CTF. Он принимает трафик игровых сервисов через NGINX, передаёт его в
`ctf_proxy`, применяет правила конкретного сервиса и только после этого
соединяется с настоящим контейнером сервиса.

Проект основан на [ByteLeMani/ctf_proxy](https://github.com/ByteLeMani/ctf_proxy)
и сохраняет его возможности: HTTP/TCP-фильтры на Python, состояние предыдущих
сообщений соединения, TLS, IPv6, hot reload модулей и NGINX failover. В этой
версии добавлены:

- web-панель управления правилами на обязательном порту `10005`;
- Basic Auth с логином и паролем из локального `config.json`;
- отдельные правила для каждого сервиса;
- немедленное включение, выключение и удаление правил без перезапуска;
- поиск литеральной строки во всём входящем HTTP-сообщении: URL, headers,
  cookies и body;
- регистронезависимое сравнение и до четырёх проходов URL-decoding;
- корректный HTTP-ответ `404 Error` при блокировке;
- статус маршрута `backend -> proxy -> nginx` в UI;
- health endpoint и JSON API состояния.

> Используйте проект только для инфраструктуры и соревнований, на которые у вас
> есть разрешение. Панель содержит защитные правила и не должна быть доступна
> всему Интернету.

## Архитектура

```text
игроки / checker
       |
       | VULNBOX_IP:SERVICE_PORT
       v
NGINX (единственный владелец host-порта)
       |
       v
ctf_proxy : SERVICE_PORT
       |
       | Docker network ctf_network
       v
контейнер игрового сервиса : TARGET_PORT

оператор -> http://VULNBOX_IP:10005 -> rules-ui
```

Критическое условие: игровой контейнер **не публикует** свой порт через
`ports:`. Иначе запрос к `VULNBOX_IP:SERVICE_PORT` сможет попасть прямо в
приложение, минуя firewall. На host-порту игрового сервиса слушает только
контейнер NGINX из этого проекта.

## Что и где хранится

```text
docker-compose.yml                  proxy, nginx и rules-ui
proxy/config/config.example.json    безопасный пример конфигурации
proxy/config/config.json            локальная конфигурация и UI credentials; не в Git
proxy/config/rules.example.json     пример набора правил
proxy/config/rules.json             активные правила; не в Git
proxy/config/certificates/          сертификаты TLS; секретные файлы не в Git
proxy/filter_modules/               генерируемые Python-фильтры сервисов
proxy/rules_ui.py                   web-панель и API
proxy/log.txt                       счётчики и локальный runtime log; не в Git
nginx/nginx.conf.example            безопасный начальный шаблон NGINX
nginx/nginx.conf                    генерируется при старте proxy; не в Git
```

`config.json`, `rules.json`, `.env`, сертификаты, runtime-модули и логи
исключены из Git. Не добавляйте их принудительно: в них могут быть пароли,
боевые сигнатуры и другая чувствительная информация. Те же файлы исключены из
Docker build context через `.dockerignore`, поэтому локальные credentials не
запекаются в образ.

## Требования

- Linux vulnbox;
- Docker Engine;
- Docker Compose plugin (`docker compose version`);
- свободный TCP-порт `10005` для панели;
- свободные host-порты всех защищаемых сервисов.

Все compose-проекты сервисов и этот proxy должны иметь доступ к одной внешней
Docker-сети `ctf_network`.

## Быстрый запуск

### 1. Клонирование и локальные файлы

```bash
git clone https://github.com/Onchous/ProxyAttackDeffence.git
cd ProxyAttackDeffence

cp proxy/config/config.example.json proxy/config/config.json
cp proxy/config/rules.example.json proxy/config/rules.json
cp nginx/nginx.conf.example nginx/nginx.conf
chmod 600 proxy/config/config.json proxy/config/rules.json
```

Панель пишет `rules.json` от непривилегированного пользователя контейнера.
Если UID/GID пользователя vulnbox отличаются от `1000`, создайте локальный
`.env`:

```dotenv
CTF_PROXY_UID=1000
CTF_PROXY_GID=1000
```

Получить свои значения можно командами `id -u` и `id -g`. Файл `.env` уже
исключён из Git.

### 2. Создание общей сети

```bash
docker network inspect ctf_network >/dev/null 2>&1 || \
  docker network create ctf_network
```

### 3. Настройка сервисов

Заполните `proxy/config/config.json`, подключите игровые контейнеры к
`ctf_network`, удалите у них публикацию host-портов и добавьте эти порты в
секцию `nginx.ports` файла `docker-compose.yml`. Полный пример приведён ниже.

### 4. Запуск

Сначала поднимите игровые сервисы, чтобы их DNS-имена уже разрешались в общей
сети, затем proxy:

```bash
docker compose up -d --build
docker compose ps
```

Панель будет доступна по адресу:

```text
http://VULNBOX_IP:10005/
```

Используйте `global_config.ui.username` и `global_config.ui.password` из
локального `config.json`.

## Конфигурация `config.json`

Минимальный пример для двух HTTP-сервисов находится в
`proxy/config/config.example.json`:

```json
{
  "services": [
    {
      "name": "service_one",
      "target_ip": "service-one",
      "target_port": 5001,
      "listen_port": 5001,
      "listen_ip": "0.0.0.0",
      "http": true
    }
  ],
  "global_config": {
    "verbose": false,
    "nginx": {
      "connect_timeout": 5,
      "max_fails": 1,
      "fail_timeout": 20,
      "fail_open": false
    },
    "dos": {
      "enabled": false,
      "duration": 60,
      "interval": 2
    },
    "ui": {
      "listen_host": "0.0.0.0",
      "listen_port": 10005,
      "username": "admin",
      "password": "CHANGE_ME_TO_A_LONG_RANDOM_PASSWORD"
    },
    "max_stored_messages": 10,
    "max_message_size": 65535
  }
}
```

### Поля сервиса

| Поле | Назначение |
|---|---|
| `name` | Уникальное имя. Используется в UI, логах, `rules.json` и имени каталога Python-модулей. После начала игры лучше не менять. |
| `target_ip` | Docker DNS hostname/alias настоящего контейнера. Он должен разрешаться из `ctf_network`. |
| `target_port` | Внутренний порт настоящего приложения в контейнере. |
| `listen_port` | Порт, на котором слушают proxy и NGINX. Обычно равен публичному игровому порту. Должен быть уникален. |
| `listen_ip` | Интерфейс proxy внутри контейнера. Для Docker рекомендуется `0.0.0.0`. Если поле отсутствует, исторический default — `::`. |
| `http` | `true` для HTTP-парсинга и HTTP-ответа `404 Error`; `false` для произвольного TCP-протокола. |
| `ssl` | Необязательная TLS-конфигурация, описана отдельно ниже. |

### Глобальные поля

| Поле | Назначение |
|---|---|
| `verbose` | Подробный вывод proxy. Может содержать payload, поэтому в обычном режиме оставляйте `false`. |
| `nginx.connect_timeout` | Сколько секунд NGINX ждёт соединения с proxy. |
| `nginx.max_fails` | После скольких неудач upstream считается недоступным. |
| `nginx.fail_timeout` | Окно подсчёта ошибок и время недоступности upstream. |
| `nginx.fail_open` | `true`: при падении proxy NGINX отправляет трафик прямо в backend. `false`: bypass отсутствует. |
| `dos.enabled` | После блокировки удерживать сокет открытым. По умолчанию и для предсказуемой эксплуатации рекомендуется `false`. |
| `dos.duration` | Время удержания заблокированного сокета. |
| `dos.interval` | Интервал отправки байтов при удержании сокета. |
| `ui.listen_host` | Для доступа с другой машины vulnbox должен быть `0.0.0.0`. |
| `ui.listen_port` | В этой версии строго `10005`; другое значение считается ошибкой конфигурации. |
| `ui.username` | Логин HTTP Basic Auth. |
| `ui.password` | Пароль HTTP Basic Auth. Используйте длинный случайный пароль. |
| `max_stored_messages` | Число предыдущих сообщений TCP-соединения, доступных stateful Python-фильтрам. |
| `max_message_size` | Максимальный объём сообщения, сохраняемый в очереди истории. |
| `keyword` | Поле совместимости с исходным проектом. Управляемые UI-правила отвечают фиксированным `404 Error`. |

### Fail-open или fail-closed

При `fail_open: true` NGINX добавляет backend как `backup`. Это повышает
доступность: если proxy упал, checker продолжит ходить в сервис. Цена — в этот
момент все правила обходятся.

При `fail_open: false` прямого upstream нет. Если proxy недоступен, сервис с
наружного интерфейса тоже недоступен, зато firewall не обходится. Для правил,
которые закрывают подтверждённый exploit, это более безопасный режим. Выбор
нужно сделать осознанно до игры и проверить падением контейнера `proxy`.

Изменение `config.json` требует пересоздания `proxy` и `nginx`; изменение
правил через UI применяется автоматически.

## Подключение контейнерного сервиса

Предположим, приложение называется `app`, внутри слушает `5001`, использует
свою БД в обычной compose-сети и должно иметь DNS alias `service-one` в общей
сети firewall.

Было:

```yaml
services:
  app:
    image: team/service-one:latest
    ports:
      - "5001:5001"
```

Должно стать:

```yaml
services:
  app:
    image: team/service-one:latest
    expose:
      - "5001"
    networks:
      default: {}
      ctf_network:
        aliases:
          - service-one

networks:
  default: {}
  ctf_network:
    name: ctf_network
    external: true
```

Важно:

1. `ports: "5001:5001"` удалён у настоящего приложения.
2. `expose` документирует внутренний порт, но не публикует его на vulnbox.
3. Сеть `default` сохранена, поэтому приложение продолжает видеть свою БД.
4. Alias `service-one` в точности совпадает с `target_ip` в `config.json`.
5. Контейнер подключён к внешней `ctf_network` вместе с proxy.

Пересоздайте контейнер, иначе старое port binding останется:

```bash
docker compose up -d --force-recreate app
```

Проверьте, что приложение больше не владеет host-портом:

```bash
docker compose ps
docker port APP_CONTAINER
```

`docker port` не должен показывать `0.0.0.0:5001` или `:::5001`.

## Добавление нового сервиса

Для каждого нового сервиса нужны **три согласованные настройки**.

### 1. Запись в `proxy/config/config.json`

```json
{
  "name": "gasoline",
  "target_ip": "gasoline",
  "target_port": 5010,
  "listen_port": 5010,
  "listen_ip": "0.0.0.0",
  "http": true
}
```

### 2. Порт NGINX в `docker-compose.yml`

```yaml
services:
  nginx:
    ports:
      - "5001:5001"
      - "5010:5010"
```

Одной записи в `config.json` недостаточно: Docker публикует только порты,
перечисленные у `nginx`. Один host-порт нельзя одновременно отдать NGINX и
игровому контейнеру.

### 3. Docker network backend-контейнера

Уберите его `ports`, подключите к `ctf_network`, задайте alias, совпадающий с
`target_ip`, и пересоздайте контейнер.

После изменений:

```bash
docker compose up -d --build --force-recreate proxy nginx rules-ui
docker compose ps
```

В левой части UI сервис должен появиться автоматически. Зелёный статус
`защищён` означает, что панель смогла установить соединение с backend, proxy и
NGINX. Красный `маршрут не готов` означает, что хотя бы одно звено недоступно.

## Web UI и управляемые правила

Откройте `http://VULNBOX_IP:10005`, пройдите Basic Auth и выберите сервис
слева. В поле правила вводится **обычная строка, не регулярное выражение**.

Если добавить `login` для сервиса `gasoline`, заблокируется любой входящий
HTTP request этого сервиса, в котором `login` встречается в request line, URL,
headers, cookies или body. Регистр не учитывается. Правило `../` также найдёт:

- `../`;
- `%2e%2e%2f`;
- `%252e%252e%252f`;
- варианты до четырёх уровней URL-encoding.

При совпадении:

- request не отправляется в приложение;
- соединение с backend закрывается;
- для HTTP клиент получает валидный ответ со статусом `404` и body
  `404 Error`;
- для TCP клиент получает строку `404 Error`;
- событие и идентификатор правила появляются в stdout proxy;
- счётчик блокировок сервиса увеличивается.

Правила можно временно выключать и удалять. Запись `rules.json` атомарная;
proxy следит за изменением файла и подхватывает новый набор без restart.
Повреждённый/частично записанный файл не заменяет последний корректный набор.

### Формат `rules.json`

```json
{
  "version": 1,
  "services": {
    "service_one": [
      {
        "id": "example-path-traversal",
        "pattern": "../",
        "enabled": true
      }
    ]
  }
}
```

Обычно файл редактировать вручную не нужно. Имя в `services` обязано точно
совпадать с `name` из `config.json`.

### API и healthcheck

```bash
# Не требует авторизации; используется Docker healthcheck.
curl -fsS http://127.0.0.1:10005/healthz

# Требует тех же UI credentials. Не оставляйте пароль в shell history.
curl -u USERNAME http://127.0.0.1:10005/api/state
```

`/api/state` возвращает список сервисов, readiness каждого звена и активный
набор правил. Изменяющие операции выполняются UI с CSRF-защитой; публичного API
записи правил нет.

## Безопасность панели

Панель намеренно слушает `0.0.0.0:10005`, чтобы оператор мог открыть её с
ноутбука. Basic Auth без HTTPS **не шифрует** пароль. На vulnbox необходимо как
минимум ограничить порт management IP/VPN правилами host firewall. Пример UFW:

```bash
sudo ufw allow from MANAGEMENT_IP to any port 10005 proto tcp
sudo ufw deny 10005/tcp
```

Проверьте порядок и политику своего firewall перед применением: сетевые правила
на vulnbox зависят от регламента игры. Для недоверенной сети поставьте перед UI
TLS reverse proxy или SSH tunnel и не публикуйте `10005` наружу.

Пароль должен быть уникальным и случайным. После утечки замените его в
`config.json` и пересоздайте `rules-ui`:

```bash
docker compose up -d --force-recreate rules-ui
```

## Python-фильтры

UI-правила удобны для срочных литеральных сигнатур. Для контекстных проверок
сохраняются исходные Python-модули проекта. При первом старте для каждого
`name` создаются:

```text
proxy/filter_modules/SERVICE/SERVICE_in.py
proxy/filter_modules/SERVICE/SERVICE_out.py
```

- `_in.py` обрабатывает трафик клиента к сервису;
- `_out.py` обрабатывает ответы сервиса;
- `stream.current_message` содержит реальные raw bytes;
- `previous_messages` содержит предыдущие сообщения этого TCP-соединения;
- при `http: true` доступны `current_http_message` и
  `previous_http_messages`.

Функция фильтра возвращает `True`, чтобы заблокировать сообщение, и `False`,
чтобы пропустить. Если меняется `stream.current_message`, нужно вернуть
`False`, иначе изменённое сообщение не будет отправлено.

Модули автоматически перезагружаются при изменении. Ошибка импорта сохраняет
предыдущую версию. Исключение во время выполнения работает fail-open: traceback
пишется в log, а пакет проходит. Поэтому каждый фильтр необходимо проверить на
реальном checker flow и на точном exploit payload.

Сначала применяются управляемые UI-правила входящего трафика, затем `_in.py`.
Ответы обрабатывает `_out.py`.

## TLS

TLS-файлы размещаются локально в `proxy/config/certificates/` и не должны
попадать в Git:

```json
{
  "name": "https_service",
  "target_ip": "https-service",
  "target_port": 443,
  "listen_port": 443,
  "listen_ip": "0.0.0.0",
  "http": true,
  "ssl": {
    "server_certificate": "server.crt",
    "server_key": "server.key",
    "client_certificate": "client.crt",
    "client_key": "client.key",
    "ca_file": "client-ca.crt"
  }
}
```

`server_certificate` и `server_key` нужны для TLS между клиентом и proxy.
`client_certificate`/`client_key` необязательны и используются при соединении
proxy с backend. `ca_file` включает проверку клиентского сертификата на внешней
стороне. После настройки проверьте SNI, checker и сертификат end-to-end.

## Интерфейсы и порты

| Назначение | Где слушает | Кто должен владеть |
|---|---|---|
| UI | `0.0.0.0:10005` на vulnbox | `ctf_proxy_rules_ui` |
| Публичный порт сервиса | `0.0.0.0:listen_port` на vulnbox | только `nginx` |
| Фильтрующий порт | `listen_ip:listen_port` внутри `ctf_network` | `proxy` |
| Backend | `target_ip:target_port` внутри Docker networks | игровой контейнер, без host binding |

Проверка владельца портов:

```bash
sudo ss -ltnp | grep -E ':(10005|5001|5010)\b'
docker compose ps
```

Проверка подключения контейнера к сети:

```bash
docker network inspect ctf_network
```

Не публикуйте вывод `docker inspect` целиком в общий чат: environment может
содержать секреты.

## Проверка после настройки

Выполните минимальный smoke test для каждого сервиса.

1. Без правила обычный запрос проходит и checker-visible поведение сохраняется.
2. Добавьте тестовую строку через UI.
3. Запрос со строкой получает именно `404 Error`.
4. Тот же запрос напрямую к backend с хоста невозможен, потому что host-port
   приложения удалён.
5. Выключите правило и убедитесь, что нормальное поведение восстановилось.

Пример:

```bash
curl -i --max-time 5 http://127.0.0.1:5010/
curl -i --max-time 5 http://127.0.0.1:5010/login
```

При активном правиле `login` второй ответ должен начинаться с:

```text
HTTP/1.1 404 Error
```

и заканчиваться body `404 Error`, а не ответом настоящего приложения.

## Логи и диагностика

```bash
docker compose ps
docker compose logs --since=10m --tail=300 proxy
docker compose logs --since=10m --tail=200 nginx
docker compose logs --since=10m --tail=200 rules-ui
watch -n 2 cat proxy/log.txt
```

Не включайте `verbose: true` надолго на боевом vulnbox: raw payload может
содержать flags, cookies и tokens.

### Правило добавлено, но виден настоящий ответ приложения

Почти всегда трафик обходит proxy. Проверьте:

- нет ли `ports:` у backend-контейнера;
- пересоздан ли backend после удаления `ports`;
- опубликован ли нужный порт у `nginx`;
- не владеет ли порт старый контейнер или процесс;
- подключены ли backend, proxy и nginx к одной `ctf_network`;
- совпадает ли alias backend с `target_ip`;
- не включился ли осознанный `fail_open` после недоступности proxy.

### В UI `маршрут не готов`

Статус требует доступности всех трёх проверок: `target`, `proxy` и `nginx`.
Откройте `/api/state`, определите красное звено и смотрите log соответствующего
контейнера.

### NGINX пишет `host not found in upstream`

`target_ip` не разрешается в `ctf_network`. Запустите backend раньше proxy,
проверьте alias и затем пересоздайте `proxy`/`nginx`.

### `port is already allocated`

Host-порт уже опубликован другим контейнером. Найдите владельца через
`docker ps --format 'table {{.Names}}\t{{.Ports}}'`, уберите конфликтующий
binding и пересоздайте контейнеры. Не меняйте игровой порт только ради обхода
конфликта — checker продолжит обращаться к исходному порту.

### UI отвечает `401 Authentication required`

Проверьте `global_config.ui.username/password` в том `config.json`, который
смонтирован в контейнер, затем пересоздайте `rules-ui`. Браузер может кешировать
Basic Auth; для проверки используйте приватное окно или `curl -u USERNAME`.

### Что требует restart

- правило из UI: restart не нужен;
- Python-модуль: hot reload, restart обычно не нужен;
- `config.json`, UI credentials, список сервисов: пересоздать контейнеры;
- NGINX port mapping: пересоздать `nginx`;
- Docker network/alias backend: пересоздать backend.

## Обновление

Перед обновлением сохраните только локальные секретные файлы и собственные
runtime-фильтры, затем:

```bash
git pull --ff-only
docker compose build --pull
docker compose up -d --force-recreate
```

Поскольку `config.json` и `rules.json` не отслеживаются Git, обычный pull их не
перезаписывает. Перед игрой всё равно сделайте локальную резервную копию.

## Тесты разработчика

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=proxy \
  python3 -B -m unittest discover -s proxy/tests -v

python3 -m json.tool proxy/config/config.example.json >/dev/null
python3 -m json.tool proxy/config/rules.example.json >/dev/null
docker compose config >/dev/null
```

Тесты покрывают literal/case-insensitive matching, URL-decoding, поиск в
headers/body, разделение правил по сервисам, reload, операции UI repository и
валидный HTTP 404.

`setup_proxy.py` из исходного проекта сохранён для совместимости и может
автоматически менять несколько compose-файлов. На боевом vulnbox безопаснее
сначала применить описанную выше ручную схему, проверить diff каждого сервиса и
только потом пересоздавать контейнеры.

## Лицензия и авторы

Проект распространяется по [GNU Affero General Public License v3](LICENSE).

Основа — [ByteLeMani/ctf_proxy](https://github.com/ByteLeMani/ctf_proxy), авторы
оригинального проекта:

- [fcirillo00](https://github.com/fcirillo00)
- [AleDecre](https://github.com/AleDecre)
- [oruamdalo](https://github.com/oruamdalo)

Исходный проект вдохновлён
[tcpproxy.py](https://github.com/ickerwx/tcpproxy/blob/master/tcpproxy.py).
