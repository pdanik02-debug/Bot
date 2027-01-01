# Cramer Helper 4.2 · матрица сохранения возможностей

**Этап 1** · срез `cf0b297` · [Аудит](AUDIT_V42_RU.md) · [Устройство системы](ARCHITECTURE_V42.md)

В первой таблице единица учёта — пользовательский сценарий. Статус относится к возможности **4.1**, а столбец справа показывает разрыв до 4.2. IMPLEMENTED означает работающую основу в указанной границе. PARTIAL означает неполную цепочку или проверку только локальной части. BROKEN означает воспроизведённый отказ конкретного пути. NOT TESTED оставлен для внешних проверок. В графе «Проверка» сокращение `workflow` означает `tests/test_workflow.py`, F — наблюдение в отчёте. Соседний успешный тест не отменяет дефект.

|№|Сценарий 4.1|Статус|Проверка|Макет и разрыв|
|---|---|---|---|---|
|01|Обзор, ближайшие события и быстрые действия|PARTIAL|workspace, rc12_workspace_acceptance|A1. Сейчас выбор 1/7/30 дней. Не подтверждены глобальный поиск, четыре перехода с фильтром и сводная очередь за 7/30/90 дней.|
|02|Отличать отсутствие данных от недоступности удалённого источника|PARTIAL|41_latency, F06|A1. Первый запрос может вернуть пустую локальную выборку.|
|03|Семейный состав, поиск, руководство, профиль|IMPLEMENTED|41_rc11, discord_profiles|A2–A3. Сохранить фильтр и выбранного участника при работе с карточкой.|
|04|Редактирование Static ID, идентичность и история|IMPLEMENTED|rc9_recruitment_identity|A2. Добавление вручную не тождественно приёму в семью Discord.|
|05|Служебные заметки|PARTIAL|cramer|A3. player_notes содержит текущее значение, без явного автора и версии заметки.|
|06|Анкета, конструктор вопросов, снимок ответов|IMPLEMENTED|question_builder|D1. Макеты Windows не выделяют редактор анкеты. Сохранить его.|
|07|Очередь набора, повторная заявка, приём, отказ|IMPLEMENTED|41_rc7|D1, A1. Решения по заявке остаются доступны сотрудникам.|
|08|Собеседование, архив и атрибуция рекрутера|IMPLEMENTED|recruitment_stage, final_polish|A2, D1. Сохранить историю и статистику вне публичного ответа.|
|09|Ранги, приоритет, стабильные ID, операции изменения|IMPLEMENTED|41_rc12|A4, A10. Ранг и роль Discord связаны, но различаются.|
|10|Проверка требований, рекомендации, блокировки|IMPLEMENTED|41_rc11, rc13_cycle|A4. Рекомендация условная. Проверка не равна отдельному одобрению.|
|11|Снимок условий и доказательства повышения|IMPLEMENTED|41_rc12, rc13_staff_server|A3–A4, D4. Сохранить доступ к архиву по правам.|
|12|Возобновление смены ролей при сбое Discord|PARTIAL|41_rc11|A4. Состояние sync не означает выдачу роли. Реальный сервер не проверялся.|
|13|Назначения, обязанности и дата отсчёта|PARTIAL|41_rc11|A11. Есть направления и полномочия. Универсальные сроки и контролёр не подтверждены.|
|14|Заявка на отпуск, пересечения и календарные дни|IMPLEMENTED|rc13_leave|A5, D2. Нет отдельного поля замещения и состояния уточнения.|
|15|Решение, продление и раннее завершение|IMPLEMENTED|rc13_leave, rc13_staff_server|A5. Сохранить revision, календарь семьи в полном виде не найден.|
|16|Исключение пропусков и пауза цикла|IMPLEMENTED|rc13_leave|A5, A4. Важны зафиксированные на дату заявки правила.|
|17|Одновременное изменение правил отпуска|BROKEN|F02|A5, A10. Старая форма возвращает уже изменённые поля.|
|18|Роль отпуска и личные уведомления|PARTIAL|rc13_leave_role, rc13_leave|D2. Нельзя снимать ранее существовавшую роль. Реальная доставка не проверена.|
|19|Календарь, создание, редактирование, история|IMPLEMENTED|workspace, workflow|A6. Сохранить часовые пояса, режим копирования и ID вместо заголовка.|
|20|Черновик события, предпросмотр, повтор доставки|PARTIAL|stage_one, 41_rc4|A6. Состояние редактора, сохранённый черновик и публикация различны. Наличие кнопки предпросмотра не доказывает обязательный просмотр.|
|21|Запись, отказ, резерв, приоритет и лимиты|IMPLEMENTED|participation, family_features|A6, D3. Не смешивать запись, готовность и фактическую явку.|
|22|Отметка, исключение, завершение, итоговый состав|IMPLEMENTED|unified_attendance, 41_rc4|A6. Ручное исключение влияет на статистику, не должно терять финансовый снимок.|
|23|Капт, допуск, результат, убийства и урон|IMPLEMENTED|41_rc3, 41_rc5|A6. Сохранить победу, поражение и ещё не введённый исход.|
|24|Шаблоны, удаление и восстановление|IMPLEMENTED|workspace|A6. Сохранить встроенные шаблоны и отметки удаления.|
|25|Переименование шаблона в занятое имя|BROKEN|F03|A6, A12. Конфликт уничтожает содержимое цели.|
|26|Напоминания и защита от повторной отправки|PARTIAL|workflow, 41_rc11|A10. Есть локальные проверки расписания и восстановления, нет проверки доставки.|
|27|Контракт и премия за сбор, округление и отмена|IMPLEMENTED|41_rc4, release_acceptance|A7. Итог и исключения должны быть видны до подтверждения.|
|28|Дневные ведомости, ставки, отмена и оплата каптов|IMPLEMENTED|rc5, 41_rc10|A7. Сохранить защиту оплаченного снимка при пересчёте.|
|29|Калькулятор, TXT, повтор экспорта и оплата|IMPLEMENTED|owner_audit, rc6|A7. Повторный экспорт не является новым переводом.|
|30|Финансовая история и личные суммы|IMPLEMENTED|41_finance, 41_rc10|A7, D6. Сохранить разные источники начислений и отдельную проверку роли.|
|31|Решения по взысканиям, сроки и частичное исполнение|IMPLEMENTED|41_rc11|A8. Нет основания вводить новые санкции по рисунку.|
|32|Передача ресурсов, приватный скриншот и проверка|IMPLEMENTED|41_rc11, rc13_staff_server|A8. Не потерять этот самостоятельный тип обращения.|
|33|Апелляция, решение и аудит|IMPLEMENTED|41_rc11, rc13_discipline_panel|A8, D5. Не приравнивать к универсальному тикету.|
|34|Статистика явок, каптов, коллеров, рекрутеров, CSV|IMPLEMENTED|41_rc5, workflow, recruitment_stage|A1, A6. Отдельного подробного макета аналитики нет.|
|35|Периоды, маски, сброс, очистка финансов и тестовых записей|IMPLEMENTED|41_rc5, 41_rc6_release, 41_rc7|A10–A12. Сохранить повторяемость и предварительную копию.|
|36|Корзина, возврат, окончательное удаление|IMPLEMENTED|cramer, final_polish|A6, A12. Удаление события не отменяет выплаты.|
|37|Авторские сообщения, черновики, оформление, сверка отправки|PARTIAL|41_rc11, 41_rc12|A9. Отличать от постоянных панелей. Доставка с реальным ботом не проверена.|
|38|Именованные панели, проверка ревизии и актуальности кнопок|PARTIAL|rc13_custom_panels|A9. 17 адаптеров не дают полного покрытия D1–D6.|
|39|Смена панели с незаписанным заголовком|BROKEN|F04|A9. Теряется черновик.|
|40|Постоянные компоненты Family Hub, карточки событий, меню|PARTIAL|workflow, 41_rc5, 41_rc6_release|D1–D6. Сохранить старые опубликованные точки входа.|
|41|Настройки каналов, ролей, журналов и приоритетов|PARTIAL|rc12_workspace_acceptance, discord_inventory|A10. Есть отдельные сохранения, единого доказательства чтения всех групп после записи нет.|
|42|Автоматизация и настройки объявлений|PARTIAL|rc12_workspace_acceptance|A10. Исходным значением становится отправленный набор, а не повторно прочитанный результат.|
|43|Подтверждение записи настроек запуска|BROKEN|F01|A10. При AccessError интерфейс сообщает об успехе.|
|44|Сообщение об ошибке локального store_write|BROKEN|F05|A10. Ошибка SQLite уходит из обработчика без вызова warn.|
|45|Локальная копия, возврат, перенос между версиями|IMPLEMENTED|owner_audit, workspace, redesign|A10, A12. Не объединять с серверным архивом и откатом помощника.|
|46|Личная рабочая история, технические журналы и аудит|IMPLEMENTED|rc13_work_journal, maintenance|Вне D. Разные аудитории и права, отдельный технический раздел.|
|47|Голосовые сессии, перемещения и пропущенные события|PARTIAL|rc13_voice|Технический раздел. Не вычислять неизвестную длительность как ноль.|
|48|Удалённое API, снимки, измерение задержки и повтор подключения|IMPLEMENTED|server_mode, 41_latency, check_headless_rc5|A1, A10. Состояние шлюза Discord отдельно от доступности HTTPS.|
|49|Telegram, привязка и единый ответ|PARTIAL|workflow|Вне макетов. Доставка не тестировалась.|
|50|Изоляция тестовой базы и разрешённого сервера|IMPLEMENTED|stage_one|A10. Отдельные профили, не использовать рабочие ключи.|
|51|Staff, локальная сессия, выход и смена сервера|IMPLEMENTED|rc13_staff_ui|Смежное приложение. Не переносить права владельца в Staff.|
|52|Staff, серверные решения и проверка доказательств|IMPLEMENTED|rc13_staff_server|A2–A8. Доступные действия ограничены API Staff.|
|53|Manager, проверка RC, пакета, плана и возврата|IMPLEMENTED|41_manager|Смежное приложение. Проверено на временных файлах, не на VPS.|
|54|Manager, диагностика, журнал, повтор и JSON|IMPLEMENTED|manager_journal, manager_plan|Отдельная эксплуатационная функция. Не смешивать с D1–D6.|
|55|Реальные Gateway, OAuth2 и публикации|NOT TESTED|Изоляция|Требуется разрешённый тестовый Discord, действующий сервер не использован.|
|56|Реальный SSH, туннель, доступность и права на VPS|NOT TESTED|Изоляция|Тестового VPS нет.|
|57|Чистые Windows 10/11, физический DPI, реестр и хранилище ключей|NOT TESTED|Этап аудита|Проверки Windows предыдущей версии не подтверждают интерфейс 4.2.|

## Шесть панелей по ТЗ

Все D1–D6 имеют статус **PARTIAL относительно нового ТЗ**. Это сопоставление, а не ещё шесть сценариев для суммирования.

|Макет|Доступная основа|Что не подтверждено как завершённая самостоятельная панель|
|---|---|---|
|D1 Заявки|ServicePanel recruitment, ReviewPanel, анкеты, собеседования, статусы|Прямые кнопки «Мои заявки» и «Правила» в одной именованной панели. recruitment_stats показывает статистику рекрутера.|
|D2 Отпуска|leave_view, leave_menu, личная заявка и история, отмена ожидающей, решения по правам|Замещение и отдельное объяснение правил. Канал фиксируется при публикации, отдельно от сохранения политики.|
|D3 События|EventView конкретного события, upcoming, roster, мастер управления|Самостоятельный агрегатор с личными записями и выбором события перед записью и отказом. В D3 четыре кнопки при общем ориентире 1–3.|
|D4 Повышения|Личное дело, promotion_profile, review_promotion, доказательства, выдача ролей|Прямой набор трёх кнопок и отдельная конфигурация. Рекомендации не выводить публично.|
|D5 Дисциплина|Личные дела, претензии и апелляции, persistent_discipline_view, панель проверяющих|Общее обращение без взыскания и самостоятельное отслеживание. Адаптер discipline открывает управленческий сценарий.|
|D6 Финансы|Личные расчёты и закрытое меню /финансы, роли и ведомости|Маршрут «Сообщить о проблеме» и отдельная заявка на выплату из визуальной доски не подтверждены. Не считать их финансовой проводкой.|

В конструкторе именованных панелей обнаружены поля заголовка, описания, цвета, канала, ролей и 1–5 кнопок с подписью и адаптером. Сообщение, активность и версия хранятся отдельно. У кнопки нет собственного списка ролей в конфигурации. Проверки конкретных команд остаются обязательными. В таблице панели отсутствуют отдельные поля количества взаимодействий, времени последней синхронизации и статуса черновика. Технический журнал не входит в этот список.

## Все 65 маршрутов Helper

Код макета указывает место смыслового пересечения. Это не согласованное новое меню. Техника означает отдельную область без публичной панели. Вложенные формы редактора мероприятия не входят в счётчик SECTIONS.

|Раздел 4.1|Вкладка 4.1|Страница Qt|Связь с ТЗ|
|---|---|---|---|
|Обзор|Обзор|Главная|A1|
|Мероприятия|Все мероприятия|Сборы|A6|
|Мероприятия|Обычные сборы|Сборы|A6|
|Мероприятия|Капты|Сборы|A6|
|Мероприятия|Календарь|Календарь|A6|
|Мероприятия|История|История|A6|
|Мероприятия|Шаблоны|Шаблоны|A6|
|Состав семьи|Все участники|Состав семьи|A2|
|Состав семьи|Руководство|Состав семьи|A2|
|Состав семьи|Профиль|Состав семьи|A3|
|Рекрутинг|Заявки|Рекрутинг|D1|
|Рекрутинг|История|Рекрутинг|D1|
|Рекрутинг|Рекрутеры|Рекрутинг|D1|
|Рекрутинг|Анкета и панель|Анкета и панель|D1|
|Персонал|Повышения|Персонал|A4|
|Персонал|Должности|Персонал|A11|
|Персонал|Взыскания|Персонал|A8|
|Персонал|Передача ресурсов|Персонал|A8|
|Персонал|Апелляции|Персонал|A8|
|Персонал|Отпуска|Отпуска|A5|
|Финансы|Начисления|Финансы|A7|
|Финансы|Ведомости|Финансовые действия|A7|
|Финансы|Калькулятор|Финансовые действия|A7|
|Финансы|Обязательства|Финансовые действия|A7|
|Финансы|Ставки каптов|Финансовые действия|A7|
|Статистика|Явки|Статистика|A1/A6|
|Статистика|Капты|Статистика|A6|
|Статистика|Коллеры|Коллеры|A1|
|Статистика|Рекрутеры|Рекрутинг|D1|
|Публикации|Создать сообщение|Создать сообщение|A9|
|Публикации|История|История публикаций|A9|
|Публикации|Оформление|Оформление|A9|
|Discord|Подключение|Подключения|A10|
|Discord|Каналы|Каналы и права|A10|
|Discord|Голосовые|Каналы и права|A10|
|Discord|Панели|Каналы и права|A9|
|Discord|Конструктор|Конструктор панелей|A9|
|Discord|Family Hub|Family Hub|A9|
|Discord|Журналы|Каналы и права|Техника|
|Discord|Профиль бота|Профиль бота|A10|
|Роли и права|Роли семьи|Каналы и права|A10|
|Роли и права|Ранги|Ранги|A4|
|Роли и права|Полномочия|Полномочия|A10|
|Роли и права|Приоритеты|Каналы и права|A6|
|Роли и права|Доступ к финансам|Доступ к финансам|A7|
|Правила семьи|Повышения|Требования|A4|
|Правила семьи|Обязанности|Полномочия|A11|
|Правила семьи|Взыскания и ресурсы|Дисциплина и апелляции|A8|
|Правила семьи|Апелляции|Дисциплина и апелляции|A8|
|Автоматизация|Мероприятия|Автоматизация RC12|A10|
|Автоматизация|Напоминания|Автоматизация RC12|A10|
|Управление данными|Статистика|Управление данными|A10|
|Управление данными|Корзина|Операции с данными|A12|
|Управление данными|Периоды|Операции с данными|A12|
|Управление данными|Финансы|Операции с данными|A7/A12|
|Управление данными|Копии|Операции с данными|A10|
|Диагностика|Состояние|Диагностика|A1|
|Диагностика|Действия семьи|Журнал действий|Техника|
|Диагностика|Технический журнал|Журнал действий|Техника|
|Диагностика|Голосовые сессии|Голосовые сессии|Техника|
|Диагностика|Рабочая история|Рабочая история|Техника|
|Приложение|Интерфейс|Приложение RC12|A10|
|Приложение|Запуск|Приложение RC12|A10|
|Приложение|Обновления|Приложение RC12|A10|
|Приложение|О программе|Приложение RC12|A10|

