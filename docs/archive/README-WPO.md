# WPO

Актуальная инструкция: [README.md](README.md).

- Ubuntu 24.04 LTS, amd64.
- Панель + нода или отдельная нода.
- Готовое приложение, сертификаты ACME, проверка регистрации.
- Подписки, хосты, каскад, резервное копирование и обновление.

Журнал установки: `/var/log/wpo-install.log`.

Тесты установщика:

```bash
python3 -m unittest discover -s deploy/wpo/tests
```

Тесты каскада: `go test ./internal/web/cascade`.

Исходная лицензия и авторство 3x-ui сохранены.
