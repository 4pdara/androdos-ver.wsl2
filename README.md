# AndroDos — מנוע WSL2 (מסלול הקונטיינר)

הריפו הזה מכיל את **מסלול הקונטיינר** של AndroDos: מערכת Android שלמה (LineageOS 20 / Android 13 של Waydroid) שרצה בקונטיינר LXC מעל ליבת WSL2 של Windows. המטרה היא תאימות רחבה כבר עכשיו, בזמן שהמנוע העצמאי (פורט ישיר של ART ו-Framework ל-Windows, בלי וירטואליזציה) נבנה בריפו הראשי [androdos](https://github.com/4pdara/androdos).

שני הריפוזיטוריז נפרדים בכוונה, כדי שהעבודה לא תתערבב. המנהל של AndroDos יפעיל את המנוע הזה כמנוע חיצוני דרך מתאם (שלב C6).

## מה יש כאן

| נתיב | תוכן |
| --- | --- |
| `wsl/kernel/` | ליבת WSL2 של Microsoft בתג נעול, עם Binder, BinderFS ואפשרויות הרשת ש-Android צריך |
| `wsl/rootfs/` | הפצת Ubuntu noble מינימלית עם LXC ו-Waydroid 1.6.3 (מפתח החתימה וה-hash נעולים) |
| `wsl/images/` | תמונות Android של Waydroid (system VANILLA, vendor MAINLINE) עם גודל ו-SHA-256 נעולים |
| `scripts/` | תסריטי הבנייה והאימות (`wsl-kernel-build.py`, `wsl-rootfs-build.py`, `wsl-images-fetch.py`) |
| `.github/workflows/` | בנייה ב-CI של Linux, עם הוכחות hash כ-artifact |
| `docs/PLAN.md` | תוכנית העבודה C1–C7, דרישות חוויית המשתמש והמצב של כל שלב |

## מצב (5 בדצמבר 2026)

- **C1 ליבה:** נבנתה ב-CI (`6.18.64.1-microsoft-standard-WSL2+`). כל האפשרויות קיימות בקונפיגורציה הסופית.
- **C2 הפצה:** נבנתה ב-CI. 430 חבילות, 313 MB, בלי תעודת proxy של הבנייה.
- **C3 תמונות Android:** נעולות ומאומתות ב-CI מול אינדקס ה-OTA הרשמי.
- **C4–C7:** טרם התחילו. דורשים מחשב Windows אמיתי עם WSL2. לשרתי GitHub של Windows אין nested virtualization.

שום דבר עוד לא רץ על WSL2 אמיתי. כל טענת הצלחה מעבר לבנייה תסומן "לא אומת" עד לבדיקה על מחשב אמיתי.

## היסטוריה

העבודה התחילה בריפו `androdos` (ענף `ccr-c55602af-jrd5ji`) והועברה לכאן ב-5 בדצמבר 2026. הרצות ה-CI שמוזכרות ב-`docs/PLAN.md` שייכות לריפו ההוא.