## Staff и Manager

Отдельных полноценных макетов для них в документах нет. Отображение данных не означает права на решение.

|Страница Staff|Получение|Действия сверх чтения|
|---|---|---|
|Обзор|overview|—|
|Состав семьи|directory|—|
|Обычные сборы|events/regular|Закрыть запись, Открыть запись, Завершить сбор, Отменить сбор|
|Капты|events/capt|Закрыть запись, Открыть запись, Отменить капт|
|Рекрутинг|work/recruitment|Назначить собеседование, Завершить собеседование, Принять, Отклонить|
|Повышения|work/promotions|Просмотр доказательств, отклонение заявки|
|Должности|work/duties|—|
|Взыскания|work/sanctions|Снять взыскание|
|Апелляции|work/appeals|Одобрить, Отклонить|
|Передачи ресурсов|claims|Проверка доказательства и решение|
|Отпуска|leave|Одобрение, отклонение, продление, завершение|
|Статистика|work/statistics|—|
|Финансы|work/finance|—|
|Публикации|work/publications|—|
|Журналы|work/journal|—|
|Голосовая активность|voice|—|

Manager сохраняет семь страниц — Обзор, Обновления, Резервные копии, Откат, Диагностика, Журналы, Обслуживание. Отдельно от профиля обслуживания в протоколе помощника разрешены `overview`, `release`, `stage`, `backups`, `backup`, `verify`, `download`, `download_verified`, `logs`, `plan`, `activate`, `rollback`. Наличие команды в списке не подтверждает полномочий на конкретной машине.

## Команды Discord

Реестр прочитан у экземпляра FamilyBot без входа в сеть. Это локальная регистрация.

|Команда|Описание в исходниках|Обработчик|
|---|---|---|
|/сбор|Создать и опубликовать сбор|majestic/bot.py:759|
|/капт|Создать капт в отдельном канале|majestic/bot.py:765|
|/выплата|Получить приватный файл выплаты за завершённый сбор|majestic/bot.py:771|
|/опубликовать_сбор|Восстановить публикацию сохранённого сбора|majestic/bot.py:794|
|/состав|Показать полный состав события в личном меню|majestic/bot.py:819|
|/сборы|Показать предстоящие сборы|majestic/bot.py:826|
|/изменить_сбор|Изменить сведения о сборе или перенести его|majestic/bot.py:839|
|/закрыть_сбор|Отменить или завершить сбор|majestic/bot.py:865|
|/статистика|Общие или индивидуальные итоги сборов|majestic/bot.py:898|
|/настройки|Настроить сервер и проверить разрешения бота|majestic/bot.py:938|
|/сообщение|Создать сообщение от имени бота в разрешённом канале|majestic/bot.py:993|
|/дисциплина|Открыть закрытую панель взысканий|majestic/bot.py:999|
|/отпуск|Открыть личный отпуск или опубликовать панель|majestic/bot.py:1014|
|/помощь|Справка по командам Cramer Helper|majestic/bot.py:1026|
|/код_привязки|Создать одноразовый код привязки аккаунта|majestic/bot.py:1032|
|/центр_управления|Показать настройки владельца|majestic/control.py:828|
|/управление|Открыть управление конкретным сбором|majestic/control.py:834|
|/шаблон|Применить, сохранить, скопировать или удалить шаблон|majestic/control.py:849|
|/личное_дело|Просмотреть личное дело или отредактировать данные игрока|majestic/control.py:891|
|/финансы|Закрытое меню выплат Cramer|majestic/service_discord.py:1050|
|/рекрутер|Личная статистика или сводка руководства|majestic/service_discord.py:1055|
|/премия_исправить|Открыть исправление расчёта премии|majestic/service_discord.py:1070|

### Конструктор, действующие адаптеры

|Ключ|Действие|
|---|---|
|leave|Мой отпуск|
|discipline|Дисциплина|
|staff_statistics|Статистика руководства|
|publication|Публикации|
|help|Помощь|
|regular|Создать сбор|
|capt|Создать капт|
|upcoming|Предстоящие сборы|
|roster|Состав мероприятия|
|manage_event|Управление мероприятием|
|contract|Файл выплаты за сбор|
|restore_event|Восстановить публикацию сбора|
|personal_record|Моё личное дело|
|finance|Финансы|
|recruitment_stats|Моя статистика рекрутинга|
|statistics|Статистика мероприятий|
|template_use|Применить шаблон сбора|

## Указатель исходников и фактических вызовов

Привязка в этой части относится к основной области модуля. Общие модули обслуживают несколько сценариев. Индекс включает все именованные def и async def, в том числе вложенные обработчики. Тестовые файлы и прототип не являются частью исполняемого продукта. Лямбды, классы и сгенерированные методы здесь не считаются отдельными функциями.

В 91 модуле majestic зарегистрирован вход в 1139 из 2121 определений при отдельном прогоне unittest под sys.monitoring в Python 3.12. Это наблюдение входа в код, **не процент готовности и не покрытие ветвей**. Символ + означает вход в текущем процессе, · означает, что вход не зафиксирован. Дочерние процессы, отдельные эксперименты и ручные проверки в этот счётчик не входят. В раскрываемых блоках рядом с именем указан номер строки исходного файла на проверенном SHA.

|Модуль|Основная область|Определений|Наблюдалось|
|---|---|---|---|
|majestic/__init__.py|A1–A12|0|0|
|majestic/app.py|A1–A12|38|16|
|majestic/attendance_scope.py|A6 D3|4|4|
|majestic/bot.py|A9 D1–D6|76|51|
|majestic/capt_discord.py|A6 D3|54|13|
|majestic/capt_results.py|A6 D3|29|27|
|majestic/capt_status.py|A6 D3|6|2|
|majestic/capt_ui.py|A6 D3|23|2|
|majestic/channels.py|A10 D1|1|1|
|majestic/compact_stats.py|A1 A6 A12|5|3|
|majestic/control.py|A9 D1–D6|68|38|
|majestic/custom_panels.py|A9 D1–D6|14|11|
|majestic/custom_panels_ui.py|A9 D1–D6|9|3|
|majestic/desktop_actions.py|A1–A12|61|19|
|majestic/diagnostics.py|A1 A10|1|1|
|majestic/discipline_discord.py|A4 A8 A11 D4 D5|55|4|
|majestic/discord_admin.py|A10 D1|25|2|
|majestic/discord_desktop.py|A1–A12|4|2|
|majestic/discord_logs.py|Техника|8|8|
|majestic/discord_profiles.py|A2 A3 D1|2|2|
|majestic/discord_response.py|A9 D1–D6|5|4|
|majestic/discord_roster.py|A6 D3|33|5|
|majestic/event_operations.py|A6 D3|4|3|
|majestic/event_wizard.py|A6 D3|43|18|
|majestic/evidence.py|A4 A8 A11 D4 D5|1|1|
|majestic/family_features.py|A2 A3 D1|36|33|
|majestic/family_hub.py|A2 A3 D1|8|6|
|majestic/family_hub_data.py|A2 A3 D1|3|3|
|majestic/family_ui.py|A2 A3 D1|14|8|
|majestic/finance_admin.py|A7 D6|15|15|
|majestic/finance_rc4.py|A7 D6|41|3|
|majestic/help_discord.py|A9 D1–D6|8|4|
|majestic/interviews.py|A2 A3 D1|2|2|
|majestic/journal.py|Manager|5|5|
|majestic/latency.py|A1 A10|3|2|
|majestic/leave.py|A5 D2|18|15|
|majestic/leave_discord.py|A5 D2|20|2|
|majestic/leave_ui.py|A5 D2|7|2|
|majestic/maintenance.py|Manager|13|12|
|majestic/maintenance_plan.py|Manager|5|5|
|majestic/maintenance_ui.py|Manager|30|25|
|majestic/manager_protocol.py|Manager|6|6|
|majestic/multiguild.py|A2 A3 D1|6|6|
|majestic/payout_discord.py|A7 D6|43|1|
|majestic/payout_ui.py|A7 D6|18|7|
|majestic/payouts.py|A7 D6|16|14|
|majestic/personal_finance.py|A7 D6|6|5|
|majestic/personnel.py|A4 A8 A11 D4 D5|52|48|
|majestic/personnel_discord.py|A4 A8 A11 D4 D5|58|10|
|majestic/personnel_ui.py|A4 A8 A11 D4 D5|21|13|
|majestic/publication_discord.py|A9 D1–D6|50|8|
|majestic/publications.py|A9 D1–D6|13|11|
|majestic/question_builder.py|A2 A3 D1|19|12|
|majestic/rank_catalog.py|A4 A8 A11 D4 D5|28|24|
|majestic/rate_preview.py|A7 D6|3|3|
|majestic/rc12_discord.py|A9 D1–D6|16|6|
|majestic/rc12_navigation.py|A1–A12|1|1|
|majestic/rc12_ui.py|A1–A12|104|70|
|majestic/rc12_workspace.py|A1–A12|9|9|
|majestic/rc3_data.py|A6 D3|3|3|
|majestic/rc4_data.py|A7 D6|18|18|
|majestic/rc7_data.py|A10 D1|12|11|
|majestic/recruitment_stats.py|A2 A3 D1|7|7|
|majestic/recruitment_ui.py|A2 A3 D1|22|12|
|majestic/registration.py|A6 D3|45|38|
|majestic/remote_desktop.py|A1 A10|35|15|
|majestic/render.py|A9 D1–D6|17|17|
|majestic/reset_discord.py|A1 A6 A12|2|2|
|majestic/reset_rc6.py|A1 A6 A12|11|11|
|majestic/server.py|A1 A10|14|10|
|majestic/server_api.py|A1 A10|12|3|
|majestic/server_manager.py|Manager|60|26|
|majestic/service_discord.py|A9 D1–D6|95|48|
|majestic/service_ui.py|A9 D1–D6|11|7|
|majestic/ssh_tunnel.py|A1 A10|1|1|
|majestic/staff_server.py|Staff|33|22|
|majestic/staff_statistics.py|Staff|8|4|
|majestic/staff_ui.py|Staff|22|14|
|majestic/statistics_admin.py|A1 A6 A12|7|7|
|majestic/statistics_rc4.py|A1 A6 A12|23|2|
|majestic/statistics_ui.py|A1 A6 A12|30|3|
|majestic/store.py|A1–A12|28|28|
|majestic/telegram.py|A10 D1|14|5|
|majestic/test_profile.py|A1 A10|6|5|
|majestic/ui.py|A1–A12|254|129|
|majestic/voice_audit.py|Техника|9|6|
|majestic/voice_ui.py|Техника|4|2|
|majestic/widgets.py|A1–A12|18|16|
|majestic/work_journal.py|Техника|1|1|
|majestic/work_journal_ui.py|Техника|3|2|
|majestic/workspace.py|A1–A12|30|28|
|run.py|Helper|0|0|
|run_manager.py|Manager|0|0|
|run_staff.py|Staff|0|0|
|scripts/acceptance/api_lab.py|Инструменты и проверки|0|0|
|scripts/acceptance/lab.py|Инструменты и проверки|2|0|
|scripts/benchmark_https.py|Инструменты и проверки|2|0|
|scripts/capture_41_rc10.py|Инструменты и проверки|7|0|
|scripts/capture_41_rc11_discord.py|Инструменты и проверки|7|0|
|scripts/capture_41_rc11_windows.py|Инструменты и проверки|1|0|
|scripts/capture_41_rc12.py|Инструменты и проверки|5|0|
|scripts/capture_41_rc12_discord.py|Инструменты и проверки|3|0|
|scripts/capture_family.py|Инструменты и проверки|3|0|
|scripts/capture_journal.py|Инструменты и проверки|1|0|
|scripts/capture_maintenance.py|Инструменты и проверки|1|0|
|scripts/capture_manager.py|Инструменты и проверки|0|0|
|scripts/capture_rc13_staff.py|Инструменты и проверки|2|0|
|scripts/capture_rc5.py|Инструменты и проверки|5|0|
|scripts/capture_rc6.py|Инструменты и проверки|6|0|
|scripts/capture_recruitment.py|Инструменты и проверки|4|0|
|scripts/capture_ui.py|Инструменты и проверки|6|0|
|scripts/check_41_rc6_upgrade.py|Инструменты и проверки|2|0|
|scripts/check_41_rc7_upgrade.py|Инструменты и проверки|2|0|
|scripts/check_headless_rc5.py|Инструменты и проверки|2|0|
|scripts/check_helper_backup.py|Инструменты и проверки|2|0|
|scripts/check_manager_ubuntu.py|Инструменты и проверки|1|0|
|scripts/check_rc3_upgrade.py|Инструменты и проверки|1|0|
|scripts/check_rc4_upgrade.py|Инструменты и проверки|1|0|
|scripts/check_rc5_upgrade.py|Инструменты и проверки|2|0|
|scripts/check_staging_rc13.py|Инструменты и проверки|4|0|
|scripts/load_test.py|Инструменты и проверки|4|0|
|scripts/manager_helper.py|Manager|39|26|
|scripts/manager_inspect.py|Manager|9|3|
|scripts/manager_replace.py|Manager|7|4|
|scripts/manual_windows.py|Инструменты и проверки|3|0|
|scripts/pair_rc12_windows.py|Инструменты и проверки|0|0|
|scripts/plan_smoke.py|Инструменты и проверки|5|0|
|scripts/qt_audit.py|Инструменты и проверки|2|0|
|scripts/run_rc12_windows_tests.py|Инструменты и проверки|1|0|
|scripts/server_backup.py|A10, Manager|7|7|
|scripts/test_maintenance_lab.py|Инструменты и проверки|2|0|

### Методы и обработчики по файлам

<details>
<summary>majestic/app.py · A1–A12 · 16 из 38</summary>

```text
+ 24 log_traceback
· 32 credential_store
+ 44 BotThread.__init__
· 53 BotThread.run
· 69 BotThread.serve
+ 103 BotThread.inventory_error
· 107 BotThread.log_async_error
· 113 BotThread.stop
+ 127 Job.__init__
+ 132 Job.run
+ 141 Window.button
· 149 Window.run_registry
· 153 Window.toggle_autostart
+ 167 Window.submit
+ 182 Window.deliver_job
+ 189 Window.job_error
+ 195 Window.job_finished
+ 204 Window.read_log
· 212 Window.backup_snapshot
· 220 Window.backup
· 229 Window.saved_token
· 237 Window.discord_token
· 246 Window.first_run
· 254 Window.configure_token
· 271 Window.start_bot
· 301 Window.set_telegram_state
+ 305 Window.set_state
· 309 Window.stop_bot
· 314 Window.restart_bot
· 318 Window.bot_finished
+ 327 Window.controls
· 335 Window.tray_clicked
+ 341 Window.closeEvent
+ 348 Window.quit
· 357 configure_fonts
+ 373 migrate_data_directory
· 409 main
· 495 main → check
```
</details>

<details>
<summary>majestic/attendance_scope.py · A6 D3 · 4 из 4</summary>

```text
+ 6 observed_scope
+ 34 freeze_scope
+ 44 enroll_late
+ 49 scope_totals
```
</details>

<details>
<summary>majestic/bot.py · A9 D1–D6 · 51 из 76</summary>

