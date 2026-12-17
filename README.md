# Luma

Локальный ИИ-ассистент для Windows с интерфейсом на PySide6. Python отправляет сообщения в Ollama на этом компьютере. По умолчанию используется Qwen3.5 4B.

![Главное окно Luma](screenshots/20-home.jpeg)

## Запуск в Windows

Проект проверен на Windows 11 с Python 3.14. Установите [Ollama](https://ollama.com/download/windows), запустите её и откройте PowerShell в каталоге проекта.

```powershell
ollama pull qwen3.5:4b
py -3.14 -m venv "$env:LOCALAPPDATA\LumaOllama\venv"
& "$env:LOCALAPPDATA\LumaOllama\venv\Scripts\python.exe" -m pip install -r requirements.txt
.\Luma.cmd
```

Для следующих запусков достаточно открыть **Luma.cmd** при работающей Ollama.

## Возможности

- Чат с историей, поиском и настройками генерации.
- Режим агента с калькулятором, датой, поиском в интернете и открытием сайтов.
- Чтение и изменение TXT, MD, DOCX и XLSX. Создание PDF, чтение текстового слоя и добавление страниц.
- Запуск и управление окнами Калькулятора, Блокнота, Paint, Word и Excel.

Включите «Агент» и проверьте детали перед подтверждением действия. Веб-поиск отправляет запрос в DuckDuckGo или Bing. Документы берутся из папки `notes`. Копируйте туда только те файлы, которые готовы предоставить модели.

История, настройки и резервные копии хранятся в `%LOCALAPPDATA%\LumaOllama`. Новые файлы в `notes` и `screenshots` игнорируются Git. Изменения уже отслеживаемых учебных примеров и снимков остаются видимыми Git.

## Проверка

```powershell
& "$env:LOCALAPPDATA\LumaOllama\venv\Scripts\python.exe" -m unittest -v test_office test_actions
```

[Отчёт об установке и проверке приложения с 29 скриншотами](Ollama.md)
