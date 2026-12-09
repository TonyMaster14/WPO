# WPO — Web Panel Online

Панель управления подключениями и нодами: VLESS Reality, Hysteria 2, подписки, каскад.

## Установка

Ubuntu 24.04 LTS (amd64). Нужны домены с DNS-записями VPS, свободные порты TCP 80/443 и UDP 443.

```bash
sudo bash -c 'curl -fsSL https://raw.githubusercontent.com/TonyMaster14/WPO/main/bootstrap-wpo.sh | bash'
```

- **1** — панель и нода.
- **2** — дополнительная нода. Ключ подключения: **Ноды → Добавить ноду**.

Целевое время: панель — около 4 минут, нода — 1–2 минуты. Фактическое время зависит от сети, загрузки пакетов и ACME.

## Управление

Вход в меню: `sudo wpo`

Обновление: `sudo wpo update`

Меню также включает состояние служб, сертификаты, резервное копирование, восстановление и диагностику.

Готовое приложение загружается из [релизов](https://github.com/TonyMaster14/WPO/releases), сборка на VPS не требуется. После установки проверь статус ноды и подключения.

## Структура проекта

- [`deploy/wpo`](deploy/wpo/) — установщик, шаблоны, тесты.
- [`deploy/docker`](deploy/docker/) — Dockerfile, Compose и скрипты образа.
- [`deploy/legacy`](deploy/legacy/) — исходные скрипты 3x-ui, не используйте для установки WPO.
- [`frontend`](frontend/) и [`internal`](internal/) — приложение.
- [`docs`](docs/) — документация, переводы и архив.

Команды разработчика: `make -f deploy/Makefile help`. Сборка Docker из корня: `docker build -f deploy/docker/Dockerfile .`.

Исполняемый код Go: `internal/app`; генератор API: `internal/tools`; ресурсы документации: `docs/media`; диагностика: `deploy/scripts`.

## Проект

[Сборки](https://github.com/TonyMaster14/WPO/actions) · [Лицензия GPL-3.0](LICENSE)

На основе [3x-ui](https://github.com/MHSanaei/3x-ui). Авторство и лицензия исходного проекта сохранены.