```text
+ 25 EventView.__init__
+ 43 EventView.__init__ → callback
· 71 EventView.on_error
+ 76 feedback
+ 87 FamilyBot.__init__
+ 113 FamilyBot.check_app_guild
+ 119 FamilyBot.require_guild
+ 123 FamilyBot.event_lock
+ 126 FamilyBot.call
+ 131 FamilyBot.setup_hook
· 175 FamilyBot.on_guild_join
· 183 FamilyBot.on_guild_remove
+ 186 FamilyBot.update_member_profiles
+ 196 FamilyBot.on_member_join
+ 202 FamilyBot.on_member_remove
+ 209 FamilyBot.reconcile_recruitment_membership
+ 218 FamilyBot.on_member_update
· 226 FamilyBot.on_voice_state_update
· 239 FamilyBot.on_user_update
· 244 FamilyBot.on_raw_message_delete
· 252 FamilyBot.on_guild_channel_create
· 255 FamilyBot.on_guild_channel_update
· 258 FamilyBot.on_guild_channel_delete
· 261 FamilyBot.on_guild_role_create
· 264 FamilyBot.on_guild_role_update
· 268 FamilyBot.on_guild_role_delete
+ 273 FamilyBot.sync_rank_members
· 280 FamilyBot.on_ready
· 318 FamilyBot.on_resumed
· 326 FamilyBot.on_disconnect
+ 329 FamilyBot.close
+ 333 FamilyBot.checked_event
+ 348 FamilyBot.system_owner_id
+ 355 FamilyBot.require_owner
+ 359 FamilyBot.tier
+ 377 FamilyBot.can_manage
+ 381 FamilyBot.personal_status
+ 425 FamilyBot.queue_card
· 429 FamilyBot.queue_card → worker
+ 445 FamilyBot.player_action
+ 489 FamilyBot.presentation
· 543 FamilyBot.embed
· 546 FamilyBot.resolve_local_images
· 584 FamilyBot.resolve_assets
+ 605 FamilyBot.remove_extra_cards
· 614 FamilyBot.channel
+ 617 FamilyBot.refresh
+ 658 FamilyBot.reminders
+ 664 FamilyBot.reminder_tick
· 722 FamilyBot.wait_for_discord
+ 726 FamilyBot.role_mention
· 731 suggest_events
+ 751 register
+ 755 register → on_error
+ 761 register → create
+ 767 register → create_capt
+ 774 register → contract
+ 775 register → contract → authorize
· 791 register → finished_contracts
+ 797 register → republish
+ 822 register → event_roster
+ 828 register → upcoming
+ 842 register → edit
+ 870 register → close_event
· 891 register → active_managed_events
· 895 register → roster_events
+ 901 register → statistics
+ 940 register → settings
+ 995 register → publication_command
+ 1002 register → discipline_command
+ 1016 register → leave_command
+ 1028 register → help_command
+ 1034 register → link_code
+ 1040 refresh_after_write
+ 1049 missing_permissions
+ 1058 publish
```
</details>

<details>
<summary>majestic/capt_discord.py · A6 D3 · 13 из 54</summary>

```text
+ 9 reviewer
+ 20 capt_administrator
· 26 finish_menu
· 40 finish_menu → choose
· 41 finish_menu → choose → run
+ 74 CombatInput.__init__
+ 81 CombatInput.on_submit
+ 88 CaptCompletion.__init__
+ 95 CaptCompletion.check
+ 104 CaptCompletion.show
+ 127 CaptCompletion.show → turn
+ 128 CaptCompletion.show → turn → move
+ 137 CaptCompletion.show → edit
+ 148 CaptCompletion.show → finish
· 163 CaptCompletion.show → outcome
· 173 CaptEdit.__init__
· 196 CaptEdit.on_submit
· 241 capt_target
· 262 capt_target → choose
· 271 capt_target → navigate
· 272 capt_target → navigate → turn
· 279 capt_target → search
· 283 capt_target → search → apply
· 286 capt_target → back
· 295 manage_results
· 307 manage_results → action
· 308 manage_results → action → run
· 347 manage_results → settlement
· 352 manage_results → view_players
· 359 manage_results → remove
· 364 manage_results → remove → approve
+ 381 CaptView.__init__
· 384 CaptView.__init__ → submit
· 392 CaptView.__init__ → manage
· 395 CaptView.__init__ → own
· 415 CaptFinanceForm.__init__
· 419 CaptFinanceForm.on_submit
· 433 capt_day_menu
· 447 capt_day_menu → selection
· 452 capt_day_menu → navigate
· 453 capt_day_menu → navigate → turn
· 461 capt_day_menu → preview
· 466 capt_day_menu → open_sheet
· 468 capt_day_menu → open_sheet → opened
· 483 preview_day
· 488 preview_day → refresh
· 501 preview_day → back
· 506 preview_day → confirm
+ 520 finance_authorize
· 539 CaptSheetDecision.__init__
· 543 CaptSheetDecision.on_submit
· 550 capt_finance_panel
· 556 capt_finance_panel → action
· 557 capt_finance_panel → action → run
```
</details>

<details>
<summary>majestic/capt_results.py · A6 D3 · 27 из 29</summary>

```text
+ 40 whole
+ 46 combat_number
+ 57 capt_payment
+ 67 reason_text
+ 75 CaptResults.migrate_capt
+ 88 CaptResults._capt_rate
+ 93 CaptResults._damage_rate
+ 97 CaptResults.capt_finish_preview
+ 102 CaptResults._finish_preview
+ 138 CaptResults.complete_capt_results
+ 154 CaptResults._capt_event
+ 166 CaptResults._capt_legacy_paid
+ 172 CaptResults._capt_sheet_state
+ 177 CaptResults._capt_log
+ 183 CaptResults.finish_capt
+ 214 CaptResults._capt_details
+ 246 CaptResults.capt_sync_pending
· 250 CaptResults.capt_synced
+ 254 CaptResults.capt_detail
+ 258 CaptResults.capt_change
+ 358 CaptResults._capt_dates
+ 367 CaptResults.capt_day
+ 383 CaptResults._capt_preview
+ 455 CaptResults.capt_preview
· 461 CaptResults.capt_blocking_sheets
+ 467 CaptResults.capt_sheet
+ 472 CaptResults._capt_get_sheet
+ 478 CaptResults.capt_sheet_action
+ 541 CaptResults.capt_statistics
```
</details>

<details>
<summary>majestic/capt_status.py · A6 D3 · 2 из 6</summary>

```text
+ 9 status_model
· 41 personal_capture
· 50 personal_capture → state
· 73 personal_capture → select
+ 83 add_status_button
· 84 add_status_button → status
```
</details>

<details>
<summary>majestic/capt_ui.py · A6 D3 · 2 из 23</summary>

```text
+ 16 CaptPages.capt_settings
+ 49 CaptPages.capt_settings → values
· 54 CaptPages.capt_settings → check
· 57 CaptPages.capt_settings → check → show
· 83 CaptPages.capt_settings → check → show → saved
· 100 CaptPages.capt_finish_dialog
· 124 CaptPages.capt_finish_results
· 141 CaptPages.capt_finish_results → preview
· 147 CaptPages.capt_finish_results → preview → show
· 163 CaptPages.capt_review_dialog
· 176 CaptPages.capt_review_dialog → run
· 180 CaptPages.capt_review_dialog → revision
· 228 CaptPages.capt_review_dialog → unlock
· 236 CaptPages.capt_day_dialog
· 249 CaptPages.capt_day_dialog → draw
· 252 CaptPages.capt_day_dialog → render
· 279 CaptPages.capt_day_dialog → render → export
· 286 CaptPages.capt_day_dialog → render → export → save
· 307 CaptPages.capt_preview_dialog
· 312 CaptPages.capt_preview_dialog → detail
· 334 CaptPages.capt_sheet_dialog
· 344 CaptPages.capt_sheet_dialog → apply
· 357 CaptPages.capt_sheet_dialog → apply → saved
```
</details>

<details>
<summary>majestic/channels.py · A10 D1 · 1 из 1</summary>

```text
+ 9 configured_text_channel
```
</details>

<details>
<summary>majestic/compact_stats.py · A1 A6 A12 · 3 из 5</summary>

```text
· 8 RoundAvatar.setPixmap
+ 26 CompactTrend.__init__
· 34 CompactTrend.paintEvent
+ 67 RecruitmentTrend.__init__
+ 73 RecruitmentTrend.paintEvent
```
</details>

<details>
<summary>majestic/control.py · A9 D1–D6 · 38 из 68</summary>

```text
+ 20 card
+ 24 wizard_reply
+ 53 reply
+ 57 add_button
+ 64 guard
· 69 log_interaction_error
+ 75 can_report_interaction_error
· 85 SafeView.on_error
· 91 SafeModal.on_error
+ 97 ControlView.__init__
+ 106 ControlView.__init__ → action
+ 118 ControlView.handle
+ 145 event_label
+ 149 choose_event
· 168 choose_event → selected
· 182 EventForm.__init__
· 190 EventForm.on_submit
+ 212 CreateEventForm.__init__
· 220 CreateEventForm.on_submit
+ 227 submit_event
+ 250 submit_event → publish_confirmed
+ 258 ConfirmView.__init__
+ 266 ConfirmView.accept
· 274 ConfirmView.cancel
+ 282 notification_roles
+ 294 create_event
+ 335 audit
+ 352 show_event
+ 364 EventControl.__init__
+ 373 EventControl.build
· 391 EventControl.build → action
· 397 EventControl.build → select
+ 411 EventControl.build → action
+ 415 EventControl.handle
· 432 EventControl.handle → back
+ 452 EventControl.handle → commit
· 479 SlotsForm.__init__
· 484 SlotsForm.on_submit
· 492 SlotsForm.on_submit → commit
· 513 in_event_voice
+ 521 MemberSearch.__init__
+ 525 MemberSearch.on_submit
+ 550 MemberSearch.on_submit → selected
+ 555 MemberSearch.on_submit → selected → commit
+ 593 member_action_panel
· 609 member_action_panel → check
· 618 member_action_panel → apply
· 631 member_action_panel → turn
· 632 member_action_panel → turn → navigate
· 640 member_action_panel → search
· 643 member_action_panel → search → entered
· 647 member_action_panel → back
· 657 MemberActionView.__init__
· 661 MemberActionView.__init__ → selected
· 664 MemberActionView.__init__ → selected → commit
+ 689 statistics
· 699 templates
· 710 templates → selected
· 720 update_panel
+ 780 maintenance
+ 825 register_control
+ 830 register_control → panel
+ 837 register_control → manage
· 845 register_control → manageable
+ 855 register_control → template
+ 880 register_control → template → commit
· 887 register_control → template_events
+ 893 register_control → profile
```
</details>

<details>
<summary>majestic/custom_panels.py · A9 D1–D6 · 11 из 14</summary>

```text
+ 44 panel_spec
+ 67 CustomPanels.migrate_custom_panels
+ 71 CustomPanels.custom_panels
+ 76 CustomPanels.custom_panel
+ 82 CustomPanels.custom_panel_save
+ 92 CustomPanels.custom_panel_disable
· 99 invoke_adapter
· 121 invoke_adapter → submit
+ 139 panel_view
+ 143 panel_view → authorize
+ 161 panel_view → click
· 164 panel_view → click → recheck
+ 173 publish_custom_panel
+ 201 publish_custom_panel → save
```
</details>

<details>
<summary>majestic/custom_panels_ui.py · A9 D1–D6 · 3 из 9</summary>

```text
+ 12 draw_custom_panels
+ 50 draw_custom_panels → invoke
· 53 draw_custom_panels → update_preview
· 64 draw_custom_panels → selected
· 68 draw_custom_panels → fill
+ 90 draw_custom_panels → load
· 91 draw_custom_panels → load → rendered
· 103 draw_custom_panels → publish
· 120 draw_custom_panels → disable
```
</details>

<details>
<summary>majestic/desktop_actions.py · A1–A12 · 19 из 61</summary>

```text
· 20 eligible_event_member
+ 38 DesktopActions.resolve_guild
+ 51 DesktopActions.operator
· 72 DesktopActions.set_system_owner
· 83 DesktopActions.toggle_guild
· 92 DesktopActions.manage_trash
· 99 DesktopActions.invitation
· 106 DesktopActions.change_caller
· 131 DesktopActions.review_recruitment
· 137 DesktopActions.review_recruitment → authorize
· 145 DesktopActions.edit_recruitment_static
+ 150 DesktopActions.edit_recruitment_identity
+ 156 DesktopActions.change_family_roles
+ 161 DesktopActions.apply_family_roles
· 216 DesktopActions.edit_family_identity
· 221 DesktopActions.refresh_members
+ 226 DesktopActions.sync_directory
+ 235 DesktopActions.save_routes
+ 240 DesktopActions.apply_routes
· 288 DesktopActions.check_routes
+ 331 DesktopActions.validate_log_routes
+ 346 DesktopActions.check_log_routes
+ 351 DesktopActions.save_log_routes
· 359 DesktopActions.personnel_settings
· 381 DesktopActions.combined_logs
· 402 DesktopActions.personnel_baseline
· 416 DesktopActions.save_rank_priorities
· 424 DesktopActions.service_roles
+ 430 DesktopActions.validate_service_roles
+ 461 DesktopActions.configure_service
+ 466 DesktopActions.apply_service_options
+ 482 DesktopActions.publish_service
· 495 DesktopActions.desktop_work_journal
· 507 DesktopActions.desktop_custom_panels
· 532 DesktopActions.desktop_leave_policy
· 544 DesktopActions.desktop_leave_rows
· 549 DesktopActions.desktop_leave_action
· 555 DesktopActions.desktop_voice_audit
· 571 DesktopActions.desktop_publish_leave
· 577 DesktopActions.publish_statistics
· 584 DesktopActions.publish_family_hub
+ 592 DesktopActions.statistics_reset
· 621 DesktopActions.desktop_finance_cleanup
· 630 DesktopActions.reset_statistics_period
· 635 DesktopActions.archive_test_rows
· 643 DesktopActions.diagnose_discord
· 665 DesktopActions.check_service
· 693 DesktopActions.publish_control
· 703 DesktopActions.test_embed
· 715 DesktopActions.attendance_admin
+ 731 DesktopActions.update_bot_identity
· 755 DesktopActions.add_late_member
+ 772 DesktopActions.desktop_bonus
· 783 DesktopActions.export_contract
+ 791 DesktopActions.desktop_event
· 879 DesktopActions.desktop_action
· 903 DesktopActions.save_capt_settings
· 912 DesktopActions.desktop_settlement
· 919 DesktopActions.desktop_payout
· 924 DesktopActions.desktop_capt
· 949 DesktopActions.desktop_capt_sheet
```
</details>

<details>
<summary>majestic/diagnostics.py · A1 A10 · 1 из 1</summary>

```text
+ 14 local_diagnostics
```
</details>

<details>
<summary>majestic/discipline_discord.py · A4 A8 A11 D4 D5 · 4 из 55</summary>

```text
· 17 case_text
· 29 add_picker
· 35 add_picker → choose
· 42 paging
· 43 paging → earlier
· 46 paging → later
· 55 decimal_entry
· 61 my_sanctions
· 67 my_sanctions → select
· 70 my_sanctions → change
· 73 my_sanctions → back
· 77 my_sanctions → turn
· 91 personal_sanction
· 101 personal_sanction → claim
· 104 personal_sanction → claim → submit
· 116 personal_sanction → claim → reordered
· 134 personal_sanction → transfer
· 137 personal_sanction → appeal
· 140 personal_sanction → back
· 148 personal_sanction → archive
+ 164 staff_access
+ 183 persistent_discipline_view
+ 186 persistent_discipline_view → open_panel
+ 195 discipline_panel
· 200 discipline_panel → active
· 203 discipline_panel → history
· 206 discipline_panel → search
· 209 discipline_panel → search → apply
· 214 discipline_panel → issue
· 217 discipline_panel → review
· 220 discipline_panel → turn
· 228 discipline_panel → select
· 238 discipline_panel → select
· 257 discipline_targets
· 265 discipline_targets → choose
· 271 discipline_targets → search
· 274 discipline_targets → search → apply
· 279 discipline_targets → move
· 282 discipline_targets → back
· 298 issue_target
· 311 issue_form
· 315 issue_form → pick
· 319 issue_form → pick → preview
· 331 issue_form → pick → preview → save
· 338 issue_form → pick → preview → back
· 355 issue_form → back
· 363 staff_case
· 368 staff_case → back
· 371 staff_case → remove
· 374 staff_case → remove → submit
· 393 review_claim
· 399 review_claim → decide
· 402 review_claim → decide → submit
· 416 review_claim → back
· 432 deliver_discipline_notifications
```
</details>

<details>
<summary>majestic/discord_admin.py · A10 D1 · 2 из 25</summary>

```text
+ 14 authorize
· 24 settings_menu
· 28 settings_menu → channels
· 30 settings_menu → data
· 37 channels_menu
· 47 channels_menu → verify
· 67 channels_menu → draw
· 72 channels_menu → choose
· 73 channels_menu → choose → selected
· 90 channels_menu → check
· 95 channels_menu → save
· 103 channels_menu → back
· 107 channels_menu → publish
· 122 data_menu
· 135 history_menu
· 144 history_menu → selected
· 157 deletion_menu
· 161 deletion_menu → remove
· 178 finance_modes
· 190 finance_confirmation
· 199 finance_confirmation → draw
· 210 finance_confirmation → backup
· 218 finance_confirmation → confirm
+ 231 FinanceCleanupModal.__init__
· 240 FinanceCleanupModal.on_submit
```
</details>

<details>
<summary>majestic/discord_desktop.py · A1–A12 · 2 из 4</summary>

```text
· 15 DiscordDesktopActions.upload_logo
+ 30 DiscordDesktopActions.inventory
+ 37 DiscordDesktopActions.inventory → read_guild
· 99 DiscordDesktopActions.inventory_error
```
</details>

