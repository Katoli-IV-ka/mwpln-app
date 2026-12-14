# Task Display Implementation Plan

**Goal:** Реализовать согласованное отображение, описание и удаление задач.
**Architecture:** Общая отрисовка в web/app.js; стили в web/app.css; существующий API задач дополнить удалением с проверкой владельца и версии.
**Tech Stack:** Vanilla JavaScript, CSS, FastAPI, SQLAlchemy.

## Constraints
Без новых зависимостей и миграций. Выполненные задачи остаются в плане дня. Переключатель выполненных действует только в проектах. Фон раскрытой задачи не меняется.

## Tasks
- [x] Добавить DELETE /api/tasks/{id} с X-Task-Version: удалять только запись текущего владельца и актуальной версии, иначе 409. Проверить авторизацию, изоляцию владельцев, конфликт версии и успешное удаление в tests/test_api.py.
- [x] В web/app.js добавить переключатель выполненных для проектов, фильтр по completed, разные пустые состояния. Сохранить фильтр по дате в плане дня.
- [x] В раскрытой задаче скрывать пустое описание и открывать его кнопкой в метаданных. Добавить удаление в очередь сохранений; после успеха убрать задачу из локального списка, после ошибки показать статус.
- [x] В web/app.css закрепить размер названия в обоих состояниях, серый цвет текста и индикатора выполненных, оформление переключателя и скрытие поля описания.
- [x] Запустить python3 -m pytest и node --check web/app.js. Проверить сценарии в браузере на настольной и мобильной ширине.

## Verification
11 pytest checks passed. JavaScript parsed with node:vm (system node CLI has a missing simdjson library). Browser verified desktop and 390px viewport: stable title sizes, hidden/visible description, saved description, project completed filter and active style, completed task retained in day plan, gray title and indicator. Live DELETE returned 204 and removed the test task from storage.
