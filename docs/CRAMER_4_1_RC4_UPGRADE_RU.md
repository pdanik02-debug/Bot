# Cramer Helper 4.1.0 RC.4 · обновление и откат

Руководство рассчитано на отдельный TEST VPS и тестового Discord-бота. Выпуск предназначен для Ubuntu 24.04 и Windows. Рабочий каталог сервиса — `/opt/cramer/current`, база — `/var/lib/cramer/main.sqlite3`, закрытый HTTPS — порт 8443. Конфигурация, токен и сертификат находятся в `/etc/cramer`. Службы — `cramer.service` и `cramer-backup.timer`.

## Обновление через Server Manager

1. Скачайте из выпуска `CramerServerManager.exe`, пакет Ubuntu и манифесты SHA-256. Для проверки Windows запустите `Get-FileHash -Algorithm SHA256 .\CramerServerManager.exe` и сравните со строкой в `SHA256SUMS.txt`.
2. Если помощник RC.4 ещё не установлен на TEST VPS, установите его один раз из проверенного архива по инструкции Server Manager. Сохраните уже существующие учётные данные SSH и настройки службы. Для первого подключения подтвердите ключ хоста только после сверки отпечатка по независимому каналу.
3. Введите профиль SSH и проверьте обзор. Должны отображаться ожидаемый TEST VPS, работающая служба и её версия. При несовпадении цели остановитесь.
4. Откройте «Резервные копии», создайте копию, дождитесь `PASS` для восстановления и скачайте архив с шифрованием age. Оставьте выбранной копию до обновления.
5. Откройте «Обновления», выберите `v4.1.0-rc.4`, проверьте релиз и выполните staging. Продолжайте только после успешной проверки SHA-256 и staging.
6. Администратор TEST отдельно разрешает переключение. Подготовьте план, проверьте цель, версию и копию, затем подтвердите точный тег. Менеджер остановит службу, создаст финальную проверенную копию и проверит systemd, локальный HTTPS, SQLite и Discord Gateway после запуска.
7. При аварии дождитесь результата автоматического отката. Если менеджер пишет, что восстановление не подтверждено, проверьте `/opt/cramer/manager/recovery.json` по инструкции Server Manager. Повторное переключение блокируется до устранения ошибки.

## Откат через Server Manager

Выберите архив **из RC.3, созданный до обновления**. RC.3 и RC.4 используют SQLite 19, но RC.3 не учитывает ведомости RC.4. Менеджер отклонит архив с данными RC.4 для отката на RC.3. На вкладке «Откат» укажите подготовленную версию `v4.1.0-rc.3`, подготовьте план, сверьте имя архива и подтвердите тег. Изменения после обновления остаются в финальной резервной копии. Финансовую сверку за этот интервал выполните до повторного экспорта выплат.

## Резервный путь PowerShell и SSH

1. В Windows выполните `Get-Command ssh.exe` и `ssh.exe -V`. Если PowerShell не запускается сам по себе, проверьте его отдельно через меню «Пуск». Скрытие консоли в Manager относится к запущенным приложением фоновым процессам.
2. Распакуйте проверенный релиз на TEST VPS и обновите root-owned helper по инструкции Server Manager. Если обновление helper запрещено локальной политикой, остановитесь.
3. Запустите PowerShell. Замените `cramer-operator@test.example` на операторский профиль TEST. Команды используют тот же ограниченный протокол, что и GUI.

```powershell
$target = 'cramer-operator@test.example'
function Invoke-Cramer($Operation, $Arguments = @{}) {
    $request = @{protocol=1; operation=$Operation; arguments=$Arguments} | ConvertTo-Json -Compress
    $reply = $request | ssh.exe -T -o BatchMode=yes -o StrictHostKeyChecking=yes $target 'sudo -n /usr/local/sbin/cramer-manager'
    if ($LASTEXITCODE -ne 0) { throw 'Оператор SSH не подтвердил запрос' }
    $response = $reply | ConvertFrom-Json
    if ($response.error) { throw $response.error }
    $response.result
}
Invoke-Cramer overview
$backup = Invoke-Cramer backup
$backup
Invoke-Cramer release @{tag='v4.1.0-rc.4'}
Invoke-Cramer stage @{tag='v4.1.0-rc.4'}
$plan = Invoke-Cramer plan @{tag='v4.1.0-rc.4'; backup=$backup.file; mode='activate'}
$plan
```

4. При `restore: PASS`, `staging: PASS` и после сверки цели администратор TEST может вручную выполнить `Invoke-Cramer activate @{receipt=$plan.receipt; confirm='v4.1.0-rc.4'}`. В случае тайм-аута проверьте обзор и журнал, прежде чем повторять запрос.
5. Для отката подставьте имя сохранённого архива, созданного до RC.4. После осмотра результата используйте с ним режим `rollback`.

```powershell
$rc3Backup = Read-Host 'Имя архива до RC.4'
$plan = Invoke-Cramer plan @{tag='v4.1.0-rc.3'; backup=$rc3Backup; mode='rollback'}
$plan
# После проверки цели и архива выполните отдельной командой:
# Invoke-Cramer rollback @{receipt=$plan.receipt; confirm='v4.1.0-rc.3'}
```

Для нестандартного порта добавьте `-p НОМЕР` перед параметром `-o BatchMode=yes`. Проверка ключа хоста и криптографическая привязка HTTPS сохраняются. Смена версии Ubuntu в процедуру не входит.