<details>
<summary>majestic/discord_logs.py · Техника · 8 из 8</summary>

```text
+ 16 log_text
+ 24 log_channel
+ 42 member_embed
+ 64 decision_embed
+ 90 synchronize
+ 158 reconcile_discord_logs
+ 174 observe_member
+ 178 observe_member → stamp
```
</details>

<details>
<summary>majestic/discord_profiles.py · A2 A3 D1 · 2 из 2</summary>

```text
+ 4 parse_nickname
+ 11 sync_directory
```
</details>

<details>
<summary>majestic/discord_response.py · A9 D1–D6 · 4 из 5</summary>

```text
+ 13 committed
+ 18 was_committed
· 22 visible_error
+ 27 acknowledge
+ 32 report_error
```
</details>

<details>
<summary>majestic/discord_roster.py · A6 D3 · 5 из 33</summary>

```text
+ 7 roster_identity
+ 16 roster
· 29 roster → turn
· 30 roster → turn → callback
+ 47 add_roster_button
· 48 add_roster_button → open_roster
+ 53 owner_check
+ 60 owner_menu
· 66 owner_menu → settings
· 69 owner_menu → settings → submit
· 93 owner_menu → review_roles
· 96 owner_menu → review_roles → submit
· 113 owner_menu → family
· 117 owner_menu → rate
· 121 owner_menu → event_routes
· 124 owner_menu → event_routes → parse_ids
· 127 owner_menu → event_routes → save
· 148 owner_menu → event_routes → render_ids
· 157 owner_menu → recruitment
· 160 owner_menu → recruitment → save
· 200 family_list
· 212 family_list → choose
· 216 family_list → turn
· 217 family_list → turn → move
· 220 family_list → search
· 222 family_list → search → apply
· 233 family_member
· 241 family_member → edit
· 243 family_member → edit → apply
· 251 family_member → manage_roles
· 257 family_member → manage_roles → apply
· 267 family_member → manage_roles → apply → execute
· 277 family_member → back
```
</details>

<details>
<summary>majestic/event_operations.py · A6 D3 · 3 из 4</summary>

```text
+ 8 EventOperations.process_replacements
· 28 EventOperations.accept_replacement
+ 46 EventOperations.has_replacement_offer
+ 51 EventOperations.contract_payout
```
</details>

<details>
<summary>majestic/event_wizard.py · A6 D3 · 18 из 43</summary>

```text
· 20 DraftDetails.__init__
· 27 DraftDetails.on_submit
· 42 DraftTime.__init__
· 47 DraftTime.on_submit
· 60 Composition.__init__
· 67 Composition.on_submit
· 83 Rates.__init__
· 88 Rates.on_submit
· 98 Timing.__init__
· 103 Timing.on_submit
+ 116 RoutingForm.__init__
· 132 RoutingForm.on_submit
+ 154 EventDraft.__init__
+ 183 EventDraft.check
+ 190 EventDraft.view
+ 193 EventDraft.bind
+ 196 EventDraft.bind → run
+ 205 EventDraft.button
+ 208 EventDraft.routing
· 213 EventDraft.details
· 216 EventDraft.custom
+ 219 EventDraft.persist
· 223 EventDraft.cancel
+ 228 EventDraft.show
+ 233 EventDraft.show → shortcut
+ 234 EventDraft.show → shortcut → choose
· 252 EventDraft.show → choose
· 273 EventDraft.composition
+ 276 EventDraft.rates
· 279 EventDraft.check_rates
· 283 EventDraft.payout
· 287 EventDraft.payout → edit
· 290 EventDraft.payout → reset
· 303 EventDraft.advanced
· 306 EventDraft.regular_settings
· 318 EventDraft.regular_cutoff
· 322 EventDraft.regular_cutoff → save
· 331 EventDraft.timing
+ 334 EventDraft.destination
+ 345 EventDraft.payload
+ 359 EventDraft.preview
+ 380 EventDraft.publish
+ 400 open_event_wizard
```
</details>

<details>
<summary>majestic/evidence.py · A4 A8 A11 D4 D5 · 1 из 1</summary>

```text
+ 10 screenshot
```
</details>

<details>
<summary>majestic/family_features.py · A2 A3 D1 · 33 из 36</summary>

```text
+ 21 calc_bonus
+ 36 recruitment_questions
+ 40 validate_questions
+ 64 FamilyFeatures.service_panel
+ 71 FamilyFeatures.freeze_finance
+ 80 FamilyFeatures.save_service_options
+ 91 FamilyFeatures.payout_candidates
+ 104 FamilyFeatures.finance_events
+ 123 FamilyFeatures._finance_rows
+ 133 FamilyFeatures.finance_lineup
· 137 FamilyFeatures.bonus_revision
+ 142 FamilyFeatures.finance_defaults
+ 154 FamilyFeatures._current_static
+ 176 FamilyFeatures.bonus_preview
+ 187 FamilyFeatures._bonus
+ 205 FamilyFeatures._require_regular_premium
+ 209 FamilyFeatures.bonus_export
+ 235 FamilyFeatures._check_draft_version
+ 239 FamilyFeatures.recruitment_draft
+ 262 FamilyFeatures._finish_recruitment_draft
+ 269 FamilyFeatures.cancel_recruitment_draft
+ 279 FamilyFeatures.recruitment_submit
+ 309 FamilyFeatures._require_available_recruitment_static
+ 330 FamilyFeatures.edit_recruitment_static
+ 333 FamilyFeatures.edit_recruitment_identity
+ 365 FamilyFeatures.recruitment_row
· 374 FamilyFeatures.recruitment_by_message
+ 380 FamilyFeatures.recruitment_rows
+ 387 FamilyFeatures.accept_recruitment_by_membership
+ 401 FamilyFeatures.recruitment_pending_messages
· 406 FamilyFeatures.queue_text_recruitment_cards
+ 413 FamilyFeatures.recruitment_message
+ 419 FamilyFeatures.recruitment_lifecycle
+ 445 FamilyFeatures.recruitment_action
+ 480 FamilyFeatures.recruitment_report
+ 544 FamilyFeatures.recruiter_stats
```
</details>

<details>
<summary>majestic/family_hub.py · A2 A3 D1 · 6 из 8</summary>

```text
+ 11 events_text
+ 17 kills_text
+ 22 hub_embed
+ 58 hub_view
+ 62 hub_view → action
· 86 hub_view → action → back
· 96 hub_private
+ 101 refresh_hub
```
</details>

<details>
<summary>majestic/family_hub_data.py · A2 A3 D1 · 3 из 3</summary>

```text
+ 6 FamilyHubData.hub_events
+ 15 FamilyHubData.personal_paid
+ 33 FamilyHubData.personal_finances
```
</details>

<details>
<summary>majestic/family_ui.py · A2 A3 D1 · 8 из 14</summary>

```text
+ 15 member_name
+ 20 FamilyPage.setup_family_page
+ 96 FamilyPage.set_family_list_visible
+ 106 FamilyPage.reset_family_page
+ 110 FamilyPage.step_family
· 114 FamilyPage.toggle_family_management
+ 121 FamilyPage.draw_family_page
+ 153 FamilyPage.draw_family_page → sort_key
+ 197 FamilyPage.open_family_member
· 202 FamilyPage.manage_family_roles
· 209 FamilyPage.family_role_dialog
· 233 FamilyPage.family_role_dialog → failed
· 240 FamilyPage.family_identity_dialog
· 258 FamilyPage.family_log_dialog
```
</details>

<details>
<summary>majestic/finance_admin.py · A7 D6 · 15 из 15</summary>

```text
+ 25 FinanceAdministration._finance_hidden
+ 29 FinanceAdministration.finance_overview
+ 44 FinanceAdministration._regular_due
+ 54 FinanceAdministration._capture_due
+ 57 FinanceAdministration._capture_due_players
+ 72 FinanceAdministration.discord_regular_dues
+ 88 FinanceAdministration.discord_capture_dues
+ 103 FinanceAdministration._finance_plan
+ 133 FinanceAdministration.finance_cleanup_plan
+ 138 FinanceAdministration.prepare_finance_cleanup
+ 161 FinanceAdministration.apply_finance_cleanup
+ 165 FinanceAdministration.apply_finance_cleanup → operation
+ 199 FinanceAdministration._invalidate_finance_panels
+ 204 FinanceAdministration.event_deletion_preview
+ 208 FinanceAdministration._event_deletion_preview
```
</details>

<details>
<summary>majestic/finance_rc4.py · A7 D6 · 3 из 41</summary>

```text
+ 19 finance_view
+ 23 finance_view → open_section
+ 45 finance_back
· 50 event_list
· 59 event_list → selected
· 64 event_list → turn
· 65 event_list → turn → go
· 72 event_list → back
· 78 event_list → obligations
· 81 event_list → history
· 92 EventPayout.__init__
· 99 EventPayout.show
· 107 EventPayout.show → back
· 119 EventPayout.show → select
· 125 EventPayout.show → turn
· 126 EventPayout.show → turn → go
· 134 EventPayout.show → members
· 136 EventPayout.show → parameters
· 138 EventPayout.show → parameters → save
· 145 EventPayout.show → export
· 146 EventPayout.show → export → send
· 173 statement
· 183 statement → back
· 186 statement → download
· 194 statement → apply
· 195 statement → apply → confirm
· 197 statement → apply → confirm → commit
· 233 capt_list
· 242 capt_list → open_day
· 249 capt_list → pick
· 253 capt_list → select_day
· 254 capt_list → select_day → show
· 259 capt_list → date_form
· 261 capt_list → date_form → submit
· 266 capt_list → all_events
· 272 capt_list → prev
· 276 capt_list → next_page
· 286 capt_list → export
· 293 capt_list → history
· 296 capt_list → back
· 302 capt_list → obligations
```
</details>

<details>
<summary>majestic/help_discord.py · A9 D1–D6 · 4 из 8</summary>

```text
· 35 SearchHelp.__init__
· 39 SearchHelp.on_submit
+ 45 HelpView.__init__
· 55 HelpView.__init__ → selected_group
+ 70 HelpView.__init__ → selected_command
· 82 HelpView.__init__ → search
+ 87 HelpView.check
+ 93 show_help
```
</details>

<details>
<summary>majestic/interviews.py · A2 A3 D1 · 2 из 2</summary>

```text
+ 8 interview_channels
+ 23 invitation
```
</details>

<details>
<summary>majestic/journal.py · Manager · 5 из 5</summary>

```text
+ 13 local_details
+ 23 ssh_details
+ 37 failure
+ 71 decode
+ 100 rows
```
</details>

<details>
<summary>majestic/latency.py · A1 A10 · 2 из 3</summary>

```text
· 13 network_sample
+ 37 summary
+ 45 diagnose
```
</details>

<details>
<summary>majestic/leave.py · A5 D2 · 15 из 18</summary>

```text
+ 34 leave_policy
+ 39 day_window
+ 52 pause_spans
+ 60 promotion_clock
+ 65 promotion_clock → wall_time
+ 77 LeaveData.migrate_leave
· 81 LeaveData.leave_policy
+ 85 LeaveData.save_leave_policy
+ 101 LeaveData._leave_audit
+ 109 LeaveData._leave_overlap
+ 115 LeaveData.leave_submit
+ 139 LeaveData.leave_action
+ 172 LeaveData.leave_expire
+ 190 LeaveData.leave_rows
+ 200 LeaveData.leave_dm_pending
+ 207 LeaveData.leave_dm_transition
· 214 LeaveData.leave_role_state
· 222 LeaveData.leave_role_track
```
</details>

<details>
<summary>majestic/leave_discord.py · A5 D2 · 2 из 20</summary>

```text
· 14 scope
· 18 reviewer
· 26 leave_menu
· 34 leave_menu → request
· 38 leave_menu → request → submit
· 53 leave_menu → end
· 64 leave_menu → extend
· 67 leave_menu → extend → submit
· 85 review_leaves
· 92 review_leaves → select
· 99 leave_review
· 104 leave_review → decision
· 107 leave_review → decision → submit
· 121 leave_review → select
+ 130 leave_view
· 133 leave_view → open_menu
· 141 publish_leave
· 155 notify_leave
· 177 validate_leave_role
+ 207 sync_leave_roles
```
</details>

<details>
<summary>majestic/leave_ui.py · A5 D2 · 2 из 7</summary>

```text
+ 9 draw_leave
+ 33 draw_leave → invoke
· 36 draw_leave → publish
· 49 draw_leave → save_policy
· 60 draw_leave → setup
· 69 draw_leave → decisions
· 91 draw_leave → show
```
</details>

<details>
<summary>majestic/maintenance.py · Manager · 12 из 13</summary>

```text
+ 23 discover_target
+ 37 candidate
+ 46 Admin.__init__
+ 58 Admin.call
+ 106 compatible
+ 115 backup_state
+ 133 plan
· 163 release_check
+ 177 diagnose
+ 179 diagnose → add
+ 276 profile_id
+ 281 record_event
+ 288 history
```
</details>

<details>
<summary>majestic/maintenance_plan.py · Manager · 5 из 5</summary>

```text
+ 11 validate_inventory
+ 33 operator_overview
+ 50 actions
+ 62 preflight
+ 107 run_preflight
```
</details>

<details>
<summary>majestic/maintenance_ui.py · Manager · 25 из 30</summary>

```text
+ 37 Maintenance.__init__
+ 59 Maintenance.__init__ → page
+ 120 Maintenance.lock
+ 127 Maintenance.reset
+ 132 Maintenance.observe
+ 135 Maintenance.clear_view
· 156 Maintenance.use_operator
· 165 Maintenance.connection
+ 171 Maintenance.start
+ 183 Maintenance.start → inspect
+ 190 Maintenance.present
+ 211 Maintenance.show_detail
+ 216 Maintenance.receive_logs
+ 223 Maintenance.filter_logs
· 232 Maintenance.refresh
· 241 Maintenance.refresh → received
· 251 Maintenance.copy
+ 255 Maintenance.plan_step
+ 267 Maintenance.prepare
+ 287 Maintenance.prepare → run
+ 294 Maintenance.plan_error
+ 305 Maintenance.plan_ready
+ 324 Maintenance.render_actions
+ 348 Maintenance.change
+ 366 Maintenance.change → apply
+ 382 Maintenance.change → done
+ 393 Maintenance.failure
+ 397 Maintenance.snapshot
+ 415 Maintenance.report_data
+ 427 Maintenance.export
```
</details>

<details>
<summary>majestic/manager_protocol.py · Manager · 6 из 6</summary>

```text
+ 11 silent_process_options
+ 20 ssh_arguments
+ 30 ManagerConnection.__init__
+ 34 ManagerConnection.verified_download
+ 60 ManagerConnection.request
+ 105 ManagerConnection.journal_request
```
</details>

<details>
<summary>majestic/multiguild.py · A2 A3 D1 · 6 из 6</summary>

```text
+ 17 MultiGuild.remember_guild
+ 22 MultiGuild.guild_info
+ 26 MultiGuild.guild_enabled
+ 33 MultiGuild.set_guild_enabled
+ 39 MultiGuild.notes
+ 46 MultiGuild.trash_operation
```
</details>

<details>
<summary>majestic/payout_discord.py · A7 D6 · 1 из 43</summary>

```text
· 12 FinanceSession.__init__
· 17 FinanceSession.check
· 22 InputForm.__init__
· 31 InputForm.on_submit
· 35 player_search
+ 40 selected_page
· 45 Calculator.__init__
· 54 Calculator.show
· 73 Calculator.show → check
· 83 Calculator.show → changed
· 90 Calculator.show → turn
· 91 Calculator.show → turn → change
· 97 Calculator.show → parameters
· 99 Calculator.show → parameters → apply
· 108 Calculator.show → search
· 110 Calculator.show → search → apply
· 118 Calculator.show → all_members
· 119 Calculator.show → all_members → change
· 141 Calculator.show → export
· 151 Calculator.show → history
· 154 Calculator.show → back
· 161 Calculator.history
· 169 Calculator.history → opened
· 174 Calculator.history → turn
· 175 Calculator.history → turn → move
· 183 Calculator.history → back
· 189 Calculator.history_item
· 195 Calculator.history_item → perform
· 196 Calculator.history_item → perform → command
· 198 Calculator.history_item → perform → command → commit
· 226 summary
· 232 txt_preview
· 236 rate_form
· 238 rate_form → owner
· 252 rate_form → select
· 262 rate_form → fields
· 265 rate_form → fields → preview
· 298 rate_form → fields → preview → draw
· 308 rate_form → fields → preview → apply
· 324 rate_form → fields → preview → cancel
· 335 rate_form → fields → preview → turn
· 336 rate_form → fields → preview → turn → move
· 347 rate_form → back
```
</details>

