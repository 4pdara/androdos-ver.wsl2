# בדיקת מנוע ה-WSL על Windows אמיתי (C1–C7)

כל מה שאפשר לבנות ולבדוק על Linux כבר נעשה. הצעדים כאן דורשים מחשב Windows 11
אמיתי עם WSL2. הם מסודרים כך שכל שלב מאמת את השלב שלו בתוכנית (`docs/PLAN.md`).
בסשן המקומי, Claude Code מריץ אותם ומתעד את התוצאות ב-`docs/PLAN.md`.

## לפני שמתחילים

- Windows 11 (או Windows 10 22H2 עם WSL מה-Store), וירטואליזציה מופעלת ב-BIOS.
- אם יש לך הפצות WSL חשובות (למשל Docker Desktop): ההתקנה משנה את `kernel=` ב-
  `%USERPROFILE%\.wslconfig`, וההגדרה הזו חלה על **כל** ההפצות. ההסרה מחזירה את
  הקובץ הקודם.
- בערך 6 GB פנויים בכונן C.

## 1. השגת ה-bundle

מריצים את ה-workflow הידני `WSL engine bundle (container track C7)` על הענף,
ומורידים את ה-artifact `androdos-wsl-bundle`:

```powershell
gh workflow run wsl-bundle.yml --repo 4pdara/androdos-ver.wsl2 --ref ccr-3a3af0bc-pakwci
gh run list --repo 4pdara/androdos-ver.wsl2 --workflow wsl-bundle.yml --limit 1
gh run download <RUN_ID> --repo 4pdara/androdos-ver.wsl2 --name androdos-wsl-bundle --dir C:\AndroDos\bundle
```

אם ה-workflow עדיין לא מופיע (GitHub מריץ ידנית רק workflow שקיים גם בענף
הראשי), מורידים את שלושת ה-artifacts של הריצות האחרונות (`wsl-android-kernel`,
`wsl-android-rootfs`, `wsl-android-images`) ומרכיבים את ה-bundle מקומית:

```powershell
python scripts\wsl-bundle.py --kernel <kernel-dir> --rootfs <rootfs-dir> --images <images-dir> --output C:\AndroDos\bundle
```

## 2. התקנה (C7)

ב-PowerShell רגיל (לא כמנהל):

```powershell
cd C:\AndroDos\bundle
powershell -ExecutionPolicy Bypass -File .\Install-AndroDos.ps1 -Bundle . -AssociateApk
```

- אם WSL לא מותקן: ההתקנה מבקשת להריץ אותה פעם אחת כמנהל, ואחר כך אתחול. אחרי
  האתחול מריצים שוב כמשתמש רגיל.
- אם כבר מוגדרת ליבה אחרת ב-`.wslconfig`: ההתקנה נעצרת. אפשר להמשיך עם `-Force`.
- השלב האחרון (אתחול Android ראשון) לוקח כמה דקות.

**תוצאה צפויה:** בסוף מודפס JSON עם `"ok": true`. היומן נשמר ב-
`%LOCALAPPDATA%\AndroDos\wsl\logs\setup.json`.

## 3. בדיקות לפי שלב

אחרי ההתקנה, הפקודות האלה מריצות את הכלי של המנוע:

```powershell
$wsl = "$env:LOCALAPPDATA\AndroDos\wsl\bin\androdos-wsl.ps1"
powershell -ExecutionPolicy Bypass -File $wsl doctor
```

| שלב | בדיקה | הצלחה |
| --- | --- | --- |
| C1 | `wsl -d AndroDos -u root -- uname -r` ו-`doctor` | `6.18.64.1-microsoft-standard-WSL2+`, `kernel_binderfs` ok |
| C2 | `doctor` | `wslg_socket` ok (בעלים uid 1000), `session_user`, `dnsmasq`, `suspend_patch` ok |
| C3 | `logs\setup.json` | `first_boot.boot_completed: true` |
| C4 | התקנת Markor ופתיחה (סעיף 4) | חלון Windows נפרד לאפליקציה, לחיצה עובדת, הקלדה בעברית |
| C5 | `... $wsl net-check`, ודפדפן או סנכרון בתוך אפליקציה | `ping_ip` ו-`ping_dns` הם true, ו-HTTPS עובד |
| C5 | כותבים קובץ ב-Markor, `... $wsl stop`, ופותחים שוב | הקובץ נשאר |
| C6 | Markor מהתפריט התחל ← AndroDos | נפתח. אחרי סגירת החלון, `status` מראה `session: STOPPED` תוך כחצי דקה |
| C7 | `Uninstall-AndroDos.ps1` (סעיף 6) | `.wslconfig` חוזר, ההפצה נמחקה, הקיצורים נמחקו |

## 4. אפליקציה ראשונה (C4, C6)

```powershell
Invoke-WebRequest https://f-droid.org/repo/net.gsantner.markor_164.apk -OutFile $env:TEMP\markor.apk
powershell -ExecutionPolicy Bypass -File $wsl install $env:TEMP\markor.apk
```

אחר כך פותחים את Markor מהתפריט התחל (תיקייה AndroDos), או בלחיצה כפולה על
ה-APK (אם הותקן עם `-AssociateApk`).

**עברית:** בתוך האפליקציה, Ctrl+Space מחליף בין אנגלית לעברית (זו ההחלפה של
Android, לא של Windows). Alt+Shift של Windows לא משנה את השפה בתוך Android.

## 5. אם משהו לא עובד

| תסמין | מה לעשות |
| --- | --- |
| חלון בגודל 1×1, או שאין חלון | `... $wsl display direct 1280 800` (גודל קבוע). אם זה לא עוזר: `... $wsl display nested` (חלון אחד עם כל Android) |
| כל חלונות WSLg שחורים | בודקים שאין mount על `/mnt/shared_memory`, ואז `wsl --shutdown` |
| אין אינטרנט ב-Android | `... $wsl post-boot` ואחר כך `net-check`. לצרף את הפלט |
| Android לא עולה | `wsl -d AndroDos -u root -- runuser -u androdos -- env XDG_RUNTIME_DIR=/run/user/1000 journalctl --user -u androdos-android -n 200` |
| כללי | `wsl -d AndroDos -u root -- waydroid logcat -d > logcat.txt` |

את הפלט של `doctor`, `setup.json`, `net-check` ושל הבדיקה שנכשלה מעבירים לסשן
המקומי.

## 6. הסרה (C7)

```powershell
powershell -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\AndroDos\wsl\bin\Uninstall-AndroDos.ps1"
```

**תוצאה צפויה:** `wslconfig: restored from backup` (או `removed`, אם הקובץ לא
היה קיים לפני ההתקנה), `distroRemoved: true`. אחרי זה `wsl -l -v` כבר לא מציג את
AndroDos, והפצות אחרות עולות עם הליבה הקודמת.
