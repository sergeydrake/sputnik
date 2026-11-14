# Документация Спутника

| Папка | Что внутри |
|---|---|
| [`guide/`](guide/) | Руководство пользователя: [PDF](guide/Спутник%20—%20руководство%20пользователя.pdf) и исходник `guide.html` |
| [`presentation/`](presentation/) | Презентация: [PDF](presentation/Спутник%20—%20презентация.pdf) и исходник `presentation.html` |
| [`howto/`](howto/) | Короткие инструкции по отдельным темам |
| [`plans/`](plans/) | Планы новых возможностей (обсуждение до реализации) |
| [`img/`](img/) | Снимки окна для руководства и презентации |
| `video/` | Ролики; в git не хранятся, собираются скриптами из `promo/` |

## Инструкции

- [Подключение Google-календаря](howto/calendar.md): где взять секретную ссылку iCal и как отличить её от неподходящих.
- [Документы и почта](howto/documents-mail.md): выбор папок, подключение Яндекс Почты паролем приложения.
- [Свои команды: примеры](howto/commands.md): готовые фразы для «Спутник, научись» и что учесть.
- [Подключение Телеграма](howto/telegram.md): создание приложения на my.telegram.org и вход.

## Как пересобрать PDF

Из корня проекта:

```
chromium --headless --no-pdf-header-footer --print-to-pdf="docs/guide/Спутник — руководство пользователя.pdf" docs/guide/guide.html
chromium --headless --no-pdf-header-footer --print-to-pdf="docs/presentation/Спутник — презентация.pdf" docs/presentation/presentation.html
```

## Ролики

```
uv run python -m promo.encode               # → docs/video/Спутник — ролик.mp4
uv run python -m promo.lesson_video encode  # → docs/video/Папины уроки со Спутником.mp4
```