<details>
<summary>majestic/payout_ui.py · A7 D6 · 7 из 18</summary>

```text
+ 16 RecipientScroll.resizeEvent
+ 23 PayoutPages.payout_calculator
+ 106 PayoutPages.payout_calculator → payload
+ 109 PayoutPages.payout_calculator → calculate
+ 124 PayoutPages.payout_calculator → calculate → show
· 136 PayoutPages.payout_calculator → changed
+ 144 PayoutPages.payout_calculator → toggle
+ 158 PayoutPages.payout_calculator → filter_rows
· 178 PayoutPages.payout_calculator → all_members
· 198 PayoutPages.payout_calculator → preview
· 200 PayoutPages.payout_calculator → preview → show
· 203 PayoutPages.payout_calculator → preview → show → done
· 217 PayoutPages.payout_calculator → confirm_export
· 223 PayoutPages.payout_snapshot
· 237 PayoutPages.payout_history_dialog
· 257 PayoutPages.payout_item
· 268 PayoutPages.payout_item → apply
· 281 PayoutPages.payout_item → apply → done
```
</details>

<details>
<summary>majestic/payouts.py · A7 D6 · 14 из 16</summary>

```text
+ 13 fingerprint
+ 17 decimal_input
+ 25 Payouts.migrate_payouts
+ 45 Payouts.finance_history
· 71 Payouts.legacy_finance_file
+ 88 Payouts._pay_players
+ 98 Payouts._pay_preview
+ 137 Payouts.payout_preview
+ 142 Payouts._manual_saved
+ 148 Payouts.payout_record
+ 152 Payouts.payout_history
+ 160 Payouts.payout_action
+ 206 Payouts._rate_plan
+ 255 Payouts.capt_rate_preview
· 260 Payouts._cancel_capt_sheet
+ 268 Payouts.capt_rate_apply
```
</details>

<details>
<summary>majestic/personal_finance.py · A7 D6 · 5 из 6</summary>

```text
+ 14 money
+ 18 payment_lines
+ 34 show_payments
+ 65 show_payments → navigation
+ 66 show_payments → navigation → open_view
· 69 show_payments → back
```
</details>

<details>
<summary>majestic/personnel.py · A4 A8 A11 D4 D5 · 48 из 52</summary>

```text
+ 102 rank_for
+ 107 positive
+ 113 clean_text
+ 119 snowflake
+ 123 identifiers
+ 129 normalize_config
+ 173 sanction_terms
+ 188 Personnel.migrate_personnel
+ 192 Personnel.queued_regular_cards
+ 201 Personnel.regular_card_revision
+ 206 Personnel.regular_card_delivered
+ 210 Personnel.claim_event_reminder
+ 217 Personnel._rc11_config
+ 231 Personnel.people_config
+ 235 Personnel.save_people_config
+ 264 Personnel.combined_log_routes
+ 273 Personnel._rc11_save_log_routes
+ 294 Personnel._rc11_audit
+ 300 Personnel.people_audit
+ 306 Personnel.people_audit_pending
+ 313 Personnel.people_audit_delivered
+ 318 Personnel.people_baseline
· 333 Personnel.people_rank_lost
+ 340 Personnel._rc11_roster_progress
+ 356 Personnel._rc11_progress
+ 407 Personnel.people_progress
+ 413 Personnel._rc11_promotion
+ 419 Personnel.promotion
+ 423 Personnel.promotion_proof
+ 438 Personnel.promotion_current
· 444 Personnel.promotion_queue
+ 449 Personnel.promotion_submit
+ 470 Personnel.promotion_decide
· 532 Personnel.promotion_link
+ 538 Personnel.promotion_synced
+ 560 Personnel._rc11_sanction
· 566 Personnel.discipline_counts
+ 574 Personnel.sanction
+ 578 Personnel.sanctions
+ 585 Personnel.sanction_issue
+ 612 Personnel.discipline_dm_pending
+ 618 Personnel.discipline_dm_claim
+ 625 Personnel.discipline_dm_record
+ 634 Personnel.discipline_dm_status
+ 642 Personnel._rc11_close_sanction
+ 651 Personnel.sanctions_expire
+ 660 Personnel._rc11_live_case
+ 666 Personnel.sanction_remove
+ 676 Personnel.sanction_claim
+ 712 Personnel.sanction_evidence
+ 719 Personnel.sanction_claims
+ 727 Personnel.sanction_review
```
</details>

<details>
<summary>majestic/personnel_discord.py · A4 A8 A11 D4 D5 · 10 из 58</summary>

```text
· 23 embed
· 27 escaped
+ 31 roles_of
+ 35 assert_person
· 40 private_member
· 49 is_family
· 54 check_family
+ 63 authorized
+ 80 checked_channel
+ 95 validate_role_assignment
+ 102 validate_settings
· 126 Form.__init__
· 146 Form.on_submit
· 155 acknowledge
· 161 search_form
· 165 show_button
· 169 navigation
· 170 navigation → previous
· 173 navigation → following
+ 180 family_pages
+ 191 guild_roster
· 222 family_directory
· 244 family_directory → redraw
· 247 family_directory → search
· 250 family_directory → search → apply
· 255 family_directory → refresh
· 258 family_directory → back
· 271 family_ranks
· 304 family_ranks → select_rank
· 313 family_history
· 320 family_history → forward
· 323 family_history → earlier
· 326 family_history → back
· 337 personal_profile
· 366 personal_profile → promote
· 369 personal_profile → discipline
· 373 personal_profile → history
· 376 personal_profile → back
· 381 personal_profile → leave
· 391 progress_text
· 425 promotion_profile
· 431 promotion_profile → submit_dialog
· 434 promotion_profile → submit_dialog → submit
· 449 promotion_profile → cancel
· 455 promotion_profile → own
· 458 promotion_profile → back
· 498 PromotionButton.__init__
· 505 PromotionButton.from_custom_id
· 508 PromotionButton.callback
· 516 promotion_context
· 531 review_promotion
· 560 review_promotion → submit
· 626 promotion_plan
+ 661 synchronize_promotion
· 701 deliver_promotion
· 769 try_promotion_card
+ 777 observe_rank
· 797 maintenance
```
</details>

<details>
<summary>majestic/personnel_ui.py · A4 A8 A11 D4 D5 · 13 из 21</summary>

```text
+ 30 heading
+ 36 text_label
· 43 spinner
+ 50 section_field
· 59 _responsive_filter
· 63 _responsive_filter → ResizeFilter.eventFilter
+ 73 settings_dialog
· 95 settings_dialog → switch
· 107 settings_dialog → responsive
+ 210 settings_dialog → render
· 219 settings_dialog → edit
+ 281 settings_dialog → data
+ 303 settings_dialog → draft_changed
+ 306 settings_dialog → apply
+ 322 settings_dialog → apply → release
+ 328 settings_dialog → apply → complete
· 353 settings_dialog → apply → failed
+ 370 open_settings
+ 379 open_settings → read
+ 384 open_settings → ready
· 401 edit_baseline
```
</details>

<details>
<summary>majestic/publication_discord.py · A9 D1–D6 · 8 из 50</summary>

```text
+ 32 quiet_text
+ 36 message_payload
+ 55 managed_attachment
· 69 publication_channel
+ 81 verify_mentions
+ 95 access
+ 111 publication_panel
· 115 publication_panel → start
· 118 publication_panel → history
· 127 select_destination
· 142 select_destination → choose
· 145 select_destination → search
· 148 select_destination → search → apply
· 153 select_destination → redraw
· 156 select_destination → back
· 167 select_kind
· 172 select_kind → start
· 175 select_kind → back
· 185 PublicationForm.__init__
· 201 PublicationForm.on_submit
· 212 draft_modal
· 216 draft_modal → save
· 232 draft_options
· 240 draft_options → preview
· 243 draft_options → edit
· 246 draft_options → roles
· 249 draft_options → clear_attachment
· 255 draft_options → cancel
· 278 select_mentions
· 290 select_mentions → apply
· 300 select_mentions → back
· 311 publication_preview
· 328 publication_preview → back
· 331 publication_preview → send
· 343 publication_preview → cancel
+ 354 discover_message
+ 362 deliver_publication
· 411 reconcile_publications
· 420 publication_history
· 428 publication_history → open_item
· 431 publication_history → search
· 434 publication_history → search → apply
· 439 publication_history → back
· 442 publication_history → turn
· 455 publication_item
· 465 publication_item → back
· 468 publication_item → mutate
· 481 publication_item → edit
· 484 publication_item → edit → save
· 489 publication_item → remove
```
</details>

<details>
<summary>majestic/publications.py · A9 D1–D6 · 11 из 13</summary>

```text
+ 23 normalize_publication
+ 42 Publications.migrate_publications
+ 47 Publications._publication
+ 53 Publications.publication
+ 57 Publications.publication_history
+ 69 Publications.publication_draft
+ 102 Publications.publication_begin
+ 116 Publications.publication_delivered
· 131 Publications.publication_unavailable
+ 136 Publications.publication_mutation
+ 154 Publications.publication_changes
+ 160 Publications.publication_mutated
· 176 Publications.publication_pending
```
</details>

<details>
<summary>majestic/question_builder.py · A2 A3 D1 · 12 из 19</summary>

```text
· 17 DragHandle.mousePressEvent
· 21 DragHandle.mouseMoveEvent
+ 33 QuestionList.__init__
· 45 QuestionList.dragEnterEvent
· 49 QuestionList.dragMoveEvent
· 60 QuestionList.scroll_drag
· 64 QuestionList.dragLeaveEvent
+ 68 QuestionList.dropEvent
+ 74 QuestionList.dropEvent → row
+ 86 QuestionBuilder.__init__
· 118 QuestionBuilder.__init__ → change_order
+ 145 QuestionBuilder.scroll
+ 152 QuestionBuilder.read
+ 155 QuestionBuilder.move
+ 167 QuestionBuilder.render
+ 211 QuestionBuilder.render_grid
+ 260 QuestionBuilder.remove
+ 267 QuestionBuilder.edit
+ 315 QuestionBuilder.refresh_preview
```
</details>

<details>
<summary>majestic/rank_catalog.py · A4 A8 A11 D4 D5 · 24 из 28</summary>

```text
+ 43 legacy_catalog
+ 59 catalog_of
+ 63 active_ranks
+ 67 rank_row
· 71 rank_title
+ 76 rank_position
+ 80 matching_ranks
+ 84 next_rank
+ 90 _text
+ 96 _integer
+ 102 normalize_rule
+ 123 normalize_catalog
+ 166 calendar_cycle
+ 171 calendar_cycle → index
+ 176 calendar_cycle → boundary
+ 192 criterion_progress
+ 225 criterion_progress → cohort_index
+ 257 attendance_events
· 270 attendance_marks
+ 277 attendance_requirement
+ 296 RankCatalog.migrate_rank_catalog
+ 304 RankCatalog.rank_catalog
+ 308 RankCatalog._rank_operation
· 312 RankCatalog.rank_operation
+ 319 RankCatalog.prepare_rank_operation
+ 344 RankCatalog.finish_rank_operation
+ 369 RankCatalog.promotion_snapshot
· 376 RankCatalog.desktop_personnel_rows
```
</details>

<details>
<summary>majestic/rate_preview.py · A7 D6 · 3 из 3</summary>

```text
+ 5 amount
+ 9 summary_lines
+ 21 event_lines
```
</details>

<details>
<summary>majestic/rc12_discord.py · A9 D1–D6 · 6 из 16</summary>

```text
+ 17 fingerprint
+ 21 check_operation
· 27 rank_catalog_plan
· 78 apply_rank_operation
· 110 reconcile_rank_operations
+ 121 publication_filter
+ 133 publication_attachment
· 146 RC12Actions.rc12_rank_catalog
· 158 RC12Actions.rc12_rank_save
· 179 RC12Actions.rc12_rank_resume
· 188 RC12Actions._rc12_resume_ranks
· 194 RC12Actions.rc12_personnel
· 204 RC12Actions._rc12_publisher
+ 211 RC12Actions.rc12_publication_targets
+ 221 RC12Actions.rc12_publication
· 265 RC12Actions.rc12_hub_preview
```
</details>

<details>
<summary>majestic/rc12_navigation.py · A1–A12 · 1 из 1</summary>

```text
+ 118 icon
```
</details>

<details>
<summary>majestic/rc12_ui.py · A1–A12 · 70 из 104</summary>

```text
· 20 linked
+ 27 selector
+ 38 selected
+ 44 replace_table
+ 55 table
+ 68 note
+ 76 panel
+ 84 actions
· 93 dialog_owner
+ 101 embed_preview
+ 111 RC12Pages.prepare_rc12_pages
· 144 RC12Pages.prepare_rc12_pages → show_hub
+ 159 RC12Pages.rc12_request
+ 161 RC12Pages.rc12_request → fail
· 176 RC12Pages.rc12_request → applied
· 181 RC12Pages.draw_rc12_hub
· 200 RC12Pages.rc12_open_hub
+ 205 RC12Pages.setup_rc12_publication
+ 244 RC12Pages.setup_rc12_publication → mode
· 251 RC12Pages.setup_rc12_publication → load
· 253 RC12Pages.setup_rc12_publication → load → loaded
· 267 RC12Pages.setup_rc12_publication → attach
· 279 RC12Pages.setup_rc12_publication → detach
· 283 RC12Pages.setup_rc12_publication → submit
· 299 RC12Pages.setup_rc12_publication → submit → verified
· 320 RC12Pages.setup_rc12_publication → submit → verified → sent
+ 348 RC12Pages.setup_rc12_publication → load_history
+ 352 RC12Pages.setup_rc12_publication → load_history → loaded
+ 381 RC12Pages.setup_rc12_publication → select_record
+ 385 RC12Pages.setup_rc12_publication → change
+ 391 RC12Pages.setup_rc12_publication → change → done
+ 400 RC12Pages.setup_rc12_publication → close_editor
+ 410 RC12Pages.setup_rc12_publication → show_record
+ 432 RC12Pages.setup_rc12_publication → edit
+ 443 RC12Pages.setup_rc12_publication → edit → save
· 447 RC12Pages.setup_rc12_publication → edit → cancel
+ 456 RC12Pages.setup_rc12_personnel
· 472 RC12Pages.setup_rc12_personnel → select_record
· 484 RC12Pages.setup_rc12_personnel → open_source
· 496 RC12Pages.setup_rc12_personnel → open_record
+ 519 RC12Pages.setup_rc12_personnel → load
· 525 RC12Pages.setup_rc12_personnel → load → done
+ 551 RC12Pages.setup_rc12_ranks
+ 575 RC12Pages.setup_rc12_ranks → draw
+ 578 RC12Pages.setup_rc12_ranks → controls
+ 589 RC12Pages.rc12_toggle_criterion
+ 599 RC12Pages.rc12_load_catalog
+ 603 RC12Pages.rc12_load_catalog → loaded
+ 614 RC12Pages.draw_rc12_catalog
+ 662 RC12Pages.rc12_catalog_rows
+ 676 RC12Pages.rc12_catalog_edit
+ 727 RC12Pages.rc12_catalog_edit → update_fields
+ 754 RC12Pages.rc12_catalog_move
+ 766 RC12Pages.rc12_catalog_delete
· 792 RC12Pages.rc12_catalog_revert
+ 798 RC12Pages.rc12_catalog_save
+ 803 RC12Pages.rc12_catalog_save → refresh_saved
+ 815 RC12Pages.rc12_catalog_save → confirm
+ 826 RC12Pages.rc12_catalog_save → confirm → saved
+ 837 RC12Pages.rc12_change_guild
+ 886 RC12Pages.rc12_buttons
+ 893 RC12Pages.rc12_footer
+ 896 RC12Pages.rc12_route_header
+ 974 RC12Pages.rc12_leave_form
+ 1007 RC12Pages.open_rc12_route
+ 1077 RC12Pages.rc12_reload_area
+ 1081 RC12Pages.rc12_settings_sequence
+ 1086 RC12Pages.rc12_settings_sequence → proceed
+ 1100 RC12Pages.rc12_settings_actions
· 1101 RC12Pages.rc12_settings_actions → run
+ 1107 RC12Pages.rc12_channel_settings
· 1127 RC12Pages.rc12_channel_settings → cancel
+ 1137 RC12Pages.rc12_channel_settings → changed
+ 1177 RC12Pages.rc12_channel_settings → read
+ 1181 RC12Pages.rc12_channel_settings → loaded
+ 1190 RC12Pages.rc12_channel_settings → loaded → run_groups
+ 1207 RC12Pages.draw_rc12_settings
+ 1270 RC12Pages.draw_rc12_settings → load
+ 1273 RC12Pages.draw_rc12_settings → show
+ 1323 RC12Pages.draw_rc12_settings → changed
+ 1326 RC12Pages.draw_rc12_settings → save
· 1342 RC12Pages.draw_rc12_settings → show
+ 1351 RC12Pages.toggle_rc12_sidebar
+ 1356 RC12Pages.rc12_sidebar_layout
· 1387 RC12Pages.rc12_leave_event
· 1408 RC12Pages.service_publication_settings
· 1411 RC12Pages.service_queue_routes
· 1421 RC12Pages.open_log_settings_rc12
+ 1424 RC12Pages.trash_dialog
+ 1432 RC12Pages.trash_dialog → show
· 1443 RC12Pages.trash_dialog → show → done
· 1449 RC12Pages.trash_dialog → show → run
+ 1469 RC12Pages.open_rc12_event
+ 1509 RC12Pages.open_rc12_event → set_time
+ 1549 RC12Pages.open_rc12_event → display
+ 1551 RC12Pages.open_rc12_event → display → token
+ 1557 RC12Pages.open_rc12_event → fields_snapshot
+ 1576 RC12Pages.open_rc12_event → draw
· 1622 RC12Pages.open_rc12_event → reset
· 1627 RC12Pages.open_rc12_event → dismiss
· 1630 RC12Pages.open_rc12_event → save
· 1643 RC12Pages.open_rc12_event → save → done
· 1666 RC12Pages.restore_rc12_event
· 1671 RC12Pages.copy_rc12_event
```
</details>

