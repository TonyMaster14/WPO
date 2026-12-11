// Native WPO shell messages, independent of the legacy panel vocabulary.
export const engineMessages: Record<string, Record<string, string>> = {
  "ru-RU": {
    "monitoring": "Мониторинг",
    "cascade": "Каскад",
    "updates": "Обновления",
    "version": "Версия",
    "settingsBackup": "Настройки / резервная копия",
    "engineUnavailable": "Данные движка недоступны",
    "waitingSample": "Ожидается первый замер сервера",
    "readFailed": "Ошибка получения данных",
    "throughputWaiting": "Скорость трафика: ожидаются данные",
    "connectionsUnavailable": "Сетевые соединения: данные недоступны",
    "tooManyAttempts": "Слишком много попыток. Повторите позже.",
    "invalidCredentials": "Неверный логин или пароль",
    "loginFailed": "Не удалось войти в панель",
    "connectionFailed": "Ошибка соединения с панелью"
  },
  "en-US": {
    "monitoring": "Monitoring",
    "cascade": "Cascade",
    "updates": "Updates",
    "version": "Version",
    "settingsBackup": "Settings / Backup",
    "engineUnavailable": "Engine data unavailable",
    "waitingSample": "Waiting for the first server sample",
    "readFailed": "Unable to read server data",
    "throughputWaiting": "Traffic speed: waiting for data",
    "connectionsUnavailable": "Network connections: data unavailable",
    "tooManyAttempts": "Too many attempts. Try again later.",
    "invalidCredentials": "Incorrect username or password",
    "loginFailed": "Unable to sign in",
    "connectionFailed": "Unable to connect to the panel"
  }
};