<details>
<summary>majestic/rc12_workspace.py · A1–A12 · 9 из 9</summary>

```text
+ 7 Columns.__init__
+ 17 Columns.add
+ 29 Columns.resizeEvent
+ 37 form_for
+ 48 WorkArea.__init__
+ 68 WorkArea.active
+ 75 WorkArea.guard
+ 80 guarded
+ 81 guarded → complete
```
</details>

<details>
<summary>majestic/rc3_data.py · A6 D3 · 3 из 3</summary>

```text
+ 23 RC3Data.migrate_rc3
+ 34 RC3Data.event_preferences
+ 40 RC3Data.recruitment_status
```
</details>

<details>
<summary>majestic/rc4_data.py · A7 D6 · 18 из 18</summary>

```text
+ 29 RC4Data.migrate_rc4
+ 48 RC4Data.event_draft
+ 66 RC4Data.capt_windows_open
+ 73 RC4Data.statistics_period
+ 77 RC4Data.start_statistics_period
+ 87 RC4Data._verified_backup
+ 108 RC4Data.backup_and_start_period
+ 112 RC4Data.archive_test_rows
+ 147 RC4Data._settlement_blocked
+ 153 RC4Data.settlement_events
+ 168 RC4Data._settlement_players
+ 185 RC4Data._check_settlement_context
+ 192 RC4Data.settlement_players
+ 198 RC4Data._settlement_row
+ 204 RC4Data.settlement
+ 208 RC4Data.settlement_export
+ 261 RC4Data.settlement_action
+ 276 RC4Data.family_rating
```
</details>

<details>
<summary>majestic/rc7_data.py · A10 D1 · 11 из 12</summary>

```text
+ 7 DiscordRC7Data.migrate_rc7
+ 35 DiscordRC7Data.discord_routes
+ 40 DiscordRC7Data.save_discord_routes
+ 73 DiscordRC7Data.recruitment_log_entry
+ 82 DiscordRC7Data._discord_enqueue
+ 86 DiscordRC7Data.discord_membership_event
+ 103 DiscordRC7Data.finish_discord_publish
+ 107 DiscordRC7Data.discord_delivery
+ 113 DiscordRC7Data.progress_discord_delivery
+ 122 DiscordRC7Data.recruitment_voice_state
+ 133 DiscordRC7Data._record_recruitment_decision
· 142 DiscordRC7Data.capture_mark_time
```
</details>

<details>
<summary>majestic/recruitment_stats.py · A2 A3 D1 · 7 из 7</summary>

```text
+ 11 ratio
+ 15 metrics
+ 20 summarize
+ 28 summarize → bucket
+ 67 summarize → enrich
+ 83 statistics_csv
+ 84 statistics_csv → safe
```
</details>

<details>
<summary>majestic/recruitment_ui.py · A2 A3 D1 · 12 из 22</summary>

```text
+ 26 application_status
+ 31 rate
+ 36 RecruitmentPages.setup_recruitment
+ 93 RecruitmentPages.fit_recruitment_tab
· 100 RecruitmentPages.reset_recruitment_lists
+ 105 RecruitmentPages.recruit_range
+ 119 RecruitmentPages.draw_recruitment
· 191 RecruitmentPages.draw_recruitment → show_candidate
+ 215 RecruitmentPages.recruit_slice
· 222 RecruitmentPages.recruit_slice → move
+ 230 RecruitmentPages.recruit_overview
· 277 RecruitmentPages.recruit_chart
· 283 RecruitmentPages.export_recruiters
+ 290 RecruitmentPages.recruit_application
· 331 RecruitmentPages.recruit_application → decide
· 348 RecruitmentPages.recruit_application → decide → done
+ 361 RecruitmentPages.recruit_application → edit_identity
+ 370 RecruitmentPages.recruit_application → edit_identity → saved
· 374 RecruitmentPages.recruit_application → edit_identity → reopen
· 377 RecruitmentPages.recruit_application → edit_identity → edit_again
+ 380 RecruitmentPages.recruit_application → edit_identity → save
· 396 RecruitmentPages.recruiter_profile
```
</details>

<details>
<summary>majestic/registration.py · A6 D3 · 38 из 45</summary>

```text
+ 37 Registration.migrate
+ 64 Registration.registration
+ 71 Registration.lineup
+ 74 Registration.set_registration
+ 116 Registration._active
+ 125 Registration._queue
+ 130 Registration._log
+ 134 Registration.save_rank_priorities
+ 149 Registration.sync_signup_roles
+ 169 Registration._rebalance
+ 191 Registration._rebalance → key
+ 226 Registration._registration_options
+ 231 Registration._record_self_signup
+ 235 Registration.signup
+ 272 Registration.signup → rank
+ 311 Registration.leave
+ 334 Registration.ready
+ 337 Registration.checkin
+ 342 Registration.mark_player
+ 345 Registration._mark_player
· 377 Registration.move_player
+ 407 Registration.registration_state
+ 441 Registration._schedule_finish
+ 452 Registration.auto_finish
+ 469 Registration.auto_close
+ 492 Registration.manager
· 498 Registration.moderators
+ 502 Registration.assign
+ 505 Registration.assign_moderators
+ 520 Registration.panel
+ 526 Registration.audit
+ 534 Registration._notify
+ 538 Registration.notify
· 542 Registration.notify_private_reminder
· 548 Registration.notify_announcement
+ 554 Registration.notifications
+ 567 Registration.linked
· 571 Registration.links
+ 575 Registration.cards
+ 581 Registration.profile
+ 587 Registration.template
· 596 Registration.sync_members
+ 601 Registration.player_rankings
+ 615 Registration.analytics
· 627 Registration.weekly_claim
```
</details>

<details>
<summary>majestic/remote_desktop.py · A1 A10 · 15 из 35</summary>

```text
+ 18 cache_render
+ 20 cache_render → run
+ 32 RemoteStore.__init__
+ 45 RemoteStore.render
+ 53 RemoteStore.cached
+ 57 RemoteStore.invalidate
+ 64 RemoteStore.drain
+ 84 RemoteStore.fresh
+ 87 RemoteStore.__getattr__
+ 89 RemoteStore.__getattr__ → read
· 106 RemoteStore.__getattr__ → write
· 114 RemoteActions.__init__
· 117 RemoteActions.__getattr__
· 120 RemoteActions.__getattr__ → call
+ 126 RemoteDesktop.setup_remote_connection
· 161 RemoteDesktop.configure_tunnel
· 189 RemoteDesktop.start_tunnel
· 203 RemoteDesktop.configure_remote
· 218 RemoteDesktop.configure_remote → changed
· 223 RemoteDesktop.configure_remote → save
· 236 RemoteDesktop.configure_remote → verify
· 251 RemoteDesktop.tunnel_finished
+ 255 RemoteDesktop.finish_remote_reads
+ 259 RemoteDesktop.load_dialog_data
+ 272 RemoteDesktop.read_for_dialog
+ 275 RemoteDesktop.store_write
· 277 RemoteDesktop.store_write → finished
· 288 RemoteDesktop.latency_target
· 299 RemoteDesktop.latency_dialog
· 307 RemoteDesktop.latency_dialog → show
· 321 RemoteDesktop.latency_dialog → show → save
· 332 RemoteDesktop.poll_remote
· 344 RemoteDesktop.poll_remote → probe
· 358 RemoteDesktop.poll_remote → success
· 408 RemoteDesktop.poll_remote → failure
```
</details>

<details>
<summary>majestic/render.py · A9 D1–D6 · 17 из 17</summary>

```text
+ 28 defaults
+ 43 guild_style
+ 53 sample
+ 64 example
+ 71 substitute
+ 75 base_embed
+ 97 list_lines
+ 102 event_kind
+ 110 button_specs
+ 120 publication_buttons
+ 135 status_text
+ 139 event_embed
+ 231 control_embed
+ 240 notice_embed
+ 244 preview_embed
+ 253 attendance_badges
+ 262 overflow_texts
```
</details>

<details>
<summary>majestic/reset_discord.py · A1 A6 A12 · 2 из 2</summary>

```text
+ 11 deactivate_message
+ 23 reconcile_resets
```
</details>

<details>
<summary>majestic/reset_rc6.py · A1 A6 A12 · 11 из 11</summary>

```text
+ 15 FullStatisticsReset.migrate_rc6
+ 44 FullStatisticsReset._active_recruitment_milestones
+ 50 FullStatisticsReset._full_reset_plan
+ 76 FullStatisticsReset._check_reset_receipt
+ 81 FullStatisticsReset._reset_checksum
+ 85 FullStatisticsReset.prepare_full_reset
+ 115 FullStatisticsReset.apply_full_reset
+ 174 FullStatisticsReset._queue_reset_sync
+ 178 FullStatisticsReset.reset_revision
+ 183 FullStatisticsReset.reset_sync_jobs
+ 188 FullStatisticsReset.settle_reset_sync
```
</details>

<details>
<summary>majestic/server.py · A1 A10 · 10 из 14</summary>

```text
+ 29 token_lock
+ 42 Server.__init__
+ 50 Server.app
+ 52 Server.app → authenticate
+ 60 Server.app → measure
+ 74 Server.gateway_latency
· 82 Server.probe
+ 88 Server.health
+ 89 Server.health → health_details
+ 113 Server.read_value
+ 128 Server.rpc
· 169 refresh_directory
· 184 serve
· 244 main
```
</details>

<details>
<summary>majestic/server_api.py · A1 A10 · 3 из 12</summary>

```text
+ 28 pack
+ 38 unpack
· 53 TransportError.__init__
· 59 TimedHTTPS.__init__
· 64 TimedHTTPS.connect
+ 94 ServerConnection.__init__
· 107 ServerConnection._acquire
· 115 ServerConnection._request
· 159 ServerConnection.request
· 162 ServerConnection.health
· 168 ServerConnection.probe
· 171 ServerConnection.call
```
</details>

<details>
<summary>majestic/server_manager.py · Manager · 26 из 60</summary>

```text
+ 31 ManagerWindow.__init__
+ 191 ManagerWindow.invalidate_plan
+ 196 ManagerWindow.load_profiles
· 204 ManagerWindow.select_profile
· 211 ManagerWindow.invalidate_release
+ 220 ManagerWindow.paint_checks
+ 229 ManagerWindow.invalidate_profile
+ 245 ManagerWindow.auto_refresh
+ 260 ManagerWindow.tab_refresh
+ 268 ManagerWindow.button
+ 276 ManagerWindow.add_buttons
+ 287 ManagerWindow.table
+ 297 ManagerWindow.rows
· 304 ManagerWindow.size
+ 307 ManagerWindow.destination
+ 310 ManagerWindow.task
+ 340 ManagerWindow.task → execute
+ 360 ManagerWindow.complete
+ 367 ManagerWindow.idle
· 381 ManagerWindow.closeEvent
+ 389 ManagerWindow.request
+ 390 ManagerWindow.request → run
· 421 ManagerWindow.overview_rows
· 432 ManagerWindow.overview
· 433 ManagerWindow.overview → show
· 439 ManagerWindow.display_overview
+ 447 ManagerWindow.activation_ready
· 455 ManagerWindow.check_release
· 461 ManagerWindow.check_release → verify
· 475 ManagerWindow.check_release → show
· 492 ManagerWindow.check_release → failed
· 500 ManagerWindow.stage
· 514 ManagerWindow.stage → staged
· 525 ManagerWindow.stage → failed
· 536 ManagerWindow.render_backups
· 547 ManagerWindow.backups
· 550 ManagerWindow.create_backup
· 551 ManagerWindow.create_backup → run
· 558 ManagerWindow.create_backup → done
· 567 ManagerWindow.backup_selection_changed
+ 574 ManagerWindow.backup_controls
+ 579 ManagerWindow.selected_archive
· 583 ManagerWindow.backup_result
· 599 ManagerWindow.verify_backup
· 606 ManagerWindow.download_backup
· 617 ManagerWindow.download_backup → save
· 634 ManagerWindow.plan
· 646 ManagerWindow.plan → show
· 664 ManagerWindow.confirm_plan
· 689 ManagerWindow.diagnostics
· 690 ManagerWindow.diagnostics → measure
· 692 ManagerWindow.diagnostics → show
+ 707 ManagerWindow.reset_log_view
+ 719 ManagerWindow.copy_log_error
+ 724 ManagerWindow.log_result
+ 735 ManagerWindow.logs
+ 763 ManagerWindow.logs → show
· 781 main
· 835 main → forbid_ssh
· 838 main → finish_release_smoke
```
</details>

<details>
<summary>majestic/service_discord.py · A9 D1–D6 · 48 из 95</summary>

```text
+ 23 permission
+ 41 finance_text
+ 48 send_private_file
+ 53 confirm_contract
+ 58 confirm_contract → export
· 79 FinanceSearch.__init__
· 83 FinanceSearch.on_submit
· 87 finance_events_menu
· 103 finance_events_menu → check
· 108 finance_events_menu → filter_type
· 123 finance_events_menu → selected
· 137 finance_events_menu → navigate
· 138 finance_events_menu → navigate → go
· 142 finance_events_menu → search
+ 155 finance_menu
+ 173 finance_menu → export
+ 182 finance_menu → confirm
· 190 finance_menu → parameters
· 195 finance_menu → exclusions
· 200 finance_menu → download
+ 214 recipients_page
+ 228 recipients_page → select
+ 239 recipients_page → navigate
+ 240 recipients_page → navigate → choose
· 248 recipients_page → finish
· 251 recipients_page → manually
· 266 BonusParameters.__init__
· 270 BonusParameters.on_submit
· 280 BonusExclusions.__init__
· 286 BonusExclusions.on_submit
+ 297 ServicePanel.__init__
+ 301 ServicePanel.__init__ → apply
· 305 ServicePanel.__init__ → status
+ 313 require_candidate
+ 320 start_application
+ 335 validate_panel
+ 343 service_embed
· 354 refresh_recruitment_panel
· 379 install_panel
+ 421 upsert_message
+ 456 application_caption
+ 469 application_name
+ 473 answer_fields
+ 478 answer_pages
+ 487 application_status
+ 492 application_status → check
· 513 application_status → confirm_cancel
· 515 application_status → confirm_cancel → cancel
+ 525 application_status → edit
· 530 application_status → restart
+ 538 ApplicationIdentityForm.__init__
+ 547 ApplicationIdentityForm.on_submit
+ 560 application_preview
+ 563 application_preview → checked
+ 585 application_preview → edit
+ 589 application_preview → send
· 613 application_preview → turn
· 614 application_preview → turn → change
· 619 application_preview → close
· 621 application_preview → close → discard
+ 641 deliver_application
+ 658 ApplicationStep.__init__
+ 671 ApplicationStep.on_submit
+ 690 ApplicationStep.on_submit → next_step
+ 701 private_channel
· 714 review_channel
+ 722 review_embed
+ 740 publish_review
· 769 locate_application
· 780 decide
· 785 decide → authorize
+ 798 process_application
· 912 RejectApplication.__init__
· 916 RejectApplication.on_submit
+ 921 ReviewPanel.__init__
· 923 ReviewPanel.__init__ → accept
· 925 ReviewPanel.__init__ → reject
· 928 ReviewPanel.__init__ → interview
· 936 ReviewPanel.__init__ → answers
· 940 ReviewPanel.__init__ → answers → show
+ 959 check_finance
+ 964 old_finance_panel
· 983 finance_history
· 992 finance_history → description
· 999 finance_history → open_row
· 1013 finance_history → open_row → download
· 1017 finance_history → open_row → back_to_history
· 1025 finance_history → turn
· 1026 finance_history → turn → go
· 1033 finance_history → back
+ 1040 finance_home
+ 1049 register_services
+ 1052 register_services → finance
+ 1057 register_services → recruit_stats
+ 1072 register_services → correct_bonus
```
</details>

<details>
<summary>majestic/service_ui.py · A9 D1–D6 · 7 из 11</summary>

```text
+ 17 ServicePages.service_settings
+ 29 ServicePages.service_settings → load
+ 135 ServicePages.service_settings → manual_id
+ 160 ServicePages.service_settings → refresh_preview
+ 169 ServicePages.service_settings → snapshot
· 182 ServicePages.service_settings → refresh_roles
· 183 ServicePages.service_settings → refresh_roles → loaded
+ 207 ServicePages.service_settings → apply
+ 226 ServicePages.service_settings → apply → saved
· 236 ServicePages.service_settings → apply → checked
· 259 ServicePages.service_settings → apply → failed
```
</details>

<details>
<summary>majestic/ssh_tunnel.py · A1 A10 · 1 из 1</summary>

```text
+ 6 arguments
```
</details>

<details>
<summary>majestic/staff_server.py · Staff · 22 из 33</summary>

```text
+ 32 StaffServer.__init__
+ 47 StaffServer.app
+ 71 StaffServer.prune
+ 80 StaffServer.bearer
+ 86 StaffServer.login
· 98 StaffServer.identify
+ 114 StaffServer.callback
+ 132 StaffServer.session
+ 153 StaffServer.member_id
+ 160 StaffServer.revoke_all
· 165 StaffServer.logout
+ 169 StaffServer.authorize
+ 187 StaffServer.allowed_guilds
+ 195 StaffServer.guilds
+ 199 StaffServer.number
+ 207 StaffServer.guild_request
+ 214 StaffServer.directory
· 220 StaffServer.overview
· 224 StaffServer.overview → snapshot
+ 255 StaffServer.discipline_request
· 262 StaffServer.claims
+ 270 StaffServer.promotion_evidence
+ 288 StaffServer.evidence
+ 296 StaffServer.decide
· 316 StaffServer.leave_list
+ 320 StaffServer.leave_decide
· 341 StaffServer.events
· 351 StaffServer.voice
· 358 StaffServer.recruitment_request
+ 367 StaffServer.work
+ 438 StaffServer.work_action
· 473 StaffServer.work_action → authorize
· 477 StaffServer.work_action → check_grants
```
</details>

<details>
<summary>majestic/staff_statistics.py · Staff · 4 из 8</summary>

```text
+ 10 check_statistics
+ 19 statistics_staff_view
+ 20 statistics_staff_view → open_stats
+ 29 show_staff_statistics
· 53 show_staff_statistics → select
· 57 show_staff_statistics → search
· 62 show_staff_statistics → search → submit
· 75 show_staff_statistics → overview
```
</details>

<details>
<summary>majestic/staff_ui.py · Staff · 14 из 22</summary>

```text
+ 78 staff_origin
+ 88 StaffWindow.__init__
+ 192 StaffWindow.update_state
+ 213 StaffWindow.request
+ 234 StaffWindow.request → finish
· 257 StaffWindow.sign_in
· 267 StaffWindow.sign_in → started
+ 289 StaffWindow.poll
+ 297 StaffWindow.poll → completed
+ 314 StaffWindow.load_guilds
+ 330 StaffWindow.sign_out
+ 349 StaffWindow.select
+ 357 StaffWindow.guild_path
+ 360 StaffWindow.reload
+ 371 StaffWindow.reload → display
· 412 StaffWindow.selected
· 419 StaffWindow.show_evidence
· 427 StaffWindow.show_evidence → display
· 449 StaffWindow.show_evidence → choose
· 463 StaffWindow.run_operation
+ 487 StaffWindow.decide
· 510 main
```
</details>

<details>
<summary>majestic/statistics_admin.py · A1 A6 A12 · 7 из 7</summary>

```text
+ 19 StatisticsAdmin.migrate_rc5_statistics
+ 36 StatisticsAdmin.statistics_periods
+ 44 StatisticsAdmin._stats_selection
+ 88 StatisticsAdmin._statistics_plan
+ 93 StatisticsAdmin.statistics_reset_plan
+ 104 StatisticsAdmin.apply_statistics_reset
+ 156 StatisticsAdmin._statistics_receipt
```
</details>

<details>
<summary>majestic/statistics_rc4.py · A1 A6 A12 · 2 из 23</summary>

```text
· 11 period_bounds
+ 18 week_bounds
· 23 statistics_embed
+ 31 statistics_view
· 34 statistics_view → open_section
· 48 actions
· 49 actions → own
· 51 actions → players
· 53 actions → leaderboard
· 60 check
· 68 periods
· 70 periods → select
· 75 profile
· 106 profile → back
· 116 player_list
· 125 player_list → callback
· 129 player_list → move
· 130 player_list → move → go
· 137 player_list → back
· 144 rating
· 150 rating → change
· 154 rating → back
· 164 refresh_statistics
```
</details>

<details>
<summary>majestic/statistics_ui.py · A1 A6 A12 · 3 из 30</summary>

```text
+ 10 StatisticsPages.setup_statistics_admin
+ 30 StatisticsPages.statistics_archive
+ 39 StatisticsPages.statistics_archive → show
· 56 StatisticsPages.statistics_archive → show → details
· 76 StatisticsPages.select_statistics_reset
· 88 StatisticsPages.statistics_player
· 98 StatisticsPages.statistics_player → filter_players
· 109 StatisticsPages.statistics_player → preview
· 117 StatisticsPages.statistics_events
· 122 StatisticsPages.statistics_events → preview
· 131 StatisticsPages.statistics_mark
· 132 StatisticsPages.statistics_mark → choose
· 138 StatisticsPages.statistics_mark → choose → preview
· 146 StatisticsPages.preview_statistics_reset
· 147 StatisticsPages.preview_statistics_reset → preview
· 159 StatisticsPages.preview_statistics_reset → preview → done
· 169 StatisticsPages.full_reset_dialog
· 207 StatisticsPages.full_reset_dialog → prepared
· 216 StatisticsPages.full_reset_dialog → failed
· 222 StatisticsPages.full_reset_dialog → prepare
· 228 StatisticsPages.full_reset_dialog → done
· 238 StatisticsPages.full_reset_dialog → apply
· 256 StatisticsPages.finance_cleanup_settings
· 272 StatisticsPages.finance_cleanup_confirmation
· 293 StatisticsPages.finance_cleanup_confirmation → controls
· 297 StatisticsPages.finance_cleanup_confirmation → prepared
· 304 StatisticsPages.finance_cleanup_confirmation → failure
· 310 StatisticsPages.finance_cleanup_confirmation → prepare
· 316 StatisticsPages.finance_cleanup_confirmation → applied
· 321 StatisticsPages.finance_cleanup_confirmation → apply
```
</details>

<details>
<summary>majestic/store.py · A1–A12 · 28 из 28</summary>

```text
+ 67 parse_date
+ 77 parse_event_time
+ 107 registration_defaults
+ 126 Store.__init__
+ 156 Store.db
+ 166 Store.settings
+ 189 Store.update_settings
+ 204 Store.create
+ 262 Store.validate
+ 271 Store.event
+ 277 Store.events
+ 285 Store.edit
+ 304 Store.transition
+ 310 Store._transition
+ 334 Store.message
+ 342 Store.reply
+ 361 Store.confirm
+ 377 Store.report
+ 415 Store.pending
+ 429 Store.claim
+ 436 Store.emergency_allowed
+ 443 Store.backup
+ 451 Store.issue_code
+ 458 Store.consume_code
+ 473 Store.reply_telegram
+ 483 summarize
+ 494 write_csv
+ 495 write_csv → cell
```
</details>

<details>
<summary>majestic/telegram.py · A10 D1 · 5 из 14</summary>

```text
+ 18 Telegram.__init__
· 29 Telegram.run
· 53 Telegram.help
· 57 Telegram.link
· 62 Telegram.identity
+ 79 Telegram.available
+ 87 Telegram.render
· 109 Telegram.send_card
· 123 Telegram.events
· 143 Telegram.stats
+ 166 Telegram.action
· 180 Telegram.announce
+ 185 Telegram.refresh
· 202 Telegram.notifications
```
</details>

<details>
<summary>majestic/test_profile.py · A1 A10 · 5 из 6</summary>

```text
+ 9 discord_id
· 21 TestProfile.name
+ 24 TestProfile.check_database
+ 28 TestProfile.connect
+ 39 database_guilds
+ 55 read_test_profile
```
</details>

<details>
<summary>majestic/ui.py · A1–A12 · 129 из 254</summary>

```text
+ 100 label
+ 109 frame
+ 118 horizontal
+ 125 wrap
+ 140 clear
+ 151 ClickableCard.__init__
· 158 ClickableCard.mouseReleaseEvent
· 165 ClickableCard.keyPressEvent
+ 174 Bars.__init__
+ 180 Bars.set_data
· 187 Bars.paintEvent
+ 229 GarpiWindow.__init__
+ 452 GarpiWindow.current_guild
+ 458 GarpiWindow.zone
+ 463 GarpiWindow.local_date
+ 466 GarpiWindow.owner_access
+ 470 GarpiWindow.find_page
· 490 GarpiWindow.navigate
· 497 GarpiWindow.rc12_tab_selected
+ 501 GarpiWindow.go
+ 509 GarpiWindow.apply_rc12_page
+ 532 GarpiWindow.update_settings_navigation
+ 537 GarpiWindow.setup_settings_center
· 581 GarpiWindow.setup_settings_center → open_item
· 592 GarpiWindow.setup_settings_center → open_category
· 597 GarpiWindow.setup_settings_center → filter_settings
+ 604 GarpiWindow.setup_finance_page
· 641 GarpiWindow.turn_finance_page
+ 646 GarpiWindow.draw_finance_page
+ 673 GarpiWindow.finance_obligations
+ 681 GarpiWindow.finance_obligations → show
· 695 GarpiWindow.finance_obligations → show → change
+ 707 GarpiWindow.finance_history_dialog
+ 716 GarpiWindow.draw_finance_history
· 731 GarpiWindow.draw_finance_history → open_row
· 741 GarpiWindow.draw_finance_history → open_row → download
· 758 GarpiWindow.draw_finance_history → change
· 769 GarpiWindow.mp_settlement
· 786 GarpiWindow.mp_settlement → export_file
· 796 GarpiWindow.mp_settlement → export_file → saved
· 810 GarpiWindow.mp_settlement_item
· 816 GarpiWindow.mp_settlement_item → download
· 824 GarpiWindow.mp_settlement_item → action
· 826 GarpiWindow.mp_settlement_item → action → updated
· 840 GarpiWindow.bonus_dialog
· 898 GarpiWindow.bonus_dialog → options
· 903 GarpiWindow.bonus_dialog → update
· 935 GarpiWindow.bonus_dialog → save_file
· 947 GarpiWindow.bonus_dialog → preview
· 954 GarpiWindow.bonus_dialog → preview → confirm
+ 971 GarpiWindow.setup_diagnostics
· 986 GarpiWindow.run_diagnostics
· 993 GarpiWindow.run_diagnostics → display
· 996 GarpiWindow.run_diagnostics → local_done
· 1005 GarpiWindow.export_diagnostics
+ 1012 GarpiWindow.network
· 1014 GarpiWindow.network → completed
+ 1024 GarpiWindow.network → run
+ 1033 GarpiWindow.set_state
+ 1045 GarpiWindow.refresh
+ 1052 GarpiWindow.render_page
+ 1108 GarpiWindow.metric_card
+ 1123 GarpiWindow.setup_home
+ 1147 GarpiWindow.series
+ 1159 GarpiWindow.draw_home
+ 1237 GarpiWindow.row_card
+ 1274 GarpiWindow.show_avatar
· 1296 GarpiWindow.show_avatar → finish
+ 1313 GarpiWindow.setup_list
· 1338 GarpiWindow.setup_list → read_filters
+ 1362 GarpiWindow.setup_list → open_row
· 1384 GarpiWindow.turn_rc12_events
· 1390 GarpiWindow.refresh_family
· 1397 GarpiWindow.refresh_family → loaded
+ 1405 GarpiWindow.caller_filters
· 1432 GarpiWindow.reset_callers
· 1438 GarpiWindow.caller_roles
+ 1463 GarpiWindow.draw_callers
· 1552 GarpiWindow.draw_callers → open_profile
· 1563 GarpiWindow.export_callers
· 1576 GarpiWindow.list_filter_dialog
+ 1606 GarpiWindow.event_subtitle
+ 1611 GarpiWindow.draw_list
· 1733 GarpiWindow.clear_history_dialog
· 1738 GarpiWindow.delete_legacy_history
· 1742 GarpiWindow.select_visible_history
· 1746 GarpiWindow.history_pick
· 1753 GarpiWindow.history_operation
· 1770 GarpiWindow.history_operation → complete
+ 1778 GarpiWindow.setup_calendar
+ 1810 GarpiWindow.move_month
· 1819 GarpiWindow.today
+ 1824 GarpiWindow.choose_day
+ 1830 GarpiWindow.draw_calendar
+ 1874 GarpiWindow.combo
+ 1882 GarpiWindow.form_dialog
+ 1900 GarpiWindow.inline_form
+ 1908 GarpiWindow.buttons
+ 1916 GarpiWindow.accept
+ 1920 GarpiWindow.confirm_dialog
· 1928 GarpiWindow.warn
· 1931 GarpiWindow.write
+ 1940 GarpiWindow.show_profile
+ 2010 GarpiWindow.close_profile
· 2016 GarpiWindow.profile_history
· 2020 GarpiWindow.profile_history → remove
· 2022 GarpiWindow.profile_history → remove → changed
· 2042 GarpiWindow.caller_dialog
+ 2082 GarpiWindow.setup_stats
+ 2151 GarpiWindow.change_period
· 2166 GarpiWindow.pick_stats_month
+ 2181 GarpiWindow.change_dates
+ 2187 GarpiWindow.stats_data
+ 2217 GarpiWindow.draw_stats
· 2304 GarpiWindow.export_stats
· 2320 GarpiWindow.safe_csv
+ 2323 GarpiWindow.detail_table
+ 2348 GarpiWindow.statistics_table
· 2359 GarpiWindow.stats_detail
· 2373 GarpiWindow.confirm_static_ids
· 2381 GarpiWindow.contract_dialog
· 2383 GarpiWindow.contract_dialog → save
· 2415 GarpiWindow.add_late_dialog
· 2431 GarpiWindow.event_dialog
· 2434 GarpiWindow.event_dialog → load
· 2471 GarpiWindow.event_dialog → action
· 2473 GarpiWindow.event_dialog → action → apply
· 2533 GarpiWindow.event_dialog → exclude
+ 2554 GarpiWindow.event_fields
+ 2607 GarpiWindow.event_fields → reserve_visibility
+ 2628 GarpiWindow.event_fields → rate_visibility
+ 2633 GarpiWindow.event_fields → reset_rates
+ 2660 GarpiWindow.event_fields → defaults_for_type
+ 2679 GarpiWindow.collect_fields
+ 2705 GarpiWindow.event_form
+ 2709 GarpiWindow.event_editor_state
+ 2726 GarpiWindow.event_preview
+ 2748 GarpiWindow.event_preview → display
+ 2794 GarpiWindow.closeEvent
+ 2805 GarpiWindow.resizeEvent
+ 2824 GarpiWindow.layout_settings_cards
+ 2835 GarpiWindow.rendered_template_columns
+ 2840 GarpiWindow.draw_templates
· 2861 GarpiWindow.template_dialog
· 2877 GarpiWindow.delete_template
+ 2882 GarpiWindow.role_picker
+ 2889 GarpiWindow.checked_roles
+ 2892 GarpiWindow.setup_channels
+ 2984 GarpiWindow.rank_priorities
+ 3017 GarpiWindow.rank_priorities → redraw
+ 3027 GarpiWindow.rank_priorities → move
· 3034 GarpiWindow.rank_priorities → remove
+ 3040 GarpiWindow.rank_priorities → add
· 3054 GarpiWindow.rank_priorities → reload_roles
· 3055 GarpiWindow.rank_priorities → reload_roles → loaded
+ 3073 GarpiWindow.rank_priorities → save
· 3076 GarpiWindow.rank_priorities → save → saved
· 3094 GarpiWindow.copy_channel_details
+ 3099 GarpiWindow.channel_feedback
· 3104 GarpiWindow.invite_bot
· 3107 GarpiWindow.toggle_current_guild
+ 3117 GarpiWindow.load_inventory
+ 3132 GarpiWindow.load_inventory → current
+ 3135 GarpiWindow.load_inventory → loaded
+ 3139 GarpiWindow.load_inventory → failed
+ 3146 GarpiWindow.receive_inventory
+ 3187 GarpiWindow.select_server
+ 3202 GarpiWindow.apply_server
+ 3223 GarpiWindow.fill_channels
+ 3269 GarpiWindow.fill_log_channels
· 3297 GarpiWindow.configure_log_routes
· 3303 GarpiWindow.configure_log_routes → complete
· 3313 GarpiWindow.configure_log_routes → failed
+ 3320 GarpiWindow.channel_values
· 3325 GarpiWindow.check_permissions
· 3342 GarpiWindow.check_permissions → checked
+ 3349 GarpiWindow.save_channels
· 3353 GarpiWindow.save_channels → retry
+ 3380 GarpiWindow.save_channels → finished
· 3394 GarpiWindow.save_channels → failed
· 3400 GarpiWindow.guided_warning
· 3409 GarpiWindow.open_route_settings
· 3413 GarpiWindow.route_error
+ 3417 GarpiWindow.ready_to_publish
· 3454 GarpiWindow.publish_panel
· 3456 GarpiWindow.publish_panel → publish
+ 3464 GarpiWindow.setup_design
· 3586 GarpiWindow.toggle_design_view
+ 3590 GarpiWindow.layout_design_preview
+ 3597 GarpiWindow.fill_design_servers
· 3600 GarpiWindow.choose_style_color
+ 3605 GarpiWindow.current_style
+ 3624 GarpiWindow.style_preview
+ 3656 GarpiWindow.style_load
+ 3674 GarpiWindow.populate_variants
+ 3681 GarpiWindow.apply_style
+ 3755 GarpiWindow.move_style_field
+ 3765 GarpiWindow.validate_style
· 3780 GarpiWindow.style_reset
· 3785 GarpiWindow.load_variant
· 3794 GarpiWindow.save_variant
· 3799 GarpiWindow.delete_variant
+ 3804 GarpiWindow.change_variant
+ 3813 GarpiWindow.change_variant → update
+ 3821 GarpiWindow.change_variant → saved
· 3826 GarpiWindow.style_revert
+ 3832 GarpiWindow.style_save
+ 3840 GarpiWindow.style_save → update
+ 3843 GarpiWindow.style_save → saved
· 3849 GarpiWindow.style_save → saved → refresh_cards
· 3856 GarpiWindow.remove_style_image
· 3862 GarpiWindow.style_upload
· 3887 GarpiWindow.style_test
+ 3905 GarpiWindow.setup_connections
· 3957 GarpiWindow.connection_dialog
+ 3965 GarpiWindow.settings_card
+ 3975 GarpiWindow.setup_settings
· 3999 GarpiWindow.system_owner_dialog
+ 4018 GarpiWindow.startup_settings
+ 4032 GarpiWindow.startup_settings → values
· 4036 GarpiWindow.startup_settings → save
· 4057 GarpiWindow.daily_backup
· 4066 GarpiWindow.publish_family_hub
· 4071 GarpiWindow.publish_statistics_panel
· 4076 GarpiWindow.new_statistics_period
· 4086 GarpiWindow.test_archive_dialog
· 4093 GarpiWindow.draw_test_archive
· 4109 GarpiWindow.draw_test_archive → archive
+ 4121 GarpiWindow.backup_settings
· 4136 GarpiWindow.backup_settings → save
· 4154 GarpiWindow.restore_database
· 4165 GarpiWindow.restore_database → restore_stopped
· 4169 GarpiWindow.restore_database → restore_stopped → restore_copy
+ 4180 GarpiWindow.reminder_settings
+ 4240 GarpiWindow.reminder_settings → values
+ 4245 GarpiWindow.reminder_settings → save
+ 4270 GarpiWindow.reminder_settings → save → saved
+ 4290 GarpiWindow.discord_identity
· 4313 GarpiWindow.discord_identity → choose
· 4331 GarpiWindow.discord_identity → preview_avatar
· 4338 GarpiWindow.discord_identity → save
· 4353 GarpiWindow.discord_identity → save → saved
· 4368 GarpiWindow.updates
· 4369 GarpiWindow.updates → version_key
· 4375 GarpiWindow.updates → latest
· 4383 GarpiWindow.updates → show
+ 4388 GarpiWindow.setup_logs
+ 4435 GarpiWindow.audit_rows
+ 4441 GarpiWindow.log_entries
· 4468 GarpiWindow.open_audit_player
· 4472 GarpiWindow.open_audit_event
+ 4481 GarpiWindow.draw_logs
· 4499 GarpiWindow.draw_logs → details
· 4519 GarpiWindow.export_logs
```
</details>

<details>
<summary>majestic/voice_audit.py · Техника · 6 из 9</summary>

```text
+ 20 VoiceAuditData.migrate_voice_audit
· 24 VoiceAuditData.voice_route
+ 29 VoiceAuditData.save_voice_route
+ 37 VoiceAuditData.voice_transition
+ 58 VoiceAuditData.voice_reconcile
+ 67 VoiceAuditData.voice_logs
+ 73 VoiceAuditData.voice_delivery
· 79 voice_destination
· 91 flush_voice_logs
```
</details>

<details>
<summary>majestic/voice_ui.py · Техника · 2 из 4</summary>

```text
+ 7 draw_voice_audit
· 20 draw_voice_audit → show
· 35 draw_voice_audit → identifier
+ 40 draw_voice_audit → load
```
</details>

<details>
<summary>majestic/widgets.py · A1–A12 · 16 из 18</summary>

```text
+ 11 scroll_page
+ 50 ChoiceBox.__init__
+ 59 ChoiceBox.showPopup
+ 74 fitted_dialog
+ 81 fitted_dialog → FittedDialog.reject
+ 85 fitted_dialog → FittedDialog.showEvent
+ 104 fitted_dialog → FittedDialog.showEvent → fit
+ 113 fitted_dialog → FittedDialog.resizeEvent
+ 130 MultiChoice.__init__
+ 150 MultiChoice.replace_options
+ 156 MultiChoice.add_selection
+ 162 MultiChoice.update_chips
· 180 MultiChoice.remove_selection
+ 184 MultiChoice.edit
+ 242 MultiChoice.edit → checked
+ 245 MultiChoice.edit → filter_rows
+ 252 MultiChoice.edit → update_count
· 261 MultiChoice.edit → clear_all
```
</details>

<details>
<summary>majestic/work_journal.py · Техника · 1 из 1</summary>

```text
+ 5 work_journal
```
</details>

<details>
<summary>majestic/work_journal_ui.py · Техника · 2 из 3</summary>

```text
+ 10 draw_work_journal
· 22 draw_work_journal → show
+ 30 draw_work_journal → load
```
</details>

<details>
<summary>majestic/workspace.py · A1–A12 · 28 из 30</summary>

```text
+ 31 date_bounds
+ 40 month_window
+ 50 attendance_rate
+ 56 percentage
+ 61 WorkspaceData.migrate_workspace
+ 223 WorkspaceData._version_final_polish
+ 235 WorkspaceData.attendance_summary
+ 262 WorkspaceData.activity_by_actor
+ 266 WorkspaceData.audit_details
+ 279 WorkspaceData.event_scope
+ 287 WorkspaceData._version_recruitment_drafts
+ 298 WorkspaceData.restore
+ 332 WorkspaceData.directory
+ 363 WorkspaceData.update_directory
· 391 WorkspaceData.set_directory_caller
+ 395 WorkspaceData.guild_ids
+ 402 WorkspaceData.event_cards
+ 431 WorkspaceData.hide_event
· 437 WorkspaceData.event_options
+ 441 WorkspaceData.event_detail
+ 461 WorkspaceData.edit_profile_identity
+ 466 WorkspaceData.family_history
+ 474 WorkspaceData.save_family_identity
+ 494 WorkspaceData.remove_visit
+ 511 WorkspaceData.clear_event_history
+ 531 WorkspaceData.event_pages
+ 540 WorkspaceData.templates
+ 549 WorkspaceData.owner_id
+ 554 WorkspaceData.save_owner_id
+ 560 WorkspaceData.edit_template
```
</details>

<details>
<summary>scripts/acceptance/lab.py · Инструменты и проверки · 0 из 2</summary>

```text
· 18 read_baseline
· 30 fixture
```
</details>

<details>
<summary>scripts/benchmark_https.py · Инструменты и проверки · 0 из 2</summary>

```text
· 15 main
· 28 main → run
```
</details>

<details>
<summary>scripts/capture_41_rc10.py · Инструменты и проверки · 0 из 7</summary>

```text
· 28 Fixtures.__init__
· 31 Fixtures.call
· 65 payload
· 69 collect
· 82 markup
· 105 html
· 120 main
```
</details>

<details>
<summary>scripts/capture_41_rc11_discord.py · Инструменты и проверки · 0 из 7</summary>

```text
· 29 profile
· 34 interaction
· 39 collect
· 81 collect → call
· 111 collect → remember
· 182 render
· 219 main
```
</details>

<details>
<summary>scripts/capture_41_rc11_windows.py · Инструменты и проверки · 0 из 1</summary>

```text
· 17 capture
```
</details>

<details>
<summary>scripts/capture_41_rc12.py · Инструменты и проверки · 0 из 5</summary>

```text
· 21 fixtures
· 48 capture
· 72 capture → grab
· 96 capture → capture_dialog
· 97 capture → capture_dialog → snapshot
```
</details>

<details>
<summary>scripts/capture_41_rc12_discord.py · Инструменты и проверки · 0 из 3</summary>

```text
· 25 collect
· 52 collect → screen
· 68 main
```
</details>

<details>
<summary>scripts/capture_family.py · Инструменты и проверки · 0 из 3</summary>

```text
· 17 capture
· 50 capture → shot
· 75 capture → close_role_dialog
```
</details>

<details>
<summary>scripts/capture_journal.py · Инструменты и проверки · 0 из 1</summary>

```text
· 18 capture
```
</details>

<details>
<summary>scripts/capture_maintenance.py · Инструменты и проверки · 0 из 1</summary>

```text
· 15 capture
```
</details>

<details>
<summary>scripts/capture_rc13_staff.py · Инструменты и проверки · 0 из 2</summary>

```text
· 11 main
· 18 main → capture
```
</details>

<details>
<summary>scripts/capture_rc5.py · Инструменты и проверки · 0 из 5</summary>

```text
· 18 capture
· 34 capture → event
· 60 capture → screenshot
· 67 capture → modal
· 69 capture → modal → save
```
</details>

<details>
<summary>scripts/capture_rc6.py · Инструменты и проверки · 0 из 6</summary>

```text
· 18 capture
· 34 capture → event
· 58 capture → screenshot
· 65 capture → modal
· 67 capture → modal → save
· 92 capture → select_people
```
</details>

<details>
<summary>scripts/capture_recruitment.py · Инструменты и проверки · 0 из 4</summary>

```text
· 19 capture
· 72 capture → shot
· 90 capture → modal
· 92 capture → modal → save
```
</details>

<details>
<summary>scripts/capture_ui.py · Инструменты и проверки · 0 из 6</summary>

```text
· 27 capture
· 80 capture → modal
· 82 capture → modal → take
· 126 capture → fake_server
· 131 capture → verified
· 140 capture → capture_verified
```
</details>

<details>
<summary>scripts/check_41_rc6_upgrade.py · Инструменты и проверки · 0 из 2</summary>

```text
· 16 check
· 19 check → old
```
</details>

<details>
<summary>scripts/check_41_rc7_upgrade.py · Инструменты и проверки · 0 из 2</summary>

```text
· 42 check
· 45 check → old
```
</details>

<details>
<summary>scripts/check_headless_rc5.py · Инструменты и проверки · 0 из 2</summary>

```text
· 29 check
· 65 check → query
```
</details>

<details>
<summary>scripts/check_helper_backup.py · Инструменты и проверки · 0 из 2</summary>

```text
· 14 check
· 36 check → rollback
```
</details>

<details>
<summary>scripts/check_manager_ubuntu.py · Инструменты и проверки · 0 из 1</summary>

```text
· 16 check
```
</details>

<details>
<summary>scripts/check_rc3_upgrade.py · Инструменты и проверки · 0 из 1</summary>

```text
· 42 check
```
</details>

<details>
<summary>scripts/check_rc4_upgrade.py · Инструменты и проверки · 0 из 1</summary>

```text
· 25 check
```
</details>

<details>
<summary>scripts/check_rc5_upgrade.py · Инструменты и проверки · 0 из 2</summary>

```text
· 41 check
· 43 check → old
```
</details>

<details>
<summary>scripts/check_staging_rc13.py · Инструменты и проверки · 0 из 4</summary>

```text
· 28 require
· 33 check_database
· 75 check_https
· 102 main
```
</details>

<details>
<summary>scripts/load_test.py · Инструменты и проверки · 0 из 4</summary>

```text
· 16 run
· 35 run → wave
· 37 run → wave → invoke
· 52 run → mark
```
</details>

<details>
<summary>scripts/manager_helper.py · Manager · 26 из 39</summary>

```text
+ 66 arguments
+ 85 digest
+ 90 database_generation
+ 100 version_key
+ 115 release_generation
+ 129 staging_files
· 135 GithubRedirect.redirect_request
+ 145 Manager.__init__
· 158 Manager.run
· 163 Manager.public
+ 179 Manager.checksum
+ 186 Manager.release
+ 200 Manager.release → asset
+ 240 Manager.verified_package
+ 273 Manager.extract
· 299 Manager.stage
+ 328 Manager.stage_health
· 352 Manager.health
+ 387 Manager.active
· 392 Manager.service_state
· 398 Manager.overview
+ 408 Manager.backups
+ 424 Manager.backup
+ 429 Manager.backup_path
+ 435 Manager.verify
· 449 Manager.download_verified
· 452 Manager.download
+ 467 Manager.logs
+ 493 Manager.version_metadata
+ 505 Manager.plan
+ 538 Manager.switch_link
· 544 Manager.service
· 547 Manager.service_access
· 552 Manager.wait_health
+ 563 Manager.restore_data
+ 582 Manager.perform
+ 631 Manager.activate
+ 634 Manager.rollback
· 638 main
```
</details>

<details>
<summary>scripts/manager_inspect.py · Manager · 3 из 9</summary>

```text
+ 35 stamp
· 39 fingerprint
· 50 read_json
· 61 trusted_files
· 66 installed_checks
+ 93 classify
· 121 journal
+ 139 verify_memory
· 198 inventory
```
</details>

<details>
<summary>scripts/manager_replace.py · Manager · 4 из 7</summary>

```text
+ 13 atomic_file
· 36 checked
+ 41 save_previous
+ 48 trial_restore
· 57 audit
· 62 safe_directory
+ 66 transaction
```
</details>

<details>
<summary>scripts/manual_windows.py · Инструменты и проверки · 0 из 3</summary>

```text
· 24 run
· 32 digest
· 37 build
```
</details>

<details>
<summary>scripts/plan_smoke.py · Инструменты и проверки · 0 из 5</summary>

```text
· 8 OfflineOperator.request
· 17 OfflinePeer.call
· 30 check
· 31 check → require
· 35 check → capture
```
</details>

<details>
<summary>scripts/qt_audit.py · Инструменты и проверки · 0 из 2</summary>

```text
· 22 resident_mib
· 30 run
```
</details>

<details>
<summary>scripts/run_rc12_windows_tests.py · Инструменты и проверки · 0 из 1</summary>

```text
· 13 cases
```
</details>

<details>
<summary>scripts/server_backup.py · A10, Manager · 7 из 7</summary>

```text
+ 18 validate
+ 25 snapshot
+ 42 _inventory
+ 59 _hash
+ 64 bundle
+ 94 restore_bundle
+ 127 record
```
</details>

<details>
<summary>scripts/test_maintenance_lab.py · Инструменты и проверки · 0 из 2</summary>

```text
· 15 Health.do_GET
· 22 lab
```
</details>
